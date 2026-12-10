"""get_comment and paged comment children."""

from __future__ import annotations

from typing import Any

import httpx2 as httpx
import respx

from gtm_linear import LinearClient, LinearQueries
from tests.conftest import API_URL, page_info_payload, user_payload


def _comment(comment_id: str) -> dict[str, Any]:
    return {
        "id": comment_id,
        "body": f"Comment {comment_id}",
        "url": f"https://linear.app/acme/comment/{comment_id}",
        "createdAt": "2026-09-01T12:00:00Z",
        "user": user_payload(),
        "externalUser": None,
        "parent": None,
    }


async def test_get_comment_returns_issue_and_parent() -> None:
    payload = _comment("c1") | {
        "updatedAt": "2026-09-01T12:00:00Z",
        "issue": {
            "id": "i1",
            "identifier": "ENG-1",
            "title": "T",
            "url": "https://linear.app/acme/issue/ENG-1",
        },
        "parent": {"id": "c0"},
    }
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"comment": payload}}),
        )
        async with LinearClient(api_key="key") as client:
            comment = await LinearQueries(client).get_comment("c1")

    assert comment is not None
    assert comment.issue is not None
    assert comment.issue.identifier == "ENG-1"
    assert comment.parent is not None
    assert comment.parent.id == "c0"


async def test_get_comment_missing_returns_none() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"comment": None}}),
        )
        async with LinearClient(api_key="key") as client:
            assert await LinearQueries(client).get_comment("nope") is None


async def test_comment_children_paginate() -> None:
    def page(ids: list[str], more: bool) -> dict[str, Any]:
        return {
            "data": {
                "comment": {
                    "children": {
                        "nodes": [_comment(i) for i in ids],
                        "pageInfo": page_info_payload(
                            has_next=more,
                            end="cur" if more else None,
                        ),
                    },
                },
            },
        }

    with respx.mock:
        respx.post(API_URL).mock(
            side_effect=[
                httpx.Response(200, json=page(["a", "b"], True)),
                httpx.Response(200, json=page(["c"], False)),
            ],
        )
        async with LinearClient(api_key="key") as client:
            ids = [
                c.id
                async for c in LinearQueries(client).iter_comment_children(
                    "c0",
                    page_size=2,
                )
            ]

    assert ids == ["a", "b", "c"]


async def test_comment_children_missing_comment_is_empty_page() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"comment": None}}),
        )
        async with LinearClient(api_key="key") as client:
            page = await LinearQueries(client).list_comment_children_page("nope")

    assert page.nodes == []


async def test_get_comment_with_children_single_request() -> None:
    payload = {
        "id": "c0",
        "body": "root",
        "createdAt": "2026-09-01T12:00:00Z",
        "children": {
            "nodes": [_comment("a"), _comment("b")],
            "pageInfo": page_info_payload(has_next=True, end="cur"),
        },
    }
    with respx.mock:
        route = respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"comment": payload}}),
        )
        async with LinearClient(api_key="key") as client:
            comment = await LinearQueries(client).get_comment_with_children("c0")

    assert route.call_count == 1
    assert comment is not None
    assert comment.body == "root"
    assert [c.id for c in comment.children.nodes] == ["a", "b"]
    assert comment.children.page_info.has_next_page is True
    assert comment.children.page_info.end_cursor == "cur"


async def test_get_comment_with_children_missing_returns_none() -> None:
    with respx.mock:
        respx.post(API_URL).mock(
            return_value=httpx.Response(200, json={"data": {"comment": None}}),
        )
        async with LinearClient(api_key="key") as client:
            comment = await LinearQueries(client).get_comment_with_children("nope")

    assert comment is None
