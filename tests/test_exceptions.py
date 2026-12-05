"""Serialization regression tests for the typed exception hierarchy.

``BaseException.__reduce__`` rebuilds an exception for ``pickle``/``copy`` by
calling ``cls(*self.args)`` *before* restoring ``__dict__``, so every override of
``__init__`` must remain callable with only ``message`` — otherwise unpickling
raises ``TypeError`` and a process pool surfaces ``BrokenProcessPool`` instead of
the original error. These tests pin that invariant so the regression cannot
silently return (no SDK call path crosses a process boundary, so the suite
previously never exercised serialization).
"""

from __future__ import annotations

import pickle  # nosec B403 - fixtures serialize self-built exceptions, never untrusted data

import pytest

from gtm_linear.exceptions import (
    GraphQLError,
    LinearAPIError,
    LinearGraphQLError,
    LinearHTTPError,
    LinearResponseError,
    LinearStorageError,
    looks_like_not_found,
)


def _http_error() -> LinearHTTPError:
    """A canonical ``LinearHTTPError`` exercising both extra attributes."""
    return LinearHTTPError("HTTP error: 503", status_code=503, body="boom")


def _assert_http_error_intact(exc: LinearHTTPError) -> None:
    """Assert every documented attribute of a round-tripped ``LinearHTTPError``.

    Also guards against the tempting-but-wrong fix of threading
    ``status_code``/``body`` into ``Exception.args``: that would change
    ``str(exc)`` from the message to a tuple repr and break logging output.
    """
    assert isinstance(exc, LinearHTTPError)
    assert isinstance(exc, LinearAPIError)
    assert exc.status_code == 503
    assert exc.body == "boom"
    assert exc.message == "HTTP error: 503"
    assert exc.errors == []
    assert str(exc) == "HTTP error: 503"
    assert exc.args == ("HTTP error: 503",)


def test_http_error_pickle_roundtrip_preserves_attributes() -> None:
    """``pickle.loads(pickle.dumps(exc))`` is the canonical reproduction.

    Before the fix this raised ``TypeError: missing required positional
    argument: 'status_code'`` because ``BaseException.__reduce__`` rebuilds via
    ``cls(message)`` before ``__dict__`` (which carries ``status_code``) is
    restored.
    """
    # Round-trips an exception this test built itself, never untrusted data.
    _assert_http_error_intact(pickle.loads(pickle.dumps(_http_error())))  # nosec B301


def test_http_error_constructible_with_message_only() -> None:
    """``cls(message)`` is the form ``BaseException.__reduce__`` uses.

    Before the fix ``status_code`` was required-positional and this call raised
    ``TypeError: missing required positional argument: 'status_code'``.
    """
    exc = LinearHTTPError("something went wrong")
    assert exc.status_code == 0
    assert exc.body == ""
    assert exc.message == "something went wrong"
    assert exc.errors == []


# Module-level so it is picklable under spawn start methods (Windows/CI), not
# just fork. ``ProcessPoolExecutor`` pickles the callable to the worker.
def _raise_http_error_in_worker() -> None:
    raise LinearHTTPError("HTTP error: 503", status_code=503, body="boom")


def test_http_error_roundtrips_through_process_pool() -> None:
    """The real-world impact: a worker's ``LinearHTTPError`` must reach the
    parent with ``status_code`` intact.

    Before the fix the executor pickled the exception to re-raise it, the
    unpickle raised ``TypeError``, and the parent saw ``BrokenProcessPool``
    instead of the actual transport error.
    """
    import concurrent.futures

    with concurrent.futures.ProcessPoolExecutor(max_workers=1) as executor:
        future = executor.submit(_raise_http_error_in_worker)
        with pytest.raises(LinearHTTPError) as caught:
            future.result(timeout=30)

    _assert_http_error_intact(caught.value)


def test_all_api_error_subclasses_constructible_with_message_only() -> None:
    """Every ``LinearAPIError`` subclass's ``__init__`` must accept ``message``
    alone — the exact contract ``BaseException.__reduce__`` relies on, so a
    future subclass cannot re-introduce the same defect.
    """
    for cls in (
        LinearAPIError,
        LinearGraphQLError,
        LinearHTTPError,
        LinearResponseError,
        LinearStorageError,
    ):
        instance = cls("only a message")  # type: ignore[call-arg]
        assert isinstance(instance, cls)
        assert isinstance(instance, LinearAPIError)
        assert instance.message == "only a message"
        # Reconstructing through the default ``__reduce__`` tuple must not raise.
        rebuilt = type(instance)(*instance.args)
        assert isinstance(rebuilt, cls)


def test_storage_error_pickle_roundtrip_preserves_status_code() -> None:
    error = LinearStorageError("File storage upload failed with HTTP status 403", 403)

    restored = pickle.loads(pickle.dumps(error))  # nosec B301

    assert isinstance(restored, LinearStorageError)
    assert isinstance(restored, LinearAPIError)
    assert restored.status_code == 403
    assert restored.message == "File storage upload failed with HTTP status 403"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        # Live-captured Linear wording for an unknown issue identifier
        # (tests/test_cli.py:830 pins this 2026-10-02 capture): the message
        # alone is enough to match (the title-case input also pins the
        # matcher's ``.lower()``, since the comparison lowercases both sides).
        (
            GraphQLError(
                message="Entity not found: Issue",
                extensions={"code": "INPUT_ERROR"},
            ),
            True,
        ),
        # Reworded top-level message, presentable message still names the
        # Issue entity (mirrors tests/test_cli.py:863, where Linear rewrote
        # the message but kept the presentable text).
        (
            GraphQLError(
                message="Look-up failed",
                extensions={
                    "userPresentableMessage": "Could not find referenced Issue.",
                },
            ),
            True,
        ),
        # A not-found for a *different* referenced entity is NOT an issue
        # not-found (mirrors tests/test_cli.py:886). This is the discrimination
        # contract that lets get_issue re-raise genuine errors while honoring
        # its not-found contract for the issue path.
        (GraphQLError(message="Entity not found: Team"), False),
        (
            GraphQLError(
                message="Entity not found: User",
                extensions={
                    "userPresentableMessage": "Could not find referenced User.",
                },
            ),
            False,
        ),
        # A presentable message that is not a string (Linear drift) must not
        # raise — the heuristic degrades to False, so the error propagates
        # rather than being silently dropped.
        (
            GraphQLError(
                message="Look-up failed",
                extensions={"userPresentableMessage": {"not": "a string"}},
            ),
            False,
        ),
    ],
)
def test_looks_like_not_found_matches_only_issue_not_found_wording(
    error: GraphQLError,
    *,
    expected: bool,
) -> None:
    """Pin the matcher reused by ``get_issue`` and the CLI ``issue`` command.

    The shared heuristic lives in :mod:`gtm_linear.exceptions` (next to
    :class:`GraphQLError`) so :mod:`gtm_linear.queries` and :mod:`gtm_linear.cli`
    cannot drift apart: loosening it would make ``get_issue`` swallow real
    errors as ``None``, and tightening it would make ``get_issue`` raise again
    on Linear's current wording. Both regressions break the documented
    ``-> IssueFields | None`` contract.
    """
    assert looks_like_not_found(error) is expected


@pytest.mark.parametrize(
    ("message", "entity", "expected"),
    [
        ("Entity not found: Team", "team", True),
        ("Entity not found: User", "user", True),
        ("Entity not found: Issue", "team", False),
        ("Entity not found: Team", "user", False),
    ],
)
def test_looks_like_not_found_discriminates_by_entity(
    message: str,
    entity: str,
    *,
    expected: bool,
) -> None:
    assert looks_like_not_found(GraphQLError(message=message), entity) is expected
