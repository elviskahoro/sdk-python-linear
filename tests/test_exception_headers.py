import httpx2 as httpx
import pytest

from gtm_linear.client import LinearClient
from gtm_linear.exceptions import LinearGraphQLError, LinearHTTPError


def _client() -> LinearClient:
    return LinearClient("lin_api_x")


def test_http_error_headers() -> None:
    resp = httpx.Response(429, headers={"X-RateLimit-Requests-Reset": "99"}, text="no")
    with pytest.raises(LinearHTTPError) as ei:
        _client()._handle_response(resp)
    assert ei.value.headers["x-ratelimit-requests-reset"] == "99"


def test_graphql_error_headers() -> None:
    resp = httpx.Response(
        200,
        headers={"X-RateLimit-Requests-Reset": "5"},
        json={"errors": [{"message": "m"}]},
    )
    with pytest.raises(LinearGraphQLError) as ei:
        _client()._handle_response(resp)
    assert ei.value.headers["x-ratelimit-requests-reset"] == "5"


def test_retry_info_from_retry_after_and_status() -> None:
    from gtm_linear.exceptions import LinearHTTPError

    exc = LinearHTTPError("x", status_code=429, headers={"retry-after": "7"})
    assert exc.is_rate_limited
    assert exc.retry_after == 7.0


def test_retry_info_from_reset_header_and_code() -> None:
    import time

    from gtm_linear.exceptions import GraphQLError, LinearGraphQLError

    reset = str(int((time.time() + 30) * 1000))
    err = GraphQLError(message="m", extensions={"code": "RATELIMITED"})
    exc = LinearGraphQLError(
        "x",
        errors=[err],
        headers={"x-ratelimit-requests-reset": reset},
    )
    assert exc.is_rate_limited
    assert exc.retry_after is not None
    assert 0 < exc.retry_after <= 30


def test_retry_info_absent() -> None:
    from gtm_linear.exceptions import LinearHTTPError

    exc = LinearHTTPError("x", status_code=500)
    assert not exc.is_rate_limited
    assert exc.retry_after is None
