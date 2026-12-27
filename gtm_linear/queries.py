"""Typed read operations against the Linear GraphQL API.

Every document and every model here is generated from Linear's schema by
scripts/codegen.py — see operations/*.graphql for the selection sets. Nothing in
this module parses a response by hand; `model_validate` does the work, which is why
the hand-rolled `_parse_issue`/`_parse_user` helpers are gone.
"""

from __future__ import annotations

from contextlib import aclosing
from typing import TYPE_CHECKING, Any

from ._generated.CliResolveLabel import (
    DOCUMENT as RESOLVE_LABEL,
    CliResolveLabelResult,
    CliResolveLabelResultIssueLabels,
    CliResolveLabelVariables,
)
from ._generated.CliResolveProject import (
    DOCUMENT as RESOLVE_PROJECT,
    CliResolveProjectResult,
    CliResolveProjectVariables,
)
from ._generated.CliResolveUser import (
    DOCUMENT as RESOLVE_USER,
    CliResolveUserResult,
    CliResolveUserVariables,
)
from ._generated.FindIssuesByAttachmentUrl import (
    DOCUMENT as FIND_ISSUES_BY_ATTACHMENT_URL,
    FindIssuesByAttachmentUrlResult,
    FindIssuesByAttachmentUrlResultIssues,
    FindIssuesByAttachmentUrlVariables,
)
from ._generated.GetComment import (
    DOCUMENT as GET_COMMENT,
    GetCommentResult,
)
from ._generated.GetCommentWithChildren import (
    DOCUMENT as GET_COMMENT_WITH_CHILDREN,
    GetCommentWithChildrenResult,
    GetCommentWithChildrenResultComment,
    GetCommentWithChildrenVariables,
)
from ._generated.GetIssue import (
    DOCUMENT as GET_ISSUE,
    GetIssueResult,
    GetIssueVariables,
)
from ._generated.GetIssueStateLabels import (
    DOCUMENT as GET_ISSUE_STATE_LABELS,
    GetIssueStateLabelsResult,
    GetIssueStateLabelsVariables,
)
from ._generated.GetReview import (
    DOCUMENT as GET_REVIEW,
    GetReviewResult,
    GetReviewVariables,
)
from ._generated.GetTeam import (
    DOCUMENT as GET_TEAM,
    GetTeamResult,
    GetTeamVariables,
)
from ._generated.GetTeamByKey import (
    DOCUMENT as GET_TEAM_BY_KEY,
    GetTeamByKeyResult,
    GetTeamByKeyVariables,
)
from ._generated.GetUser import (
    DOCUMENT as GET_USER,
    GetUserResult,
    GetUserVariables,
)
from ._generated.GetViewer import (
    DOCUMENT as GET_VIEWER,
    GetViewerResult,
)
from ._generated.ListCommentChildren import (
    DOCUMENT as LIST_COMMENT_CHILDREN,
    ListCommentChildrenResult,
    ListCommentChildrenResultCommentChildren,
    ListCommentChildrenVariables,
)
from ._generated.ListComments import (
    DOCUMENT as LIST_COMMENTS,
    ListCommentsResult,
    ListCommentsResultComments,
    ListCommentsVariables,
)
from ._generated.ListIssueAttachments import (
    DOCUMENT as LIST_ISSUE_ATTACHMENTS,
    ListIssueAttachmentsResult,
    ListIssueAttachmentsResultIssueAttachments,
    ListIssueAttachmentsVariables,
)
from ._generated.ListIssueComments import (
    DOCUMENT as LIST_ISSUE_COMMENTS,
    ListIssueCommentsResult,
    ListIssueCommentsResultIssueComments,
    ListIssueCommentsVariables,
)
from ._generated.ListIssueDetails import (
    DOCUMENT as LIST_ISSUE_DETAILS,
    ListIssueDetailsResult,
    ListIssueDetailsResultIssues,
    ListIssueDetailsVariables,
    PaginationOrderBy as DetailsOrderBy,
)
from ._generated.ListIssueInverseRelations import (
    DOCUMENT as LIST_ISSUE_INVERSE_RELATIONS,
    ListIssueInverseRelationsResult,
    ListIssueInverseRelationsResultIssueInverseRelations,
    ListIssueInverseRelationsVariables,
)
from ._generated.ListIssueLabels import (
    DOCUMENT as LIST_ISSUE_LABELS,
    ListIssueLabelsResult,
    ListIssueLabelsResultIssueLabels,
    ListIssueLabelsVariables,
    PaginationOrderBy as IssueLabelsOrderBy,
)
from ._generated.ListIssueRelations import (
    DOCUMENT as LIST_ISSUE_RELATIONS,
    ListIssueRelationsResult,
    ListIssueRelationsResultIssueRelations,
    ListIssueRelationsVariables,
)
from ._generated.ListIssues import (
    DOCUMENT as LIST_ISSUES,
    ListIssuesResult,
    ListIssuesResultIssues,
    ListIssuesVariables,
    PaginationOrderBy,
)
from ._generated.ListWorkflowStates import (
    DOCUMENT as LIST_WORKFLOW_STATES,
    ListWorkflowStatesResult,
    ListWorkflowStatesResultWorkflowStates,
    ListWorkflowStatesVariables,
    PaginationOrderBy as WorkflowStatesOrderBy,
)
from ._generated.SearchIssues import (
    DOCUMENT as SEARCH_ISSUES,
    SearchIssuesResult,
    SearchIssuesResultSearchIssues,
    SearchIssuesVariables,
)
from ._generated.fragments import (
    AttachmentLookupIssueFields,
    CommentWithIssueFields,
    IssueContextAttachmentFields,
    IssueContextCommentFields,
    IssueContextRelationFields,
    IssueDetailFields,
    IssueSearchResultFields,
    WorkflowStateFields,
)
from .exceptions import (
    LinearGraphQLError,
    LinearWorkflowStateLookupError,
    looks_like_not_found,
)
from .models import dump_variables
from .pagination import paginate, validate_pagination_options


def _empty_page_payload() -> dict[str, object]:
    """A Relay empty page used when the issue itself does not exist."""
    return {
        "nodes": [],
        "pageInfo": {
            "endCursor": None,
            "hasNextPage": False,
            "hasPreviousPage": False,
            "startCursor": None,
        },
    }


def _dump_issue_filter(
    filter: IssueFilter | dict[str, Any] | None,  # noqa: A002
) -> dict[str, Any] | None:
    """Coerce a typed ``IssueFilter`` to the plain dict the variables models carry.

    Dicts pass through unchanged, so the existing dict path stays
    byte-identical on the wire. Typed input dumps by alias with ``None``
    fields omitted: Linear's grammar expresses null checks via the ``null``
    field on ``Nullable*Comparator`` models, never via an explicit null, so
    omitting unset fields is semantics-preserving. This module never imports
    the generated package at runtime, so dict-only callers never pay for the
    filter closure; a typed filter only arrives from a caller who imported
    ``gtm_linear._generated_filters`` themselves.
    """
    if filter is None or isinstance(filter, dict):
        return filter
    return filter.model_dump(mode="json", by_alias=True, exclude_none=True)


if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator

    from ._generated.fragments import (
        IssueFields,
        IssueLabelRefFields,
        IssueStateLabelsFields,
        ProjectRefFields,
        ReviewFields,
        TeamFields,
        UserFields,
        UserLookupFields,
    )
    from ._generated_filters import IssueFilter
    from .client import LinearClient


class LinearQueries:
    """Typed query methods for common Linear read operations."""

    def __init__(self, client: LinearClient) -> None:
        """Initialize LinearQueries.

        Args:
            client: LinearClient instance for API access.
        """
        self._client = client

    async def get_issue(self, issue_id: str) -> IssueFields | None:
        """Fetch a single issue by ID.

        Args:
            issue_id: The Linear issue ID or identifier (for example ``ENG-123``).

        Returns:
            The issue, or None if it does not exist.
        """
        try:
            data = await self._client.execute_async(
                GET_ISSUE,
                dump_variables(GetIssueVariables(id=issue_id)),
            )
        except LinearGraphQLError as exc:
            # Linear reports unknown identifiers as a top-level GraphQL
            # ``errors`` array rather than a null ``issue``, and
            # ``LinearClient._handle_response`` raises the moment it sees that
            # array — so ``data`` never reaches the null-``issue`` guard below
            # for this not-found shape. Translate the issue-not-found wording
            # back into the documented ``None`` (mirroring the CLI's
            # ``looks_like_not_found`` heuristic so a not-found for a
            # *different* referenced entity — a team, a user — still
            # propagates). See README ("Returns ``None`` on not-found (not an
            # error)") and ``tests/test_cli.py``'s pinned live capture of
            # Linear's wording.
            if any(looks_like_not_found(e) for e in exc.errors):
                return None
            raise
        if not data.get("issue"):
            return None
        return GetIssueResult.model_validate(data).issue

    async def get_issue_state_and_labels(
        self,
        issue_id: str,
    ) -> IssueStateLabelsFields | None:
        """Fetch an issue's workflow state and labels in a single request.

        Labels are the first page Linear returns (up to 50).

        Args:
            issue_id: The Linear issue ID or identifier (for example ``ENG-123``).

        Returns:
            The issue's id, identifier, ``state`` and ``labels.nodes``, or None
            if it does not exist.
        """
        try:
            data = await self._client.execute_async(
                GET_ISSUE_STATE_LABELS,
                dump_variables(GetIssueStateLabelsVariables(id=issue_id)),
            )
        except LinearGraphQLError as exc:
            # Same not-found translation as ``get_issue``.
            if any(looks_like_not_found(e) for e in exc.errors):
                return None
            raise
        if not data.get("issue"):
            return None
        return GetIssueStateLabelsResult.model_validate(data).issue

    async def get_review(self, review_id: str) -> ReviewFields | None:
        """Fetch a Linear review (diff) by id, slug, or review URL.

        Linear accepts review page URLs (``linear.app/.../review/...``), GitHub
        pull request URLs, UUIDs, and slug identifiers on the ``diff`` query.

        Args:
            review_id: Review lookup key as accepted by Linear's ``diff`` query.

        Returns:
            The review diff and linked pull request metadata, or ``None`` if not
            found or inaccessible.
        """
        try:
            data = await self._client.execute_async(
                GET_REVIEW,
                dump_variables(GetReviewVariables(id=review_id)),
            )
        except LinearGraphQLError as exc:
            if any(looks_like_not_found(e, "diff") for e in exc.errors):
                return None
            raise
        if not data.get("diff"):
            return None
        return GetReviewResult.model_validate(data).diff

    async def get_comment(self, comment_id: str) -> CommentWithIssueFields | None:
        """Fetch a comment by id with its parent issue; ``None`` if not found."""
        try:
            data = await self._client.execute_async(
                GET_COMMENT,
                {"id": comment_id},
            )
        except LinearGraphQLError as exc:
            if any(looks_like_not_found(e) for e in exc.errors):
                return None
            raise
        if not data.get("comment"):
            return None
        return GetCommentResult.model_validate(data).comment

    async def list_comment_children_page(
        self,
        comment_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
    ) -> ListCommentChildrenResultCommentChildren:
        """Fetch one cursor page of a comment's replies.

        A missing comment produces a valid empty page.
        """
        try:
            data = await self._client.execute_async(
                LIST_COMMENT_CHILDREN,
                dump_variables(
                    ListCommentChildrenVariables(
                        id=comment_id,
                        first=first,
                        after=after,
                        include_archived=include_archived,
                    ),
                ),
            )
        except LinearGraphQLError as exc:
            if any(looks_like_not_found(e) for e in exc.errors):
                return ListCommentChildrenResultCommentChildren.model_validate(
                    _empty_page_payload(),
                )
            raise
        if data.get("comment") is None and "comment" in data:
            return ListCommentChildrenResultCommentChildren.model_validate(
                _empty_page_payload(),
            )
        return ListCommentChildrenResult.model_validate(data).comment.children

    async def get_comment_with_children(
        self,
        comment_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
    ) -> GetCommentWithChildrenResultComment | None:
        """Fetch a comment (id, body, createdAt) and one page of replies in one request.

        Returns ``None`` if the comment is missing. Page further with
        ``list_comment_children_page(after=comment.children.page_info.end_cursor)``.
        """
        try:
            data = await self._client.execute_async(
                GET_COMMENT_WITH_CHILDREN,
                dump_variables(
                    GetCommentWithChildrenVariables(
                        id=comment_id,
                        first=first,
                        after=after,
                        include_archived=include_archived,
                    ),
                ),
            )
        except LinearGraphQLError as exc:
            if any(looks_like_not_found(e) for e in exc.errors):
                return None
            raise
        if not data.get("comment"):
            return None
        return GetCommentWithChildrenResult.model_validate(data).comment

    def iter_comment_children(
        self,
        comment_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
    ) -> AsyncIterator[IssueContextCommentFields]:
        """Iterate every reply to a comment, following cursors automatically."""
        validate_pagination_options(page_size, limit)

        async def fetch(cursor: str | None) -> ListCommentChildrenResultCommentChildren:
            return await self.list_comment_children_page(
                comment_id,
                first=page_size,
                after=cursor,
                include_archived=include_archived,
            )

        return paginate(fetch, limit=limit)

    async def list_comments_page(
        self,
        filter: dict[str, Any] | None = None,  # noqa: A002
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
    ) -> ListCommentsResultComments:
        """Fetch one page of comments across the whole workspace.

        Args:
            filter: A Linear ``CommentFilter`` as a plain ``dict[str, Any]``, e.g.
                ``{"body": {"contains": email_id}}``, applied server-side.
            first: Page size.
            after: Cursor from a previous page's ``page_info.end_cursor``.
            include_archived: Whether to include archived comments.

        Returns:
            The page; each node carries its parent ``issue`` (``id``,
            ``identifier``, ``title``, ``url``).
        """
        data = await self._client.execute_async(
            LIST_COMMENTS,
            dump_variables(
                ListCommentsVariables(
                    filter=filter,
                    first=first,
                    after=after,
                    include_archived=include_archived,
                ),
            ),
        )
        return ListCommentsResult.model_validate(data).comments

    def iter_comments(
        self,
        filter: dict[str, Any] | None = None,  # noqa: A002
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
    ) -> AsyncIterator[CommentWithIssueFields]:
        """Iterate workspace-wide comments matching a ``CommentFilter``."""
        validate_pagination_options(page_size, limit)

        async def fetch(cursor: str | None) -> ListCommentsResultComments:
            return await self.list_comments_page(
                filter,
                first=page_size,
                after=cursor,
                include_archived=include_archived,
            )

        return paginate(fetch, limit=limit)

    async def list_issue_comments_page(
        self,
        issue_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
        filter: dict[str, Any] | None = None,  # noqa: A002
    ) -> ListIssueCommentsResultIssueComments:
        """Fetch one cursor page of issue comments, including author context.

        Args:
            issue_id: Linear issue UUID or identifier (for example ``ENG-123``).
            first: Maximum comments to return.
            after: Cursor from a previous page's ``page_info.end_cursor``.
            include_archived: Whether to include archived comments.
            filter: A Linear ``CommentFilter`` as a plain ``dict[str, Any]``, e.g.
                ``{"body": {"contains": "deploy"}}``, applied server-side.

        Returns:
            The page with typed comment nodes and cursor metadata. A missing issue
            produces a valid empty page.
        """
        try:
            data = await self._client.execute_async(
                LIST_ISSUE_COMMENTS,
                dump_variables(
                    ListIssueCommentsVariables(
                        id=issue_id,
                        first=first,
                        after=after,
                        include_archived=include_archived,
                        filter=filter,
                    ),
                ),
            )
        except LinearGraphQLError as exc:
            # Linear returns unknown issue identifiers as a top-level
            # ``errors`` array (pinned in ``tests/test_queries.py``), and
            # ``LinearClient._handle_response`` raises on it before ``data``
            # reaches the null-``issue`` guard below — so translate an
            # issue-not-found into the documented valid empty page (mirroring
            # ``get_issue``). A not-found for a different referenced entity
            # — a team, a user — still propagates.
            if any(looks_like_not_found(e) for e in exc.errors):
                return ListIssueCommentsResultIssueComments.model_validate(
                    _empty_page_payload(),
                )
            raise
        if data.get("issue") is None and "issue" in data:
            return ListIssueCommentsResultIssueComments.model_validate(
                _empty_page_payload(),
            )
        return ListIssueCommentsResult.model_validate(data).issue.comments

    def iter_issue_comments(
        self,
        issue_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
        filter: dict[str, Any] | None = None,  # noqa: A002
    ) -> AsyncIterator[IssueContextCommentFields]:
        """Iterate every comment on an issue, following cursors automatically.

        ``filter`` is a ``CommentFilter`` dict applied server-side.
        """
        validate_pagination_options(page_size, limit)

        async def fetch(cursor: str | None) -> ListIssueCommentsResultIssueComments:
            return await self.list_issue_comments_page(
                issue_id,
                first=page_size,
                after=cursor,
                include_archived=include_archived,
                filter=filter,
            )

        return paginate(fetch, limit=limit)

    async def list_issue_attachments_page(
        self,
        issue_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
    ) -> ListIssueAttachmentsResultIssueAttachments:
        """Fetch one cursor page of an issue's attachments and source metadata."""
        try:
            data = await self._client.execute_async(
                LIST_ISSUE_ATTACHMENTS,
                dump_variables(
                    ListIssueAttachmentsVariables(
                        id=issue_id,
                        first=first,
                        after=after,
                        include_archived=include_archived,
                    ),
                ),
            )
        except LinearGraphQLError as exc:
            # Linear returns unknown issue identifiers as a top-level
            # ``errors`` array (pinned in ``tests/test_queries.py``), and
            # ``LinearClient._handle_response`` raises on it before ``data``
            # reaches the null-``issue`` guard below — so translate an
            # issue-not-found into the documented valid empty page (mirroring
            # ``get_issue``). A not-found for a different referenced entity
            # — a team, a user — still propagates.
            if any(looks_like_not_found(e) for e in exc.errors):
                return ListIssueAttachmentsResultIssueAttachments.model_validate(
                    _empty_page_payload(),
                )
            raise
        if data.get("issue") is None and "issue" in data:
            return ListIssueAttachmentsResultIssueAttachments.model_validate(
                _empty_page_payload(),
            )
        return ListIssueAttachmentsResult.model_validate(data).issue.attachments

    def iter_issue_attachments(
        self,
        issue_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
    ) -> AsyncIterator[IssueContextAttachmentFields]:
        """Iterate every attachment on an issue, following cursors automatically."""
        validate_pagination_options(page_size, limit)

        async def fetch(
            cursor: str | None,
        ) -> ListIssueAttachmentsResultIssueAttachments:
            return await self.list_issue_attachments_page(
                issue_id,
                first=page_size,
                after=cursor,
                include_archived=include_archived,
            )

        return paginate(fetch, limit=limit)

    async def list_issue_relations_page(
        self,
        issue_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
    ) -> ListIssueRelationsResultIssueRelations:
        """Fetch one cursor page of outgoing issue relations."""
        try:
            data = await self._client.execute_async(
                LIST_ISSUE_RELATIONS,
                dump_variables(
                    ListIssueRelationsVariables(
                        id=issue_id,
                        first=first,
                        after=after,
                        include_archived=include_archived,
                    ),
                ),
            )
        except LinearGraphQLError as exc:
            # Linear returns unknown issue identifiers as a top-level
            # ``errors`` array (pinned in ``tests/test_queries.py``), and
            # ``LinearClient._handle_response`` raises on it before ``data``
            # reaches the null-``issue`` guard below — so translate an
            # issue-not-found into the documented valid empty page (mirroring
            # ``get_issue``). A not-found for a different referenced entity
            # — a team, a user — still propagates.
            if any(looks_like_not_found(e) for e in exc.errors):
                return ListIssueRelationsResultIssueRelations.model_validate(
                    _empty_page_payload(),
                )
            raise
        if data.get("issue") is None and "issue" in data:
            return ListIssueRelationsResultIssueRelations.model_validate(
                _empty_page_payload(),
            )
        return ListIssueRelationsResult.model_validate(data).issue.relations

    def iter_issue_relations(
        self,
        issue_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
    ) -> AsyncIterator[IssueContextRelationFields]:
        """Iterate every outgoing issue relation, following cursors automatically."""
        validate_pagination_options(page_size, limit)

        async def fetch(cursor: str | None) -> ListIssueRelationsResultIssueRelations:
            return await self.list_issue_relations_page(
                issue_id,
                first=page_size,
                after=cursor,
                include_archived=include_archived,
            )

        return paginate(fetch, limit=limit)

    async def list_issue_inverse_relations_page(
        self,
        issue_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
    ) -> ListIssueInverseRelationsResultIssueInverseRelations:
        """Fetch one cursor page of incoming (inverse) issue relations."""
        try:
            data = await self._client.execute_async(
                LIST_ISSUE_INVERSE_RELATIONS,
                dump_variables(
                    ListIssueInverseRelationsVariables(
                        id=issue_id,
                        first=first,
                        after=after,
                        include_archived=include_archived,
                    ),
                ),
            )
        except LinearGraphQLError as exc:
            # Linear returns unknown issue identifiers as a top-level
            # ``errors`` array (pinned in ``tests/test_queries.py``), and
            # ``LinearClient._handle_response`` raises on it before ``data``
            # reaches the null-``issue`` guard below — so translate an
            # issue-not-found into the documented valid empty page (mirroring
            # ``get_issue``). A not-found for a different referenced entity
            # — a team, a user — still propagates.
            if any(looks_like_not_found(e) for e in exc.errors):
                return (
                    ListIssueInverseRelationsResultIssueInverseRelations.model_validate(
                        _empty_page_payload(),
                    )
                )
            raise
        if data.get("issue") is None and "issue" in data:
            return ListIssueInverseRelationsResultIssueInverseRelations.model_validate(
                _empty_page_payload(),
            )
        return ListIssueInverseRelationsResult.model_validate(
            data,
        ).issue.inverse_relations

    def iter_issue_inverse_relations(
        self,
        issue_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
    ) -> AsyncIterator[IssueContextRelationFields]:
        """Iterate every incoming issue relation, following cursors automatically."""
        validate_pagination_options(page_size, limit)

        async def fetch(
            cursor: str | None,
        ) -> ListIssueInverseRelationsResultIssueInverseRelations:
            return await self.list_issue_inverse_relations_page(
                issue_id,
                first=page_size,
                after=cursor,
                include_archived=include_archived,
            )

        return paginate(fetch, limit=limit)

    async def list_issues(self, team_id: str, first: int = 50) -> list[IssueFields]:
        """List issues for a team.

        Args:
            team_id: The Linear team ID.
            first: Maximum number of issues to return (default 50).

        Returns:
            A list of issues. Use :meth:`list_issues_page` when you need the cursor.
        """
        page = await self.list_issues_page(
            {"team": {"id": {"eq": team_id}}},
            first=first,
        )
        return page.nodes

    async def list_issues_page(
        self,
        filter: IssueFilter | dict[str, Any] | None = None,  # noqa: A002
        first: int = 50,
        after: str | None = None,
        order_by: PaginationOrderBy | None = None,
        *,
        include_archived: bool = False,
    ) -> ListIssuesResultIssues:
        """List a filtered page of issues, with cursor metadata.

        Args:
            filter: A Linear ``IssueFilter`` — either a typed
                ``gtm_linear._generated_filters.IssueFilter`` model (unknown
                keys raise ``ValidationError`` client-side) or a plain
                ``dict[str, Any]``, e.g. ``{"team": {"id": {"eq": team_id}}}``.
                Dict keys are GraphQL wire keys, passed unchanged (for
                example, ``in`` and ``nin``); Linear validates the full filter
                grammar server-side. Title, label, attachment and
                creator filters are all plain dict entries, e.g.
                ``{"title": {"containsIgnoreCase": "invoice"},
                "labels": {"some": {"name": {"eq": "inbox"}}},
                "attachments": {"some": {"url": {"eq": url}}}}``.
            first: Page size.
            after: Cursor from a previous page's ``page_info.end_cursor``.
            order_by: Sort field.
            include_archived: Whether to include archived issues.

        Returns:
            The page: ``.nodes`` and ``.page_info``.
        """
        variables = ListIssuesVariables(
            filter=_dump_issue_filter(filter),
            first=first,
            after=after,
            include_archived=include_archived,
        )
        # Linear currently returns an internal error when an optional enum is
        # explicitly sent as null. Leaving it unset omits the variable, which
        # has the intended server-side default behavior.
        if order_by is not None:
            variables.order_by = order_by

        data = await self._client.execute_async(
            LIST_ISSUES,
            dump_variables(variables),
        )
        return ListIssuesResult.model_validate(data).issues

    async def list_issue_details_page(
        self,
        filter: IssueFilter | dict[str, Any] | None = None,  # noqa: A002
        first: int = 50,
        after: str | None = None,
        order_by: PaginationOrderBy | None = None,
        *,
        include_archived: bool = False,
    ) -> ListIssueDetailsResultIssues:
        """List a page of issues with labels, attachments and lifecycle timestamps.

        Like :meth:`list_issues_page`, but each node also carries ``labels``
        (``id``, ``name``), ``attachments`` (``id``, ``url``), and
        ``created_at`` / ``completed_at`` / ``canceled_at`` / ``archived_at``,
        all in one request.

        Args:
            filter: A Linear ``IssueFilter``, as a typed
                ``gtm_linear._generated_filters.IssueFilter`` model or a plain
                ``dict[str, Any]``.
            first: Page size.
            after: Cursor from a previous page's ``page_info.end_cursor``.
            order_by: Sort field.
            include_archived: Whether to include archived issues.

        Returns:
            The page: ``.nodes`` and ``.page_info``.
        """
        variables = ListIssueDetailsVariables(
            filter=_dump_issue_filter(filter),
            first=first,
            after=after,
            include_archived=include_archived,
        )
        if order_by is not None:
            variables.order_by = DetailsOrderBy(order_by.value)

        data = await self._client.execute_async(
            LIST_ISSUE_DETAILS,
            dump_variables(variables),
        )
        return ListIssueDetailsResult.model_validate(data).issues

    def iter_issue_details(
        self,
        filter: IssueFilter | dict[str, Any] | None = None,  # noqa: A002
        *,
        page_size: int = 50,
        limit: int | None = None,
        order_by: PaginationOrderBy | None = None,
        include_archived: bool = False,
    ) -> AsyncIterator[IssueDetailFields]:
        """Iterate issues with labels, attachments and lifecycle timestamps.

        Same as :meth:`iter_issues`, but selects the extra fields described in
        :meth:`list_issue_details_page` so no per-issue follow-up is needed.
        """
        validate_pagination_options(page_size, limit)

        async def fetch(cursor: str | None) -> ListIssueDetailsResultIssues:
            return await self.list_issue_details_page(
                filter,
                first=page_size,
                after=cursor,
                order_by=order_by,
                include_archived=include_archived,
            )

        return paginate(fetch, limit=limit)

    async def list_workflow_states_page(
        self,
        team_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> ListWorkflowStatesResultWorkflowStates:
        """List a page of workflow states belonging to a team.

        Args:
            team_id: The Linear team ID.
            first: Page size.
            after: Cursor from a previous page's ``page_info.end_cursor``.
            include_archived: Whether to include archived workflow states.
            order_by: Sort field.

        Returns:
            The page: ``.nodes`` and ``.page_info``.
        """
        variables = ListWorkflowStatesVariables(
            filter={"team": {"id": {"eq": team_id}}},
            first=first,
            after=after,
            include_archived=include_archived,
        )
        # Linear rejects optional enums sent as null, so order_by stays unset
        # (and is omitted from the variables) unless the caller chose one.
        # Each generated operation owns its own PaginationOrderBy enum; the
        # public parameter uses the issues flavor, so re-wrap it here.
        if order_by is not None:
            variables.order_by = WorkflowStatesOrderBy(order_by.value)

        data = await self._client.execute_async(
            LIST_WORKFLOW_STATES,
            dump_variables(variables),
        )
        return ListWorkflowStatesResult.model_validate(data).workflow_states

    async def list_workflow_states(
        self,
        team_id: str,
        first: int = 50,
    ) -> list[WorkflowStateFields]:
        """List the first page of workflow states belonging to a team.

        Use :meth:`iter_workflow_states` to follow every page automatically.
        """
        return (await self.list_workflow_states_page(team_id, first=first)).nodes

    def iter_workflow_states(
        self,
        team_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> AsyncGenerator[WorkflowStateFields, None]:
        """Iterate every workflow state belonging to a team, following cursors.

        Args:
            team_id: The Linear team ID.
            page_size: How many states to request per round trip.
            limit: Stop after this many states. None fetches every state.
            include_archived: Whether to include archived workflow states.
            order_by: Sort field.

        Returns:
            An async iterator over the team's workflow states.
        """
        validate_pagination_options(page_size, limit)

        async def fetch(cursor: str | None) -> ListWorkflowStatesResultWorkflowStates:
            return await self.list_workflow_states_page(
                team_id,
                first=page_size,
                after=cursor,
                include_archived=include_archived,
                order_by=order_by,
            )

        return paginate(fetch, limit=limit)

    async def list_issue_labels_page(
        self,
        team_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> ListIssueLabelsResultIssueLabels:
        """List a page of issue labels usable by a team.

        Returns team-scoped and workspace-level labels, the same universe
        :meth:`find_issue_labels` resolves against.

        Args:
            team_id: The Linear team ID.
            first: Page size.
            after: Cursor from a previous page's ``page_info.end_cursor``.
            include_archived: Whether to include archived labels.
            order_by: Sort field.

        Returns:
            The page: ``.nodes`` and ``.page_info``.
        """
        variables = ListIssueLabelsVariables(
            filter={
                "or": [
                    {"team": {"id": {"eq": team_id}}},
                    {"team": {"null": True}},
                ],
            },
            first=first,
            after=after,
            include_archived=include_archived,
        )
        # Linear rejects optional enums sent as null; leave order_by unset.
        if order_by is not None:
            variables.order_by = IssueLabelsOrderBy(order_by.value)

        data = await self._client.execute_async(
            LIST_ISSUE_LABELS,
            dump_variables(variables),
        )
        return ListIssueLabelsResult.model_validate(data).issue_labels

    async def list_issue_labels(
        self,
        team_id: str,
        first: int = 50,
    ) -> list[IssueLabelRefFields]:
        """List the first page of issue labels usable by a team.

        Use :meth:`iter_issue_labels` to follow every page automatically.
        """
        return (await self.list_issue_labels_page(team_id, first=first)).nodes

    def iter_issue_labels(
        self,
        team_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> AsyncGenerator[IssueLabelRefFields, None]:
        """Iterate every issue label usable by a team, following cursors.

        Args:
            team_id: The Linear team ID.
            page_size: How many labels to request per round trip.
            limit: Stop after this many labels. None fetches every label.
            include_archived: Whether to include archived labels.
            order_by: Sort field.

        Returns:
            An async iterator over team-scoped and workspace-level labels.
        """
        validate_pagination_options(page_size, limit)

        async def fetch(cursor: str | None) -> ListIssueLabelsResultIssueLabels:
            return await self.list_issue_labels_page(
                team_id,
                first=page_size,
                after=cursor,
                include_archived=include_archived,
                order_by=order_by,
            )

        return paginate(fetch, limit=limit)

    async def get_workflow_state_by_type(
        self,
        team_id: str,
        state_type: str,
        *,
        include_archived: bool = False,
    ) -> WorkflowStateFields:
        """Return the unique state of ``state_type`` for a team.

        Common types are ``triage``, ``backlog``, ``unstarted``, ``started``,
        ``completed``, and ``canceled``. Linear exposes state types as strings, so
        this method does not restrict values to a client-side list. Types are not
        guaranteed to be unique within a team; in particular, teams may have
        multiple ``canceled`` states such as Canceled and Duplicate. This method
        searches all pages and raises :class:`LinearWorkflowStateLookupError` when
        there is no unique match.

        Raises:
            LinearWorkflowStateLookupError: No state or multiple states match.
            LinearAPIError: Linear rejects the query or the request fails.
            LinearPaginationError: The workflow-state connection stalls.
        """
        matches: list[WorkflowStateFields] = []
        states = self.iter_workflow_states(
            team_id,
            include_archived=include_archived,
        )
        async with aclosing(states):
            async for state in states:
                if state.type == state_type:
                    matches.append(state)
                    if len(matches) > 1:
                        raise LinearWorkflowStateLookupError.for_result(
                            team_id,
                            state_type,
                            multiple=True,
                        )

        if not matches:
            raise LinearWorkflowStateLookupError.for_result(
                team_id,
                state_type,
                multiple=False,
            )
        return matches[0]

    async def get_workflow_state_by_name(
        self,
        team_id: str,
        name: str,
        *,
        include_archived: bool = False,
    ) -> WorkflowStateFields:
        """Return the unique state of a team whose name matches ``name``.

        Matching is case-insensitive (``str.casefold``). All pages are searched.

        Raises:
            LinearWorkflowStateLookupError: No state or multiple states match.
            LinearAPIError: Linear rejects the query or the request fails.
            LinearPaginationError: The workflow-state connection stalls.
        """
        wanted = name.casefold()
        matches: list[WorkflowStateFields] = []
        states = self.iter_workflow_states(
            team_id,
            include_archived=include_archived,
        )
        async with aclosing(states):
            async for state in states:
                if state.name.casefold() == wanted:
                    matches.append(state)
                    if len(matches) > 1:
                        raise LinearWorkflowStateLookupError.for_result(
                            team_id,
                            name,
                            multiple=True,
                            by="name",
                        )
        if not matches:
            raise LinearWorkflowStateLookupError.for_result(
                team_id,
                name,
                multiple=False,
                by="name",
            )
        return matches[0]

    async def resolve_workflow_state(
        self,
        team_id: str,
        state_type: str,
        name: str | None = None,
        *,
        include_archived: bool = False,
    ) -> WorkflowStateFields:
        """Resolve a team's workflow state by lifecycle type and optional name.

        States are read directly from the team. When ``name`` is given and a
        state of ``state_type`` has exactly that name (case-insensitive), it
        wins. Otherwise the lookup falls back to the single state of
        ``state_type``. Ambiguity raises before any caller can mutate an issue.

        Raises:
            LinearWorkflowStateLookupError: No state, or more than one, matches.
            LinearAPIError: Linear rejects the query or the request fails.
            LinearPaginationError: The workflow-state connection stalls.
        """
        of_type: list[WorkflowStateFields] = []
        states = self.iter_workflow_states(
            team_id,
            include_archived=include_archived,
        )
        async with aclosing(states):
            async for state in states:
                if state.type == state_type:
                    of_type.append(state)
        if name is not None:
            wanted = name.casefold()
            named = [s for s in of_type if s.name.casefold() == wanted]
            if len(named) == 1:
                return named[0]
            if len(named) > 1:
                raise LinearWorkflowStateLookupError.for_result(
                    team_id,
                    name,
                    multiple=True,
                    by="name",
                )
        if len(of_type) != 1:
            raise LinearWorkflowStateLookupError.for_result(
                team_id,
                state_type,
                multiple=len(of_type) > 1,
            )
        return of_type[0]

    async def find_issues_by_attachment_url_page(
        self,
        url: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = True,
    ) -> FindIssuesByAttachmentUrlResultIssues:
        """Fetch one page of issues that have an attachment with exactly ``url``.

        Each issue's ``attachments.nodes`` is narrowed to the attachments whose
        ``url`` equals ``url``, so ``metadata`` is the matching attachment's.

        Caveat: the nested ``attachments`` connection uses Linear's default
        page size (50) and is not filtered server-side. An issue with more than
        50 attachments can match yet return an empty ``attachments.nodes``.
        """
        data = await self._client.execute_async(
            FIND_ISSUES_BY_ATTACHMENT_URL,
            dump_variables(
                FindIssuesByAttachmentUrlVariables(
                    filter={"attachments": {"some": {"url": {"eq": url}}}},
                    first=first,
                    after=after,
                    include_archived=include_archived,
                ),
            ),
        )
        page = FindIssuesByAttachmentUrlResult.model_validate(data).issues
        for issue in page.nodes:
            issue.attachments.nodes = [
                a for a in issue.attachments.nodes if a.url == url
            ]
        return page

    def iter_issues_by_attachment_url(
        self,
        url: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = True,
    ) -> AsyncGenerator[AttachmentLookupIssueFields, None]:
        """Iterate every issue with an attachment whose URL equals ``url``."""
        validate_pagination_options(page_size, limit)

        async def fetch(cursor: str | None) -> FindIssuesByAttachmentUrlResultIssues:
            return await self.find_issues_by_attachment_url_page(
                url,
                first=page_size,
                after=cursor,
                include_archived=include_archived,
            )

        return paginate(fetch, limit=limit)

    async def find_issues_by_attachment_url(
        self,
        url: str,
        *,
        include_archived: bool = True,
    ) -> list[AttachmentLookupIssueFields]:
        """Return every issue that has an attachment with exactly ``url``.

        Archived issues are included by default because this is typically an
        idempotency check. Each result carries ``created_at``, ``state.type``,
        and the matching attachment's ``metadata``.
        """
        issues = self.iter_issues_by_attachment_url(
            url,
            include_archived=include_archived,
        )
        async with aclosing(issues):
            return [issue async for issue in issues]

    async def get_project_by_name(
        self,
        name: str,
        team_id: str | None = None,
    ) -> ProjectRefFields | None:
        """Fetch a project by name (case-insensitive).

        Args:
            name: Project name.
            team_id: When given, only projects accessible to this team match.

        Returns:
            The project, or None if none matches. Project names are not unique;
            when several match, Linear's first result is returned.
        """
        project_filter: dict[str, Any] = {"name": {"eqIgnoreCase": name}}
        if team_id is not None:
            project_filter["accessibleTeams"] = {"id": {"eq": team_id}}
        data = await self._client.execute_async(
            RESOLVE_PROJECT,
            dump_variables(
                CliResolveProjectVariables(
                    filter=project_filter,
                ),
            ),
        )
        nodes = CliResolveProjectResult.model_validate(data).projects.nodes
        return nodes[0] if nodes else None

    async def find_user(self, query: str) -> list[UserLookupFields]:
        """Find users whose name, display name, or email equals ``query``.

        Matching is case-insensitive and ORs the three fields. Names are not
        unique, so a list (at most 10) is returned for the caller to
        disambiguate.
        """
        data = await self._client.execute_async(
            RESOLVE_USER,
            dump_variables(
                CliResolveUserVariables(
                    filter={
                        "or": [
                            {"name": {"eqIgnoreCase": query}},
                            {"displayName": {"eqIgnoreCase": query}},
                            {"email": {"eqIgnoreCase": query}},
                        ],
                    },
                ),
            ),
        )
        return CliResolveUserResult.model_validate(data).users.nodes

    async def find_issue_labels(
        self,
        team_id: str,
        names: list[str],
    ) -> dict[str, list[IssueLabelRefFields]]:
        """Resolve label names for a team without creating anything.

        Considers labels scoped to ``team_id`` and workspace-level labels,
        matching case-insensitively.

        Returns:
            A mapping from each requested name to its matching labels. A name
            with no match maps to an empty list; more than one entry means the
            name is ambiguous.
        """
        result: dict[str, list[IssueLabelRefFields]] = {n: [] for n in names}
        if not names:
            return result
        folded: dict[str, list[str]] = {}
        for n in names:
            folded.setdefault(n.casefold(), []).append(n)

        async def fetch(cursor: str | None) -> CliResolveLabelResultIssueLabels:
            data = await self._client.execute_async(
                RESOLVE_LABEL,
                dump_variables(
                    CliResolveLabelVariables(
                        filter={
                            "and": [
                                {"or": [{"name": {"eqIgnoreCase": n}} for n in names]},
                                {
                                    "or": [
                                        {"team": {"id": {"eq": team_id}}},
                                        {"team": {"null": True}},
                                    ],
                                },
                            ],
                        },
                        after=cursor,
                        first=50,
                    ),
                ),
            )
            return CliResolveLabelResult.model_validate(data).issue_labels

        labels = paginate(fetch)
        async with aclosing(labels):
            async for label in labels:
                for requested in folded.get(label.name.casefold(), []):
                    result[requested].append(label)
        return result

    async def get_team(self, team_id: str) -> TeamFields | None:
        """Fetch a single team by ID.

        Args:
            team_id: The Linear team ID.

        Returns:
            The team, or None if it does not exist.
        """
        try:
            data = await self._client.execute_async(
                GET_TEAM,
                dump_variables(GetTeamVariables(id=team_id)),
            )
        except LinearGraphQLError as exc:
            if any(looks_like_not_found(e, "team") for e in exc.errors):
                return None
            raise
        if not data.get("team"):
            return None
        return GetTeamResult.model_validate(data).team

    async def get_team_by_key(self, key: str) -> TeamFields | None:
        """Fetch a single team by its human-readable key, such as ``ENG``.

        Args:
            key: The team key.

        Returns:
            The team, or None if no team has that key.
        """
        data = await self._client.execute_async(
            GET_TEAM_BY_KEY,
            dump_variables(GetTeamByKeyVariables(key=key)),
        )
        nodes = GetTeamByKeyResult.model_validate(data).teams.nodes
        return nodes[0] if nodes else None

    async def search_issues(
        self,
        term: str,
        first: int = 50,
        after: str | None = None,
        *,
        filter: IssueFilter | dict[str, Any] | None = None,  # noqa: A002
    ) -> SearchIssuesResultSearchIssues:
        """Full-text search for issues.

        Args:
            term: The search term.
            first: Page size.
            after: Cursor from a previous page's ``page_info.end_cursor``.
            filter: A Linear ``IssueFilter``, as a typed
                ``gtm_linear._generated_filters.IssueFilter`` model or a plain
                ``dict[str, Any]``, e.g. ``{"team": {"key": {"eq": "ENG"}}}``;
                results outside it are never returned.

        Returns:
            The page: ``.nodes`` and ``.page_info``.

        Note:
            Linear returns ``IssueSearchResult``, a distinct type from ``Issue``,
            so nodes are :class:`IssueSearchResultFields`.
        """
        data = await self._client.execute_async(
            SEARCH_ISSUES,
            dump_variables(
                SearchIssuesVariables(
                    term=term,
                    first=first,
                    after=after,
                    filter=_dump_issue_filter(filter),
                ),
            ),
        )
        return SearchIssuesResult.model_validate(data).search_issues

    async def get_user(self, user_id: str) -> UserFields | None:
        """Fetch a single user by ID.

        Args:
            user_id: The Linear user ID.

        Returns:
            The user, or None if they do not exist.
        """
        try:
            data = await self._client.execute_async(
                GET_USER,
                dump_variables(GetUserVariables(id=user_id)),
            )
        except LinearGraphQLError as exc:
            if any(looks_like_not_found(e, "user") for e in exc.errors):
                return None
            raise
        if not data.get("user"):
            return None
        return GetUserResult.model_validate(data).user

    async def get_viewer(self) -> UserFields:
        """Fetch the user the API key authenticates as.

        Returns:
            The authenticated user. Useful as a credential check.
        """
        data = await self._client.execute_async(GET_VIEWER)
        return GetViewerResult.model_validate(data).viewer

    def iter_issues(
        self,
        filter: IssueFilter | dict[str, Any] | None = None,  # noqa: A002
        *,
        page_size: int = 50,
        limit: int | None = None,
        order_by: PaginationOrderBy | None = None,
        include_archived: bool = False,
    ) -> AsyncIterator[IssueFields]:
        """Iterate every issue matching a filter, following cursors automatically.

        Args:
            filter: A Linear ``IssueFilter``, as a typed
                ``gtm_linear._generated_filters.IssueFilter`` model or a plain
                ``dict[str, Any]`` mapping.
            page_size: How many issues to request per round trip.
            limit: Stop after this many issues. None fetches everything.
            order_by: Sort field.
            include_archived: Whether to include archived issues.

        Returns:
            An async iterator over issues.

        Example:
            >>> async for issue in queries.iter_issues({"team": {"id": {"eq": tid}}}):
            ...     print(issue.identifier)
        """
        validate_pagination_options(page_size, limit)

        async def fetch(cursor: str | None) -> ListIssuesResultIssues:
            return await self.list_issues_page(
                filter,
                first=page_size,
                after=cursor,
                order_by=order_by,
                include_archived=include_archived,
            )

        return paginate(fetch, limit=limit)

    def iter_team_issues(
        self,
        team_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
    ) -> AsyncIterator[IssueFields]:
        """Iterate every issue on a team.

        Args:
            team_id: The Linear team ID.
            page_size: How many issues to request per round trip.
            limit: Stop after this many issues.

        Returns:
            An async iterator over the team's issues.
        """
        return self.iter_issues(
            {"team": {"id": {"eq": team_id}}},
            page_size=page_size,
            limit=limit,
        )

    def iter_search_issues(
        self,
        term: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        filter: IssueFilter | dict[str, Any] | None = None,  # noqa: A002
    ) -> AsyncIterator[IssueSearchResultFields]:
        """Iterate every search hit, following cursors automatically.

        Args:
            term: The search term.
            page_size: How many results to request per round trip.
            limit: Stop after this many results.
            filter: A Linear ``IssueFilter``, as a typed
                ``gtm_linear._generated_filters.IssueFilter`` model or a plain
                ``dict[str, Any]``.

        Returns:
            An async iterator over search results.
        """
        validate_pagination_options(page_size, limit)

        async def fetch(cursor: str | None) -> SearchIssuesResultSearchIssues:
            return await self.search_issues(
                term,
                first=page_size,
                after=cursor,
                filter=filter,
            )

        return paginate(fetch, limit=limit)


__all__ = [
    "IssueSearchResultFields",
    "LinearQueries",
    "PaginationOrderBy",
    "WorkflowStateFields",
]
