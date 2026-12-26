"""Helpers for thorough, team-scoped issue search (CLI and shell agents)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class _TeamRef(Protocol):
    id: str
    key: str


class _TeamKeyedIssue(Protocol):
    id: str
    team: _TeamRef | None


def expand_query_terms(primary: str, extra: Sequence[str] | None = None) -> list[str]:
    """Return unique non-empty search terms with the primary query first."""
    terms = [primary.strip()]
    for value in extra or ():
        normalized = value.strip()
        if normalized and normalized not in terms:
            terms.append(normalized)
    return [term for term in terms if term]


def partition_search_results_by_team(
    issues: Sequence[_TeamKeyedIssue],
    *,
    team_id: str,
    team_key: str,
) -> tuple[list[_TeamKeyedIssue], list[_TeamKeyedIssue], str | None]:
    """Split search hits into on-team vs off-team rows.

    Returns ``(matching, excluded, warning)``. When any hit belongs to another
  team, ``warning`` describes the mismatch so callers never treat mixed teams as
    a clean team-filtered result.
    """
    matching: list[_TeamKeyedIssue] = []
    excluded: list[_TeamKeyedIssue] = []
    for issue in issues:
        team = issue.team
        if team is None:
            matching.append(issue)
            continue
        on_team = team.id == team_id or team.key.upper() == team_key.upper()
        if on_team:
            matching.append(issue)
        else:
            excluded.append(issue)
    if not excluded:
        return matching, excluded, None
    off_keys = sorted({issue.team.key for issue in excluded if issue.team is not None})
    warning = (
        f"team filter {team_key!r}: dropped {len(excluded)} hit(s) from other team(s) "
        f"({', '.join(off_keys)}); keep only {team_key} results or drop --team"
    )
    return matching, excluded, warning


def dedupe_issues_by_id(issues: Sequence[_TeamKeyedIssue]) -> list[_TeamKeyedIssue]:
    """Preserve order while removing duplicate issue ids."""
    seen: set[str] = set()
    unique: list[_TeamKeyedIssue] = []
    for issue in issues:
        if issue.id in seen:
            continue
        seen.add(issue.id)
        unique.append(issue)
    return unique


def not_found_search_report(
    *,
    queries_tried: Sequence[str],
    teams: Sequence[tuple[str, str, str]],
    recent_open_identifiers: Sequence[str],
) -> dict[str, object]:
    """Build a machine-readable summary when a thorough team search found nothing."""
    return {
        "queriesTried": list(queries_tried),
        "teamsSearched": [
            {"key": key, "id": team_id, "name": name}
            for key, team_id, name in teams
        ],
        "recentOpen": list(recent_open_identifiers),
    }