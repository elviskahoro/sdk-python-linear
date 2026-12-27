"""Unit tests for fuzzy entity resolution."""

from gtm_linear.entity_resolution import (
    format_resolved_intent,
    normalize_near_miss,
    pick_fuzzy_match,
    rank_candidates,
    similarity,
)


def test_normalize_near_miss_strips_noise() -> None:
    assert normalize_near_miss("  Resend-v1!! ") == "resend v1"


def test_similarity_prefers_near_miss() -> None:
    assert similarity("addio", "adio") > 0.7
    assert similarity("eng", "engineering") >= 0.85


def test_pick_fuzzy_match_requires_gap() -> None:
    choices = [
        ("Engineering", "t1", {"key": "ENG"}),
        ("Engage", "t2", {"key": "EG"}),
    ]
    picked, ranked = pick_fuzzy_match("enginer", choices)
    assert picked is not None
    assert picked.entity_id == "t1"
    assert len(ranked) >= 2


def test_pick_fuzzy_match_rejects_weak_scores() -> None:
    picked, ranked = pick_fuzzy_match(
        "zzzz",
        [("Backend", "p1", {}), ("Frontend", "p2", {})],
    )
    assert picked is None
    assert ranked


def test_format_resolved_intent_joins_clauses() -> None:
    line = format_resolved_intent(["Update AI-1", "state Todo"])
    assert "Update AI-1" in line
    assert "--apply" in line