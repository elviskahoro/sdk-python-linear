"""Write-path tests.

The input models are generated from Linear's schema, so field names are snake_case
in Python and camelCase on the wire. The alias round-trip is asserted directly here
because a regression in it would silently break every mutation.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import httpx2 as httpx
import pytest
import respx
from pydantic import ValidationError

from gtm_linear import (
    AttachmentCreateInput,
    IssueCreateInput,
    IssueLabelUpdateInput,
    IssueRelationCreateInput,
    IssueRelationType,
    IssueUpdateInput,
    LinearAPIError,
    LinearClient,
    LinearMutations,
    LinearStorageError,
)
from gtm_linear._generated.CreateIssue import SLADayCountType
from tests.conftest import API_URL, issue_payload


def _create_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={"data": {"issueCreate": {"success": True, "issue": issue_payload()}}},
    )


def _update_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={"data": {"issueUpdate": {"success": True, "issue": issue_payload()}}},
    )


async def test_create_issue_sends_input_and_parses_response() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(return_value=_create_response())
        async with LinearClient(api_key="key") as client:
            issue = await LinearMutations(client).create_issue(
                IssueCreateInput(title="Hello", team_id="team-1", description="desc"),
            )

    body = json.loads(route.calls.last.request.read())
    # snake_case in Python, camelCase on the wire.
    assert body["variables"]["input"] == {
        "title": "Hello",
        "teamId": "team-1",
        "description": "desc",
    }
    assert issue.identifier == "ENG-1"


async def test_create_issue_omits_fields_that_were_never_set() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(return_value=_create_response())
        async with LinearClient(api_key="key") as client:
            await LinearMutations(client).create_issue(
                IssueCreateInput(title="Hello", team_id="team-1"),
            )

    sent = json.loads(route.calls.last.request.read())["variables"]["input"]
    assert "description" not in sent
    # The generated input carries all 36 schema fields; none of the untouched ones
    # may leak into the request.
    assert set(sent) == {"title", "teamId"}


async def test_create_issue_sends_extended_input_fields() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(return_value=_create_response())
        async with LinearClient(api_key="key") as client:
            await LinearMutations(client).create_issue(
                IssueCreateInput(
                    title="Hello",
                    team_id="team-1",
                    label_ids=[],
                    priority=0,
                    assignee_id="user-1",
                    project_id="project-1",
                    state_id="state-1",
                ),
            )

    assert json.loads(route.calls.last.request.read())["variables"]["input"] == {
        "title": "Hello",
        "teamId": "team-1",
        "labelIds": [],
        "priority": 0,
        "assigneeId": "user-1",
        "projectId": "project-1",
        "stateId": "state-1",
    }


@pytest.mark.parametrize(
    "sla_type",
    [SLADayCountType.onlyBusinessDays, "onlyBusinessDays"],
)
async def test_create_issue_json_serializes_dates_and_enums(
    sla_type: SLADayCountType | str,
) -> None:
    """The enum member is the typed path; the raw string stays covered because
    pydantic coerces valid enum values by name, and callers do pass strings.
    """
    with respx.mock:
        route = respx.post(API_URL).mock(return_value=_create_response())
        async with LinearClient(api_key="key") as client:
            await LinearMutations(client).create_issue(
                IssueCreateInput(
                    title="Hello",
                    team_id="team-1",
                    due_date=date(2026, 8, 1),
                    created_at=datetime(2026, 8, 1, tzinfo=UTC),
                    sla_type=sla_type,
                ),
            )

    sent = json.loads(route.calls.last.request.read())["variables"]["input"]
    assert sent["dueDate"] == "2026-08-01"
    assert sent["createdAt"] == "2026-08-01T00:00:00Z"
    assert sent["slaType"] == "onlyBusinessDays"


async def test_create_issue_raises_when_no_issue_returned() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"issueCreate": {"success": False, "issue": None}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(ValueError, match="did not return an issue"):
                await LinearMutations(client).create_issue(
                    IssueCreateInput(title="x", team_id="t"),
                )


async def test_update_issue() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(return_value=_update_response())
        async with LinearClient(api_key="key") as client:
            issue = await LinearMutations(client).update_issue(
                "iss-1",
                IssueUpdateInput(title="New title"),
            )

    body = json.loads(route.calls.last.request.read())
    assert body["variables"] == {"id": "iss-1", "input": {"title": "New title"}}
    assert issue.id == "iss-1"


async def test_update_issue_can_clear_a_field() -> None:
    """Explicit None must reach the API as null, not be dropped.

    This is the case ``exclude_none`` could not express: with it, clearing an
    issue's description was impossible because the field was silently omitted.
    """
    with respx.mock:
        route = respx.post(API_URL).mock(return_value=_update_response())
        async with LinearClient(api_key="key") as client:
            await LinearMutations(client).update_issue(
                "iss-1",
                IssueUpdateInput(description=None),
            )

    sent = json.loads(route.calls.last.request.read())["variables"]["input"]
    assert sent == {"description": None}


async def test_update_issue_omits_untouched_fields() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(return_value=_update_response())
        async with LinearClient(api_key="key") as client:
            await LinearMutations(client).update_issue(
                "iss-1",
                IssueUpdateInput(title="only this"),
            )

    sent = json.loads(route.calls.last.request.read())["variables"]["input"]
    assert sent == {"title": "only this"}


async def test_delete_attachment_returns_success_bool() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"attachmentDelete": {"success": True}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            assert await LinearMutations(client).delete_attachment("att-1") is True
    assert b"att-1" in route.calls.last.request.content


async def test_delete_issue_returns_success_bool() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"issueDelete": {"success": True}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            assert await LinearMutations(client).delete_issue("iss-1") is True


async def test_delete_issue_permanently_delete_sent_only_when_set() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"issueDelete": {"success": True}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            mutations = LinearMutations(client)
            await mutations.delete_issue("iss-1")
            await mutations.delete_issue("iss-1", permanently_delete=True)

    omitted, sent = (json.loads(c.request.read())["variables"] for c in route.calls)
    assert omitted == {"id": "iss-1"}
    assert sent == {"id": "iss-1", "permanentlyDelete": True}


@pytest.mark.parametrize(
    ("method", "root"),
    [("archive_issue", "issueArchive"), ("unarchive_issue", "issueUnarchive")],
)
async def test_archive_and_unarchive_issue_return_success_bool(
    method: str,
    root: str,
) -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {root: {"success": True}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            assert await getattr(LinearMutations(client), method)("iss-1") is True
        assert root in route.calls.last.request.content.decode()


async def test_create_comment() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "commentCreate": {
                            "success": True,
                            "comment": {
                                "id": "c-1",
                                "body": "hello",
                                "url": "https://linear.app/x/comment/c-1",
                                "createdAt": "2026-01-01T00:00:00.000Z",
                            },
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            comment = await LinearMutations(client).create_comment("iss-1", "hello")

    assert comment.id == "c-1"
    # createdAt is DateTime! in the schema, so it parses to a real datetime.
    assert comment.created_at.year == 2026
    body = json.loads(route.calls.last.request.read())
    assert body["variables"]["input"] == {"issueId": "iss-1", "body": "hello"}
    assert "commentCreate" in body["query"]
    assert "createdAt" in body["query"]


@pytest.mark.parametrize(
    "comment_payload",
    [None, {"id": "c-1", "body": "hello"}],
    ids=["null-comment", "malformed-comment"],
)
async def test_create_comment_rejects_missing_or_malformed_response(
    comment_payload: object,
) -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "commentCreate": {
                            "success": True,
                            "comment": comment_payload,
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(ValueError):
                await LinearMutations(client).create_comment("iss-1", "hello")


async def test_create_comment_null_payload_fails_validation_not_a_silent_none() -> None:
    """``CommentPayload.comment`` is ``Comment!`` in Linear's schema, unlike
    ``IssuePayload.issue`` (nullable, guarded in create_issue). A null comment
    is therefore a schema violation by the server and must fail model
    validation loudly — never parse to ``None`` and flow onward as a None
    return. This pins that asymmetry as deliberate: it mirrors Linear's SDL,
    not an oversight.
    """
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"commentCreate": {"success": True, "comment": None}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(ValidationError):
                await LinearMutations(client).create_comment("iss-1", "hello")


async def test_create_attachment_sends_input_and_returns_typed_attachment() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "attachmentCreate": {
                            "success": True,
                            "attachment": {
                                "id": "a-1",
                                "metadata": {"pr": 456},
                                "createdAt": "2026-01-01T00:00:00Z",
                                "updatedAt": "2026-01-01T00:00:00Z",
                                "subtitle": "Pull request #456",
                                "title": "Implement service change",
                                "url": "https://github.com/acme/service/pull/456",
                            },
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            attachment = await LinearMutations(client).create_attachment(
                AttachmentCreateInput(
                    issue_id="ENG-123",
                    url="https://github.com/acme/service/pull/456",
                    title="Implement service change",
                    subtitle="Pull request #456",
                ),
            )

    sent = json.loads(route.calls.last.request.read())["variables"]["input"]
    assert sent == {
        "issueId": "ENG-123",
        "url": "https://github.com/acme/service/pull/456",
        "title": "Implement service change",
        "subtitle": "Pull request #456",
    }
    assert attachment.id == "a-1"
    assert attachment.metadata == {"pr": 456}
    assert attachment.created_at.year == 2026


async def test_create_issue_relation_serializes_enum_and_returns_related_issues() -> (
    None
):
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issueRelationCreate": {
                            "success": True,
                            "issueRelation": {
                                "id": "rel-1",
                                "type": "blocks",
                                "createdAt": "2026-01-01T00:00:00Z",
                                "updatedAt": "2026-01-01T00:00:00Z",
                                "issue": {"id": "iss-1", "identifier": "ENG-123"},
                                "relatedIssue": {
                                    "id": "iss-2",
                                    "identifier": "ENG-124",
                                },
                            },
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            relation = await LinearMutations(client).create_issue_relation(
                IssueRelationCreateInput(
                    issue_id="ENG-123",
                    related_issue_id="ENG-124",
                    type=IssueRelationType.blocks,
                ),
            )

    sent = json.loads(route.calls.last.request.read())["variables"]["input"]
    assert sent == {
        "issueId": "ENG-123",
        "relatedIssueId": "ENG-124",
        "type": "blocks",
    }
    assert relation.type == "blocks"
    assert relation.issue.identifier == "ENG-123"
    assert relation.related_issue.identifier == "ENG-124"


@pytest.mark.parametrize(
    "input_data",
    [
        {},
        {"issue_id": "ENG-123", "title": "PR"},
        {"issue_id": "ENG-123", "url": "https://example.com/pr/1"},
        {"url": "https://example.com/pr/1", "title": "PR"},
    ],
    ids=["all-missing", "url-missing", "title-missing", "issue-missing"],
)
def test_create_attachment_input_requires_issue_url_and_title(
    input_data: dict[str, str],
) -> None:
    with pytest.raises(ValidationError):
        AttachmentCreateInput.model_validate(input_data)


@pytest.mark.parametrize(
    "input_data",
    [
        {},
        {"issue_id": "ENG-123", "related_issue_id": "ENG-124"},
        {"issue_id": "ENG-123", "type": "related"},
        {"related_issue_id": "ENG-124", "type": "related"},
        {"issue_id": "ENG-123", "related_issue_id": "ENG-124", "type": "invalid"},
    ],
    ids=[
        "all-missing",
        "type-missing",
        "related-issue-missing",
        "issue-missing",
        "invalid-type",
    ],
)
def test_create_issue_relation_input_requires_both_issues_and_type(
    input_data: dict[str, str],
) -> None:
    with pytest.raises(ValidationError):
        IssueRelationCreateInput.model_validate(input_data)


@pytest.mark.parametrize("entity_mode", ["missing", "null"])
@pytest.mark.parametrize(
    ("method", "input_", "result_entity"),
    [
        (
            "create_attachment",
            AttachmentCreateInput(
                issue_id="ENG-123",
                url="https://example.com/pr/1",
                title="PR",
            ),
            "attachment",
        ),
        (
            "create_issue_relation",
            IssueRelationCreateInput(
                issue_id="ENG-123",
                related_issue_id="ENG-124",
                type=IssueRelationType.related,
            ),
            "issueRelation",
        ),
    ],
)
async def test_create_attachment_and_relation_reject_malformed_payloads(
    method: str,
    input_: AttachmentCreateInput | IssueRelationCreateInput,
    result_entity: str,
    entity_mode: str,
) -> None:
    root = (
        "attachmentCreate" if method == "create_attachment" else "issueRelationCreate"
    )
    payload: dict[str, object] = {"success": True}
    if entity_mode == "null":
        payload[result_entity] = None
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {root: payload}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(ValidationError):
                await getattr(LinearMutations(client), method)(input_)


@pytest.mark.parametrize(
    ("method", "input_"),
    [
        (
            "create_attachment",
            AttachmentCreateInput(
                issue_id="ENG-123",
                url="https://example.com/pr/1",
                title="PR",
            ),
        ),
        (
            "create_issue_relation",
            IssueRelationCreateInput(
                issue_id="ENG-123",
                related_issue_id="ENG-124",
                type=IssueRelationType.related,
            ),
        ),
    ],
)
async def test_create_attachment_and_relation_propagate_api_errors(
    method: str,
    input_: AttachmentCreateInput | IssueRelationCreateInput,
) -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"errors": [{"message": "not authorized"}]},
            ),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(LinearAPIError, match="not authorized"):
                await getattr(LinearMutations(client), method)(input_)


async def test_find_or_create_issue_label_returns_existing_without_creating() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issueLabels": {
                            "nodes": [{"id": "l-1", "name": "Bug"}],
                            "pageInfo": {
                                "endCursor": None,
                                "hasNextPage": False,
                                "hasPreviousPage": False,
                                "startCursor": None,
                            },
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            label = await LinearMutations(client).find_or_create_issue_label(
                "t-1",
                "bug",
            )

    assert label.id == "l-1"
    assert route.call_count == 1
    body = json.loads(route.calls.last.request.read())
    assert body["variables"]["filter"]["and"][0] == {"name": {"eqIgnoreCase": "bug"}}


async def test_find_or_create_issue_label_creates_when_missing() -> None:
    empty = {
        "data": {
            "issueLabels": {
                "nodes": [],
                "pageInfo": {
                    "endCursor": None,
                    "hasNextPage": False,
                    "hasPreviousPage": False,
                    "startCursor": None,
                },
            },
        },
    }
    created = {
        "data": {
            "issueLabelCreate": {
                "success": True,
                "issueLabel": {"id": "l-2", "name": "New"},
            },
        },
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            side_effect=[
                httpx.Response(200, json=empty),
                httpx.Response(200, json=created),
            ],
        )
        async with LinearClient(api_key="key") as client:
            label = await LinearMutations(client).find_or_create_issue_label(
                "t-1",
                "New",
            )

    assert (label.id, label.name) == ("l-2", "New")
    assert route.call_count == 2
    body = json.loads(route.calls.last.request.read())
    assert body["variables"]["input"] == {"teamId": "t-1", "name": "New"}


async def test_create_issue_label_sends_color() -> None:
    created = {
        "data": {
            "issueLabelCreate": {
                "success": True,
                "issueLabel": {"id": "l-3", "name": "C"},
            },
        },
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(200, json=created),
        )
        async with LinearClient(api_key="key") as client:
            label = await LinearMutations(client).create_issue_label(
                "t-1",
                "C",
                "#00ff00",
            )
    assert label.id == "l-3"
    body = json.loads(route.calls.last.request.read())
    assert body["variables"]["input"] == {
        "teamId": "t-1",
        "name": "C",
        "color": "#00ff00",
    }


async def test_create_issue_label_workspace_omits_team_id() -> None:
    created = {
        "data": {
            "issueLabelCreate": {
                "success": True,
                "issueLabel": {"id": "l-4", "name": "W"},
            },
        },
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(200, json=created),
        )
        async with LinearClient(api_key="key") as client:
            label = await LinearMutations(client).create_issue_label(None, "W")
    assert label.id == "l-4"
    body = json.loads(route.calls.last.request.read())
    assert body["variables"]["input"] == {"name": "W"}


@pytest.mark.parametrize(
    ("method", "root"),
    [("add_issue_label", "issueAddLabel"), ("remove_issue_label", "issueRemoveLabel")],
)
async def test_single_label_mutations_send_ids_and_parse_issue(
    method: str,
    root: str,
) -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {root: {"success": True, "issue": issue_payload()}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            issue = await getattr(LinearMutations(client), method)("iss-1", "lab-1")

    body = json.loads(route.calls.last.request.read())
    assert body["variables"] == {"id": "iss-1", "labelId": "lab-1"}
    assert issue.id == "iss-1"


async def test_update_issue_label_sends_only_set_fields() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "issueLabelUpdate": {
                            "success": True,
                            "issueLabel": {"id": "l1", "name": "new"},
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            label = await LinearMutations(client).update_issue_label(
                "l1",
                IssueLabelUpdateInput(name="new"),
            )
    assert label.name == "new"
    variables = json.loads(route.calls.last.request.read())["variables"]
    assert variables == {"id": "l1", "input": {"name": "new"}}


async def test_delete_issue_label_returns_success_bool() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"issueLabelDelete": {"success": True}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            assert await LinearMutations(client).delete_issue_label("l1") is True


async def test_update_comment_sends_body_and_returns_comment() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "commentUpdate": {
                            "success": True,
                            "comment": {
                                "id": "c-1",
                                "body": "edited",
                                "url": "https://linear.app/x/comment/c-1",
                                "createdAt": "2026-01-01T00:00:00.000Z",
                            },
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            comment = await LinearMutations(client).update_comment("c-1", "edited")

    assert comment.body == "edited"
    body = json.loads(route.calls.last.request.read())
    assert body["variables"] == {"id": "c-1", "input": {"body": "edited"}}
    assert "commentUpdate" in body["query"]


async def test_delete_comment_returns_success_bool() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"commentDelete": {"success": True}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            assert await LinearMutations(client).delete_comment("c-1") is True

    body = json.loads(route.calls.last.request.read())
    assert body["variables"] == {"id": "c-1"}


@pytest.mark.parametrize(
    ("method", "args", "root", "payload"),
    [
        (
            "update_comment",
            ("c-1", "x"),
            "commentUpdate",
            {"success": True, "comment": None},
        ),
        (
            "update_comment",
            ("c-1", "x"),
            "commentUpdate",
            {"success": True, "comment": {"id": "c-1"}},
        ),
        ("delete_comment", ("c-1",), "commentDelete", {}),
    ],
    ids=["update-null", "update-malformed", "delete-missing-success"],
)
async def test_comment_edit_mutations_reject_malformed_response(
    method: str,
    args: tuple[str, ...],
    root: str,
    payload: object,
) -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {root: payload}}),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(ValidationError):
                await getattr(LinearMutations(client), method)(*args)


async def test_update_issue_state_and_labels_sends_only_given_fields() -> None:
    payload = {
        "id": "iss-1",
        "identifier": "ENG-1",
        "state": {"id": "st-2", "name": "Done"},
        "labels": {"nodes": []},
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {"issueUpdate": {"success": True, "issue": payload}},
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            issue = await LinearMutations(client).update_issue_state_and_labels(
                "iss-1",
                state_id="st-2",
                label_ids=[],
            )

    body = json.loads(route.calls.last.request.read())
    assert body["variables"] == {
        "id": "iss-1",
        "input": {"stateId": "st-2", "labelIds": []},
    }
    assert issue.state.name == "Done"
    assert issue.labels.nodes == []


async def test_create_project_sends_input_and_returns_project() -> None:
    from gtm_linear._generated.CreateProject import ProjectCreateInput

    project = {
        "id": "p1",
        "name": "Roadmap",
        "url": "https://linear.app/p1",
        "slugId": "abc",
        "description": "",
        "targetDate": None,
        "status": {"id": "s1", "name": "Planned", "type": "planned"},
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "projectCreate": {"success": True, "project": project},
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            result = await LinearMutations(client).create_project(
                ProjectCreateInput(name="Roadmap", team_ids=["t1"]),
            )
    assert result.id == "p1"
    sent = json.loads(route.calls.last.request.read())["variables"]["input"]
    assert sent == {"name": "Roadmap", "teamIds": ["t1"]}


async def test_create_project_raises_when_no_project_returned() -> None:
    from gtm_linear._generated.CreateProject import ProjectCreateInput

    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"projectCreate": {"success": False, "project": None}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(ValueError, match="did not return a project"):
                await LinearMutations(client).create_project(
                    ProjectCreateInput(name="x", team_ids=["t1"]),
                )


async def test_delete_project_returns_success_bool() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"projectDelete": {"success": True}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            assert await LinearMutations(client).delete_project("p1") is True
    sent = json.loads(route.calls.last.request.read())["variables"]
    assert sent == {"id": "p1"}


@pytest.mark.parametrize(
    "signed_content_type",
    [None, "image/png"],
    ids=["default-content-type", "case-insensitive-signed-content-type"],
)
async def test_upload_file_requests_url_then_puts_without_api_key(
    signed_content_type: str | None,
) -> None:
    upload_url = "https://storage.example.com/signed"
    upload_headers = [{"key": "x-amz-acl", "value": "private"}]
    if signed_content_type is not None:
        upload_headers.append({"key": "content-type", "value": signed_content_type})
    with respx.mock:
        gql = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "fileUpload": {
                            "success": True,
                            "uploadFile": {
                                "assetUrl": "https://uploads.linear.app/a/b.png",
                                "contentType": "image/png",
                                "filename": "b.png",
                                "size": 3,
                                "uploadUrl": upload_url,
                                "headers": upload_headers,
                            },
                        },
                    },
                },
            ),
        )
        put = respx.put(upload_url).mock(return_value=httpx.Response(200))
        async with LinearClient(api_key="key") as client:
            url = await LinearMutations(client).upload_file(
                b"abc",
                "b.png",
                "image/png",
            )

    assert url == "https://uploads.linear.app/a/b.png"
    sent = json.loads(gql.calls.last.request.read())["variables"]
    assert sent == {"contentType": "image/png", "filename": "b.png", "size": 3}
    request = put.calls.last.request
    assert request.read() == b"abc"
    assert request.headers["x-amz-acl"] == "private"
    assert request.headers["content-type"] == "image/png"
    assert request.headers.get_list("content-type") == ["image/png"]
    assert "authorization" not in request.headers


async def test_upload_file_forwards_make_public_true() -> None:
    upload_url = "https://storage.example.com/signed"
    with respx.mock:
        gql = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "fileUpload": {
                            "success": True,
                            "uploadFile": {
                                "assetUrl": "https://uploads.linear.app/a/b.png",
                                "contentType": "image/png",
                                "filename": "b.png",
                                "size": 3,
                                "uploadUrl": upload_url,
                                "headers": [],
                            },
                        },
                    },
                },
            ),
        )
        respx.put(upload_url).mock(return_value=httpx.Response(200))
        async with LinearClient(api_key="key") as client:
            await LinearMutations(client).upload_file(
                b"abc",
                "b.png",
                "image/png",
                make_public=True,
            )

    sent = json.loads(gql.calls.last.request.read())["variables"]
    assert sent == {
        "contentType": "image/png",
        "filename": "b.png",
        "size": 3,
        "makePublic": True,
    }


async def test_upload_file_wraps_storage_http_error() -> None:
    upload_url = "https://storage.example.com/signed"
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "fileUpload": {
                            "success": True,
                            "uploadFile": {
                                "assetUrl": "https://uploads.linear.app/a/b.png",
                                "contentType": "image/png",
                                "filename": "b.png",
                                "size": 3,
                                "uploadUrl": upload_url,
                                "headers": [],
                            },
                        },
                    },
                },
            ),
        )
        respx.put(upload_url).mock(return_value=httpx.Response(403))
        async with LinearClient(api_key="key") as client:
            with pytest.raises(LinearStorageError, match="HTTP status 403") as caught:
                await LinearMutations(client).upload_file(
                    b"abc",
                    "b.png",
                    "image/png",
                )

    assert isinstance(caught.value, LinearAPIError)
    assert caught.value.status_code == 403
    assert isinstance(caught.value.__cause__, httpx.HTTPStatusError)


async def test_upload_file_raises_when_no_upload_details() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={"data": {"fileUpload": {"success": False, "uploadFile": None}}},
            ),
        )
        async with LinearClient(api_key="key") as client:
            with pytest.raises(ValueError, match="no upload details"):
                await LinearMutations(client).upload_file(b"x", "x.txt", "text/plain")


async def test_upload_file_injected_put_and_extra_headers() -> None:
    upload_url = "https://storage.example.com/signed"
    calls: list[tuple[str, bytes, dict[str, str]]] = []

    async def fake_put(url: str, content: bytes, headers: dict[str, str]) -> None:
        calls.append((url, content, headers))

    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "fileUpload": {
                            "success": True,
                            "uploadFile": {
                                "assetUrl": "https://uploads.linear.app/a/b.png",
                                "contentType": "image/png",
                                "filename": "b.png",
                                "size": 3,
                                "uploadUrl": upload_url,
                                "headers": [{"key": "x-amz-acl", "value": "private"}],
                            },
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            url = await LinearMutations(client).upload_file(
                b"abc",
                "b.png",
                "image/png",
                extra_headers={"Cache-Control": "public, max-age=31536000"},
                put=fake_put,
            )

    assert url == "https://uploads.linear.app/a/b.png"
    assert calls == [
        (
            upload_url,
            b"abc",
            {
                "x-amz-acl": "private",
                "Content-Type": "image/png",
                "Cache-Control": "public, max-age=31536000",
            },
        ),
    ]


async def test_create_comment_reply_sends_parent_id() -> None:
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "commentCreate": {
                            "success": True,
                            "comment": {
                                "id": "c-2",
                                "body": "re",
                                "url": "https://linear.app/x/comment/c-2",
                                "createdAt": "2026-01-01T00:00:00.000Z",
                            },
                        },
                    },
                },
            ),
        )
        async with LinearClient(api_key="key") as client:
            await LinearMutations(client).create_comment("iss-1", "re", "c-1")
    body = json.loads(route.calls.last.request.read())
    assert body["variables"]["input"] == {
        "issueId": "iss-1",
        "body": "re",
        "parentId": "c-1",
    }
