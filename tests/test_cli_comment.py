"""CLI tests for the ``comment`` group (update/delete)."""

from __future__ import annotations

import json

import httpx2 as httpx
import respx
from typer.testing import CliRunner

from gtm_linear.cli import app
from tests.conftest import API_URL, user_payload

runner = CliRunner()
AUTH = {"LINEAR_API_KEY": "lin_api_test"}

COMMENT = {
    "id": "c1",
    "body": "dup\nline2",
    "url": "https://linear.app/x/c1",
    "createdAt": "2026-09-01T12:00:00Z",
    "updatedAt": "2026-09-01T12:00:00Z",
    "user": user_payload(),
    "externalUser": None,
    "parent": None,
    "issue": {"id": "i1", "identifier": "ENG-1", "title": "T", "url": "u"},
}


def _router(names: list[str]):  # noqa: ANN202
    def respond(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if "GetComment" in query:
            names.append("GetComment")
            data = {"comment": COMMENT}
        else:
            names.append("mutation")
            data = {"commentDelete": {"success": True}}
        return httpx.Response(200, json={"data": data})

    return respond


def test_comment_delete_previews_without_mutation() -> None:
    names: list[str] = []
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_router(names))
        result = runner.invoke(app, ["comment", "delete", "c1", "--json"], env=AUTH)
    assert result.exit_code == 0  # noqa: S101
    out = json.loads(result.stdout)
    assert out["applied"] is False  # noqa: S101
    assert out["target"]["issue"] == "ENG-1"  # noqa: S101
    assert out["target"]["author"] == "Alice"  # noqa: S101
    assert names == ["GetComment"]  # noqa: S101


def test_comment_delete_apply_sends_mutation() -> None:
    names: list[str] = []
    with respx.mock:
        respx.post(API_URL).mock(side_effect=_router(names))
        result = runner.invoke(
            app,
            ["comment", "delete", "c1", "--apply", "--json"],
            env=AUTH,
        )
    assert result.exit_code == 0  # noqa: S101
    assert names == ["GetComment", "mutation"]  # noqa: S101
