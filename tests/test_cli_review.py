"""CLI tests for ``gtm-linear review``."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx2 as httpx
import pytest
import respx
from typer.testing import CliRunner

from gtm_linear.cli import app
from tests.conftest import API_URL

runner = CliRunner()
AUTH = {"LINEAR_API_KEY": "lin_api_test"}
REVIEW_URL = (
    "https://linear.app/acme/review/keep-transient-verdict-d6e9367a84ce"
)
SLUG_SUFFIX = "d6e9367a84ce"
PR_ID = "677036e1-f07c-4165-b035-8c6587350ce1"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.chdir(tmp_path)
    for key in ("LINEAR_API_KEY", "LINEAR_BASE_URL", "LINEAR_TIMEOUT"):
        monkeypatch.delenv(key, raising=False)


def _review_node() -> dict[str, Any]:
    return {
        "id": "diff-1",
        "slugId": SLUG_SUFFIX,
        "createdAt": "2026-01-01T00:00:00.000Z",
        "updatedAt": "2026-01-02T00:00:00.000Z",
        "fileCount": 3.0,
        "additions": 10.0,
        "deletions": 4.0,
        "pullRequest": {
            "id": PR_ID,
            "title": "Keep transient verdict when logging failures",
            "url": "https://github.com/acme/widgets/pull/446",
            "status": "merged",
            "sourceBranch": "feature/msg-1931",
            "targetBranch": "main",
            "number": 446.0,
            "slugId": SLUG_SUFFIX,
        },
    }


def test_review_json_accepts_review_url() -> None:
    sent: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        assert body["variables"]["id"] == REVIEW_URL  # noqa: S101
        return httpx.Response(200, json={"data": {"diff": _review_node()}})

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["review", REVIEW_URL, "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0, result.output  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["slugId"] == SLUG_SUFFIX  # noqa: S101
    assert payload["pullRequest"]["number"] == 446  # noqa: S101
    op = re.search(r"(?:query|mutation)\s+(\w+)", sent[0]["query"]).group(1)
    assert op == "GetReview"  # noqa: S101


def test_review_slug_suffix_uses_get_review() -> None:
    sent: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        assert body["variables"]["id"] == SLUG_SUFFIX  # noqa: S101
        return httpx.Response(200, json={"data": {"diff": _review_node()}})

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["review", f"keep-transient-verdict-{SLUG_SUFFIX}", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0, result.output  # noqa: S101
    assert sent  # noqa: S101


def test_review_not_found_exits_nonzero() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "errors": [
                    {
                        "message": "Entity not found: Diff",
                        "extensions": {
                            "userPresentableMessage": "Could not find referenced Diff",
                        },
                    },
                ],
            },
        )

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(app, ["review", "missing-slug"], env=AUTH)
    assert result.exit_code == 1  # noqa: S101
    assert "no review found" in result.output  # noqa: S101