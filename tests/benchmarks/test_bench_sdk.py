"""CodSpeed benchmarks for the SDK's CPU-bound hot paths.

The network is mocked with ``respx``, so every benchmark measures the SDK's own
work: building GraphQL variables, decoding and checking the response envelope,
validating it into the generated Pydantic models, following cursors, and
rendering CLI output. Run them with ``uv run pytest tests/benchmarks --codspeed``.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import TYPE_CHECKING, Any

import httpx2 as httpx
import pytest
import respx
from typer.testing import CliRunner

from gtm_linear import (
    IssueCreateInput,
    LinearClient,
    LinearMutations,
    LinearQueries,
    LinearWorkflow,
)
from gtm_linear._generated.ListIssues import ListIssuesResult
from gtm_linear.cli import _print_issues, app
from gtm_linear.exceptions import LinearGraphQLError
from tests.conftest import API_URL, issue_payload, page_info_payload

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Iterator
    from pathlib import Path

    from pytest_codspeed import BenchmarkFixture

PAGE_SIZE = 50
PAGES = 5
LARGE_PAGE = 250


def _issues(count: int, prefix: str = "iss") -> list[dict[str, Any]]:
    nodes = []
    for n in range(count):
        node = issue_payload(f"{prefix}-{n}", assignee=n % 3 != 0, project=n % 2 == 0)
        node["identifier"] = f"ENG-{n}"
        node["title"] = f"Issue number {n}: investigate the slow sync"
        node["description"] = "Steps to reproduce:\n1. open the app\n2. wait\n" * 4
        nodes.append(node)
    return nodes


def _issues_page(
    nodes: list[dict[str, Any]],
    *,
    has_next: bool,
    end: str | None,
) -> dict[str, Any]:
    return {
        "data": {
            "issues": {
                "nodes": nodes,
                "pageInfo": page_info_payload(has_next=has_next, end=end),
            },
        },
    }


def _paged_issues_router(
    total: int,
    page_size: int,
) -> Callable[[httpx.Request], httpx.Response]:
    """Serve ``ListIssues`` pages; the cursor is the index of the next node."""
    all_nodes = _issues(total)
    bodies: dict[int, bytes] = {}
    for start in range(0, total, page_size):
        end = start + page_size
        bodies[start] = json.dumps(
            _issues_page(
                all_nodes[start:end],
                has_next=end < total,
                end=str(end),
            ),
        ).encode()

    def respond(request: httpx.Request) -> httpx.Response:
        after = json.loads(request.content)["variables"].get("after")
        return httpx.Response(200, content=bodies[int(after or 0)])

    return respond


@pytest.fixture(scope="module")
def event_loop_runner() -> Iterator[Callable[[Coroutine[Any, Any, Any]], Any]]:
    """Run coroutines on one reused loop, so loop setup stays out of the timing."""
    loop = asyncio.new_event_loop()
    yield loop.run_until_complete
    loop.close()


@pytest.fixture
def mocked_api() -> Iterator[respx.Router]:
    with respx.mock(assert_all_called=False) as router:
        yield router


# --- response parsing -------------------------------------------------------


@pytest.mark.benchmark
def test_parse_list_issues_page(benchmark: BenchmarkFixture) -> None:
    """Validate a 250-issue page into the generated Pydantic models."""
    data = _issues_page(_issues(LARGE_PAGE), has_next=True, end="c")["data"]

    result = benchmark(ListIssuesResult.model_validate, data)

    assert len(result.issues.nodes) == LARGE_PAGE


@pytest.mark.benchmark
def test_handle_response_large_page(benchmark: BenchmarkFixture) -> None:
    """Decode and check the envelope of a 250-issue JSON response."""
    client = LinearClient(api_key="lin_api_bench")
    body = json.dumps(
        _issues_page(_issues(LARGE_PAGE), has_next=False, end=None),
    ).encode()

    def run() -> dict[str, Any]:
        return client._handle_response(httpx.Response(200, content=body))

    data = benchmark(run)

    assert len(data["issues"]["nodes"]) == LARGE_PAGE


@pytest.mark.benchmark
def test_handle_response_graphql_errors(benchmark: BenchmarkFixture) -> None:
    """Coerce a mix of well-formed and spec-violating ``errors[]`` entries."""
    client = LinearClient(api_key="lin_api_bench")
    errors: list[Any] = []
    for n in range(20):
        errors.extend(
            [
                {
                    "message": f"Entity not found {n}",
                    "path": ["issue"],
                    "locations": [{"line": 1, "column": 3}],
                    "extensions": {"code": "NOT_FOUND", "type": "invalid input"},
                },
                {"message": f"bad path {n}", "path": "issue", "locations": [1]},
                f"bare string error {n}",
            ],
        )
    body = json.dumps({"data": None, "errors": errors}).encode()

    def run() -> LinearGraphQLError:
        try:
            client._handle_response(httpx.Response(200, content=body))
        except LinearGraphQLError as exc:
            return exc
        raise AssertionError

    exc = benchmark(run)

    assert len(exc.errors) == len(errors)


# --- async SDK over a mocked transport ---------------------------------------


@pytest.mark.benchmark
def test_iter_issues_paginated(
    benchmark: BenchmarkFixture,
    event_loop_runner: Callable[[Coroutine[Any, Any, Any]], Any],
    mocked_api: respx.Router,
) -> None:
    """Follow cursors across five 50-issue pages with ``iter_issues``."""
    total = PAGE_SIZE * PAGES
    mocked_api.post(API_URL).mock(side_effect=_paged_issues_router(total, PAGE_SIZE))
    client = LinearClient(api_key="lin_api_bench")
    queries = LinearQueries(client)

    async def collect() -> list[str]:
        return [
            issue.identifier
            async for issue in queries.iter_issues(
                {"team": {"id": {"eq": "team-1"}}},
                page_size=PAGE_SIZE,
            )
        ]

    identifiers = benchmark(lambda: event_loop_runner(collect()))
    event_loop_runner(client.aclose())

    assert len(identifiers) == total


@pytest.mark.benchmark
def test_create_issue(
    benchmark: BenchmarkFixture,
    event_loop_runner: Callable[[Coroutine[Any, Any, Any]], Any],
    mocked_api: respx.Router,
) -> None:
    """Serialize an ``IssueCreateInput`` and parse the created issue."""
    body = json.dumps(
        {"data": {"issueCreate": {"success": True, "issue": issue_payload()}}},
    ).encode()
    mocked_api.post(API_URL).mock(return_value=httpx.Response(200, content=body))
    client = LinearClient(api_key="lin_api_bench")
    mutations = LinearMutations(client)

    def run() -> str:
        issue_input = IssueCreateInput(
            title="Investigate the slow sync",
            team_id="team-1",
            description="Steps to reproduce:\n1. open the app\n2. wait",
            priority=2,
            label_ids=["label-1", "label-2"],
            assignee_id="u-1",
        )
        return event_loop_runner(mutations.create_issue(issue_input)).id

    issue_id = benchmark(run)
    event_loop_runner(client.aclose())

    assert issue_id == "iss-1"


# --- sync facade and CLI -----------------------------------------------------


@pytest.mark.benchmark
def test_workflow_list_issues_sync(
    benchmark: BenchmarkFixture,
    mocked_api: respx.Router,
) -> None:
    """One sync ``LinearWorkflow`` call: event loop, client and a 50-issue page."""
    body = json.dumps(
        _issues_page(_issues(PAGE_SIZE), has_next=False, end=None),
    ).encode()
    mocked_api.post(API_URL).mock(return_value=httpx.Response(200, content=body))
    workflow = LinearWorkflow("lin_api_bench")

    issues = benchmark(workflow.list_issues, "team-1", PAGE_SIZE)

    assert len(issues) == PAGE_SIZE


@pytest.mark.benchmark
@pytest.mark.parametrize("as_json", [False, True], ids=["table", "json"])
def test_cli_print_issues(
    benchmark: BenchmarkFixture,
    capsys: pytest.CaptureFixture[str],
    *,
    as_json: bool,
) -> None:
    """Render 250 issues as the ``issues`` command's table or JSON output."""
    issues = ListIssuesResult.model_validate(
        _issues_page(_issues(LARGE_PAGE), has_next=False, end=None)["data"],
    ).issues.nodes

    benchmark(_print_issues, issues, as_json=as_json, verbose=True)

    assert "ENG-249" in capsys.readouterr().out


@pytest.mark.benchmark
def test_cli_issues_command(
    benchmark: BenchmarkFixture,
    mocked_api: respx.Router,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """End-to-end ``gtm-linear issues --team ENG --all`` over five pages."""
    monkeypatch.chdir(tmp_path)
    list_issues = _paged_issues_router(PAGE_SIZE * PAGES, PAGE_SIZE)
    team = {"data": {"teams": {"nodes": [{"id": "t-1", "key": "ENG", "name": "Eng"}]}}}

    def respond(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if re.search(r"query\s+GetTeamByKey\b", query):
            return httpx.Response(200, json=team)
        return list_issues(request)

    mocked_api.post(API_URL).mock(side_effect=respond)
    runner = CliRunner()
    env = {"LINEAR_API_KEY": "lin_api_bench"}

    result = benchmark(
        runner.invoke,
        app,
        ["issues", "--team", "ENG", "--all"],
        env=env,
    )

    assert result.exit_code == 0, result.output
    assert "ENG-249" in result.output
