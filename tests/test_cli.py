"""Tests for the shipped CLI (:mod:`gtm_linear.cli`).

The CLI is exercised end to end: ``CliRunner`` drives the Typer app while
``respx`` serves the wire payloads each underlying operation expects, so the
tests cover argument parsing, auth resolution, output rendering, and exit codes
through the real command stack rather than mocked-out command bodies.

``main()`` is the one piece CliRunner cannot drive faithfully (it wraps the app
with the ``LinearAPIError`` / transport → stderr + exit 1 mapping), so its
tests invoke it directly with ``sys.argv`` patched and capture stderr via
``capsys``.
"""

from __future__ import annotations

import errno
import json
import os
import re
import sys
from typing import TYPE_CHECKING, Any

import httpx2 as httpx
import pytest
import respx
from pydantic import ValidationError
from pydantic_core import PydanticCustomError
from typer.testing import CliRunner

from gtm_linear import (
    LinearAPIError,
    LinearPaginationError,
    LinearWorkflow,
    __version__,
)
from gtm_linear.cli import (
    _ANSI_SEQUENCES,
    _DotenvApiKey,
    _display_width,
    _parse_priority,
    _priority_label,
    app,
    main,
)
from tests.conftest import API_URL, issue_payload, page_info_payload, user_payload


def _plain(output: str) -> str:
    r"""Strip ANSI styling from rendered output.

    Under colored Rich rendering (CI sets FORCE_COLOR/GITHUB_ACTIONS), option
    names are split by escape sequences — ``'-\\x1b[0m\\x1b[1;36m-team'`` — so
    plain-text assertions on styled tokens must run against de-styled output.
    """
    return _ANSI_SEQUENCES.sub("", output)


if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

runner = CliRunner()


# Every mock-suite test runs isolated from the host: pydantic-settings matches
# env names case-insensitively, so clear every casing of LINEAR_* (a
# differently-cased export in a developer's shell could otherwise leak in),
# and run from an empty directory so no .env / .env.local can satisfy auth or
# redirect the respx-mocked endpoint. Tests then set exactly what they intend,
# via CliRunner env= or monkeypatch. Live (network-marked) tests opt out: they
# need the real environment and the repository's own dotenv files.
@pytest.fixture(autouse=True)
def _isolated_linear_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    request: Any,
) -> None:
    if request.node.get_closest_marker("network"):  # pragma: no cover - marker gate
        return
    for name in [n for n in os.environ if n.upper().startswith("LINEAR_")]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


# CliRunner env overrides os.environ for the duration of one invocation, which
# also outranks dotenv files for variables it sets.
AUTH = {"LINEAR_API_KEY": "lin_api_test"}

TEAM_PAYLOAD: dict[str, Any] = {"id": "team-1", "key": "ENG", "name": "Engineering"}


def search_result_payload(
    issue_id: str = "iss-1",
    *,
    team: dict[str, Any] | None = None,
    project: bool = True,
) -> dict[str, Any]:
    """A Linear search hit including the team projection the CLI now selects."""
    payload = issue_payload(issue_id, project=project)
    payload["team"] = team if team is not None else {
        "id": TEAM_PAYLOAD["id"],
        "key": TEAM_PAYLOAD["key"],
    }
    return payload


def _named(query: str, operation: str) -> bool:
    """Exact operation-name match, including mutations."""
    return re.search(rf"(?:query|mutation)\s+{operation}\b", query) is not None


def _graphql_router(
    *,
    team: dict[str, Any] | None = TEAM_PAYLOAD,
    issue_exists: bool = True,
    issues: list[dict[str, Any]] | None = None,
    search_issues: list[dict[str, Any]] | None = None,
    workflow_states: list[dict[str, Any]] | None = None,
    more: bool = False,
    users: list[dict[str, Any]] | None = None,
    projects: list[dict[str, Any]] | None = None,
    labels: list[dict[str, Any]] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    """Respx side effect serving each CLI operation by GraphQL document name.

    ``team=None`` means "no team matches the requested key" so the not-found
    path can be exercised without a second router. ``more=True`` makes the
    issue/search pages claim a next page, for truncation-note tests.
    """
    resolved_issues = [issue_payload("iss-1")] if issues is None else issues
    resolved_search = (
        [search_result_payload("iss-1")]
        if search_issues is None
        else search_issues
    )
    resolved_states = [] if workflow_states is None else workflow_states

    def respond(request: httpx.Request) -> httpx.Response:  # noqa: PLR0912
        query = json.loads(request.content)["query"]
        if _named(query, "GetViewer"):
            data: dict[str, Any] = {"viewer": user_payload()}
        elif _named(query, "GetUser"):
            user_id = json.loads(request.content)["variables"]["id"]
            data = {"user": user_payload(user_id)}
        elif _named(query, "CliResolveUser"):
            data = {
                "users": {
                    "nodes": [{"displayName": "alice", **u} for u in users or []],
                },
            }
        elif _named(query, "CliResolveProject"):
            data = {"projects": {"nodes": projects or []}}
        elif _named(query, "CliResolveLabel"):
            # Two labels per page so tests can prove the CLI follows cursors.
            all_labels = labels or []
            start = int(json.loads(request.content)["variables"].get("after") or 0)
            end = start + 2
            data = {
                "issueLabels": {
                    "nodes": all_labels[start:end],
                    "pageInfo": page_info_payload(
                        has_next=end < len(all_labels),
                        end=str(end),
                    ),
                },
            }
        elif _named(query, "CliIssueTeam"):
            data = {"issue": {"id": "iss-1", "team": {"id": "team-1", "key": "ENG"}}}
        elif _named(query, "GetTeam"):
            data = {"team": team}
        elif _named(query, "GetTeamByKey") or _named(query, "CliResolveTeamName"):
            data = {"teams": {"nodes": [team] if team else []}}
        elif _named(query, "GetIssueStateLabels"):
            data = {
                "issue": {
                    "id": "iss-1",
                    "identifier": "ENG-1",
                    "state": {"id": "s-1", "name": "Todo"},
                    "labels": {"nodes": [{"id": "l-1", "name": "Backend"}]},
                },
            }
        elif _named(query, "GetIssue"):
            data = {
                "issue": issue_payload("iss-1") if issue_exists else None,
            }
        elif "mutation CreateIssue" in query:
            data = {
                "issueCreate": {
                    "success": True,
                    "issue": issue_payload("created-1"),
                },
            }
        elif _named(query, "BatchCreateIssues"):
            issues_input = json.loads(request.content)["variables"]["input"]["issues"]
            created_nodes = []
            for index, item in enumerate(issues_input):
                node = issue_payload(f"iss-{index + 1}")
                node["title"] = item["title"]
                node["identifier"] = f"ENG-{index + 1}"
                created_nodes.append(node)
            data = {
                "issueBatchCreate": {
                    "success": True,
                    "issues": created_nodes,
                },
            }
        elif "mutation UpdateIssue" in query:
            data = {
                "issueUpdate": {
                    "success": True,
                    "issue": issue_payload("iss-1"),
                },
            }
        elif "mutation CreateComment" in query:
            data = {
                "commentCreate": {
                    "success": True,
                    "comment": {
                        "id": "comment-1",
                        "body": "A comment",
                        "url": "https://linear.app/x/comment-1",
                        "createdAt": "2025-01-01T00:00:00Z",
                    },
                },
            }
        elif _named(query, "ListIssues"):
            data = {
                "issues": {
                    "nodes": resolved_issues,
                    "pageInfo": page_info_payload(has_next=more),
                },
            }
        elif _named(query, "ListWorkflowStates"):
            data = {
                "workflowStates": {
                    "nodes": resolved_states,
                    "pageInfo": page_info_payload(),
                },
            }
        elif _named(query, "SearchIssues"):
            data = {
                "searchIssues": {
                    "nodes": resolved_search,
                    "pageInfo": page_info_payload(has_next=more),
                },
            }
        elif _named(query, "CliTeams"):
            # The generated document the `teams` command executes.
            data = {
                "teams": {
                    "nodes": [team] if team else [],
                    "pageInfo": page_info_payload(has_next=more),
                },
            }
        else:
            raise AssertionError(f"unexpected GraphQL document: {query[:40]!r}")
        return httpx.Response(200, json={"data": data})

    return respond


def _sent_variables(route: respx.Route, operation: str) -> dict[str, Any]:
    """Variables of the one request whose GraphQL document is ``operation``."""
    bodies = [json.loads(call.request.content) for call in route.calls]
    matches = [b for b in bodies if _named(b["query"], operation)]
    assert len(matches) == 1  # noqa: S101
    return matches[0]["variables"]


def test_help_lists_every_command() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0  # noqa: S101
    for command in ("viewer", "teams", "issues", "issue", "search"):
        assert command in result.output  # noqa: S101
    issue_help = runner.invoke(app, ["issue", "--help"])
    assert issue_help.exit_code == 0  # noqa: S101
    for subcommand in ("create", "update", "comment"):
        assert subcommand in issue_help.output  # noqa: S101


def test_bare_invocation_prints_help() -> None:
    """Guard the no_args_is_help + invoke_without_command combination.

    invoke_without_command exists so ``--version`` works without a subcommand.
    A bare invocation is a *usage error*: the full help text is printed with
    exit code 2. That contract is stable because typer>=0.27 vendors its own
    CLI engine (``typer._click``) — the behavior moves only with a typer
    major bump, not with whatever unrelated ``click`` lands in the tree.
    """
    result = runner.invoke(app, [])
    assert result.exit_code == 2  # noqa: S101
    assert "Usage:" in result.output  # noqa: S101
    assert "viewer" in result.output  # noqa: S101


def test_version_flag_prints_package_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0  # noqa: S101
    assert f"gtm-linear {__version__}" in result.output  # noqa: S101


def test_viewer_prints_the_authenticated_user() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["viewer"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "Alice <alice@example.com>" in result.output  # noqa: S101


def test_viewer_json_is_machine_readable() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["viewer", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout) == {  # noqa: S101
        "id": "u-1",
        "name": "Alice",
        "email": "alice@example.com",
    }


def test_teams_lists_key_name_and_id() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["teams"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "ENG" in result.output  # noqa: S101
    assert "Engineering" in result.output  # noqa: S101


def test_teams_pads_the_key_column_by_display_width() -> None:
    """A CJK key must not skew the name column; padding follows display width."""
    nodes = [
        {"id": "t-1", "key": "中文", "name": "One"},
        {"id": "t-2", "key": "ENG", "name": "Two"},
    ]

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {"teams": {"nodes": nodes, "pageInfo": page_info_payload()}},
            },
        )

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(app, ["teams"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    lines = result.output.splitlines()

    def _column_of(line: str, text: str) -> int:
        # str.index measures code points; alignment lives in display columns.
        return _display_width(line[: line.index(text)])

    assert _column_of(lines[0], "One") == _column_of(lines[1], "Two")  # noqa: S101


def test_teams_json_returns_raw_nodes() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["teams", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout) == [TEAM_PAYLOAD]  # noqa: S101


def test_teams_empty_state_prints_a_message() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(team=None))
        result = runner.invoke(app, ["teams"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "no teams found" in result.output  # noqa: S101


@pytest.mark.parametrize(
    "body",
    [
        {"data": {"teams": None}},
        {"data": {}},
        {"data": {"teams": {"nodes": [{"id": "t-1", "key": "ENG"}]}}},
        # Non-string fields would make the sanitizer raise TypeError.
        {"data": {"teams": {"nodes": [{"id": "t-1", "key": 7, "name": "Eng"}]}}},
    ],
)
def test_teams_malformed_response_fails_cleanly(body: dict[str, Any]) -> None:
    """Raw-GraphQL shape surprises must become an error line, not a traceback."""
    with respx.mock:
        respx.post(API_URL).mock(return_value=httpx.Response(200, json=body))
        result = runner.invoke(app, ["teams"], env=AUTH)
    assert result.exit_code == 1  # noqa: S101
    assert "unexpected teams response" in result.output  # noqa: S101


def test_teams_notes_when_page_info_says_more_exist() -> None:
    """The note follows pageInfo, like issues and search — not a full-page guess."""
    nodes = [
        {"id": f"t-{n}", "key": f"T{n:02d}", "name": f"Team {n}"} for n in range(3)
    ]

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "teams": {
                        "nodes": nodes,
                        "pageInfo": page_info_payload(has_next=True),
                    },
                },
            },
        )

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(app, ["teams", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    # The truncation note goes to stderr, so combined output has it…
    assert "more teams may exist" in result.output  # noqa: S101
    # …while stdout remains pure JSON for piped consumers.
    assert len(json.loads(result.stdout)) == 3  # noqa: S101


def test_teams_does_not_cry_wolf_on_an_exactly_full_page() -> None:
    """100 teams with pageInfo denying a next page must not print the note."""
    nodes = [
        {"id": f"t-{n}", "key": f"T{n:02d}", "name": f"Team {n}"} for n in range(100)
    ]

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "teams": {
                        "nodes": nodes,
                        "pageInfo": page_info_payload(has_next=False),
                    },
                },
            },
        )

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(app, ["teams", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "more teams may exist" not in result.output  # noqa: S101
    assert len(json.loads(result.stdout)) == 100  # noqa: S101


def test_issues_open_by_default_filters_and_sorts() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["issues", "--team", "ENG"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "ENG-1" in result.output  # noqa: S101
    assert "complete: all matching issues fetched" in result.output  # noqa: S101
    assert "Hello" in result.output  # noqa: S101
    # Open-listing contract: unfinished states excluded, newest update first.
    assert _sent_variables(route, "ListIssues") == {  # noqa: S101
        "filter": {
            "team": {"id": {"eq": "team-1"}},
            "state": {"type": {"nin": ["completed", "canceled"]}},
        },
        "first": 25,
        "after": None,
        "includeArchived": False,
        "orderBy": "updatedAt",
    }


def test_issues_notes_when_more_results_exist() -> None:
    """A full page means more issues exist behind an unfollowed cursor."""
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(more=True))
        result = runner.invoke(
            app,
            ["issues", "--team", "ENG", "--limit", "1"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert "note: showing the first 1; more issues may exist" in result.output  # noqa: S101


def test_issues_json_stays_parseable_alongside_the_note() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(more=True))
        result = runner.invoke(
            app,
            ["issues", "--team", "ENG", "--limit", "1", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    # The note lands on stderr; stdout remains pure JSON.
    assert json.loads(result.stdout)[0]["identifier"] == "ENG-1"  # noqa: S101
    assert "more issues may exist" in result.output  # noqa: S101


def test_issues_all_fetches_pages_and_emits_completion_metadata() -> None:
    base = _graphql_router()
    calls: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        query = body["query"]
        if _named(query, "ListIssues"):
            variables = body["variables"]
            calls.append(variables)
            second_page = variables["after"] is not None
            issue = issue_payload("iss-2" if second_page else "iss-1")
            issue["identifier"] = "ENG-2" if second_page else "ENG-1"
            return httpx.Response(
                200,
                json={
                    "data": {
                        "issues": {
                            "nodes": [issue],
                            "pageInfo": page_info_payload(
                                has_next=not second_page,
                                end="cursor-2" if second_page else "cursor-1",
                            ),
                        },
                    },
                },
            )
        return base(request)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["issues", "--team", "ENG", "--all", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert [item["identifier"] for item in payload["results"]] == ["ENG-1", "ENG-2"]  # noqa: S101
    assert payload["complete"] is True  # noqa: S101
    assert payload["truncated"] is False  # noqa: S101
    assert [variables["after"] for variables in calls] == [None, "cursor-1"]  # noqa: S101
    assert [variables["first"] for variables in calls] == [100, 100]  # noqa: S101


def test_bounded_issue_limit_stops_mid_page_after_following_cursor() -> None:
    base = _graphql_router()
    calls: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if _named(body["query"], "ListIssues"):
            variables = body["variables"]
            calls.append(variables)
            second_page = variables["after"] is not None
            ids = ["iss-3", "iss-4"] if second_page else ["iss-1", "iss-2"]
            nodes = [issue_payload(issue_id) for issue_id in ids]
            for offset, issue in enumerate(nodes):
                issue["identifier"] = (
                    f"ENG-{3 + offset}" if second_page else f"ENG-{1 + offset}"
                )
            return httpx.Response(
                200,
                json={
                    "data": {
                        "issues": {
                            "nodes": nodes,
                            "pageInfo": page_info_payload(
                                has_next=not second_page,
                                end="cursor-2" if second_page else "cursor-1",
                            ),
                        },
                    },
                },
            )
        return base(request)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["issues", "--team", "ENG", "--limit", "3", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    # The JSON array contract for bounded invocations is unchanged, and only
    # three nodes are emitted even though the second response contains two.
    assert [item["identifier"] for item in json.loads(result.stdout)] == [  # noqa: S101
        "ENG-1",
        "ENG-2",
        "ENG-3",
    ]
    assert [variables["after"] for variables in calls] == [None, "cursor-1"]  # noqa: S101
    assert all(variables["first"] == 3 for variables in calls)  # noqa: S101
    assert "more issues may exist" in result.output  # noqa: S101


def test_search_notes_when_more_results_exist() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(more=True))
        result = runner.invoke(app, ["search", "zotero", "--limit", "1"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "note: showing the first 1; more results may exist" in result.output  # noqa: S101


def test_search_all_fetches_pages_and_emits_completion_metadata() -> None:
    base = _graphql_router()
    calls: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if _named(body["query"], "SearchIssues"):
            variables = body["variables"]
            calls.append(variables)
            second_page = variables["after"] is not None
            issue = search_result_payload(
                "search-2" if second_page else "search-1",
            )
            issue["identifier"] = "ENG-2" if second_page else "ENG-1"
            return httpx.Response(
                200,
                json={
                    "data": {
                        "searchIssues": {
                            "nodes": [issue],
                            "pageInfo": page_info_payload(
                                has_next=not second_page,
                                end="search-cursor-2"
                                if second_page
                                else "search-cursor-1",
                            ),
                        },
                    },
                },
            )
        return base(request)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["search", "term", "--all", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert [item["identifier"] for item in payload["results"]] == ["ENG-1", "ENG-2"]  # noqa: S101
    assert payload["complete"] is True  # noqa: S101
    assert payload["truncated"] is False  # noqa: S101
    assert [variables["after"] for variables in calls] == [None, "search-cursor-1"]  # noqa: S101
    assert [variables["first"] for variables in calls] == [100, 100]  # noqa: S101


@pytest.mark.parametrize(
    "cursor_mode",
    [
        "missing",
        "repeated",
    ],
    ids=["missing-cursor", "repeated-cursor"],
)
def test_all_marks_cursor_guard_stops_as_truncated(
    cursor_mode: str,
) -> None:
    first_cursor = None if cursor_mode == "missing" else "cursor-1"
    second_page = cursor_mode == "repeated"
    base = _graphql_router()
    calls: list[str | None] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if _named(body["query"], "SearchIssues"):
            after = body["variables"]["after"]
            calls.append(after)
            is_second = after is not None
            if second_page and not is_second:
                has_next = True
                end_cursor = first_cursor
            else:
                has_next = True
                end_cursor = first_cursor
            return httpx.Response(
                200,
                json={
                    "data": {
                        "searchIssues": {
                            "nodes": [
                                search_result_payload(f"search-{len(calls)}"),
                            ],
                            "pageInfo": page_info_payload(
                                has_next=has_next,
                                end=end_cursor,
                            ),
                        },
                    },
                },
            )
        return base(request)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["search", "term", "--all", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["complete"] is False  # noqa: S101
    assert payload["truncated"] is True  # noqa: S101
    assert len(calls) == (2 if second_page else 1)  # noqa: S101


def test_search_all_surfaces_stalled_pagination_error() -> None:
    base = _graphql_router()
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        body = json.loads(request.content)
        if _named(body["query"], "SearchIssues"):
            calls += 1
            return httpx.Response(
                200,
                json={
                    "data": {
                        "searchIssues": {
                            "nodes": [],
                            "pageInfo": page_info_payload(
                                has_next=True,
                                end=f"empty-{calls}",
                            ),
                        },
                    },
                },
            )
        return base(request)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["search", "term", "--all"],
            env=AUTH,
        )
    assert result.exit_code == 1  # noqa: S101
    assert isinstance(result.exception, LinearPaginationError)  # noqa: S101
    assert calls == 3  # noqa: S101


@pytest.mark.parametrize(
    ("args", "operation", "connection"),
    [
        (["issues", "--team", "ENG", "--all", "--json"], "ListIssues", "issues"),
        (["search", "term", "--all", "--json"], "SearchIssues", "searchIssues"),
    ],
)
def test_all_json_stall_emits_partial_results_and_error(
    args: list[str],
    operation: str,
    connection: str,
) -> None:
    base = _graphql_router()
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        query = json.loads(request.content)["query"]
        if not _named(query, operation):
            return base(request)
        calls += 1
        nodes = [search_result_payload("iss-1")] if calls == 1 else []
        if nodes and operation == "SearchIssues":
            nodes[0]["identifier"] = "ENG-1"
        elif nodes:
            nodes = [issue_payload("iss-1")]
            nodes[0]["identifier"] = "ENG-1"
        return httpx.Response(
            200,
            json={
                "data": {
                    connection: {
                        "nodes": nodes,
                        "pageInfo": page_info_payload(
                            has_next=True,
                            end=f"cursor-{calls}",
                        ),
                    },
                },
            },
        )

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(app, args, env=AUTH)

    assert result.exit_code == 1  # noqa: S101
    assert result.stderr == ""  # noqa: S101
    payload = json.loads(result.stdout)
    assert [issue["identifier"] for issue in payload["results"]] == ["ENG-1"]  # noqa: S101
    assert payload["complete"] is False  # noqa: S101
    assert payload["truncated"] is True  # noqa: S101
    assert "hasnextpage stayed true" in payload["error"].casefold()  # noqa: S101
    assert calls == 4  # noqa: S101


def test_issues_normalizes_lowercase_team_keys() -> None:
    """`--team eng` must resolve like `--team ENG`, matching `issue`'s casing."""
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["issues", "--team", "eng"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "GetTeamByKey") == {"key": "ENG"}  # noqa: S101


@pytest.mark.parametrize("empty", ["", "   "])
def test_empty_team_key_is_a_usage_error(empty: str) -> None:
    """An empty --team fails at parse time, not after a network round trip."""
    with respx.mock:
        result = runner.invoke(app, ["issues", "--team", empty], env=AUTH)
    assert result.exit_code == 2  # noqa: S101
    assert "--team" in _plain(result.output)  # noqa: S101


def test_issues_state_all_keeps_completed_and_canceled() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issues", "--team", "ENG", "--state", "all", "--limit", "3"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "ListIssues") == {  # noqa: S101
        "filter": {"team": {"id": {"eq": "team-1"}}},
        "first": 3,
        "after": None,
        "includeArchived": False,
        "orderBy": "updatedAt",
    }


def test_issues_filter_by_exact_state_priority_assignee_and_label() -> None:
    state = {
        "id": "state-1",
        "name": "In Progress",
        "type": "started",
        "color": "#fff",
        "position": 1.0,
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=_graphql_router(workflow_states=[state]),
        )
        result = runner.invoke(
            app,
            [
                "issues",
                "--team",
                "ENG",
                "--state",
                "In Progress",
                "--priority",
                "high",
                "--assignee",
                "Alice",
                "--label",
                "bug",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "ListWorkflowStates")["filter"] == {  # noqa: S101
        "team": {"id": {"eq": "team-1"}},
    }
    assert _sent_variables(route, "ListIssues")["filter"] == {  # noqa: S101
        "team": {"id": {"eq": "team-1"}},
        "state": {"name": {"eq": "In Progress"}},
        "priority": {"eq": 2},
        "assignee": {"displayName": {"eq": "Alice"}},
        "labels": {"some": {"name": {"eq": "bug"}}},
    }


def test_issues_assignee_me_uses_is_me_filter() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issues", "--team", "ENG", "--assignee", "me"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "ListIssues")["filter"]["assignee"] == {  # noqa: S101
        "isMe": {"eq": True},
    }


@pytest.mark.parametrize(
    ("value", "expected"),
    [("Urgent", 1), ("High", 2), ("medium", 3), ("Low", 4), ("0", 0), ("4", 4)],
)
def test_priority_filter_accepts_names_and_numeric_values(
    value: str,
    expected: int,
) -> None:
    assert _parse_priority(value) == expected  # noqa: S101


@pytest.mark.parametrize(
    "extra_args",
    [
        ["--priority", "critical"],
        ["--priority", "none"],
        ["--assignee", "   "],
        ["--label", "   "],
        ["--state", "   "],
    ],
)
def test_invalid_issue_filter_values_are_usage_errors_before_requests(
    extra_args: list[str],
) -> None:
    with respx.mock:
        route = respx.post(API_URL)
        result = runner.invoke(
            app,
            ["issues", "--team", "ENG", *extra_args],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    assert not route.calls  # noqa: S101


@pytest.mark.parametrize("command", [["issues", "--team", "ENG"], ["search", "term"]])
def test_all_and_limit_cannot_be_combined(command: list[str]) -> None:
    with respx.mock:
        route = respx.post(API_URL)
        result = runner.invoke(app, [*command, "--all", "--limit", "3"], env=AUTH)
    assert result.exit_code == 2  # noqa: S101
    assert "cannot be combined" in _plain(result.output)  # noqa: S101
    assert not route.calls  # noqa: S101


def test_issues_verbose_prints_urls_and_descriptions() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["issues", "--team", "ENG", "-v"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    # Descriptions print indented so a multi-line one cannot impersonate a
    # header or table row.
    assert "description:\n   desc" in result.output  # noqa: S101
    assert "https://linear.app/x/issue/ENG-1" in result.output  # noqa: S101


def test_issues_verbose_flattens_and_indents_hostile_text() -> None:
    """Newlines in a URL or description must not forge rows in -v output."""
    hostile = issue_payload("iss-1")
    hostile["url"] = "https://linear.app/x/issue/ENG-1\nFORGED https://evil"
    hostile["description"] = "line one\nline two"
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(issues=[hostile]))
        result = runner.invoke(app, ["issues", "--team", "ENG", "-v"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    # The URL is flattened to one line, so it cannot forge a new row…
    assert "\nFORGED" not in result.output  # noqa: S101
    # …and the multi-line description is indented per line, as data.
    assert "   line one" in result.output  # noqa: S101
    assert "   line two" in result.output  # noqa: S101


def test_teams_rows_flatten_hostile_names() -> None:
    nodes = [{"id": "t-1", "key": "ENG", "name": "Evil\nForged (id: x)"}]

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "teams": {"nodes": nodes, "pageInfo": page_info_payload()},
                },
            },
        )

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(app, ["teams"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "\nForged" not in result.output  # noqa: S101
    assert "Evil Forged (id: x)" in result.output  # noqa: S101


def test_unreadable_env_file_fails_cleanly(tmp_path: Path) -> None:
    """A non-UTF-8 .env must not escape as a raw UnicodeDecodeError traceback."""
    (tmp_path / ".env").write_bytes(b"LINEAR_API_KEY=\xff\xfe not utf-8")
    with respx.mock:
        result = runner.invoke(app, ["viewer"])
    assert result.exit_code == 1  # noqa: S101
    assert "could not read a .env file" in result.output  # noqa: S101


def test_issues_json_emits_none_for_non_finite_priority() -> None:
    """NaN priorities must not serialize as bare NaN (invalid JSON for jq)."""
    drifted = issue_payload("iss-1")
    drifted["priority"] = float("nan")
    # httpx refuses to encode NaN into a json= body, so serve the drifted
    # payload as raw text — the client's json.loads does accept the bare NaN
    # literal a hand-crafted hostile response could carry.
    body = json.dumps(
        {"data": {"issues": {"nodes": [drifted], "pageInfo": page_info_payload()}}},
    )

    def respond(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if _named(query, "GetTeamByKey"):
            return httpx.Response(
                200,
                json={"data": {"teams": {"nodes": [TEAM_PAYLOAD]}}},
            )
        return httpx.Response(200, text=body)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(app, ["issues", "--team", "ENG", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)[0]["priority"] is None  # noqa: S101


def test_empty_env_api_key_does_not_shadow_dotenv(tmp_path: Path) -> None:
    """An exported-but-empty LINEAR_API_KEY falls through to the dotenv key."""
    (tmp_path / ".env").write_text("LINEAR_API_KEY=lin_api_dotenv\n")
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["viewer"], env={"LINEAR_API_KEY": ""})
    assert result.exit_code == 0  # noqa: S101
    assert route.calls.last.request.headers["Authorization"] == "lin_api_dotenv"  # noqa: S101


def test_empty_env_timeout_falls_back_to_default() -> None:
    """An exported-but-empty LINEAR_TIMEOUT falls through to the documented default.

    Symmetric to ``test_empty_env_api_key_does_not_shadow_dotenv``: the
    ``export X=$UNSET_VAR`` pattern is handled for endpoint fields too, so a
    valid run is not aborted with ``invalid LINEAR_* settings: timeout: ...`` —
    the empty value is ignored and the field default (``30.0``) is used, the
    request succeeds, and the viewer is printed.
    """
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["viewer"],
            env={"LINEAR_API_KEY": "lin_api_test", "LINEAR_TIMEOUT": ""},
        )
    assert result.exit_code == 0  # noqa: S101
    assert route.calls.called  # noqa: S101
    assert "Alice" in result.output  # noqa: S101
    assert "invalid LINEAR_* settings" not in result.output  # noqa: S101


@pytest.mark.parametrize("api_key_env", ["", None])
def test_empty_env_timeout_does_not_shadow_missing_key(
    api_key_env: str | None,
) -> None:
    """An empty LINEAR_TIMEOUT must not mask the missing-key guidance.

    Pass 2's ``ValidationError`` handler runs *before* the missing-key check,
    so an empty timeout that raised would blame ``timeout`` instead of
    pointing the user at ``LINEAR_API_KEY``. Both an explicitly-empty key
    (``export LINEAR_API_KEY=$UNSET_VAR``) and an unset key (not exported at
    all) must surface the actionable ``no LINEAR_API_KEY found`` guidance.
    """
    env: dict[str, str] = {"LINEAR_TIMEOUT": ""}
    if api_key_env is not None:
        env["LINEAR_API_KEY"] = api_key_env
    with respx.mock:
        result = runner.invoke(app, ["viewer"], env=env)
    assert result.exit_code == 1  # noqa: S101
    assert "no LINEAR_API_KEY found" in result.output  # noqa: S101
    assert "invalid LINEAR_* settings" not in result.output  # noqa: S101


def test_issue_json_lists_issue_dicts() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["issues", "--team", "ENG", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload[0]["identifier"] == "ENG-1"  # noqa: S101
    assert payload[0]["state"] == "In Progress"  # noqa: S101
    assert payload[0]["assignee"] == "Alice"  # noqa: S101
    assert "team" not in payload[0]  # noqa: S101


def _operation_names(route: respx.Route) -> list[str]:
    """Names of GraphQL operations sent through a mocked route."""
    names: list[str] = []
    for call in route.calls:
        query = json.loads(call.request.content)["query"]
        match = re.search(r"(?:query|mutation)\s+(\w+)", query)
        assert match is not None  # noqa: S101
        names.append(match.group(1))
    return names


def test_issue_create_json_preview_sends_no_mutation() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "create",
                "--team",
                "eng",
                "--title",
                "Investigate alert",
                "--description",
                "From agent",
                "--priority",
                "2",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    preview = json.loads(result.stdout)
    assert preview["applied"] is False  # noqa: S101
    assert preview["operation"] == "issue.create"  # noqa: S101
    assert preview["target"] == {  # noqa: S101
        "teamKey": "ENG",
        "teamName": "Engineering",
        "teamId": "team-1",
    }
    assert preview["payload"] == {  # noqa: S101
        "teamId": "team-1",
        "title": "Investigate alert",
        "description": "From agent",
        "priority": 2,
    }
    assert "resolvedIntent" in preview  # noqa: S101
    assert _operation_names(route) == ["GetTeamByKey", "GetTeam"]  # noqa: S101


def test_issue_create_batch_preview_lists_shared_payloads() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "create-batch",
                "First",
                "Second",
                "--team",
                "ENG",
                "--priority",
                "2",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    preview = json.loads(result.stdout)
    assert preview["operation"] == "issue.createBatch"  # noqa: S101
    assert len(preview["payload"]["issues"]) == 2  # noqa: S101
    assert "Create 2 issues" in preview["resolvedIntent"]  # noqa: S101
    assert "CreateIssue" not in _operation_names(route)  # noqa: S101


def test_issue_create_batch_apply_uses_batch_mutation() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "create-batch",
                "A",
                "B",
                "--team",
                "ENG",
                "--apply",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert len(json.loads(result.stdout)) == 2  # noqa: S101
    assert _operation_names(route) == [  # noqa: S101
        "GetTeamByKey",
        "GetTeam",
        "BatchCreateIssues",
    ]


def test_issue_create_rejects_non_assignable_app_user() -> None:
    bot = user_payload("bot-1", assignable=False, app=True)
    bot["displayName"] = "Linear Agent"
    bot["name"] = "Linear Agent"

    base = _graphql_router()

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        query = body["query"]
        if _named(query, "CliResolveUser"):
            return httpx.Response(
                200,
                json={"data": {"users": {"nodes": [bot]}}},
            )
        return base(request)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            [
                "issue",
                "create",
                "--team",
                "ENG",
                "--title",
                "x",
                "--assignee",
                "Linear Agent",
            ],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    assert "non-assignable" in result.output  # noqa: S101
    assert "--assignee me" in result.output  # noqa: S101


def test_issue_triage_multi_apply_preview() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "triage",
                "ENG-1",
                "ENG-2",
                "--priority",
                "2",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["operation"] == "issue.triage"  # noqa: S101
    assert len(payload["results"]) == 2  # noqa: S101
    assert "UpdateIssue" not in _operation_names(route)  # noqa: S101


def test_issue_create_human_preview_is_explicitly_dry_run() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issue", "create", "--team", "ENG", "--title", "Dry run"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert "DRY RUN: no mutation sent" in result.stdout  # noqa: S101
    assert "use --apply to execute" in result.stdout  # noqa: S101
    assert '"title": "Dry run"' in result.stdout  # noqa: S101
    assert _operation_names(route) == ["GetTeamByKey", "GetTeam"]  # noqa: S101


def test_issue_create_apply_returns_resource_and_mutates() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "create",
                "--team",
                "ENG",
                "--title",
                "Create me",
                "--apply",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)["identifier"] == "ENG-1"  # noqa: S101
    assert _operation_names(route) == ["GetTeamByKey", "GetTeam", "CreateIssue"]  # noqa: S101
    variables = _sent_variables(route, "CreateIssue")
    assert variables == {  # noqa: S101
        "input": {"teamId": "team-1", "title": "Create me"},
    }


@pytest.mark.parametrize(
    ("args", "api_operation", "operation", "target"),
    [
        (
            ["issue", "create", "--team", "ENG", "--title", "x", "--apply", "--json"],
            "CreateIssue",
            "issue.create",
            {"teamKey": "ENG", "teamName": "Engineering", "teamId": "team-1"},
        ),
        (
            ["issue", "update", "ENG-1", "--priority", "2", "--apply", "--json"],
            "UpdateIssue",
            "issue.update",
            {"identifier": "ENG-1", "id": "iss-1"},
        ),
        (
            ["issue", "comment", "ENG-1", "--body", "x", "--apply", "--json"],
            "CreateComment",
            "issue.comment",
            {"identifier": "ENG-1", "id": "iss-1"},
        ),
    ],
)
def test_issue_apply_json_graphql_failure_emits_error_envelope(
    args: list[str],
    api_operation: str,
    operation: str,
    target: dict[str, str],
) -> None:
    base = _graphql_router()

    def respond(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if _named(query, api_operation):
            return httpx.Response(
                200,
                json={
                    "errors": [
                        {
                            "message": "Authentication required",
                            "extensions": {"code": "AUTHENTICATION_ERROR"},
                        },
                    ],
                },
            )
        return base(request)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(app, args, env=AUTH)

    assert result.exit_code == 1  # noqa: S101
    assert result.stderr == ""  # noqa: S101
    assert json.loads(result.stdout) == {  # noqa: S101
        "applied": False,
        "operation": operation,
        "target": target,
        "error": "GraphQL error: Authentication required",
    }


def test_issue_comment_json_validation_failure_emits_error_envelope() -> None:
    base = _graphql_router()

    def respond(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if _named(query, "CreateComment"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "commentCreate": {"success": True, "comment": None},
                    },
                },
            )
        return base(request)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["issue", "comment", "ENG-1", "--body", "x", "--apply", "--json"],
            env=AUTH,
        )

    assert result.exit_code == 1  # noqa: S101
    assert result.stderr == ""  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["applied"] is False  # noqa: S101
    assert payload["operation"] == "issue.comment"  # noqa: S101
    assert payload["target"] == {"identifier": "ENG-1", "id": "iss-1"}  # noqa: S101
    assert "unexpected response shape from Linear" in payload["error"]  # noqa: S101


def test_issue_update_json_http_failure_emits_error_envelope() -> None:
    base = _graphql_router()

    def respond(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if _named(query, "UpdateIssue"):
            return httpx.Response(503, text="service unavailable")
        return base(request)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--priority", "2", "--apply", "--json"],
            env=AUTH,
        )

    assert result.exit_code == 1  # noqa: S101
    assert result.stderr == ""  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["applied"] is False  # noqa: S101
    assert payload["operation"] == "issue.update"  # noqa: S101
    assert payload["target"] == {"identifier": "ENG-1", "id": "iss-1"}  # noqa: S101
    assert payload["error"] == "HTTP error: 503"  # noqa: S101


def test_issue_update_json_preview_supports_explicit_clear() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issue", "update", "eng-1", "--clear-description", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    preview = json.loads(result.stdout)
    assert preview["applied"] is False  # noqa: S101
    assert preview["target"] == {"identifier": "ENG-1", "id": "iss-1"}  # noqa: S101
    assert preview["payload"] == {"description": None}  # noqa: S101
    assert _operation_names(route) == ["GetIssue"]  # noqa: S101


def test_issue_update_apply_returns_resource_and_uses_resolved_id() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issue", "update", "eng-1", "--priority", "3", "--apply", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)["identifier"] == "ENG-1"  # noqa: S101
    assert _operation_names(route) == ["GetIssue", "UpdateIssue"]  # noqa: S101
    assert _sent_variables(route, "UpdateIssue") == {  # noqa: S101
        "id": "iss-1",
        "input": {"priority": 3},
    }


def test_issue_update_multi_preview_lists_each_target_without_mutation() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "eng-2", "--priority", "3", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["applied"] is False  # noqa: S101
    assert len(payload["results"]) == 2  # noqa: S101
    assert all(r["payload"] == {"priority": 3} for r in payload["results"])  # noqa: S101
    assert _operation_names(route) == ["GetIssue", "GetIssue"]  # noqa: S101


def test_issue_update_multi_apply_reports_each_item() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "update",
                "ENG-1",
                "ENG-2",
                "--priority",
                "3",
                "--apply",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["applied"] is True  # noqa: S101
    assert (payload["succeeded"], payload["failed"]) == (2, 0)  # noqa: S101
    assert _operation_names(route).count("UpdateIssue") == 2  # noqa: S101


def test_issue_update_multi_mixed_failure_continues_and_exits_1() -> None:
    base = _graphql_router()
    updates = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal updates
        query = json.loads(request.content)["query"]
        if _named(query, "UpdateIssue"):
            updates += 1
            if updates == 1:
                return httpx.Response(503, text="service unavailable")
        return base(request)

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            [
                "issue",
                "update",
                "ENG-1",
                "ENG-2",
                "--priority",
                "3",
                "--apply",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 1  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["applied"] is False  # noqa: S101
    assert (payload["succeeded"], payload["failed"]) == (1, 1)  # noqa: S101
    assert payload["results"][0]["error"] == "HTTP error: 503"  # noqa: S101
    assert payload["results"][1]["applied"] is True  # noqa: S101


def test_issue_update_multi_missing_issue_is_item_error() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(issue_exists=False))
        result = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "ENG-2", "--priority", "3", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 1  # noqa: S101
    results = json.loads(result.stdout)["results"]
    assert len(results) == 2  # noqa: S101
    assert "no issue found with identifier ENG-1" in results[0]["error"]  # noqa: S101


def test_issue_update_multi_state_resolution_failure_is_item_error() -> None:
    # ENG-1's team carries the state, ENG-2's does not, so the per-team
    # resolution fails for one item only. That failure must become item 2's
    # error — after item 1's mutation — instead of aborting the batch with
    # exit 2 and no envelope.
    state = {
        "id": "state-1",
        "name": "In Progress",
        "type": "started",
        "color": "#fff",
        "position": 1.0,
    }
    base = _graphql_router(workflow_states=[state])

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        query, variables = body["query"], body["variables"]
        if _named(query, "GetIssue") and variables["id"] == "ENG-2":
            data = {"issue": {**issue_payload("iss-2"), "identifier": "ENG-2"}}
        elif _named(query, "CliIssueTeam") and variables["id"] == "iss-2":
            data = {
                "issue": {"id": "iss-2", "team": {"id": "team-2", "key": "OTHER"}},
            }
        elif (
            _named(query, "ListWorkflowStates")
            and variables["filter"]["team"]["id"]["eq"] == "team-2"
        ):
            data = {
                "workflowStates": {
                    "nodes": [
                        {
                            "id": "state-2",
                            "name": "Todo",
                            "type": "unstarted",
                            "color": "#fff",
                            "position": 1.0,
                        },
                    ],
                    "pageInfo": page_info_payload(),
                },
            }
        else:
            return base(request)
        return httpx.Response(200, json={"data": data})

    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            [
                "issue",
                "update",
                "ENG-1",
                "ENG-2",
                "--state",
                "In Progress",
                "--apply",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 1  # noqa: S101
    payload = json.loads(result.stdout)
    assert (payload["succeeded"], payload["failed"]) == (1, 1)  # noqa: S101
    assert payload["results"][0]["applied"] is True  # noqa: S101
    error = payload["results"][1]["error"]
    assert "unknown workflow state 'In Progress' for team OTHER" in error  # noqa: S101
    assert _operation_names(route).count("UpdateIssue") == 1  # noqa: S101


def test_issue_update_ids_file_merges_dedupes_and_skips_comments(
    tmp_path: Path,
) -> None:
    ids = tmp_path / "ids.txt"
    ids.write_text("# batch\nENG-2\n\n  ENG-1  \n", encoding="utf-8")
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "update",
                "ENG-1",
                "--ids-file",
                str(ids),
                "--priority",
                "3",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    results = json.loads(result.stdout)["results"]
    assert len(results) == 2  # noqa: S101 - ENG-1 deduped, ENG-2 from file


def test_issue_update_dedupes_case_variant_identifiers() -> None:
    # ENG-1 and eng-1 normalize to the same issue, so the update runs once
    # rather than sending the same mutation twice.
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "update",
                "ENG-1",
                "eng-1",
                "--priority",
                "3",
                "--apply",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)["identifier"] == "ENG-1"  # noqa: S101
    assert _operation_names(route) == ["GetIssue", "UpdateIssue"]  # noqa: S101


def test_issue_update_requires_an_identifier() -> None:
    result = runner.invoke(app, ["issue", "update", "--priority", "3"], env=AUTH)
    assert result.exit_code == 2  # noqa: S101


def test_issue_comment_json_preview_sends_no_mutation() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issue", "comment", "ENG-1", "--body", "Please investigate", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    preview = json.loads(result.stdout)
    assert preview["applied"] is False  # noqa: S101
    assert preview["operation"] == "issue.comment"  # noqa: S101
    assert preview["target"] == {"identifier": "ENG-1", "id": "iss-1"}  # noqa: S101
    assert preview["payload"] == {  # noqa: S101
        "issueId": "iss-1",
        "body": "Please investigate",
    }
    assert _operation_names(route) == ["GetIssue"]  # noqa: S101


def test_issue_comment_apply_returns_comment_resource() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "comment",
                "ENG-1",
                "--body",
                "A comment",
                "--apply",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout) == {  # noqa: S101
        "id": "comment-1",
        "body": "A comment",
        "url": "https://linear.app/x/comment-1",
        "createdAt": "2025-01-01T00:00:00+00:00",
    }
    assert _operation_names(route) == ["GetIssue", "CreateComment"]  # noqa: S101
    assert _sent_variables(route, "CreateComment") == {  # noqa: S101
        "input": {"issueId": "iss-1", "body": "A comment"},
    }


@pytest.mark.parametrize(
    "args",
    [
        ["issue", "create", "--team", "ENG"],
        ["issue", "create", "--team", "ENG", "--title", "  "],
        ["issue", "update", "ENG-1"],
        [
            "issue",
            "update",
            "ENG-1",
            "--description",
            "new",
            "--clear-description",
        ],
        ["issue", "update", "ENG-1", "--priority", "5"],
        ["issue", "comment", "ENG-1", "--body", "  "],
    ],
)
def test_write_validation_errors_are_non_interactive_and_pre_request(
    args: list[str],
) -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, args, env=AUTH, input="")
    assert result.exit_code == 2  # noqa: S101
    assert not route.calls  # noqa: S101


@pytest.mark.parametrize(
    ("args", "team", "target_kind", "operations"),
    [
        (
            ["issue", "create", "--team", "ENG", "--title", "No team"],
            None,
            "team",
            ["GetTeamByKey", "CliResolveTeamName", "CliTeams"],
        ),
        (
            ["issue", "update", "ENG-999", "--title", "No issue"],
            TEAM_PAYLOAD,
            "issue",
            ["GetIssue"],
        ),
    ],
)
def test_write_commands_fail_cleanly_for_unresolved_targets(
    args: list[str],
    team: dict[str, Any] | None,
    target_kind: str,
    operations: list[str],
) -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=_graphql_router(
                team=team,
                issue_exists=target_kind != "issue",
            ),
        )
        result = runner.invoke(app, args, env=AUTH)
    assert result.exit_code == 1  # noqa: S101
    assert _operation_names(route) == operations  # noqa: S101


def _empty_search(request: httpx.Request) -> httpx.Response:
    """A SearchIssues page with zero nodes."""
    return httpx.Response(
        200,
        json={"data": {"searchIssues": {"nodes": [], "pageInfo": page_info_payload()}}},
    )


def test_empty_results_json_is_an_empty_list() -> None:
    """JSON of zero results must be ``[]``, not the human ``no issues found`` line.

    The ``as_json`` branch deliberately runs before the human empty-state
    check, so piped consumers get a parseable list in every case.
    """
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(issues=[]))
        result = runner.invoke(app, ["issues", "--team", "ENG", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout) == []  # noqa: S101

    with respx.mock:
        respx.post(API_URL).mock(side_effect=_empty_search)
        result = runner.invoke(app, ["search", "zotero", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout) == []  # noqa: S101


def test_empty_results_human_output_states_so() -> None:
    """The human rendering of zero results is an explicit message, not silence."""
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(issues=[]))
        result = runner.invoke(app, ["issues", "--team", "ENG"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "no issues found" in result.output  # noqa: S101

    with respx.mock:
        respx.post(API_URL).mock(side_effect=_empty_search)
        result = runner.invoke(app, ["search", "zotero"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "no issues found" in result.output  # noqa: S101


def test_issues_table_cells_are_whitespace_safe() -> None:
    messy = issue_payload("iss-1")
    messy["title"] = "Multi\nline\ttitle"
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(issues=[messy]))
        result = runner.invoke(app, ["issues", "--team", "ENG"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    # Newlines and tabs are collapsed so one issue cannot break the table.
    assert "Multi line title" in result.output  # noqa: S101
    assert "Multi\nline" not in result.output  # noqa: S101


def test_issues_table_aligns_wide_characters() -> None:
    """CJK titles occupy double columns; padding must follow display width."""
    wide = issue_payload("iss-1")
    wide["title"] = "日本語"  # 3 code points, 6 display columns
    narrow = issue_payload("iss-2")
    narrow["identifier"] = "ENG-2"
    narrow["title"] = "abcdef"  # 6 code points, 6 display columns
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(issues=[wide, narrow]))
        result = runner.invoke(app, ["issues", "--team", "ENG"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    lines = result.output.splitlines()
    # The TITLE column starts at the same offset in both rows and both rows
    # occupy the same display width — code-point padding would skew both.
    assert lines[2].index("日本語") == lines[3].index("abcdef")  # noqa: S101
    assert _display_width(lines[2]) == _display_width(lines[3])  # noqa: S101


def test_priority_label_mapping() -> None:
    """Linear sends priorities as floats; 0 and None mean unset."""
    cases: list[tuple[float | None, str]] = [
        (None, "-"),
        (0.0, "-"),
        (1.0, "Urgent"),
        (2.0, "High"),
        (3.0, "Medium"),
        (4.0, "Low"),
        (5.0, "5"),  # future/unknown levels degrade to the raw number
        (float("nan"), "-"),  # legal floats a drifted payload could carry
        (float("inf"), "-"),
    ]
    for priority, expected in cases:
        assert _priority_label(priority) == expected  # noqa: S101


def test_display_width_counts_columns_not_code_points() -> None:
    """Alignment must follow terminal columns: CJK 2, zero-width marks 0."""
    assert _display_width("AB") == 2  # noqa: S101
    assert _display_width("中文") == 4  # noqa: S101
    assert _display_width("cafe\u0301") == 4  # noqa: S101
    assert _display_width("🚀") == 2  # noqa: S101
    # VS16 has combining class 0 but is still zero-width (category Mn).
    assert _display_width("\ufe0f") == 0  # noqa: S101
    # ZWJ is kept and counted as zero-width; a joined run sums its parts —
    # best-effort, matching terminals that do not ligate it into one glyph.
    assert _display_width("👨\u200d👩") == 4  # noqa: S101
    # Narrow base + VS16 requests emoji presentation: rendered at 2 columns.
    assert _display_width("❤\ufe0f") == 2  # noqa: S101
    assert _display_width("☎\ufe0f") == 2  # noqa: S101
    # An already-wide base keeps its own width (no double count)…
    assert _display_width("中\ufe0f") == 2  # noqa: S101
    # …and a zero-width base stays zero: VS16 is just a mark there.
    assert _display_width("\u0301\ufe0f") == 0  # noqa: S101


def test_issues_table_strips_terminal_control_characters() -> None:
    """Titles are other members' text; ESC sequences must not reach the tty."""
    hostile = issue_payload("iss-1")
    # \u202e is a bidi override; \u061c the Arabic Letter Mark, another bidi
    # control. (ZWJ \u200d is deliberately kept — see _CONTROL_CHARS.)
    hostile["title"] = "".join(
        (
            "Evil",
            chr(27),
            "[31mTi",
            chr(13),
            "tle",
            chr(7),
            chr(0x202E),
            chr(0x061C),
        ),
    )
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(issues=[hostile]))
        result = runner.invoke(app, ["issues", "--team", "ENG"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    # Whole sequences vanish; a bare carriage return (which could overwrite
    # the printed line) and the bidi controls are stripped too.
    assert "EvilTitle" in result.output  # noqa: S101
    assert "\x1b" not in result.output  # noqa: S101
    assert "\r" not in result.output  # noqa: S101
    assert "\u202e" not in result.output  # noqa: S101
    assert "\u061c" not in result.output  # noqa: S101


def test_sanitizer_neutralizes_unterminated_sequences() -> None:
    """An ESC with no complete sequence behind it must never reach the tty.

    Both tails below are unterminated: the OSC body never meets BEL or ST, so
    the ESC and its ``]`` are consumed by the two-character escape
    alternative; the CSI tail never meets a final byte, so its lone ESC is
    stripped by the control-character pass. What survives is inert bracket
    text — ugly, but harmless. Only the never-an-ESC property is asserted, so
    an improved regex does not have to preserve the exact residue.
    """
    hostile = issue_payload("iss-1")
    hostile["title"] = "Bad\x1b]0;evil and \x1b[31"
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(issues=[hostile]))
        result = runner.invoke(app, ["issues", "--team", "ENG"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "\x1b" not in result.output  # noqa: S101
    assert "0;evil" in result.output  # noqa: S101


def _router_with_issue(issue: dict[str, Any]) -> Callable[[httpx.Request], httpx.Response]:
    """Default router, but ``GetIssue`` returns ``issue``."""
    base = _graphql_router()

    def respond(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if _named(query, "GetIssue"):
            return httpx.Response(200, json={"data": {"issue": issue}})
        return base(request)

    return respond


def test_issue_output_strips_terminal_control_characters() -> None:
    hostile = issue_payload("iss-1")
    hostile["description"] = "Evil\x1b[2Kdescription\x1b]0;pwned\x07 line"
    hostile["id"] = "iss\x1b[31m-1"  # ids are remote strings too
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_router_with_issue(hostile))
        result = runner.invoke(app, ["issue", "ENG-1"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "\x1b" not in result.output  # noqa: S101
    assert "Evildescription line" in result.output  # noqa: S101


def test_sanitizer_strips_invisible_format_characters() -> None:
    """Risky Cf code points must go (soft hyphen, joiners, BOM, tags).

    ZWJ and ZWNJ stay: ZWJ holds emoji sequences together, and ZWNJ carries
    word-splitting meaning in Persian, Kurdish, and several Indic scripts.
    """
    hostile = issue_payload("iss-1")
    hostile["title"] = "A\u00adB\u2060C\u200cD\u200dE\ufeffF\U000e0041G"
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(issues=[hostile]))
        result = runner.invoke(app, ["issues", "--team", "ENG"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    # Soft hyphen, word joiner, BOM, and the tag character vanish…
    assert "AB" in result.output  # noqa: S101
    assert "\u00ad" not in result.output  # noqa: S101
    assert "\ufeff" not in result.output  # noqa: S101
    assert "\U000e0041" not in result.output  # noqa: S101
    # …while ZWNJ and ZWJ survive, between C/D and D/E respectively.
    assert "C\u200cD\u200dE" in result.output  # noqa: S101


def test_issues_verbose_handles_missing_description() -> None:
    """A null description renders the documented '-' placeholder, not a crash."""
    payload = issue_payload("iss-1")
    payload["description"] = None
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(issues=[payload]))
        result = runner.invoke(app, ["issues", "--team", "ENG", "-v"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "   -" in result.output  # noqa: S101


def test_real_env_endpoint_error_wins_over_dotenv_key(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Two-pass resolution end to end: dotenv supplies the key, real env owns the endpoint.

    A malformed LINEAR_BASE_URL in the real environment must still fail even
    when a dotenv file satisfies auth — the endpoint never comes from dotenv.
    """
    (tmp_path / ".env").write_text("LINEAR_API_KEY=lin_api_dotenv\n")
    monkeypatch.setattr(sys, "argv", ["gtm-linear", "viewer"])
    monkeypatch.setenv("LINEAR_BASE_URL", "http://[zz]/graphql")
    with respx.mock:
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1  # noqa: S101
    assert "error: invalid LINEAR_BASE_URL" in capsys.readouterr().err  # noqa: S101


def test_issue_output_flattens_newlines_in_single_line_fields() -> None:
    """A title carrying newlines must not forge `state:` / `priority:` rows."""
    hostile = issue_payload("iss-1")
    hostile["title"] = "x\n state: Done\n priority: Urgent"
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_router_with_issue(hostile))
        result = runner.invoke(app, ["issue", "ENG-1"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    # The whole hostile title lands on one line, as data — not as field rows:
    # unflattened, "Done" would terminate a forged line of its own.
    assert "ENG-1: x state: Done priority: Urgent" in result.output  # noqa: S101
    assert "Done\n" not in result.output  # noqa: S101


def test_viewer_flattens_newlines_in_remote_fields() -> None:
    """A user name cannot forge an `(id: ...)` row via an embedded newline."""
    hostile = user_payload()
    hostile["name"] = "Alice\n id: forged"
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"viewer": hostile}}),
        )
        result = runner.invoke(app, ["viewer"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "Alice id: forged" in result.output  # noqa: S101
    assert "\n id:" not in result.output  # noqa: S101


def test_issues_unknown_team_fails_with_a_clean_error() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(team=None))
        result = runner.invoke(app, ["issues", "--team", "NOPE"], env=AUTH)
    assert result.exit_code == 1  # noqa: S101
    assert "no Linear team with key or name 'NOPE'" in result.output  # noqa: S101


@pytest.mark.parametrize(
    "prefix",
    [["issues", "--team", "ENG"], ["search", "zotero"]],
)
@pytest.mark.parametrize("bad_limit", ["0", "101", "-5"])
def test_limit_out_of_range_is_a_usage_error(prefix: list[str], bad_limit: str) -> None:
    # No routes are registered: respx raises on any request, so a bug that let
    # parsing succeed would hit AllMockedAssertionError, not the network.
    with respx.mock:
        result = runner.invoke(
            app,
            [*prefix, "--limit", bad_limit],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    assert "--limit" in _plain(result.output)  # noqa: S101


def test_state_rejects_unknown_values() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issues", "--team", "ENG", "--state", "bogus"],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    assert "--state" in _plain(result.output)  # noqa: S101
    assert not any(
        _named(json.loads(call.request.content)["query"], "ListIssues")
        for call in route.calls
    )  # noqa: S101


def test_issue_normalizes_and_fetches_by_identifier() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["issue", "eng-1"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    # Lowercase input is normalized before the lookup.
    assert "ENG-1: Hello" in result.output  # noqa: S101
    assert _sent_variables(route, "GetIssue") == {"id": "ENG-1"}  # noqa: S101


def test_issue_passes_uuids_through_unchanged() -> None:
    """Uppercasing a lowercase UUID would corrupt the lookup — pass it as-is."""
    uuid = "2f6a1a41-59a3-4568-8e43-c315ee80e3ec"
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["issue", uuid], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "GetIssue") == {"id": uuid}  # noqa: S101


def test_issue_json_is_one_dict() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["issue", "ENG-1", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    data = json.loads(result.stdout)
    assert data["identifier"] == "ENG-1"  # noqa: S101
    assert data["labels"] == ["Backend"]  # noqa: S101


def test_issue_text_shows_labels() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["issue", "ENG-1"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert " labels: Backend" in result.output  # noqa: S101


def test_issue_not_found_via_null_issue_is_a_clean_error() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"issue": None}}),
        )
        result = runner.invoke(app, ["issue", "ENG-404"], env=AUTH)
    assert result.exit_code == 1  # noqa: S101
    assert "no issue found with identifier ENG-404" in result.output  # noqa: S101


def test_issue_not_found_via_api_error_is_a_clean_error() -> None:
    """Linear reports unknown ids as a GraphQL error, not a null issue.

    The payload below is captured verbatim from Linear's live API (2026-10-02)
    so the wording this heuristic matches is pinned to reality.
    """
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "errors": [
                        {
                            "message": "Entity not found: Issue",
                            "extensions": {
                                "type": "invalid input",
                                "code": "INPUT_ERROR",
                                "statusCode": 400,
                                "userError": True,
                                "userPresentableMessage": (
                                    "Could not find referenced Issue."
                                ),
                            },
                        },
                    ],
                },
            ),
        )
        result = runner.invoke(app, ["issue", "ENG-404"], env=AUTH)
    assert result.exit_code == 1  # noqa: S101
    assert "no issue found with identifier ENG-404" in result.output  # noqa: S101


def test_issue_not_found_via_extension_wording_is_a_clean_error() -> None:
    """A reworded message still matches through userPresentableMessage."""
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "errors": [
                        {
                            "message": "Look-up failed",
                            "extensions": {
                                "userPresentableMessage": "Could not find referenced Issue.",
                            },
                        },
                    ],
                },
            ),
        )
        result = runner.invoke(app, ["issue", "ENG-404"], env=AUTH)
    assert result.exit_code == 1  # noqa: S101
    assert "no issue found with identifier ENG-404" in result.output  # noqa: S101


def test_issue_other_entity_not_found_is_not_issue_not_found() -> None:
    """A not-found for a different entity reaches the generic error line."""
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"errors": [{"message": "Entity not found: Team"}]},
            ),
        )
        result = runner.invoke(app, ["issue", "ENG-1"], env=AUTH)
    assert result.exit_code == 1  # noqa: S101
    assert "no issue found" not in result.output  # noqa: S101
    assert isinstance(result.exception, LinearAPIError)  # noqa: S101


def test_issue_unrelated_api_error_reaches_main_mapping(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Unrelated API errors must not be translated into the not-found message.

    An error merely flavored like not-found wording risks the same
    misreport; a genuinely unrelated one (auth, rate limit) must propagate
    untouched to main()'s one-line error mapping.
    """
    _prepare_main_env(["issue", "ENG-1"], monkeypatch)
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"errors": [{"message": "boom"}]}),
        )
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1  # noqa: S101
    err = capsys.readouterr().err
    assert "error: GraphQL error: boom" in err  # noqa: S101
    assert "no issue found" not in err  # noqa: S101


@pytest.mark.parametrize(
    ("invocation", "expected"),
    [
        # No term at all fails in argument collection, before the body check.
        (["search"], "Missing argument"),
        (["search", ""], "search term must not be empty"),
        (["search", "   "], "search term must not be empty"),
    ],
)
def test_empty_search_term_is_a_usage_error(
    invocation: list[str],
    expected: str,
) -> None:
    """No or blank search term fails at parse time, like an empty --team."""
    with respx.mock:
        result = runner.invoke(app, invocation, env=AUTH)
    assert result.exit_code == 2  # noqa: S101
    assert expected in result.output  # noqa: S101


def test_search_joins_unquoted_multiword_terms() -> None:
    """`search onboarding flow` searches for "onboarding flow", no quotes needed."""
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["search", "onboarding", "flow"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "SearchIssues")["term"] == "onboarding flow"  # noqa: S101


def test_search_accepts_terms_that_look_like_options() -> None:
    """`search "-foo"` must search for "-foo", not demand the `--` separator."""
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["search", "-foo"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "SearchIssues")["term"] == "-foo"  # noqa: S101


@pytest.mark.network
def test_issue_not_found_wording_against_live_api() -> None:
    """Pin Linear's live not-found wording (CI `integration-tests` pipeline on main pushes, cron, and approved PR runs; needs auth).

    The not-found heuristic matches Linear's message wording, so a rewording
    upstream would silently degrade `issue` to the generic error line. This
    live check makes that drift surface in the main-branch network run instead.
    The probe uses the CLI's own first-pass settings class, so the skip
    decision and the code under test agree on where a key may come from.
    """
    if not _DotenvApiKey().api_key.get_secret_value():
        pytest.skip("no LINEAR_API_KEY available for the live check")
    result = runner.invoke(app, ["issue", "ZZZ-999999"])
    assert result.exit_code == 1  # noqa: S101
    assert "no issue found with identifier ZZZ-999999" in result.output  # noqa: S101


def test_search_renders_hits_and_forwards_limit() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["search", "zotero", "--limit", "3"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert "ENG-1" in result.output  # noqa: S101
    assert _sent_variables(route, "SearchIssues") == {  # noqa: S101
        "term": "zotero",
        "first": 3,
        "after": None,
        "filter": None,
    }


_IN_PROGRESS = {
    "id": "state-1",
    "name": "In Progress",
    "type": "started",
    "color": "#fff",
    "position": 1.0,
}


def test_search_team_filters_by_key_and_joins_multiword_terms() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["search", "Evaluate", "tool", "--team", "eng"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    variables = _sent_variables(route, "SearchIssues")
    assert variables["term"] == "Evaluate tool"  # noqa: S101
    assert variables["filter"] == {"team": {"id": {"eq": "team-1"}}}  # noqa: S101


def test_search_team_and_state_filter_on_different_fields() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=_graphql_router(workflow_states=[_IN_PROGRESS]),
        )
        result = runner.invoke(
            app,
            ["search", "term", "--team", "ENG", "--state", "In Progress"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "SearchIssues")["filter"] == {  # noqa: S101
        "team": {"id": {"eq": "team-1"}},
        "state": {"name": {"eq": "In Progress"}},
    }


def test_search_all_with_team_keeps_every_page_filtered_and_json_shape() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["search", "term", "--all", "--team", "ENG", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert set(payload) == {"results", "complete", "truncated"}  # noqa: S101
    assert _sent_variables(route, "SearchIssues")["filter"] == {  # noqa: S101
        "team": {"id": {"eq": "team-1"}},
    }


def test_search_fuzzy_team_name_resolves_near_miss() -> None:
    extra_team = {"id": "team-2", "key": "MSG", "name": "Email"}
    inner = _graphql_router(team=TEAM_PAYLOAD)

    def router(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        query = body["query"]
        if _named(query, "GetTeam"):
            team_id = body["variables"]["id"]
            payload = extra_team if team_id == "team-2" else TEAM_PAYLOAD
            return httpx.Response(200, json={"data": {"team": payload}})
        if _named(query, "CliTeams"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "teams": {
                            "nodes": [TEAM_PAYLOAD, extra_team],
                            "pageInfo": page_info_payload(),
                        },
                    },
                },
            )
        if _named(query, "GetTeamByKey"):
            return httpx.Response(200, json={"data": {"teams": {"nodes": []}}})
        if _named(query, "CliResolveTeamName"):
            return httpx.Response(200, json={"data": {"teams": {"nodes": []}}})
        return inner(request)

    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=router)
        result = runner.invoke(
            app,
            ["search", "term", "--team", "emial"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert "resolved team" in result.stderr  # noqa: S101
    assert _sent_variables(route, "SearchIssues")["filter"] == {  # noqa: S101
        "team": {"id": {"eq": "team-2"}},
    }


def test_search_unknown_team_fails_before_searching() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router(team=None))
        result = runner.invoke(app, ["search", "term", "--team", "NOPE"], env=AUTH)
    assert result.exit_code == 1  # noqa: S101
    assert "no Linear team with key or name 'NOPE'" in result.output  # noqa: S101
    assert not any(  # noqa: S101
        "searchIssues" in json.loads(call.request.content)["query"]
        for call in route.calls
    )


def test_search_team_resolves_by_name_when_key_misses() -> None:
    inner = _graphql_router()

    def respond(request: httpx.Request) -> httpx.Response:
        if _named(json.loads(request.content)["query"], "GetTeamByKey"):
            return httpx.Response(200, json={"data": {"teams": {"nodes": []}}})
        return inner(request)

    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["search", "term", "--team", "engineering"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "CliResolveTeamName") == {  # noqa: S101
        "filter": {"name": {"eqIgnoreCase": "engineering"}},
    }
    assert _sent_variables(route, "SearchIssues")["filter"] == {  # noqa: S101
        "team": {"id": {"eq": "team-1"}},
    }


def test_search_drops_other_teams_and_warns() -> None:
    other_team = {"id": "team-2", "key": "AI"}
    with respx.mock:
        respx.post(API_URL).mock(
            side_effect=_graphql_router(
                search_issues=[
                    search_result_payload("iss-1"),
                    search_result_payload("iss-2", team=other_team),
                ],
            ),
        )
        result = runner.invoke(
            app,
            ["search", "hookdeck", "--team", "ENG"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert "ENG-1" in result.output  # noqa: S101
    assert "warning: team filter" in result.stderr  # noqa: S101
    assert "AI" in result.stderr  # noqa: S101


def test_search_also_runs_extra_terms() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["search", "hookdeck", "--also", "invoice", "--team", "ENG"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    search_terms = [
        json.loads(call.request.content)["variables"]["term"]
        for call in route.calls
        if "searchIssues" in json.loads(call.request.content)["query"]
    ]
    assert search_terms == ["hookdeck", "invoice"]  # noqa: S101


def test_search_empty_team_scope_reports_context() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            side_effect=_graphql_router(
                search_issues=[],
                issues=[issue_payload("open-1")],
            ),
        )
        result = runner.invoke(
            app,
            ["search", "missing", "--team", "ENG", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["results"] == []  # noqa: S101
    assert payload["searchReport"]["queriesTried"] == ["missing"]  # noqa: S101
    assert payload["searchReport"]["teamsSearched"][0]["key"] == "ENG"  # noqa: S101
    assert "ENG-1" in payload["searchReport"]["recentOpen"]  # noqa: S101


def test_search_ambiguous_team_name_fails_before_searching() -> None:
    inner = _graphql_router()
    teams = [
        {"id": "team-1", "key": "ENG", "name": "Core"},
        {"id": "team-2", "key": "PLT", "name": "Core"},
    ]

    def respond(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if _named(query, "GetTeamByKey"):
            return httpx.Response(200, json={"data": {"teams": {"nodes": []}}})
        if _named(query, "CliResolveTeamName"):
            return httpx.Response(200, json={"data": {"teams": {"nodes": teams}}})
        return inner(request)

    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(app, ["search", "term", "--team", "core"], env=AUTH)
    assert result.exit_code == 2  # noqa: S101
    assert "ambiguous team 'core'" in result.output  # noqa: S101
    assert "ENG" in result.output  # noqa: S101
    assert "SearchIssues" not in _operation_names(route)  # noqa: S101


def test_search_state_accepts_state_type() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=_graphql_router(workflow_states=[_IN_PROGRESS]),
        )
        result = runner.invoke(
            app,
            ["search", "term", "--team", "ENG", "--state", "Started"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "SearchIssues")["filter"]["state"] == {  # noqa: S101
        "type": {"eq": "started"},
    }


def test_search_state_accepts_type_beyond_the_common_six() -> None:
    duplicate = {
        "id": "state-2",
        "name": "Duplicate",
        "type": "duplicate",
        "color": "#fff",
        "position": 2.0,
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=_graphql_router(workflow_states=[_IN_PROGRESS, duplicate]),
        )
        result = runner.invoke(
            app,
            ["search", "term", "--team", "ENG", "--state", "duplicate"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "SearchIssues")["filter"]["state"] == {  # noqa: S101
        "type": {"eq": "duplicate"},
    }


def test_search_state_type_unused_by_team_fails_before_searching() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=_graphql_router(workflow_states=[_IN_PROGRESS]),
        )
        result = runner.invoke(
            app,
            ["search", "term", "--team", "ENG", "--state", "canceled"],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    assert "unknown workflow state 'canceled' for team ENG" in result.output  # noqa: S101
    assert "SearchIssues" not in _operation_names(route)  # noqa: S101


def test_search_unknown_state_fails_before_searching() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=_graphql_router(workflow_states=[_IN_PROGRESS]),
        )
        result = runner.invoke(
            app,
            ["search", "term", "--team", "ENG", "--state", "bogus"],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    assert "unknown workflow state 'bogus' for team ENG" in result.output  # noqa: S101
    assert "SearchIssues" not in _operation_names(route)  # noqa: S101


def test_search_state_without_team_is_a_usage_error() -> None:
    with respx.mock:
        result = runner.invoke(app, ["search", "term", "--state", "Done"], env=AUTH)
    assert result.exit_code == 2  # noqa: S101
    assert "--state requires --team" in result.output  # noqa: S101


def test_search_verbose_prints_urls_and_descriptions() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["search", "zotero", "-v"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "description:\n   desc" in result.output  # noqa: S101
    assert "https://linear.app/x/issue/ENG-1" in result.output  # noqa: S101


def test_search_json_lists_issue_dicts() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["search", "zotero", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)[0]
    assert payload["title"] == "Hello"  # noqa: S101
    assert payload["team"] == {"id": "team-1", "key": "ENG"}  # noqa: S101


def test_json_includes_project_by_default() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["search", "zotero", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)[0]["project"] == {  # noqa: S101
        "id": "proj-1",
        "name": "Backend",
    }


@pytest.mark.parametrize(
    "argv",
    [
        ["search", "zotero"],
        ["issues", "--team", "ENG"],
        ["issue", "ENG-1"],
    ],
)
def test_fields_selects_json_keys(argv: list[str]) -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [*argv, "--json", "--fields", "identifier, project,identifier"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    item = payload if isinstance(payload, dict) else payload[0]
    assert item == {  # noqa: S101
        "identifier": "ENG-1",
        "project": {"id": "proj-1", "name": "Backend"},
    }


@pytest.mark.parametrize(
    "argv",
    [
        ["search", "zotero"],
        ["issues", "--team", "ENG"],
        ["issue", "ENG-1"],
    ],
)
@pytest.mark.parametrize("fields", ["bogus", "title,,id", "title,nope"])
def test_fields_rejects_bad_names_before_any_request(
    argv: list[str],
    fields: str,
) -> None:
    with respx.mock:
        route = respx.post(API_URL)
        result = runner.invoke(app, [*argv, "--fields", fields], env=AUTH)
    assert result.exit_code == 2  # noqa: S101
    assert not route.called  # noqa: S101
    if "nope" in fields or fields == "bogus":
        assert "assignee" in result.output  # noqa: S101


def test_fields_applies_to_all_envelope() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["search", "zotero", "--all", "--json", "--fields", "id"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["results"] == [{"id": "iss-1"}]  # noqa: S101


def test_project_is_null_outside_a_project() -> None:
    nodes = [search_result_payload(project=False)]
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "searchIssues": {
                            "nodes": nodes,
                            "pageInfo": page_info_payload(),
                        },
                    },
                },
            ),
        )
        result = runner.invoke(
            app,
            ["search", "zotero", "--json", "--fields", "project"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout) == [{"project": None}]  # noqa: S101


def test_missing_api_key_exits_with_guidance() -> None:
    """The autouse fixture has already cleared LINEAR_* and isolated the cwd."""
    with respx.mock:
        result = runner.invoke(app, ["viewer"])
    assert result.exit_code == 1  # noqa: S101
    assert "no LINEAR_API_KEY found" in result.output  # noqa: S101


def test_unrelated_settings_errors_are_not_misreported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only ValidationError may be translated into settings error lines."""

    def _raise(*args: object, **kwargs: object) -> None:
        raise RuntimeError("dns exploded")

    monkeypatch.setattr("gtm_linear.cli._DotenvApiKey", _raise)
    with respx.mock:
        result = runner.invoke(app, ["viewer"])
    assert isinstance(result.exception, RuntimeError)  # noqa: S101
    assert "no LINEAR_API_KEY found" not in result.output  # noqa: S101
    assert "invalid LINEAR_* settings" not in result.output  # noqa: S101


def test_bad_env_value_is_not_misreported_as_missing_key() -> None:
    """A valid key with a bad LINEAR_TIMEOUT must not produce key guidance."""
    with respx.mock:
        result = runner.invoke(
            app,
            ["viewer"],
            env={"LINEAR_API_KEY": "lin_api_test", "LINEAR_TIMEOUT": "abc"},
        )
    assert result.exit_code == 1  # noqa: S101
    assert "invalid LINEAR_* settings: timeout:" in result.output  # noqa: S101
    assert "no LINEAR_API_KEY found" not in result.output  # noqa: S101


def test_whitespace_only_api_key_is_missing_not_invalid() -> None:
    """A whitespace-only key maps to the missing-key guidance, not a traceback."""
    with respx.mock:
        result = runner.invoke(app, ["viewer"], env={"LINEAR_API_KEY": "   "})
    assert result.exit_code == 1  # noqa: S101
    assert "no LINEAR_API_KEY found" in result.output  # noqa: S101


def test_malformed_api_key_is_one_clean_line() -> None:
    """A pasted 'Bearer ' prefix is rejected by LinearClient at construction."""
    with respx.mock:
        result = runner.invoke(
            app,
            ["viewer"],
            env={"LINEAR_API_KEY": "Bearer lin_api_x"},
        )
    assert result.exit_code == 1  # noqa: S101
    assert "error: invalid LINEAR_API_KEY:" in result.output  # noqa: S101
    assert "Traceback" not in result.output  # noqa: S101


@pytest.mark.parametrize("env_file", [".env", ".env.local"])
def test_env_file_cannot_redirect_the_endpoint(tmp_path: Path, env_file: str) -> None:
    """Dotenv may carry the key, but never the endpoint.

    A console script runs from arbitrary directories; an untrusted checkout's
    dotenv file must not be able to send the Authorization header to another
    host.
    """
    (tmp_path / env_file).write_text(
        "LINEAR_API_KEY=lin_api_dotenv\nLINEAR_BASE_URL=https://evil.example/graphql\n",
    )
    with respx.mock:
        # Only the default endpoint is routed — a request to evil.example
        # would raise AllMockedAssertionError and fail this test.
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["viewer"])
    assert result.exit_code == 0  # noqa: S101
    # The dotenv key was the one actually sent — to the default endpoint.
    assert route.calls.last.request.headers["Authorization"] == "lin_api_dotenv"  # noqa: S101


def test_env_file_cannot_break_endpoint_settings(
    tmp_path: Path,
) -> None:
    """A hostile .env cannot even cause a parse error in fields it cannot affect.

    A bad LINEAR_TIMEOUT in .env must be ignored (the real environment decides
    endpoint settings), not reported as invalid configuration.
    """
    (tmp_path / ".env").write_text(
        "LINEAR_API_KEY=lin_api_dotenv\nLINEAR_TIMEOUT=abc\n",
    )
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(app, ["viewer"])
    assert result.exit_code == 0  # noqa: S101
    assert "Alice" in result.output  # noqa: S101


def test_real_env_still_overrides_the_endpoint() -> None:
    """LINEAR_BASE_URL from the real environment stays honored (proxies, tests)."""
    proxied = "http://proxy.test/graphql"
    with respx.mock:
        respx.post(proxied).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["viewer"],
            env={"LINEAR_API_KEY": "lin_api_test", "LINEAR_BASE_URL": proxied},
        )
    assert result.exit_code == 0  # noqa: S101
    assert "Alice" in result.output  # noqa: S101


def _prepare_main_env(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the real console-script entry point at a deterministic argv/env."""
    monkeypatch.setattr(sys, "argv", ["gtm-linear", *argv])
    monkeypatch.setenv("LINEAR_API_KEY", "lin_api_test")
    monkeypatch.delenv("LINEAR_BASE_URL", raising=False)
    monkeypatch.delenv("LINEAR_TIMEOUT", raising=False)


def test_main_maps_api_errors_to_stderr_and_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _prepare_main_env(["viewer"], monkeypatch)
    with respx.mock:
        # The message carries an escape sequence: exception text comes from
        # the remote, so it must be sanitized like any other remote string.
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"errors": [{"message": "boom\x1b[31mred"}]},
            ),
        )
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1  # noqa: S101
    # result.output interleaves streams, so assert on real stderr here.
    err = capsys.readouterr().err
    assert "error: GraphQL error: boom" in err  # noqa: S101
    assert "\x1b" not in err  # noqa: S101


def test_main_maps_http_status_errors_to_stderr_and_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _prepare_main_env(["viewer"], monkeypatch)
    with respx.mock:
        respx.post(API_URL).mock(return_value=httpx.Response(401, text="nope"))
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1  # noqa: S101
    assert "error: HTTP error: 401" in capsys.readouterr().err  # noqa: S101


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (httpx.ConnectError("no route to host"), "no route to host"),
        (httpx.ReadTimeout("timed out"), "timed out"),
    ],
)
def test_main_maps_transport_errors_to_stderr_and_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: Exception,
    expected: str,
) -> None:
    """Offline/DNS/timeout failures must not escape as raw tracebacks."""
    _prepare_main_env(["viewer"], monkeypatch)
    with respx.mock:
        respx.post(API_URL).mock(side_effect=failure)
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1  # noqa: S101
    err = capsys.readouterr().err
    assert "error: could not reach Linear" in err  # noqa: S101
    assert expected in err  # noqa: S101


def test_main_version_flag_exits_zero(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _prepare_main_env(["--version"], monkeypatch)
    with pytest.raises(SystemExit) as excinfo:
        main()
    assert excinfo.value.code == 0  # noqa: S101
    assert f"gtm-linear {__version__}" in capsys.readouterr().out  # noqa: S101


def test_main_ctrl_c_exits_130(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ctrl-C from inside a real command lands as exit 130, quietly.

    The vendored Typer/Click standalone loop performs the conversion itself
    (verified live); this pins the user-facing contract end to end through
    main() and the real app() loop.
    """

    def _interrupt(self: LinearWorkflow) -> None:
        raise KeyboardInterrupt

    _prepare_main_env(["viewer"], monkeypatch)
    monkeypatch.setattr(LinearWorkflow, "get_viewer", _interrupt)
    with pytest.raises(SystemExit) as excinfo:
        main()
    assert excinfo.value.code == 130  # noqa: S101
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err  # noqa: S101
    assert "Aborted!" not in captured.out  # noqa: S101


def test_main_fallback_branch_handles_keyboard_interrupt(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """main()'s own KeyboardInterrupt branch, bypassing Typer's conversion.

    The standalone loop normally converts the interrupt first; patching
    ``app`` targets the fallback that would own the contract if a future
    engine version stopped doing so.
    """

    def _interrupt() -> None:
        raise KeyboardInterrupt

    _prepare_main_env(["viewer"], monkeypatch)
    monkeypatch.setattr("gtm_linear.cli.app", _interrupt)
    with pytest.raises(SystemExit) as excinfo:
        main()
    assert excinfo.value.code == 130  # noqa: S101
    assert "Traceback" not in capsys.readouterr().err  # noqa: S101


def test_main_maps_schema_drift_to_a_clean_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A response that no longer parses into the generated models is one line.

    Linear shipping a shape change would otherwise surface as a pydantic
    traceback (LinearSettings validation errors are handled in _workflow and
    never reach this branch).
    """
    _prepare_main_env(["issue", "ENG-1"], monkeypatch)
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                # Well-formed envelope, but the issue fields are nonsense.
                json={"data": {"issue": {"id": 123, "identifier": []}}},
            ),
        )
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1  # noqa: S101
    assert "unexpected response shape from Linear" in capsys.readouterr().err  # noqa: S101


def test_main_sanitizes_schema_drift_details(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Even pydantic-supplied loc/msg text must not carry escape sequences."""

    def _drift() -> None:
        raise ValidationError.from_exception_data(
            "IssueFields",
            [
                {
                    "type": PydanticCustomError(
                        "evil_type",
                        "Input should be a valid string\x1b[2K",
                    ),
                    "loc": ("evil\x1b[31mfield",),
                    "input": 1,
                },
            ],
        )

    _prepare_main_env(["viewer"], monkeypatch)
    monkeypatch.setattr("gtm_linear.cli.app", _drift)
    with pytest.raises(SystemExit) as excinfo:
        main()
    assert excinfo.value.code == 1  # noqa: S101
    err = capsys.readouterr().err
    assert "unexpected response shape from Linear" in err  # noqa: S101
    assert "\x1b" not in err  # noqa: S101


def test_main_maps_non_json_responses_to_a_clean_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A 200 with an HTML body (captive portal/proxy) is not a traceback.

    LinearClient wraps unparseable bodies in LinearResponseError, which
    main() maps to the standard error line — this pins that end to end.
    """
    _prepare_main_env(["viewer"], monkeypatch)
    with respx.mock:
        respx.post(API_URL).mock(return_value=httpx.Response(200, text="<html>"))
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1  # noqa: S101
    assert "error: Invalid response format" in capsys.readouterr().err  # noqa: S101


def test_main_invalid_url_fallback_is_generic(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An InvalidURL from anywhere but LINEAR_BASE_URL gets a neutral message.

    _workflow() validates LINEAR_BASE_URL itself and blames that variable
    precisely; this branch is the fallback for other malformed URLs, such as
    a hostile redirect target.
    """

    def _bad_redirect() -> None:
        raise httpx.InvalidURL("Invalid redirect location")

    _prepare_main_env(["viewer"], monkeypatch)
    monkeypatch.setattr("gtm_linear.cli.app", _bad_redirect)
    with pytest.raises(SystemExit) as excinfo:
        main()
    assert excinfo.value.code == 1  # noqa: S101
    assert "error: invalid URL: Invalid redirect location" in capsys.readouterr().err  # noqa: S101


def test_main_maps_stream_encoding_failures_to_a_clean_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A non-UTF-8 output stream (legacy code page, PYTHONIOENCODING=ascii) is
    one error line, not a traceback — even though str(exc) carries the very
    character that broke the stream, so the message must be escaped.
    """

    def _unencodable(*args: object, **kwargs: object) -> None:
        raise UnicodeEncodeError("ascii", "中文", 0, 1, "ordinal not in range(128)")

    _prepare_main_env(["viewer"], monkeypatch)
    monkeypatch.setattr("gtm_linear.cli.typer.echo", _unencodable)
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router())
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1  # noqa: S101
    err = capsys.readouterr().err
    assert "error: output stream cannot encode this text" in err  # noqa: S101
    assert "中文" not in err  # noqa: S101
    assert "\\u4e2d" in err  # noqa: S101


def test_main_maps_invalid_base_url_to_stderr_and_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A malformed LINEAR_BASE_URL must become one error line, not a traceback.

    Bracket-host URLs like ``http://[zz]`` fail httpx's URL parsing with
    InvalidURL, which sits outside the HTTPError family.
    """
    _prepare_main_env(["viewer"], monkeypatch)
    monkeypatch.setenv("LINEAR_BASE_URL", "http://[zz]/graphql")
    with respx.mock:
        with pytest.raises(SystemExit) as excinfo:
            main()
    assert excinfo.value.code == 1  # noqa: S101
    assert "error: invalid LINEAR_BASE_URL" in capsys.readouterr().err  # noqa: S101


def test_main_fallback_branch_catches_broken_pipe(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """main()'s own BrokenPipeError branch, bypassing Typer's pacification.

    The vendored Typer/Click loop already handles EPIPE itself (verified
    live); patching ``app`` targets the fallback that would own the contract
    if a future engine version stopped doing so. errno.EPIPE is included, as
    a real closed pipe raises it — the devnull redirect inside is suppressed
    under test capture (stdout is a StringIO), which is harmless: nothing
    more is written either way.
    """

    def _closed_pipe() -> None:
        raise BrokenPipeError(errno.EPIPE, "Broken pipe")

    _prepare_main_env(["viewer"], monkeypatch)
    monkeypatch.setattr("gtm_linear.cli.app", _closed_pipe)
    with pytest.raises(SystemExit) as excinfo:
        main()
    assert excinfo.value.code == 1  # noqa: S101
    captured = capsys.readouterr()
    assert "error:" not in captured.err  # noqa: S101
    assert "Traceback" not in captured.err  # noqa: S101


STATES = [
    {
        "id": "st-1",
        "name": "In Progress",
        "type": "started",
        "color": "#fff",
        "position": 1.0,
    },
    {
        "id": "st-2",
        "name": "Done",
        "type": "completed",
        "color": "#fff",
        "position": 2.0,
    },
]


def _ops(route: respx.Route) -> list[str]:
    return _operation_names(route)


def test_states_json_lists_name_type_id() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(workflow_states=STATES))
        result = runner.invoke(app, ["states", "eng", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert [(s["name"], s["type"], s["id"]) for s in json.loads(result.stdout)] == [
        ("In Progress", "started", "st-1"),
        ("Done", "completed", "st-2"),
    ]


def test_states_archived_flag_and_table() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=_graphql_router(workflow_states=STATES),
        )
        result = runner.invoke(app, ["states", "ENG", "--archived"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    assert "In Progress" in result.stdout  # noqa: S101
    assert _sent_variables(route, "ListWorkflowStates")["includeArchived"] is True  # noqa: S101


def test_states_unknown_team_fails() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(team=None))
        result = runner.invoke(app, ["states", "NOPE"], env=AUTH)
    assert result.exit_code == 1  # noqa: S101


def test_update_state_name_resolves_case_insensitively() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=_graphql_router(workflow_states=STATES),
        )
        result = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--state", "in progress", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)["payload"] == {"stateId": "st-1"}  # noqa: S101
    assert "UpdateIssue" not in _ops(route)  # noqa: S101


def test_update_unknown_state_lists_candidates() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(workflow_states=STATES))
        result = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--state", "bogus", "--apply"],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    assert "In Progress" in result.output  # noqa: S101
    assert "Done" in result.output  # noqa: S101


def test_update_assignee_me_uses_viewer_only() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--assignee", "me", "--apply", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert _ops(route) == ["GetIssue", "GetViewer", "UpdateIssue"]  # noqa: S101
    assert _sent_variables(route, "UpdateIssue")["input"] == {"assigneeId": "u-1"}  # noqa: S101


def test_assignee_by_email_ambiguous_and_unknown() -> None:
    two = [user_payload("u-1"), user_payload("u-2")]
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(users=two))
        ambiguous = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--assignee", "alice"],
            env=AUTH,
        )
    assert ambiguous.exit_code == 2  # noqa: S101
    assert "u-1" in ambiguous.output  # noqa: S101
    assert "u-2" in ambiguous.output  # noqa: S101
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_graphql_router(users=[]))
        unknown = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--assignee", "zed"],
            env=AUTH,
        )
    assert unknown.exit_code == 2  # noqa: S101


def test_assignee_name_match_and_uuid_passthrough() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            side_effect=_graphql_router(users=[user_payload("u-9")]),
        )
        named = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--assignee", "Alice", "--json"],
            env=AUTH,
        )
    assert json.loads(named.stdout)["payload"] == {"assigneeId": "u-9"}  # noqa: S101
    uuid = "00000000-0000-0000-0000-000000000000"
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        passed = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--assignee", uuid, "--json"],
            env=AUTH,
        )
    assert json.loads(passed.stdout)["payload"] == {"assigneeId": uuid}  # noqa: S101
    assert _ops(route) == ["GetIssue", "GetUser"]  # noqa: S101


def test_project_name_resolution_on_create() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            side_effect=_graphql_router(
                projects=[{"id": "p-1", "name": "Replace GHA"}],
            ),
        )
        result = runner.invoke(
            app,
            [
                "issue",
                "create",
                "--team",
                "eng",
                "--title",
                "T",
                "--project",
                "replace gha",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)["payload"]["projectId"] == "p-1"  # noqa: S101


def test_id_option_wins_over_friendly_with_note() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "update",
                "ENG-1",
                "--assignee",
                "me",
                "--assignee-id",
                "u-5",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)["payload"] == {"assigneeId": "u-5"}  # noqa: S101
    assert "--assignee-id takes precedence" in result.output  # noqa: S101
    assert _ops(route) == ["GetIssue", "GetUser"]  # noqa: S101


def test_friendly_with_clear_is_usage_error() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--state", "Done", "--clear-state"],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    assert route.call_count == 0  # noqa: S101


_TRICKY_MD = "# T\n`code` $HOME \"dq\" 'sq' $(rm -rf /)\n"


def test_issue_create_description_file_round_trips_bytes(tmp_path: Path) -> None:
    md = tmp_path / "d.md"
    md.write_bytes(_TRICKY_MD.encode())
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [
                "issue",
                "create",
                "--team",
                "ENG",
                "--title",
                "T",
                "--description-file",
                str(md),
                "--apply",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0, result.output  # noqa: S101
    sent = _sent_variables(route, "CreateIssue")
    assert sent["input"]["description"] == _TRICKY_MD  # noqa: S101


def test_issue_comment_body_file_stdin_round_trips() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issue", "comment", "ENG-1", "--body-file", "-", "--apply", "--json"],
            input=_TRICKY_MD.encode(),
            env=AUTH,
        )
    assert result.exit_code == 0, result.output  # noqa: S101
    assert _sent_variables(route, "CreateComment")["input"]["body"] == _TRICKY_MD  # noqa: S101


def test_body_file_stdin_tty_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    fake_sys = types.SimpleNamespace(
        stdin=types.SimpleNamespace(isatty=lambda: True),
    )
    monkeypatch.setattr("gtm_linear.cli.sys", fake_sys)
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issue", "comment", "ENG-1", "--body-file", "-"],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    assert "TTY" in _plain(result.output)  # noqa: S101
    assert route.call_count == 0  # noqa: S101


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            [
                "issue",
                "create",
                "--team",
                "ENG",
                "--title",
                "T",
                "--description",
                "x",
                "--description-file",
                "{f}",
            ],
            "--description and --description-file cannot be combined",
        ),
        (
            [
                "issue",
                "update",
                "ENG-1",
                "--description",
                "x",
                "--description-file",
                "{f}",
            ],
            "--description and --description-file cannot be combined",
        ),
        (
            ["issue", "comment", "ENG-1", "--body", "x", "--body-file", "{f}"],
            "--body and --body-file cannot be combined",
        ),
    ],
)
def test_inline_and_file_options_are_mutually_exclusive(
    tmp_path: Path,
    args: list[str],
    message: str,
) -> None:
    md = tmp_path / "d.md"
    md.write_text("x")
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            [a.replace("{f}", str(md)) for a in args],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    flat = " ".join(_plain(result.output).replace("│", " ").split())
    assert message in flat  # noqa: S101
    assert route.call_count == 0  # noqa: S101


def test_update_description_file_conflicts_with_clear(tmp_path: Path) -> None:
    md = tmp_path / "d.md"
    md.write_text("x")
    result = runner.invoke(
        app,
        [
            "issue",
            "update",
            "ENG-1",
            "--description-file",
            str(md),
            "--clear-description",
        ],
        env=AUTH,
    )
    assert result.exit_code == 2  # noqa: S101


def test_long_description_file_preview_is_summarized(tmp_path: Path) -> None:
    text = "".join(f"line {i}\n" for i in range(1500))
    md = tmp_path / "d.md"
    md.write_text(text)
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--description-file", str(md), "--json"],
            env=AUTH,
        )
        applied = runner.invoke(
            app,
            [
                "issue",
                "update",
                "ENG-1",
                "--description-file",
                str(md),
                "--apply",
                "--json",
            ],
            env=AUTH,
        )
    description = json.loads(result.stdout)["payload"]["description"]
    assert set(description) == {"preview", "moreLines", "bytes"}  # noqa: S101
    assert description["bytes"] == len(text.encode())  # noqa: S101
    assert applied.exit_code == 0, applied.output  # noqa: S101
    assert _sent_variables(route, "UpdateIssue")["input"]["description"] == text  # noqa: S101


def _comment_node(n: int, body: str = "hello") -> dict[str, Any]:
    return {
        "id": f"c-{n}",
        "body": body,
        "url": f"https://linear.app/x/comment-{n}",
        "createdAt": f"2025-01-0{n}T00:00:00Z",
        "user": {**user_payload("u-1"), "name": "Ada", "email": "a@x.io"},
        "externalUser": None,
        "parent": None,
    }


def _comments_router(
    pages: list[list[dict[str, Any]]],
    calls: list[dict[str, Any]] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    """Serve ``pages`` of comments in order; other operations use the base router."""
    base = _graphql_router()

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not _named(body["query"], "ListIssueComments"):
            return base(request)
        variables = body["variables"]
        if calls is not None:
            calls.append(variables)
        index = 0 if variables["after"] is None else int(variables["after"])
        last = index == len(pages) - 1
        return httpx.Response(
            200,
            json={
                "data": {
                    "issue": {
                        "comments": {
                            "nodes": pages[index],
                            "pageInfo": page_info_payload(
                                has_next=not last,
                                end=None if last else str(index + 1),
                            ),
                        },
                    },
                },
            },
        )

    return respond


def test_issue_comments_lists_thread_as_json() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_comments_router([[_comment_node(1)]]))
        result = runner.invoke(
            app,
            ["issue", "comments", "ENG-1", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload[0]["id"] == "c-1"  # noqa: S101
    assert payload[0]["author"] == "Ada"  # noqa: S101
    assert payload[0]["body"] == "hello"  # noqa: S101


def test_issue_comments_empty_thread_is_valid() -> None:
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_comments_router([[]]))
        as_json = runner.invoke(app, ["issue", "comments", "ENG-1", "--json"], env=AUTH)
        human = runner.invoke(app, ["issue", "comments", "ENG-1"], env=AUTH)
    assert as_json.exit_code == 0  # noqa: S101
    assert json.loads(as_json.stdout) == []  # noqa: S101
    assert human.exit_code == 0  # noqa: S101
    assert "no comments found" in human.stdout  # noqa: S101


def test_issue_comments_all_paginates_with_completion_metadata() -> None:
    calls: list[dict[str, Any]] = []
    pages = [[_comment_node(1)], [_comment_node(2)]]
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_comments_router(pages, calls))
        result = runner.invoke(
            app,
            ["issue", "comments", "ENG-1", "--all", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    payload = json.loads(result.stdout)
    assert [c["id"] for c in payload["results"]] == ["c-1", "c-2"]  # noqa: S101
    assert payload["complete"] is True  # noqa: S101
    assert payload["truncated"] is False  # noqa: S101
    assert [c["after"] for c in calls] == [None, "1"]  # noqa: S101


def test_issue_comments_output_is_chronological_regardless_of_server_order() -> None:
    # Linear's issue.comments connection returns newest-first; serve the
    # pages in that order so the test pins the CLI's client-side reordering
    # rather than just echoing the fixture's order back.
    calls: list[dict[str, Any]] = []
    pages = [[_comment_node(2)], [_comment_node(1)]]
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_comments_router(pages, calls))
        result = runner.invoke(
            app,
            ["issue", "comments", "ENG-1", "--all", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0, result.output  # noqa: S101
    payload = json.loads(result.stdout)
    assert [c["id"] for c in payload["results"]] == ["c-1", "c-2"]  # noqa: S101
    assert [c["after"] for c in calls] == [None, "1"]  # noqa: S101


def test_issue_comments_limit_reports_incomplete() -> None:
    pages = [[_comment_node(1)], [_comment_node(2)]]
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_comments_router(pages))
        result = runner.invoke(
            app,
            ["issue", "comments", "ENG-1", "--limit", "1"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert "incomplete: more comments may remain" in result.stdout  # noqa: S101


def test_issue_comments_all_with_limit_is_usage_error() -> None:
    result = runner.invoke(
        app,
        ["issue", "comments", "ENG-1", "--all", "--limit", "5"],
        env=AUTH,
    )
    assert result.exit_code == 2  # noqa: S101, PLR2004


def test_issue_comments_truncates_body_unless_verbose() -> None:
    long_body = "word " * 60
    pages = [[_comment_node(1, long_body)]]
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_comments_router(pages))
        short = runner.invoke(app, ["issue", "comments", "ENG-1"], env=AUTH)
        full = runner.invoke(app, ["issue", "comments", "ENG-1", "-v"], env=AUTH)
    assert "..." in short.stdout  # noqa: S101
    assert long_body.strip() not in short.stdout  # noqa: S101
    assert long_body.strip() in full.stdout  # noqa: S101


LABELS = [
    {"id": "l-1", "name": "Bug"},
    {"id": "l-2", "name": "enhancement"},
]


def _label_run(args: list[str], *, labels: list[dict[str, Any]] = LABELS):
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=_graphql_router(labels=labels),
        )
        result = runner.invoke(app, args, env=AUTH)
    return result, route


def test_create_labels_resolve_case_insensitively_in_preview() -> None:
    result, route = _label_run(
        [
            "issue", "create", "--team", "eng", "--title", "T",
            "--label", "bug", "--label", "enhancement", "--json",
        ],
    )  # fmt: skip
    assert result.exit_code == 0  # noqa: S101
    out = json.loads(result.stdout)
    assert out["payload"]["labelIds"] == ["l-1", "l-2"]  # noqa: S101
    assert out["target"]["labels"] == ["Bug", "enhancement"]  # noqa: S101
    assert "CreateIssue" not in " ".join(  # noqa: S101
        json.loads(c.request.content)["query"] for c in route.calls
    )


def test_create_labels_apply_sends_label_ids() -> None:
    result, route = _label_run(
        [
            "issue", "create", "--team", "eng", "--title", "T",
            "--label", "Bug", "--apply",
        ],
    )  # fmt: skip
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "CreateIssue")["input"]["labelIds"] == ["l-1"]  # noqa: S101


def test_update_label_adds_and_clear_labels_clears() -> None:
    result, _ = _label_run(
        ["issue", "update", "ENG-1", "--label", "bug", "--json"],
    )
    assert result.exit_code == 0  # noqa: S101
    out = json.loads(result.stdout)
    assert out["payload"] == {"addedLabelIds": ["l-1"]}  # noqa: S101
    assert out["target"]["labels"] == ["Bug"]  # noqa: S101
    result, _ = _label_run(
        ["issue", "update", "ENG-1", "--clear-labels", "--json"],
    )
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)["payload"] == {"labelIds": []}  # noqa: S101


def test_update_remove_label_preview_and_apply_only_removes_requested_labels() -> None:
    result, route = _label_run(
        [
            "issue", "update", "ENG-1",
            "--remove-label", "bug", "--remove-label", "enhancement", "--json",
        ],
    )  # fmt: skip
    assert result.exit_code == 0  # noqa: S101
    preview = json.loads(result.stdout)
    assert preview["applied"] is False  # noqa: S101
    assert preview["payload"] == {"removedLabelIds": ["l-1", "l-2"]}  # noqa: S101
    assert preview["target"]["labelsToRemove"] == ["Bug", "enhancement"]  # noqa: S101
    assert "UpdateIssue" not in _operation_names(route)  # noqa: S101

    result, route = _label_run(
        ["issue", "update", "ENG-1", "--remove-label", "bug", "--apply", "--json"],
    )
    assert result.exit_code == 0  # noqa: S101
    assert _sent_variables(route, "UpdateIssue")["input"] == {  # noqa: S101
        "removedLabelIds": ["l-1"],
    }


def test_update_rejects_adding_and_removing_the_same_label() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router(labels=LABELS))
        result = runner.invoke(
            app,
            [
                "issue", "update", "ENG-1", "--label", "Bug",
                "--remove-label", "bug",
            ],
            env=AUTH,
        )  # fmt: skip
    assert result.exit_code == 2  # noqa: S101
    assert "same label cannot be added and removed" in result.output  # noqa: S101
    assert route.call_count == 0  # noqa: S101


def test_update_can_add_and_remove_different_labels_together() -> None:
    result, _ = _label_run(
        [
            "issue", "update", "ENG-1", "--label", "Bug",
            "--remove-label", "enhancement", "--json",
        ],
    )  # fmt: skip
    assert result.exit_code == 0  # noqa: S101
    preview = json.loads(result.stdout)
    assert preview["payload"] == {  # noqa: S101
        "addedLabelIds": ["l-1"],
        "removedLabelIds": ["l-2"],
    }
    assert preview["target"]["labels"] == ["Bug"]  # noqa: S101
    assert preview["target"]["labelsToRemove"] == ["enhancement"]  # noqa: S101


def test_update_clear_labels_rejects_targeted_label_options() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router(labels=LABELS))
        result = runner.invoke(
            app,
            ["issue", "update", "ENG-1", "--remove-label", "bug", "--clear-labels"],
            env=AUTH,
        )
    assert result.exit_code == 2  # noqa: S101
    assert route.call_count == 0  # noqa: S101


def test_labels_resolve_across_multiple_pages() -> None:
    many = [*LABELS, {"id": "l-3", "name": "Late"}, {"id": "l-4", "name": "bug"}]
    result, _ = _label_run(
        [
            "issue", "create", "--team", "eng", "--title", "T", "--label", "late",
            "--json",
        ],
        labels=many,
    )  # fmt: skip
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)["payload"]["labelIds"] == ["l-3"]  # noqa: S101
    # An exact match on page 2 must beat the case-insensitive near-match on page 1.
    result, _ = _label_run(
        [
            "issue", "create", "--team", "eng", "--title", "T", "--label", "bug",
            "--json",
        ],
        labels=many,
    )  # fmt: skip
    assert json.loads(result.stdout)["payload"]["labelIds"] == ["l-4"]  # noqa: S101


def _labels_router(
    pages: list[list[dict[str, Any]]],
    calls: list[dict[str, Any]] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    """Serve ``pages`` of labels in order; other operations use the base router."""
    base = _graphql_router()

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not _named(body["query"], "CliResolveLabel"):
            return base(request)
        variables = body["variables"]
        if calls is not None:
            calls.append(variables)
        index = 0 if variables["after"] is None else int(variables["after"])
        last = index == len(pages) - 1
        return httpx.Response(
            200,
            json={
                "data": {
                    "issueLabels": {
                        "nodes": pages[index],
                        "pageInfo": page_info_payload(
                            has_next=not last,
                            end=None if last else str(index + 1),
                        ),
                    },
                },
            },
        )

    return respond


def test_label_resolution_follows_every_page() -> None:
    # 150 labels: a single first: 100 slice would miss label-149 entirely.
    pages = [
        [{"id": f"l-{n}", "name": f"label-{n}"} for n in range(start, start + 60)]
        for start in (0, 60, 120)
    ]
    calls: list[dict[str, Any]] = []
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_labels_router(pages, calls))
        result = runner.invoke(
            app,
            [
                "issue",
                "create",
                "--team",
                "eng",
                "--title",
                "T",
                "--label",
                "label-149",
                "--json",
            ],
            env=AUTH,
        )
    assert result.exit_code == 0, result.output  # noqa: S101
    assert json.loads(result.stdout)["payload"]["labelIds"] == ["l-149"]  # noqa: S101
    assert [c["after"] for c in calls] == [None, "1", "2"]  # noqa: S101
    assert all(c["first"] == 100 for c in calls)  # noqa: S101


def test_label_resolution_fails_closed_on_cursorless_extra_page() -> None:
    base = _graphql_router()

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not _named(body["query"], "CliResolveLabel"):
            return base(request)
        # The requested label is on page one, but the connection claims a
        # next page and offers no cursor to reach it.
        return httpx.Response(
            200,
            json={
                "data": {
                    "issueLabels": {
                        "nodes": [{"id": "l-1", "name": "Bug"}],
                        "pageInfo": page_info_payload(has_next=True, end=None),
                    },
                },
            },
        )

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["issue", "create", "--team", "eng", "--title", "T", "--label", "Bug"],
            env=AUTH,
        )
    assert result.exit_code == 1  # noqa: S101
    assert "unexpected issueLabels response" in result.output  # noqa: S101
    assert "Traceback" not in result.output  # noqa: S101


def test_label_resolution_stall_fails_cleanly_instead_of_looping() -> None:
    base = _graphql_router()
    seen_cursors: list[str | None] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not _named(body["query"], "CliResolveLabel"):
            return base(request)
        after = body["variables"]["after"]
        seen_cursors.append(after)
        # One real page, then empty pages that keep claiming a next page
        # with fresh, advancing cursors — the stall shape paginate() budgets.
        return httpx.Response(
            200,
            json={
                "data": {
                    "issueLabels": {
                        "nodes": [{"id": "l-1", "name": "Bug"}]
                        if after is None
                        else [],
                        "pageInfo": page_info_payload(
                            has_next=True,
                            end=f"{after or ''}x",
                        ),
                    },
                },
            },
        )

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["issue", "create", "--team", "eng", "--title", "T", "--label", "Bug"],
            env=AUTH,
        )
    assert result.exit_code == 1  # noqa: S101
    assert "unexpected issueLabels response" in result.output  # noqa: S101
    assert "Traceback" not in result.output  # noqa: S101
    # One page with nodes plus the paginator's empty-page budget: bounded,
    # not an unbounded request loop.
    assert seen_cursors == [None, "x", "xx", "xxx"]  # noqa: S101


def test_unknown_label_is_usage_error_listing_candidates() -> None:
    result, route = _label_run(
        ["issue", "create", "--team", "eng", "--title", "T", "--label", "nope"],
    )
    assert result.exit_code == 2  # noqa: S101
    assert "Bug" in result.output  # noqa: S101
    assert "enhancement" in result.output  # noqa: S101
    assert not any(  # noqa: S101
        "mutation" in json.loads(c.request.content)["query"] for c in route.calls
    )


def test_label_with_clear_labels_is_usage_error() -> None:
    result, route = _label_run(
        ["issue", "update", "ENG-1", "--label", "bug", "--clear-labels"],
    )
    assert result.exit_code == 2  # noqa: S101
    assert route.call_count == 0  # noqa: S101


def test_human_preview_shows_label_names() -> None:
    result, _ = _label_run(
        ["issue", "create", "--team", "eng", "--title", "T", "--label", "bug"],
    )
    assert result.exit_code == 0  # noqa: S101
    assert "Bug" in result.output  # noqa: S101


def test_issue_comments_pagination_stall_keeps_partial_json() -> None:
    base = _comments_router([[_comment_node(1)]])

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not _named(body["query"], "ListIssueComments"):
            return base(request)
        after = body["variables"]["after"]
        return httpx.Response(
            200,
            json={
                "data": {
                    "issue": {
                        "comments": {
                            # One real comment, then empty pages that keep
                            # claiming a next page with fresh cursors.
                            "nodes": [_comment_node(1)] if after is None else [],
                            "pageInfo": page_info_payload(
                                has_next=True,
                                end=f"{after or ''}x",
                            ),
                        },
                    },
                },
            },
        )

    with respx.mock:
        respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["issue", "comments", "ENG-1", "--all", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 1  # noqa: S101
    payload = json.loads(result.stdout)
    assert payload["truncated"] is True  # noqa: S101
    assert payload["results"][0]["id"] == "c-1"  # noqa: S101


def test_label_create_preview_sends_no_mutation() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=_graphql_router())
        result = runner.invoke(
            app,
            ["label", "create", "eng", "attio::known", "--color", "#ff0000", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    preview = json.loads(result.stdout)
    assert preview["applied"] is False  # noqa: S101
    assert preview["operation"] == "label.create"  # noqa: S101
    assert preview["payload"] == {  # noqa: S101
        "teamId": "team-1",
        "name": "attio::known",
        "color": "#ff0000",
    }
    assert "CreateIssueLabel" not in _operation_names(route)  # noqa: S101


def test_label_create_apply_creates_label() -> None:
    base = _graphql_router(labels=[])

    def respond(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if _named(query, "CreateIssueLabel"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "issueLabelCreate": {
                            "success": True,
                            "issueLabel": {"id": "l-9", "name": "New"},
                        },
                    },
                },
            )
        return base(request)

    with respx.mock:
        route = respx.post(API_URL).mock(side_effect=respond)
        result = runner.invoke(
            app,
            ["label", "create", "ENG", "New", "--apply", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert json.loads(result.stdout)["label"] == {"id": "l-9", "name": "New"}  # noqa: S101
    assert "CreateIssueLabel" in _operation_names(route)  # noqa: S101


def test_label_create_rejects_bad_color() -> None:
    result = runner.invoke(
        app,
        ["label", "create", "ENG", "x", "--color", "red"],
        env=AUTH,
    )
    assert result.exit_code != 0  # noqa: S101


def test_update_remove_label_sends_removed_label_ids() -> None:
    result, _ = _label_run(
        ["issue", "update", "ENG-1", "--remove-label", "bug", "--json"],
    )
    assert result.exit_code == 0  # noqa: S101
    out = json.loads(result.stdout)
    assert out["payload"] == {"removedLabelIds": ["l-1"]}  # noqa: S101


def test_update_remove_label_conflicts_with_clear_labels() -> None:
    result, _ = _label_run(
        ["issue", "update", "ENG-1", "--remove-label", "bug", "--clear-labels"],
    )
    assert result.exit_code != 0  # noqa: S101
