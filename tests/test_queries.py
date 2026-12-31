"""Read-path tests.

``respx.mock`` is used as a context manager rather than a decorator: the decorator is
untyped, so every use needed a ``# type: ignore[misc]``.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx2 as httpx
import pytest
import respx

import gtm_linear
from gtm_linear import (
    LinearClient,
    LinearQueries,
    LinearWorkflowStateLookupError,
    PaginationOrderBy,
    WorkflowState,
)
from gtm_linear.exceptions import LinearGraphQLError
from tests.conftest import API_URL, issue_payload, page_info_payload, user_payload


def _workflow_state_page(
    state_ids_and_types: list[tuple[str, str]],
    *,
    has_next: bool,
    end: str | None,
) -> dict[str, object]:
    return {
        "data": {
            "workflowStates": {
                "nodes": [
                    {
                        "id": state_id,
                        "name": state_id.title(),
                        "type": state_type,
                        "color": "#ffffff",
                        "position": float(index),
                    }
                    for index, (state_id, state_type) in enumerate(state_ids_and_types)
                ],
                "pageInfo": page_info_payload(has_next=has_next, end=end),
            },
        },
    }


def test_queries_wildcard_exports_search_result_type() -> None:
    namespace: dict[str, object] = {}
    # exec runs a fixed import-* string to check __all__ exports.
    exec("from gtm_linear.queries import *", namespace)  # noqa: S102  # nosec B102
    assert "IssueSearchResultFields" in namespace


def test_filter_inputs_are_not_public_exports_or_documented_api() -> None:
    obsolete_names = (
        "IssueFilterInput",
        "StringComparatorInput",
        "TeamFilterInput",
        "WorkflowStateFilterInput",
        "WorkflowStateTypeComparatorInput",
        "WorkflowStateType",
    )

    assert not any(hasattr(gtm_linear, name) for name in obsolete_names)
    assert not any(name in gtm_linear.__all__ for name in obsolete_names)
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    assert not any(name in readme for name in obsolete_names)


@pytest.mark.parametrize("archive_mode", ["exclude", "include"])
async def test_get_workflow_state_by_type_returns_unique_match_from_iterator(
    monkeypatch: pytest.MonkeyPatch,
    archive_mode: str,
) -> None:
    include_archived = archive_mode == "include"
    states = [
        WorkflowState(
            id="todo",
            name="Todo",
            type="unstarted",
            color="#ffffff",
            position=1,
        ),
        WorkflowState(
            id="done",
            name="Done",
            type="completed",
            color="#ffffff",
            position=2,
        ),
    ]
    seen: list[tuple[str, dict[str, object]]] = []

    async def iter_states(
        _self: object,
        team_id: str,
        **kwargs: object,
    ):
        seen.append((team_id, kwargs))
        for state in states:
            yield state

    monkeypatch.setattr(LinearQueries, "iter_workflow_states", iter_states)
    async with LinearClient(api_key="key") as client:
        state = await LinearQueries(client).get_workflow_state_by_type(
            "team-1",
            "completed",
            include_archived=include_archived,
        )

    assert state.id == "done"
    # ``include_archived`` is the lookup's only iterator option.
    assert seen == [("team-1", {"include_archived": include_archived})]


async def test_get_workflow_state_by_type_accepts_unrecognized_state_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = WorkflowState(
        id="future",
        name="Future",
        type="future-type",
        color="#ffffff",
        position=1,
    )

    async def iter_states(_self: object, _team_id: str, **_kwargs: object):
        yield state

    monkeypatch.setattr(LinearQueries, "iter_workflow_states", iter_states)
    async with LinearClient(api_key="key") as client:
        result = await LinearQueries(client).get_workflow_state_by_type(
            "team-1",
            "future-type",
        )

    assert result is state


@pytest.mark.parametrize(
    ("states", "message"),
    [([], "found no state"), (["completed", "completed"], "found multiple states")],
)
async def test_get_workflow_state_by_type_requires_one_match(
    monkeypatch: pytest.MonkeyPatch,
    states: list[str],
    message: str,
) -> None:
    async def iter_states(
        _self: object,
        _team_id: str,
        **_kwargs: object,
    ):
        for index, state_type in enumerate(states):
            yield WorkflowState(
                id=f"state-{index}",
                name=f"State {index}",
                type=state_type,
                color="#ffffff",
                position=index,
            )

    monkeypatch.setattr(LinearQueries, "iter_workflow_states", iter_states)
    async with LinearClient(api_key="key") as client:
        with pytest.raises(LinearWorkflowStateLookupError, match=message):
            await LinearQueries(client).get_workflow_state_by_type(
                "team-1",
                "completed",
            )


async def test_get_workflow_state_by_type_finds_match_on_later_page() -> None:
    with respx.mock:
        route = respx.post(API_URL)
        route.side_effect = [
            httpx.Response(
                200,
                json=_workflow_state_page(
                    [("todo", "unstarted")],
                    has_next=True,
                    end="states-1",
                ),
            ),
            httpx.Response(
                200,
                json=_workflow_state_page(
                    [("done", "completed")],
                    has_next=False,
                    end=None,
                ),
            ),
        ]
        async with LinearClient(api_key="key") as client:
            state = await LinearQueries(client).get_workflow_state_by_type(
                "team-1",
                "completed",
            )

    assert state.id == "done"
    first, second = (json.loads(call.request.content) for call in route.calls)
    assert first["variables"]["after"] is None
    assert first["variables"]["includeArchived"] is False
    assert second["variables"]["after"] == "states-1"


async def test_get_workflow_state_by_type_reports_multiple_real_matches() -> None:
    with respx.mock:
        route = respx.post(API_URL)
        route.side_effect = [
            httpx.Response(
                200,
                json=_workflow_state_page(
                    [("done-a", "completed")],
                    has_next=True,
                    end="states-1",
                ),
            ),
            httpx.Response(
                200,
                json=_workflow_state_page(
                    [("done-b", "completed")],
                    has_next=True,
                    end="states-2",
                ),
            ),
            httpx.Response(
                200,
                json=_workflow_state_page(
                    [("done-c", "completed")],
                    has_next=False,
                    end=None,
                ),
            ),
        ]
        async with LinearClient(api_key="key") as client:
            with pytest.raises(LinearWorkflowStateLookupError) as error:
                await LinearQueries(client).get_workflow_state_by_type(
                    "team-1",
                    "completed",
                )

    assert error.value.team_id == "team-1"
    assert error.value.state_type == "completed"
    assert error.value.multiple is True
    assert len(route.calls) == 2


async def test_get_workflow_state_by_type_closes_iterator_after_multiple_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed = False

    async def iter_states(_self: object, _team_id: str, **_kwargs: object):
        nonlocal closed
        try:
            for index in range(2):
                yield WorkflowState(
                    id=f"done-{index}",
                    name=f"Done {index}",
                    type="completed",
                    color="#ffffff",
                    position=index,
                )
        finally:
            closed = True

    monkeypatch.setattr(LinearQueries, "iter_workflow_states", iter_states)
    async with LinearClient(api_key="key") as client:
        with pytest.raises(LinearWorkflowStateLookupError, match="found multiple"):
            await LinearQueries(client).get_workflow_state_by_type(
                "team-1",
                "completed",
            )

    assert closed


def test_workflow_state_lookup_error_direct_construction_has_default_attributes() -> (
    None
):
    error = LinearWorkflowStateLookupError("manual lookup error")

    assert error.team_id is None
    assert error.state_type is None
    assert error.multiple is None


async def test_get_issue_returns_parsed_issue() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"issue": issue_payload()}}),
        )
        async with LinearClient(api_key="key") as client:
            issue = await LinearQueries(client).get_issue("iss-1")

    assert issue is not None
    assert issue.identifier == "ENG-1"
    # `state` is a real object now, not a string flattened from `state { name }`.
    assert issue.state.name == "In Progress"
    assert issue.state.type == "started"
    # Linear's schema types priority as Float!, so the model does too.
    assert issue.priority == 2.0
    assert isinstance(issue.priority, float)
    assert issue.assignee is not None
    assert issue.assignee.email == "alice@example.com"
    # #392: IssueFields selects createdAt/updatedAt, like IssueDetailFields.
    assert issue.created_at.isoformat() == "2026-01-01T00:00:00+00:00"
    assert issue.updated_at.isoformat() == "2026-01-02T00:00:00+00:00"


async def test_get_issue_returns_none_when_missing() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"issue": None}}),
        )
        async with LinearClient(api_key="key") as client:
            assert await LinearQueries(client).get_issue("nope") is None


async def test_get_issue_returns_none_for_not_found_identifier() -> None:
    """The errors-array not-found shape Linear returns for unknown identifiers.

    The payload below is captured verbatim from Linear's live API (the same
    capture pinned in ``tests/test_cli.py::test_issue_not_found_via_api_error_is_a_clean_error``,
    2026-10-02). Before the fix, ``LinearClient._handle_response`` raised
    ``LinearGraphQLError`` the moment it saw the top-level ``errors`` array,
    so the null-``issue`` guard never ran for this shape and ``get_issue``
    violated its ``-> IssueFields | None`` contract for the docstring's own
    ``ENG-123``-style identifier inputs.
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
        async with LinearClient(api_key="key") as client:
            assert await LinearQueries(client).get_issue("ENG-404") is None


async def test_get_issue_returns_none_for_reworded_not_found_via_user_presentable_message() -> (
    None
):
    """The matcher also covers reworded messages via ``userPresentableMessage``.

    Mirrors ``tests/test_cli.py::test_issue_not_found_via_extension_wording_is_a_clean_error``:
    ``message`` is the one Linear may rewrite at will, but the presentable
    message still names the Issue entity, so the SDK should still honor its
    not-found contract rather than raise.
    """
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "errors": [
                        {
                            "message": "Look-up failed",
                            "extensions": {
                                "userPresentableMessage": (
                                    "Could not find referenced Issue."
                                ),
                            },
                        },
                    ],
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            assert await LinearQueries(client).get_issue("ENG-404") is None


async def test_get_issue_re_raises_for_other_entity_not_found() -> None:
    """A not-found for a different entity (Team, User) is NOT an issue not-found.

    Mirrors ``tests/test_cli.py::test_issue_other_entity_not_found_is_not_issue_not_found``:
    the wording heuristic names the Issue entity specifically so a
    referenced-team/referenced-user not-found still propagates as a
    ``LinearGraphQLError`` instead of being silenced into ``None``. Without
    this guard, every ``LinearGraphQLError`` would be swallowed and callers
    could not distinguish issue-not-found from genuine failures.
    """
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"errors": [{"message": "Entity not found: Team"}]},
            ),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(LinearGraphQLError):
                await LinearQueries(client).get_issue("ENG-1")


async def test_get_issue_re_raises_for_unrelated_api_errors() -> None:
    """An unrelated GraphQL error (auth, rate limit) must still propagate.

    Mirrors ``tests/test_cli.py::test_issue_unrelated_api_error_reaches_main_mapping``:
    a payload that does not mention the Issue not-found wording escapes
    untouched, so callers following the documented ``if issue is None: ...``
    pattern still see real failures as exceptions.
    """
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"errors": [{"message": "boom"}]},
            ),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(LinearGraphQLError):
                await LinearQueries(client).get_issue("ENG-1")


async def test_unknown_response_fields_are_ignored() -> None:
    """Linear adding a field must not break a pinned SDK version."""
    payload = issue_payload()
    payload["someFieldAddedLater"] = {"nested": True}
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"issue": payload}}),
        )
        async with LinearClient(api_key="key") as client:
            issue = await LinearQueries(client).get_issue("iss-1")
    assert issue is not None


async def test_list_issues_page() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issues": {
                            "nodes": [issue_payload("a"), issue_payload("b")],
                            "pageInfo": page_info_payload(has_next=True),
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            page = await LinearQueries(client).list_issues_page(
                {
                    "team": {"id": {"eq": "team-1"}},
                    "state": {"type": {"nin": ["completed", "canceled"]}},
                },
                first=100,
                after="previous-page",
                order_by=PaginationOrderBy.updatedAt,
            )

    assert [i.id for i in page.nodes] == ["a", "b"]
    assert page.page_info.has_next_page is True
    assert page.page_info.end_cursor == "cursor-b"

    body = json.loads(route.calls.last.request.content)
    assert body["variables"] == {
        "filter": {
            "team": {"id": {"eq": "team-1"}},
            "state": {"type": {"nin": ["completed", "canceled"]}},
        },
        "first": 100,
        "after": "previous-page",
        "orderBy": "updatedAt",
        "includeArchived": False,
    }


async def test_list_issues_page_accepts_documented_mapping_filter() -> None:
    documented_filter = {
        "team": {"id": {"eq": "team-1"}},
        "state": {"type": {"nin": ["completed", "canceled"]}},
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issues": {"nodes": [], "pageInfo": page_info_payload()},
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            await LinearQueries(client).list_issues_page(documented_filter)

    body = json.loads(route.calls.last.request.content)
    assert body["variables"]["filter"] == documented_filter


async def test_list_issues_page_passes_title_label_attachment_filters() -> None:
    flt = {
        "title": {"containsIgnoreCase": "invoice"},
        "creator": {"email": {"eq": "a@example.com"}},
        "labels": {"some": {"name": {"in": ["inbox", "mail"]}}},
        "attachments": {"some": {"url": {"eq": "https://x.test/1"}}},
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issues": {"nodes": [], "pageInfo": page_info_payload()},
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            await LinearQueries(client).list_issues_page(flt, include_archived=True)

    body = json.loads(route.calls.last.request.content)
    assert body["variables"]["filter"] == flt
    assert body["variables"]["includeArchived"] is True


async def test_list_issues_page_omits_unset_order_by() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issues": {
                            "nodes": [],
                            "pageInfo": page_info_payload(),
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            await LinearQueries(client).list_issues_page({"team": {"id": {"eq": "t1"}}})

    body = json.loads(route.calls.last.request.content)
    assert "orderBy" not in body["variables"]


async def test_typed_issue_filter_matches_dict_on_the_wire() -> None:
    from gtm_linear._generated_filters import (
        IDComparator,
        IssueFilter,
        IssueLabelCollectionFilter,
        IssueLabelFilter,
        StringComparator,
        TeamFilter,
        WorkflowStateFilter,
    )

    expected = {
        "team": {"id": {"eq": "team-1"}},
        "state": {"type": {"nin": ["completed", "canceled"]}},
        "title": {"containsIgnoreCase": "invoice", "in": ["a", "b"]},
        "labels": {"some": {"name": {"eq": "inbox"}}},
        "and": [{"title": {"eq": "second"}}],
    }
    typed = IssueFilter(
        team=TeamFilter(id=IDComparator(eq="team-1")),
        state=WorkflowStateFilter(
            type=StringComparator(nin=["completed", "canceled"]),
        ),
        title=StringComparator(contains_ignore_case="invoice", in_=["a", "b"]),
        labels=IssueLabelCollectionFilter(
            some=IssueLabelFilter(name=StringComparator(eq="inbox")),
        ),
        and_=[IssueFilter(title=StringComparator(eq="second"))],
    )
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issues": {"nodes": [], "pageInfo": page_info_payload()},
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            await LinearQueries(client).list_issues_page(expected)
            await LinearQueries(client).list_issues_page(typed)

    bodies = [json.loads(call.request.content) for call in route.calls]
    assert bodies[0]["variables"]["filter"] == expected
    assert bodies[1]["variables"] == bodies[0]["variables"]


def test_typed_issue_filter_rejects_unknown_keys() -> None:
    from pydantic import ValidationError

    from gtm_linear._generated_filters import IssueFilter

    # The typo trap from #154/#199: with extra="ignore" this silently dropped
    # to {"team": {}} and broadened the query; it must fail client-side.
    with pytest.raises(ValidationError):
        IssueFilter.model_validate({"team": {"lables": {"some": {}}}})
    with pytest.raises(ValidationError):
        IssueFilter.model_validate({"lables": {}})


async def test_list_workflow_states_page_builds_team_filter() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "workflowStates": {
                            "nodes": [
                                {
                                    "id": "state-1",
                                    "name": "In Progress",
                                    "type": "started",
                                    "color": "#f2c94c",
                                    "position": 2.0,
                                },
                            ],
                            "pageInfo": page_info_payload(
                                has_next=True,
                                end="state-cursor",
                            ),
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            page = await LinearQueries(client).list_workflow_states_page(
                "team-1",
                first=25,
                after="previous-state-page",
                include_archived=True,
                order_by=PaginationOrderBy.updatedAt,
            )

    assert page.nodes[0].id == "state-1"
    assert page.nodes[0].name == "In Progress"
    assert page.nodes[0].position == 2.0
    assert page.page_info.has_next_page is True
    body = json.loads(route.calls.last.request.content)
    assert body["variables"] == {
        "filter": {"team": {"id": {"eq": "team-1"}}},
        "first": 25,
        "after": "previous-state-page",
        "includeArchived": True,
        "orderBy": "updatedAt",
    }


async def test_list_issue_labels_page_builds_team_or_workspace_filter() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issueLabels": {
                            "nodes": [{"id": "label-1", "name": "Bug"}],
                            "pageInfo": page_info_payload(
                                has_next=True,
                                end="label-cursor",
                            ),
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            page = await LinearQueries(client).list_issue_labels_page(
                "team-1",
                first=25,
                after="prev",
                include_archived=True,
                order_by=PaginationOrderBy.updatedAt,
            )
            labels = await LinearQueries(client).list_issue_labels("team-1")

    assert page.nodes[0].name == "Bug"
    assert page.page_info.has_next_page is True
    assert [label.id for label in labels] == ["label-1"]
    body = json.loads(route.calls[0].request.content)
    assert body["variables"] == {
        "filter": {
            "or": [
                {"team": {"id": {"eq": "team-1"}}},
                {"team": {"null": True}},
            ],
        },
        "first": 25,
        "after": "prev",
        "includeArchived": True,
        "orderBy": "updatedAt",
    }


async def test_list_workflow_states_returns_nodes() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "workflowStates": {
                            "nodes": [
                                {
                                    "id": "state-1",
                                    "name": "Todo",
                                    "type": "unstarted",
                                    "color": "#ffffff",
                                    "position": 1.0,
                                },
                            ],
                            "pageInfo": page_info_payload(),
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            states = await LinearQueries(client).list_workflow_states("team-1")

    assert [state.name for state in states] == ["Todo"]


async def test_list_issues_builds_team_filter() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issues": {
                            "nodes": [issue_payload("a")],
                            "pageInfo": page_info_payload(),
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            issues = await LinearQueries(client).list_issues("team-1")

    assert [issue.id for issue in issues] == ["a"]
    body = json.loads(route.calls.last.request.content)
    assert body["variables"]["filter"] == {"team": {"id": {"eq": "team-1"}}}


async def test_get_team() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"team": {"id": "t1", "name": "Eng", "key": "ENG"}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            team = await LinearQueries(client).get_team("t1")
    assert team is not None
    assert team.key == "ENG"


@pytest.mark.parametrize(
    ("method", "arg", "entity"),
    [("get_team", "t1", "Team"), ("get_user", "u1", "User")],
)
async def test_get_by_id_returns_none_for_errors_array_not_found(
    method: str,
    arg: str,
    entity: str,
) -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"errors": [{"message": f"Entity not found: {entity}"}]},
            ),
        )
        async with LinearClient(api_key="key") as client:
            assert await getattr(LinearQueries(client), method)(arg) is None


@pytest.mark.parametrize(
    ("method", "arg"),
    [("get_team", "t1"), ("get_user", "u1")],
)
async def test_get_by_id_re_raises_other_entity_not_found(
    method: str,
    arg: str,
) -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"errors": [{"message": "Entity not found: Issue"}]},
            ),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(LinearGraphQLError):
                await getattr(LinearQueries(client), method)(arg)


async def test_get_team_by_key() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "teams": {"nodes": [{"id": "t1", "name": "Eng", "key": "ENG"}]},
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            team = await LinearQueries(client).get_team_by_key("ENG")

    assert team is not None
    assert team.id == "t1"
    body = json.loads(route.calls.last.request.content)
    assert body["variables"] == {"key": "ENG"}


async def test_get_team_by_key_returns_none_when_missing() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"teams": {"nodes": []}}}),
        )
        async with LinearClient(api_key="key") as client:
            assert await LinearQueries(client).get_team_by_key("NOPE") is None


async def test_search_issues() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "searchIssues": {
                            "nodes": [
                                {
                                    **issue_payload(),
                                    "team": {
                                        "id": "team-1",
                                        "key": "ENG",
                                    },
                                },
                            ],
                            "pageInfo": page_info_payload(),
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            results = await LinearQueries(client).search_issues("hello")

    assert len(results.nodes) == 1
    assert results.nodes[0].identifier == "ENG-1"


async def test_get_user() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"user": user_payload("u1")}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            user = await LinearQueries(client).get_user("u1")
    assert user is not None
    assert user.name == "Alice"


async def test_get_viewer() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"viewer": user_payload("me")}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            viewer = await LinearQueries(client).get_viewer()
    assert viewer.id == "me"


async def test_get_issue_assignee_is_shared_user_class() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"issue": issue_payload()}}),
        )
        async with LinearClient(api_key="key") as client:
            issue = await LinearQueries(client).get_issue("iss-1")

    assert issue is not None
    assert isinstance(issue.assignee, gtm_linear.User)


def test_variables_models_use_snake_case_and_omit_unset() -> None:
    from gtm_linear._generated.ListIssues import ListIssuesVariables
    from gtm_linear.models import dump_variables

    omitted = ListIssuesVariables(first=5, include_archived=False)
    assert dump_variables(omitted) == {"first": 5, "includeArchived": False}

    explicit = ListIssuesVariables(first=5, after=None, include_archived=False)
    assert dump_variables(explicit) == {
        "first": 5,
        "after": None,
        "includeArchived": False,
    }


def _attachment_issue(url: str, *, other: bool = False) -> dict[str, object]:
    attachments = [
        {
            "id": "a1",
            "title": "t",
            "subtitle": None,
            "url": url,
            "source": None,
            "sourceType": None,
            "metadata": {"k": "v"},
            "createdAt": "2026-01-01T00:00:00.000Z",
        },
    ]
    if other:
        attachments.append({**attachments[0], "id": "a2", "url": "https://other"})
    return {
        "id": "i1",
        "identifier": "ENG-1",
        "title": "T",
        "url": "https://linear.app/i1",
        "createdAt": "2026-01-01T00:00:00.000Z",
        "state": {"id": "s1", "name": "Done", "type": "completed"},
        "attachments": {"nodes": attachments},
    }


async def test_find_issues_by_attachment_url_sends_filter_and_narrows() -> None:
    url = "https://x.test/a"
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issues": {
                            "nodes": [_attachment_issue(url, other=True)],
                            "pageInfo": page_info_payload(has_next=False, end=None),
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            issues = await LinearQueries(client).find_issues_by_attachment_url(url)

    variables = json.loads(route.calls.last.request.content)["variables"]
    assert variables["filter"] == {"attachments": {"some": {"url": {"eq": url}}}}
    assert variables["includeArchived"] is True
    assert issues[0].state.type == "completed"
    assert [a.id for a in issues[0].attachments.nodes] == ["a1"]
    assert issues[0].attachments.nodes[0].metadata == {"k": "v"}


async def test_get_project_by_name() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {"projects": {"nodes": [{"id": "p1", "name": "Roadmap"}]}},
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            project = await LinearQueries(client).get_project_by_name("roadmap")

    assert project is not None
    assert project.id == "p1"
    body = json.loads(route.calls.last.request.content)
    assert body["variables"]["filter"] == {"name": {"eqIgnoreCase": "roadmap"}}


async def test_get_project_by_name_scopes_to_team() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"projects": {"nodes": []}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            project = await LinearQueries(client).get_project_by_name(
                "roadmap",
                team_id="t1",
            )

    assert project is None
    body = json.loads(route.calls.last.request.content)
    assert body["variables"]["filter"] == {
        "name": {"eqIgnoreCase": "roadmap"},
        "accessibleTeams": {"id": {"eq": "t1"}},
    }


async def test_find_user_ors_name_display_name_and_email() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "users": {
                            "nodes": [
                                {
                                    "id": "u1",
                                    "name": "Ann",
                                    "displayName": "ann",
                                    "email": "a@x.test",
                                    "isAssignable": True,
                                    "app": False,
                                },
                            ],
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            users = await LinearQueries(client).find_user("Ann")

    assert [u.id for u in users] == ["u1"]
    body = json.loads(route.calls.last.request.content)
    assert body["variables"]["filter"] == {
        "or": [
            {"name": {"eqIgnoreCase": "Ann"}},
            {"displayName": {"eqIgnoreCase": "Ann"}},
            {"email": {"eqIgnoreCase": "Ann"}},
        ],
    }


async def test_find_issue_labels_maps_names_and_reports_unmatched() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issueLabels": {
                            "nodes": [{"id": "l1", "name": "Bug"}],
                            "pageInfo": page_info_payload(has_next=False, end=None),
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            found = await LinearQueries(client).find_issue_labels(
                "t1",
                ["bug", "nope"],
            )

    assert [lbl.id for lbl in found["bug"]] == ["l1"]
    assert found["nope"] == []
    body = json.loads(route.calls.last.request.content)
    assert body["query"].lstrip().startswith("query CliResolveLabel")
    assert len(route.calls) == 1


async def test_get_workflow_state_by_name_is_case_insensitive() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json=_workflow_state_page(
                    [("done", "completed"), ("todo", "unstarted")],
                    has_next=False,
                    end=None,
                ),
            ),
        )
        async with LinearClient(api_key="key") as client:
            queries = LinearQueries(client)
            assert (await queries.get_workflow_state_by_name("t1", "DONE")).id == "done"
            with pytest.raises(LinearWorkflowStateLookupError):
                await queries.get_workflow_state_by_name("t1", "missing")


def _ws(id_: str, name: str, type_: str) -> WorkflowState:
    return WorkflowState(id=id_, name=name, type=type_, color="#fff", position=1)


async def _resolve(
    monkeypatch: pytest.MonkeyPatch,
    states: list[WorkflowState],
    state_type: str,
    name: str | None,
) -> WorkflowState:
    async def iter_states(_self: object, _team_id: str, **_kw: object):
        for state in states:
            yield state

    monkeypatch.setattr(LinearQueries, "iter_workflow_states", iter_states)
    async with LinearClient(api_key="key") as client:
        return await LinearQueries(client).resolve_workflow_state(
            "team-1",
            state_type,
            name,
        )


async def test_resolve_workflow_state_prefers_exact_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states = [_ws("a", "Done", "completed"), _ws("b", "Shipped", "completed")]
    assert (await _resolve(monkeypatch, states, "completed", "Done")).id == "a"


async def test_resolve_workflow_state_falls_back_to_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states = [_ws("a", "Shipped", "completed"), _ws("t", "Todo", "unstarted")]
    assert (await _resolve(monkeypatch, states, "completed", "Done")).id == "a"


async def test_resolve_workflow_state_ambiguous_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states = [_ws("a", "Shipped", "completed"), _ws("b", "Released", "completed")]
    with pytest.raises(LinearWorkflowStateLookupError):
        await _resolve(monkeypatch, states, "completed", "Done")


async def test_resolve_workflow_state_no_state_of_type_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states = [_ws("t", "Todo", "unstarted")]
    with pytest.raises(LinearWorkflowStateLookupError) as info:
        await _resolve(monkeypatch, states, "completed", "Done")
    assert info.value.multiple is False


async def test_resolve_workflow_state_duplicate_name_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states = [_ws("a", "Done", "completed"), _ws("b", "done", "completed")]
    with pytest.raises(LinearWorkflowStateLookupError) as info:
        await _resolve(monkeypatch, states, "completed", "Done")
    assert info.value.multiple is True
    assert info.value.state_type == "Done"


def _state_labels_payload() -> dict:
    return {
        "id": "iss-1",
        "identifier": "ENG-1",
        "state": {"id": "st-1", "name": "Todo"},
        "labels": {"nodes": [{"id": "l-1", "name": "bug"}]},
    }


async def test_get_issue_state_and_labels_is_one_request() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"issue": _state_labels_payload()}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            issue = await LinearQueries(client).get_issue_state_and_labels("iss-1")

    assert route.call_count == 1
    assert issue is not None
    assert issue.state.name == "Todo"
    assert [label.name for label in issue.labels.nodes] == ["bug"]


async def test_get_issue_state_and_labels_returns_none_when_missing() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"issue": None}}),
        )
        async with LinearClient(api_key="key") as client:
            assert (
                await LinearQueries(client).get_issue_state_and_labels("nope") is None
            )


async def test_get_review_parses_diff_and_pull_request() -> None:
    node = {
        "id": "diff-1",
        "slugId": "abc123def456",
        "createdAt": "2026-01-01T00:00:00.000Z",
        "updatedAt": "2026-01-02T00:00:00.000Z",
        "fileCount": 2.0,
        "additions": 5.0,
        "deletions": 1.0,
        "pullRequest": {
            "id": "pr-1",
            "title": "Example PR",
            "url": "https://github.com/acme/widgets/pull/1",
            "status": "open",
            "sourceBranch": "feat/x",
            "targetBranch": "main",
            "number": 1.0,
            "slugId": "abc123def456",
        },
    }
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"diff": node}}),
        )
        async with LinearClient(api_key="key") as client:
            review = await LinearQueries(client).get_review("abc123def456")

    assert review is not None
    assert review.pull_request is not None
    assert review.pull_request.title == "Example PR"
    assert review.file_count == 2.0


async def test_list_issue_details_page_selects_labels_attachments_timestamps() -> None:
    node = {
        **issue_payload("a"),
        "createdAt": "2026-01-01T00:00:00.000Z",
        "completedAt": "2026-01-02T00:00:00.000Z",
        "canceledAt": None,
        "archivedAt": None,
        "labels": {
            "nodes": [{"id": "l1", "name": "inbox"}],
            "pageInfo": page_info_payload(has_next=False),
        },
        "attachments": {
            "nodes": [{"id": "at1", "url": "https://example.com/x"}],
            "pageInfo": page_info_payload(has_next=False),
        },
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issues": {
                            "nodes": [node],
                            "pageInfo": page_info_payload(has_next=False),
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            page = await LinearQueries(client).list_issue_details_page(
                {"team": {"id": {"eq": "team-1"}}},
                order_by=PaginationOrderBy.updatedAt,
            )

    issue = page.nodes[0]
    assert issue.labels.nodes[0].name == "inbox"
    assert issue.attachments.nodes[0].url == "https://example.com/x"
    assert issue.completed_at is not None
    assert issue.canceled_at is None
    body = json.loads(route.calls.last.request.content)
    assert "ListIssueDetails" in body["query"]
    assert body["variables"]["orderBy"] == "updatedAt"
