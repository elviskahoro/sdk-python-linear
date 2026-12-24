"""Property-based invariants for the typed error hierarchy.

Pins over arbitrary payloads: ``GraphQLError.code`` surfaces only string
codes, ``codes``/``is_rate_limited`` agree with the structured errors,
``retry_after`` parses numeric headers and never goes negative, not-found
detection is case-insensitive, and the exceptions pickle round-trip (the
contract ``LinearHTTPError`` defaults exist for).
"""

from __future__ import annotations

import pickle
import time

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from gtm_linear.exceptions import (
    GraphQLError,
    LinearAPIError,
    LinearHTTPError,
    looks_like_not_found,
)

SETTINGS = settings(max_examples=60, deadline=None)

_any_value = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(allow_nan=False, allow_infinity=False),
    st.text(max_size=12),
    st.lists(st.integers(max_value=9), max_size=3),
    st.dictionaries(st.text(max_size=4), st.integers(max_value=9), max_size=2),
)
_code_value = st.one_of(
    st.text(max_size=12),
    st.sampled_from(["RATELIMITED", "FORBIDDEN", "AUTHENTICATION_ERROR", ""]),
)
_errors = st.lists(
    st.builds(
        GraphQLError,
        message=st.text(max_size=20),
        extensions=st.dictionaries(
            st.text(max_size=6),
            st.one_of(_code_value, _any_value),
            max_size=3,
        ),
    ),
    max_size=5,
)


@SETTINGS
@given(value=_any_value)
def test_graphql_error_code_is_value_iff_string(value: object) -> None:
    error = GraphQLError(message="m", extensions={"code": value})
    assert error.code == (value if isinstance(value, str) else None)


@SETTINGS
@given(errors=_errors)
def test_codes_collects_only_string_codes_in_order(errors: list[GraphQLError]) -> None:
    exc = LinearAPIError("m", errors=errors)
    assert exc.codes == [
        code
        for e in errors
        if isinstance((code := e.extensions.get("code")), str)
    ]
    assert exc.is_rate_limited == ("RATELIMITED" in exc.codes)


@SETTINGS
@given(
    status=st.integers(min_value=100, max_value=599),
    errors=_errors,
)
def test_http_error_rate_limited_iff_429_or_ratelimited(
    status: int, errors: list[GraphQLError]
) -> None:
    exc = LinearHTTPError("m", status_code=status)
    exc.errors = list(errors)
    assert exc.is_rate_limited == (status == 429 or "RATELIMITED" in exc.codes)


@SETTINGS
@given(
    seconds=st.floats(
        min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False
    )
)
def test_retry_after_numeric_header_is_clamped_at_zero(seconds: float) -> None:
    exc = LinearAPIError("m", headers={"retry-after": repr(seconds)})
    assert exc.retry_after == max(0.0, seconds)


@SETTINGS
@given(text=st.text(alphabet="abcdefghij -,", max_size=15))
def test_retry_after_garbage_header_without_resets_is_none(text: str) -> None:
    exc = LinearAPIError("m", headers={"retry-after": text})
    assert exc.retry_after is None


@SETTINGS
@given(delta=st.floats(min_value=1.0, max_value=3600.0, allow_nan=False))
def test_retry_after_future_reset_header_counts_down(delta: float) -> None:
    reset = time.time() + delta
    for raw in (repr(reset), repr(reset * 1000)):  # epoch seconds and ms
        exc = LinearAPIError("m", headers={"x-ratelimit-requests-reset": raw})
        retry_after = exc.retry_after
        assert retry_after is not None
        assert 0.0 < retry_after <= delta


@SETTINGS
@given(
    entity=st.sampled_from(["issue", "team", "user", "Issue", "TEAM"]),
    prefix=st.text(max_size=10),
    suffix=st.text(max_size=10),
)
def test_looks_like_not_found_matches_entity_wording_any_case(
    entity: str, prefix: str, suffix: str
) -> None:
    message = f"{prefix}Entity Not Found: {entity}{suffix}"
    assert looks_like_not_found(GraphQLError(message=message), entity=entity)


@SETTINGS
@given(
    entity=st.sampled_from(["issue", "team", "user"]),
    message=st.text(max_size=30),
)
def test_looks_like_not_found_false_without_the_wording(
    entity: str, message: str
) -> None:
    assume(f"entity not found: {entity}" not in message.lower())
    assume("could not find referenced" not in message.lower())
    error = GraphQLError(message=message, extensions={"userPresentableMessage": 42})
    assert not looks_like_not_found(error, entity=entity)


@SETTINGS
@given(
    message=st.text(max_size=30),
    status=st.integers(min_value=0, max_value=599),
    body=st.text(max_size=30),
    headers=st.dictionaries(
        st.text(alphabet="abc-", min_size=1, max_size=8),
        st.text(max_size=10),
        max_size=3,
    ),
)
def test_http_error_pickle_round_trip(
    message: str, status: int, body: str, headers: dict[str, str]
) -> None:
    exc = LinearHTTPError(message, status_code=status, body=body, headers=headers)
    restored = pickle.loads(pickle.dumps(exc))  # noqa: S301 - self-built fixture
    assert restored.message == message
    assert restored.status_code == status
    assert restored.body == body
    assert restored.headers == headers
    assert restored.errors == []


@SETTINGS
@given(message=st.text(max_size=30), errors=_errors)
def test_api_error_pickle_round_trip(
    message: str, errors: list[GraphQLError]
) -> None:
    restored = pickle.loads(pickle.dumps(LinearAPIError(message, errors=errors)))
    assert restored.message == message
    assert restored.errors == errors
    assert restored.codes == LinearAPIError(message, errors=errors).codes
