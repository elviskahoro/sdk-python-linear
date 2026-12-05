"""Typed errors for Linear API and signed upload failures.

Linear returns errors in the standard GraphQL envelope, with a machine-readable code
under ``extensions.code``. That structure is modelled here so callers can branch on
``exc.errors[0].code == "RATELIMITED"`` instead of digging through raw dicts.
"""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field


class GraphQLErrorLocation(BaseModel):
    """Position in the query document that produced an error."""

    line: int
    column: int


class GraphQLError(BaseModel):
    """A single entry from a GraphQL ``errors`` array.

    ``extra="allow"`` because Linear attaches vendor-specific keys that are useful
    to surface even though they are not part of the spec.
    """

    model_config = ConfigDict(extra="allow")

    message: str
    path: list[str | int] | None = None
    locations: list[GraphQLErrorLocation] | None = None
    extensions: dict[str, Any] = Field(default_factory=dict)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def code(self) -> str | None:
        """Linear's machine-readable error code, e.g. ``AUTHENTICATION_ERROR``.

        Codes worth branching on: ``AUTHENTICATION_ERROR``, ``FORBIDDEN``,
        ``INVALID_INPUT``, ``RATELIMITED``.
        """
        code = self.extensions.get("code")
        return code if isinstance(code, str) else None


def looks_like_not_found(error: GraphQLError, entity: str = "issue") -> bool:
    """Best-effort not-found detection for Linear's GraphQL errors.

    ``entity`` names the entity the caller looked up (``"issue"`` by default,
    or ``"team"`` / ``"user"``); the Issue wording is pinned live by
    ``tests/test_cli.py`` and the Team and User wording by the live checks in
    ``tests/integration/test_reads.py``.

    Linear sends no dedicated code (``INPUT_ERROR`` is shared with genuine
    input errors), so match its wording — the message names the Issue entity
    specifically, so a not-found for some other referenced entity (a team, a
    user) falls through to the caller's non-not-found handling instead. Used
    by :meth:`gtm_linear.queries.LinearQueries.get_issue` to honor its
    ``-> Issue | None`` contract for the ``errors``-array shape Linear returns
    for unknown identifiers, and by the CLI for the same wording caveat;
    kept here so the two layers cannot drift apart.
    """
    entity = entity.lower()
    if f"entity not found: {entity}" in error.message.lower():
        return True
    presentable = error.extensions.get("userPresentableMessage")
    return (
        isinstance(presentable, str)
        and f"could not find referenced {entity}" in presentable.lower()
    )


_HTTP_TOO_MANY_REQUESTS = 429
_EPOCH_MS_THRESHOLD = 1e11


class LinearError(Exception):
    """Base class for every error this SDK raises."""


class LinearAPIError(LinearError):
    """A request to Linear failed.

    Attributes:
        message: Human-readable summary.
        errors: Structured GraphQL errors, empty for transport-level failures.
        headers: Response headers with lowercased names (e.g.
            ``x-ratelimit-requests-reset``), empty when no response was seen.
    """

    def __init__(
        self,
        message: str,
        errors: list[GraphQLError] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        """Store the human summary and any structured GraphQL errors.

        ``message`` must remain the only required argument: unpickling rebuilds
        via ``cls(message)`` before ``__dict__`` is restored.
        """
        self.message = message
        self.errors = errors or []
        self.headers = headers or {}
        super().__init__(message)

    @property
    def codes(self) -> list[str]:
        """Every non-null ``extensions.code`` present, for convenient branching."""
        return [e.code for e in self.errors if e.code is not None]

    @property
    def is_rate_limited(self) -> bool:
        """True for an HTTP 429 or a GraphQL ``RATELIMITED`` error code."""
        return getattr(self, "status_code", 0) == _HTTP_TOO_MANY_REQUESTS or (
            "RATELIMITED" in self.codes
        )

    @property
    def retry_after(self) -> float | None:
        """Seconds to wait before retrying, or ``None`` if the headers say nothing.

        Uses ``Retry-After`` (seconds) when present, else the latest of Linear's
        ``x-ratelimit-*-reset`` headers (epoch time, ms or s) minus now. Never
        negative.
        """
        raw = self.headers.get("retry-after")
        try:
            if raw is not None:
                return max(0.0, float(raw))
        except ValueError:
            pass
        resets: list[float] = []
        for name, value in self.headers.items():
            if name.startswith("x-ratelimit-") and name.endswith("-reset"):
                try:
                    resets.append(float(value))
                except ValueError:
                    continue
        if not resets:
            return None
        reset = max(resets)
        if reset > _EPOCH_MS_THRESHOLD:
            reset /= 1000
        return max(0.0, reset - time.time())


class LinearGraphQLError(LinearAPIError):
    """Linear returned a GraphQL ``errors`` array."""


class LinearHTTPError(LinearAPIError):
    """Linear returned a non-200 status.

    ``status_code`` is a real attribute here. It used to be smuggled into a
    fabricated entry in ``errors``, which made that list two different shapes
    depending on how the request failed.
    """

    def __init__(
        self,
        message: str,
        status_code: int = 0,
        body: str = "",
        headers: dict[str, str] | None = None,
    ) -> None:
        """Capture the transport failure verbatim.

        ``status_code`` defaults so that ``cls(message)`` — the form
        ``BaseException.__reduce__`` uses when rebuilding the instance for
        ``pickle``/``copy`` — succeeds; the real ``status_code``/``body`` are
        then restored from ``__dict__`` by the default reconstruction, the
        same way ``errors`` survives on the sibling classes. Without the
        default, unpickling raises ``TypeError: missing required positional
        argument: 'status_code'`` and a process pool surfaces
        ``BrokenProcessPool`` instead of the original error.
        """
        self.status_code = status_code
        self.body = body
        super().__init__(message, headers=headers)


class LinearStorageError(LinearAPIError):
    """A pre-signed file upload request to storage failed."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        """Store the storage response status when one was received."""
        self.status_code = status_code
        super().__init__(message)


class LinearResponseError(LinearAPIError):
    """The response was not a usable GraphQL envelope.

    Covers unparseable JSON, a non-object body, and a 200 response with no ``data``
    key — the last of which previously escaped as a bare ``KeyError``.
    """


class LinearPaginationError(LinearAPIError):
    """A paginated connection stalled while claiming more data follows.

    Raised by :func:`gtm_linear.pagination.paginate` when several consecutive
    pages return no nodes while ``pageInfo.hasNextPage`` stays true: the
    connection claims forward progress it cannot make, and continuing would
    either hang on refetches or silently truncate results. Nodes yielded
    before the error remain with the caller, so partial results survive by
    catching this.
    """


class LinearWorkflowStateLookupError(LinearError):
    """A team has zero or multiple workflow states of the requested type."""

    def __init__(
        self,
        message: str,
        *,
        team_id: str | None = None,
        state_type: str | None = None,
        multiple: bool | None = None,
    ) -> None:
        """Store lookup details; optional defaults preserve exception pickling."""
        self.team_id = team_id
        self.state_type = state_type
        self.multiple = multiple
        super().__init__(message)

    @classmethod
    def for_result(
        cls,
        team_id: str,
        state_type: str,
        *,
        multiple: bool,
        by: str = "type",
    ) -> LinearWorkflowStateLookupError:
        """Build a lookup error while retaining the query that produced it."""
        if multiple:
            message = (
                f"Expected one workflow state for team {team_id!r}; found multiple "
                f"states with {by} {state_type!r}."
            )
        else:
            message = (
                f"Expected one workflow state for team {team_id!r}; found no state "
                f"with {by} {state_type!r}."
            )
        return cls(
            message,
            team_id=team_id,
            state_type=state_type,
            multiple=multiple,
        )
