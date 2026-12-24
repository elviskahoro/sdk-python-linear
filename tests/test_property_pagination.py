"""Property-based invariants for cursor pagination.

Example-based coverage lives in ``test_pagination.py``; these tests pin the
invariants over arbitrary page shapes: flattening equals concatenation,
``limit`` is always a prefix truncation, missing/sticky cursors terminate,
and a run of empty pages with fresh cursors stalls loudly.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from gtm_linear.exceptions import LinearPaginationError
from gtm_linear.pagination import (
    MAX_CONSECUTIVE_EMPTY_PAGES,
    paginate,
    validate_pagination_options,
)

SETTINGS = settings(max_examples=60, deadline=None)


@dataclass
class _PageInfo:
    has_next_page: bool
    end_cursor: str | None


@dataclass
class _Conn:
    nodes: list[int]
    page_info: _PageInfo


def _run(
    pages: list[list[int]], limit: int | None,
) -> tuple[list[int], list[str | None]]:
    """Collect ``paginate`` over scripted pages; return (nodes, cursors seen)."""
    calls: list[str | None] = []

    async def fetch(cursor: str | None) -> _Conn:
        calls.append(cursor)
        index = 0 if cursor is None else int(cursor[1:])
        nodes = pages[index]
        has_next = index < len(pages) - 1
        return _Conn(
            nodes=list(nodes),
            page_info=_PageInfo(
                has_next_page=has_next,
                end_cursor=f"c{index + 1}" if has_next else None,
            ),
        )

    async def collect() -> list[int]:
        return [node async for node in paginate(fetch, limit=limit)]

    return asyncio.run(collect()), calls


_pages = st.lists(
    st.lists(st.integers(min_value=0, max_value=1000), min_size=1, max_size=5),
    min_size=1,
    max_size=6,
)


@SETTINGS
@given(pages=_pages, limit=st.one_of(st.none(), st.integers(min_value=0, max_value=40)))
def test_paginate_yields_concatenation_truncated_to_limit(
    pages: list[list[int]], limit: int | None,
) -> None:
    flat = [node for page in pages for node in page]
    got, calls = _run(pages, limit)
    assert got == (flat if limit is None else flat[:limit])
    if limit == 0:
        assert calls == []  # no fetch at all
    else:
        # Cursors advance monotonically through every page not cut short by limit.
        assert calls[0] is None
        assert calls == [None] + [f"c{i}" for i in range(1, len(calls))]


@SETTINGS
@given(
    first=st.lists(st.integers(max_value=1000), max_size=4),
    second=st.lists(st.integers(max_value=1000), max_size=4),
)
def test_paginate_sticky_cursor_terminates(first: list[int], second: list[int]) -> None:
    """A page echoing back the cursor it was fed must not refetch forever."""

    async def fetch(cursor: str | None) -> _Conn:
        if cursor is None:
            return _Conn(list(first), _PageInfo(True, "c1"))
        return _Conn(list(second), _PageInfo(True, "c1"))  # sticky: same cursor

    async def collect() -> list[int]:
        return [node async for node in paginate(fetch)]

    assert asyncio.run(collect()) == first + second


@SETTINGS
@given(
    nodes=st.lists(st.integers(max_value=1000), max_size=4),
    has_next=st.booleans(),
)
def test_paginate_missing_cursor_or_no_next_page_terminates(
    nodes: list[int], has_next: bool,
) -> None:
    calls = 0

    async def fetch(cursor: str | None) -> _Conn:
        nonlocal calls
        calls += 1
        return _Conn(list(nodes), _PageInfo(has_next, None))

    async def collect() -> list[int]:
        return [node async for node in paginate(fetch)]

    assert asyncio.run(collect()) == nodes
    assert calls == 1


@SETTINGS
@given(prefix=st.lists(st.integers(max_value=1000), min_size=1, max_size=4))
def test_paginate_empty_page_stall_raises_after_prefix(prefix: list[int]) -> None:
    calls: list[str | None] = []

    async def fetch(cursor: str | None) -> _Conn:
        calls.append(cursor)
        if cursor is None:
            return _Conn(list(prefix), _PageInfo(True, "c1"))
        index = int(cursor[1:])
        return _Conn([], _PageInfo(True, f"c{index + 1}"))  # fresh cursor, no nodes

    async def collect() -> list[int]:
        return [node async for node in paginate(fetch)]

    got: list[int] = []
    with pytest.raises(LinearPaginationError):

        async def drain() -> None:
            async for node in paginate(fetch):
                got.append(node)

        asyncio.run(drain())
    assert got == prefix
    # First (nonempty) page plus exactly the empty-page budget.
    assert len(calls) == 1 + MAX_CONSECUTIVE_EMPTY_PAGES


@SETTINGS
@given(
    page_size=st.integers(min_value=-20, max_value=20),
    limit=st.one_of(st.none(), st.integers(min_value=-20, max_value=20)),
)
def test_validate_pagination_options_accepts_exactly_the_valid_region(
    page_size: int, limit: int | None,
) -> None:
    if page_size <= 0:
        # page_size is checked first, whatever limit holds.
        with pytest.raises(ValueError, match="page_size must be greater than zero"):
            validate_pagination_options(page_size, limit)
    elif limit is not None and limit < 0:
        with pytest.raises(
            ValueError, match="limit must be greater than or equal to zero",
        ):
            validate_pagination_options(page_size, limit)
    else:
        validate_pagination_options(page_size, limit)  # must not raise
