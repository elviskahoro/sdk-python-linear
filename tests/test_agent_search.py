"""Unit tests for team-scoped search helpers."""

from __future__ import annotations

from dataclasses import dataclass

from gtm_linear.agent_search import (
    dedupe_issues_by_id,
    expand_query_terms,
    not_found_search_report,
    partition_search_results_by_team,
)


@dataclass
class _Team:
    id: str
    key: str


@dataclass
class _Issue:
    id: str
    team: _Team | None


def test_expand_query_terms_dedupes_and_preserves_order() -> None:
    assert expand_query_terms(" Hookdeck ", ["support", "invoice", "support"]) == [
        "Hookdeck",
        "support",
        "invoice",
    ]


def test_partition_search_results_by_team_separates_and_warns() -> None:
    on_team = _Issue("a", _Team("t-1", "MSG"))
    off_team = _Issue("b", _Team("t-2", "AI"))
    matching, excluded, warning = partition_search_results_by_team(
        [on_team, off_team],
        team_id="t-1",
        team_key="MSG",
    )
    assert matching == [on_team]
    assert excluded == [off_team]
    assert warning is not None
    assert "AI" in warning


def test_dedupe_issues_by_id_keeps_first_occurrence() -> None:
    first = _Issue("same", _Team("t-1", "ENG"))
    second = _Issue("same", _Team("t-1", "ENG"))
    assert dedupe_issues_by_id([first, second]) == [first]


def test_not_found_search_report_shape() -> None:
    report = not_found_search_report(
        queries_tried=["a", "b"],
        teams=[("MSG", "t-1", "Email")],
        recent_open_identifiers=["MSG-1"],
    )
    assert report["queriesTried"] == ["a", "b"]
    assert report["teamsSearched"] == [
        {"key": "MSG", "id": "t-1", "name": "Email"},
    ]
    assert report["recentOpen"] == ["MSG-1"]