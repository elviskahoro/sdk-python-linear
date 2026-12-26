"""Fuzzy matching for near-miss team, project, and user references."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

_MIN_SCORE = 0.62
_MIN_GAP = 0.06


@dataclass(frozen=True)
class RankedCandidate:
    """One entity match with a human label and similarity score."""

    label: str
    score: float
    entity_id: str
    extra: dict[str, str]


def normalize_near_miss(value: str) -> str:
    """Fold voice/typo noise for comparison: case, punctuation, extra spaces."""
    folded = value.casefold()
    folded = re.sub(r"[^a-z0-9]+", " ", folded)
    return " ".join(folded.split())


def similarity(left: str, right: str) -> float:
    """Return a 0-1 similarity ratio between two user-facing strings."""
    a = normalize_near_miss(left)
    b = normalize_near_miss(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return max(SequenceMatcher(None, a, b).ratio(), 0.85)
    return SequenceMatcher(None, a, b).ratio()


def rank_candidates(
    query: str,
    choices: list[tuple[str, str, dict[str, str]]],
) -> list[RankedCandidate]:
    """Rank ``(label, entity_id, extra)`` tuples by similarity to ``query``."""
    scored = [
        RankedCandidate(
            label=label,
            score=similarity(query, label),
            entity_id=entity_id,
            extra=extra,
        )
        for label, entity_id, extra in choices
    ]
    return sorted(scored, key=lambda c: c.score, reverse=True)


def pick_fuzzy_match(
    query: str,
    choices: list[tuple[str, str, dict[str, str]]],
    *,
    min_score: float = _MIN_SCORE,
    min_gap: float = _MIN_GAP,
) -> tuple[RankedCandidate | None, list[RankedCandidate]]:
    """Auto-select a unique strong match, otherwise return ranked candidates only."""
    ranked = rank_candidates(query, choices)
    if not ranked:
        return None, ranked
    best = ranked[0]
    if best.score < min_score:
        return None, ranked
    if len(ranked) > 1 and (best.score - ranked[1].score) < min_gap:
        return None, ranked
    return best, ranked


def format_resolved_intent(clauses: list[str]) -> str:
    """One-line mutation summary for preview/confirmation."""
    parts = [clause for clause in clauses if clause]
    if not parts:
        return "preview (use --apply to execute)"
    return f"{', '.join(parts)} — preview (use --apply to execute)"
