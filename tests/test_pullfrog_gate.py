"""Tests for scripts/pullfrog_gate.js, the Pullfrog merge-gate decision."""

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parent.parent / "scripts" / "pullfrog_gate.js"

# CI (ci/main.py, used by .rwx/tests.yml) sets REQUIRE_NODE so a missing node
# fails the node-dependent tests instead of skipping them.
needs_node = pytest.mark.skipif(
    shutil.which("node") is None and not os.environ.get("REQUIRE_NODE"),
    reason="node not installed",
)


def _line(*, approve: bool, summary: str = "s") -> str:
    payload = json.dumps({"approve": approve, "summary": summary}).encode()
    return "::pullfrog-output::" + base64.b64encode(payload).decode()


def _run(
    tmp_path: Path,
    log: str,
    model: str,
    trusted: str,
) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "log"
    path.write_text(log)
    return subprocess.run(  # noqa: S603  # nosec B607
        ["node", str(GATE), str(path), model, trusted],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )


@needs_node
def test_trusted_approve_passes(tmp_path: Path) -> None:
    r = _run(tmp_path, _line(approve=True), "m", "1")
    assert r.returncode == 0
    assert "APPROVE" in r.stdout


@needs_node
def test_untrusted_approve_fails(tmp_path: Path) -> None:
    r = _run(tmp_path, _line(approve=True), "free", "0")
    assert r.returncode == 1
    assert "APPROVAL NOT TRUSTED" in r.stderr


@needs_node
def test_untrusted_request_changes_fails(tmp_path: Path) -> None:
    r = _run(tmp_path, _line(approve=False, summary="fix x"), "free", "0")
    assert r.returncode == 1
    assert "CHANGES NEEDED" in r.stderr


@needs_node
def test_trusted_request_changes_fails(tmp_path: Path) -> None:
    assert _run(tmp_path, _line(approve=False), "m", "1").returncode == 1


@needs_node
def test_no_verdict_fails(tmp_path: Path) -> None:
    r = _run(tmp_path, "nothing here", "", "0")
    assert r.returncode == 1
    assert "no verdict" in r.stderr


@needs_node
def test_multiple_verdict_lines_fail(tmp_path: Path) -> None:
    r = _run(tmp_path, _line(approve=False) + "\n" + _line(approve=True), "m", "1")
    assert r.returncode == 1
    assert "AMBIGUOUS VERDICT" in r.stderr


@needs_node
def test_identical_verdict_lines_are_one_verdict(tmp_path: Path) -> None:
    log = _line(approve=True) + "\nsummary\n" + _line(approve=True) + "\n"
    assert _check("check-verdict", log).returncode == 0
    assert _run(tmp_path, log, "m", "1").returncode == 0


# Runner-shaped log: ANSI progress and spinner lines on their own lines, the
# verdict on its own line. Synthetic: no real pullfrog@0.1.131 log is
# available offline; replace with a captured one when a run log is at hand.
RUNNER_LOG = (
    "\x1b[2m\u280b reviewing\x1b[0m\r\u2819 reviewing\r\n"
    "\x1b[32m\u2714\x1b[0m set_output called\r\n"
    + _line(approve=True, summary="ok")
    + "\r\n"
    "\x1b[2mdone\x1b[0m\r\n"
)


@needs_node
def test_runner_shaped_log_accepted(tmp_path: Path) -> None:
    assert _check("check-verdict", RUNNER_LOG).returncode == 0
    r = _run(tmp_path, RUNNER_LOG, "m", "1")
    assert r.returncode == 0
    assert "APPROVE" in r.stdout


@needs_node
def test_ansi_prefixed_verdict_rejected(tmp_path: Path) -> None:
    log = "\x1b[0m" + _line(approve=True)
    assert _check("check-verdict", log).returncode == 1
    assert "no verdict" in _run(tmp_path, log, "m", "1").stderr


@needs_node
def test_verdict_must_start_its_line(tmp_path: Path) -> None:
    r = _run(tmp_path, "model said: " + _line(approve=True), "m", "1")
    assert r.returncode == 1
    assert "no verdict" in r.stderr


@needs_node
def test_verdict_amid_other_lines_passes(tmp_path: Path) -> None:
    assert (
        _run(tmp_path, "log\n" + _line(approve=True) + "\nmore\n", "m", "1").returncode
        == 0
    )


@needs_node
@pytest.mark.parametrize("payload", ["abc", base64.b64encode(b"not json").decode()])
def test_malformed_verdict_fails(tmp_path: Path, payload: str) -> None:
    r = _run(tmp_path, "::pullfrog-output::" + payload, "m", "1")
    assert r.returncode == 1
    assert "MALFORMED VERDICT" in r.stderr


@needs_node
def test_missing_summary_prints_empty(tmp_path: Path) -> None:
    payload = base64.b64encode(json.dumps({"approve": True}).encode()).decode()
    r = _run(tmp_path, "::pullfrog-output::" + payload, "m", "1")
    assert r.returncode == 0
    assert "undefined" not in r.stdout


@needs_node
@pytest.mark.parametrize("payload", ["null", "[]", '"x"', "1"])
def test_non_object_json_fails(tmp_path: Path, payload: str) -> None:
    line = "::pullfrog-output::" + base64.b64encode(payload.encode()).decode()
    r = _run(tmp_path, line, "m", "1")
    assert r.returncode == 1
    assert "MALFORMED VERDICT" in r.stderr


@needs_node
@pytest.mark.parametrize("trusted", ["0", "", "true", "2"])
def test_only_trusted_one_can_approve(tmp_path: Path, trusted: str) -> None:
    r = _run(tmp_path, _line(approve=True), "m", trusted)
    assert r.returncode == 1


@needs_node
def test_gate_runs_from_process_substitution(tmp_path: Path) -> None:
    """Production runs the gate and log as /dev/fd pipes; mirror that."""
    log = tmp_path / "log"
    log.write_text(_line(approve=True))
    r = subprocess.run(  # noqa: S603  # nosec B607
        [  # noqa: S607
            "bash",
            "-c",
            'node --preserve-symlinks-main <(cat "$0") <(cat "$1") m 1',
            str(GATE),
            str(log),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stderr
    assert "APPROVE" in r.stdout


def _check(mode: str, stdin: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603  # nosec B607
        ["node", str(GATE), mode],  # noqa: S607
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


def test_workflow_uses_shared_checks() -> None:
    wf_path = GATE.parent.parent / ".rwx" / "pullfrog.yml"
    if not wf_path.exists():
        pytest.skip(".rwx is excluded from the CI container (ci/main.py EXCLUDE)")
    wf = wf_path.read_text()
    assert "check-attempts" in wf
    assert "check-verdict" in wf
    assert "tee -a /dev/stderr" in wf


@needs_node
@pytest.mark.parametrize(
    ("table", "ok"),
    [
        ("m|1|1|1|20m\nkilo|||1|20m", True),
        ("m|1|1|1|20m\nfree|1|1|0|20m", True),
        ("m|1|1|0|20m\nkilo|||1|20m", False),
        ("free|1|1|0|1m\nfree2|1|1|0|1m", False),
        ("m|1|1|yes|20m", False),
        ("m|1|1||20m", False),
        ("m|1|1|1|20m\n\n  \n", True),
        ("m|1|1|1|", True),
        ("m||1|1|20m", False),
        ("m|1||1|20m", False),
        ("m|x|1|1|20m", False),
        ("m|0|1|1|20m", False),
        ("m|1|-1|1|20m", False),
        ("m|1|1|1|20", False),
        ("m|1|1|1|20 m", False),
        ("kilo|||1|2x", False),
        ("kilo|||1|0m", False),
        ("m|1|1|1|0s", False),
        ("m|1|1|1|20m|extra", False),
        ("m|1|1|1", False),
    ],
)
def test_attempts_validation(table: str, ok: bool) -> None:  # noqa: FBT001
    r = _check("check-attempts", table + "\n")
    assert (r.returncode == 0) is ok, r.stderr


@needs_node
def test_attempts_error_names_entry() -> None:
    r = _check("check-attempts", "a|1|1|0|1m\nb|1|1|1|1m\n")
    assert "entry b follows an untrusted entry" in r.stderr


@needs_node
@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_check_verdict_accepts_crlf(eol: str) -> None:
    assert (
        _check("check-verdict", "log" + eol + _line(approve=True) + eol).returncode == 0
    )


@needs_node
@pytest.mark.parametrize(
    "log",
    [
        "",
        _line(approve=True) + "\n" + _line(approve=False),
        "x " + _line(approve=True),
        "spinner\r" + _line(approve=True),
        "x\u2028" + _line(approve=True),
        "x\u2029" + _line(approve=True),
        "::pullfrog-output::abc",
        "::pullfrog-output::" + base64.b64encode(b"[]").decode(),
        "::pullfrog-output::" + base64.b64encode(b"null").decode(),
    ],
)
def test_check_verdict_rejects(log: str) -> None:
    assert _check("check-verdict", log).returncode == 1


@needs_node
@pytest.mark.parametrize("prefix", ["spinner\r", "x\u2028", "x\u2029"])
def test_gate_and_check_agree_on_embedded_separators(
    tmp_path: Path,
    prefix: str,
) -> None:
    log = prefix + _line(approve=True)
    assert _check("check-verdict", log).returncode == 1
    assert "no verdict" in _run(tmp_path, log, "m", "1").stderr


@needs_node
def test_untrusted_approve_without_model_blames_no_attempt(tmp_path: Path) -> None:
    r = _run(tmp_path, _line(approve=True), "", "0")
    assert r.returncode == 1
    assert "no attempt produced an accepted verdict" in r.stderr
    assert "untrusted fallback model" not in r.stderr
