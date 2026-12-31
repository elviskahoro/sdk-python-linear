"""CLI-friendly workflow facade over the typed Linear query and mutation APIs."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from typing import TYPE_CHECKING, Self, TypeVar

from ._generated.ListIssues import PaginationOrderBy
from ._generated_filters import (
    IDComparator,
    IssueFilter,
    StringComparator,
    TeamFilter,
    WorkflowStateFilter,
)
from .client import DEFAULT_TIMEOUT, LinearClient
from .mutations import LinearMutations, StoragePut
from .queries import LinearQueries

if TYPE_CHECKING:
    from pydantic import SecretStr

    from ._generated.CreateAttachment import AttachmentCreateInput
    from ._generated.CreateIssue import IssueCreateInput
    from ._generated.CreateIssueRelation import IssueRelationCreateInput
    from ._generated.CreateProject import ProjectCreateInput
    from ._generated.ListComments import ListCommentsResultComments
    from ._generated.ListIssueComments import ListIssueCommentsResultIssueComments
    from ._generated.ListIssueDetails import ListIssueDetailsResultIssues
    from ._generated.ListIssueLabels import ListIssueLabelsResultIssueLabels
    from ._generated.ListIssues import ListIssuesResultIssues
    from ._generated.ListWorkflowStates import ListWorkflowStatesResultWorkflowStates
    from ._generated.SearchIssues import SearchIssuesResultSearchIssues
    from ._generated.UpdateIssue import IssueUpdateInput
    from ._generated.UpdateIssueLabel import IssueLabelUpdateInput
    from ._generated.fragments import (
        AttachmentFields,
        AttachmentLookupIssueFields,
        CommentFields,
        CommentWithIssueFields,
        IssueDetailFields,
        IssueFields,
        IssueLabelRefFields,
        IssueRelationFields,
        IssueSearchResultFields,
        IssueStateLabelsFields,
        ProjectFields,
        ProjectRefFields,
        ReviewFields,
        TeamFields,
        UserFields,
        UserLookupFields,
        WorkflowStateFields,
    )
    from ._generated_filters import CommentFilter


T = TypeVar("T")

# Identity-decorator TypeVar for _sync_doc: binding to the wrapper's own type
# is what keeps the sync method's real signature visible to type checkers.
_F = TypeVar("_F", bound=Callable[..., object])


def _sync_doc(source: Callable[..., object]) -> Callable[[_F], _F]:
    """Copy the async source method's docstring onto a sync wrapper.

    ``functools.wraps(source)`` looks like the obvious tool here, but it also
    sets ``__wrapped__`` — and pyright then resolves every call through the
    source's *unbound* signature, so the instance never satisfies ``self`` and
    each correct ``workflow.<method>(...)`` call is flagged "Argument missing
    for parameter ..." (six such false ``reportCallIssue`` findings landed on
    gtm-sdk's main; see elviskahoro/gtm-sdk#848). Copying only ``__doc__``
    keeps ``help()`` output identical while the wrapper keeps its own — bound
    and correct — signature. It also stops ``wraps`` from stamping the source's
    ``__qualname__`` over the wrapper's, which misattributed the workflow
    methods to ``LinearQueries``/``LinearMutations`` in tracebacks.
    """

    def decorate(wrapper: _F) -> _F:
        wrapper.__doc__ = source.__doc__
        return wrapper

    return decorate


class LinearWorkflow:
    """A single injected-key facade for Linear CLI and automation workflows.

    The facade owns one :class:`LinearClient` and exposes the SDK's typed read and
    write operations as paired asynchronous and synchronous methods. The
    constructor takes the API key itself — not a :class:`LinearClient`, unlike
    :class:`LinearQueries` / :class:`LinearMutations`, which borrow one;
    passing a client raises :class:`TypeError` at construction rather than
    crashing the first request inside httpx. Use it as a context manager when
    a workflow makes more than one call::

        with LinearWorkflow("lin_api_...") as linear:
            team = linear.get_team_by_key("ENG")
            assert team is not None
            issue = linear.create_issue(
                IssueCreateInput(title="Triage", team_id=team.id)
            )

    The ``*_async`` methods are for async applications and should normally be used
    under ``async with``. Synchronous methods use :func:`asyncio.run`, so Python
    raises its usual ``RuntimeError`` if they are called from an active event loop.

    Note: Chaining multiple synchronous calls inside a single ``with`` block does not
    pool HTTP connections because each call spins up its own temporary event loop and
    ``httpx.AsyncClient``. For performance-sensitive workflows making many calls, use
    the ``*_async`` methods.
    """

    def __init__(
        self,
        api_key: str | SecretStr,
        *,
        base_url: str | None = None,
        timeout: float | None = DEFAULT_TIMEOUT,
    ) -> None:
        """Build the facade from the same inputs :class:`LinearClient` takes."""
        self._client = LinearClient(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
        )
        self._queries = LinearQueries(self._client)
        self._mutations = LinearMutations(self._client)

    @property
    def client(self) -> LinearClient:
        """The owned client for callers needing the raw GraphQL escape hatch."""
        return self._client

    async def get_issue_async(self, issue_id: str) -> IssueFields | None:
        return await self._queries.get_issue(issue_id)

    @_sync_doc(LinearQueries.get_issue)
    def get_issue(self, issue_id: str) -> IssueFields | None:
        return self._run(self.get_issue_async(issue_id))

    async def get_issue_state_and_labels_async(
        self,
        issue_id: str,
    ) -> IssueStateLabelsFields | None:
        return await self._queries.get_issue_state_and_labels(issue_id)

    @_sync_doc(LinearQueries.get_issue_state_and_labels)
    def get_issue_state_and_labels(
        self,
        issue_id: str,
    ) -> IssueStateLabelsFields | None:
        return self._run(self.get_issue_state_and_labels_async(issue_id))

    async def get_comment_async(self, comment_id: str) -> CommentWithIssueFields | None:
        return await self._queries.get_comment(comment_id)

    @_sync_doc(LinearQueries.get_comment)
    def get_comment(self, comment_id: str) -> CommentWithIssueFields | None:
        return self._run(self.get_comment_async(comment_id))

    async def get_review_async(self, review_id: str) -> ReviewFields | None:
        return await self._queries.get_review(review_id)

    @_sync_doc(LinearQueries.get_review)
    def get_review(self, review_id: str) -> ReviewFields | None:
        return self._run(self.get_review_async(review_id))

    async def list_issues_async(
        self,
        team_id: str,
        first: int = 50,
    ) -> list[IssueFields]:
        return await self._queries.list_issues(team_id, first)

    @_sync_doc(LinearQueries.list_issues)
    def list_issues(self, team_id: str, first: int = 50) -> list[IssueFields]:
        return self._run(self.list_issues_async(team_id, first))

    async def list_workflow_states_page_async(
        self,
        team_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> ListWorkflowStatesResultWorkflowStates:
        return await self._queries.list_workflow_states_page(
            team_id,
            first=first,
            after=after,
            include_archived=include_archived,
            order_by=order_by,
        )

    @_sync_doc(LinearQueries.list_workflow_states_page)
    def list_workflow_states_page(
        self,
        team_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> ListWorkflowStatesResultWorkflowStates:
        return self._run(
            self.list_workflow_states_page_async(
                team_id,
                first=first,
                after=after,
                include_archived=include_archived,
                order_by=order_by,
            ),
        )

    async def list_workflow_states_async(
        self,
        team_id: str,
        first: int = 50,
    ) -> list[WorkflowStateFields]:
        return await self._queries.list_workflow_states(team_id, first=first)

    @_sync_doc(LinearQueries.list_workflow_states)
    def list_workflow_states(
        self,
        team_id: str,
        first: int = 50,
    ) -> list[WorkflowStateFields]:
        return self._run(self.list_workflow_states_async(team_id, first=first))

    def iter_workflow_states_async(
        self,
        team_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> AsyncIterator[WorkflowStateFields]:
        return self._queries.iter_workflow_states(
            team_id,
            page_size=page_size,
            limit=limit,
            include_archived=include_archived,
            order_by=order_by,
        )

    def iter_workflow_states(
        self,
        team_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> Iterator[WorkflowStateFields]:
        """Sync iterator over all states; materializes every page before yielding."""
        async_iterator = self.iter_workflow_states_async(
            team_id,
            page_size=page_size,
            limit=limit,
            include_archived=include_archived,
            order_by=order_by,
        )
        return iter(self._run(self._collect(async_iterator)))

    async def list_issue_labels_page_async(
        self,
        team_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> ListIssueLabelsResultIssueLabels:
        return await self._queries.list_issue_labels_page(
            team_id,
            first=first,
            after=after,
            include_archived=include_archived,
            order_by=order_by,
        )

    @_sync_doc(LinearQueries.list_issue_labels_page)
    def list_issue_labels_page(
        self,
        team_id: str,
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> ListIssueLabelsResultIssueLabels:
        return self._run(
            self.list_issue_labels_page_async(
                team_id,
                first=first,
                after=after,
                include_archived=include_archived,
                order_by=order_by,
            ),
        )

    async def list_issue_labels_async(
        self,
        team_id: str,
        first: int = 50,
    ) -> list[IssueLabelRefFields]:
        return await self._queries.list_issue_labels(team_id, first=first)

    @_sync_doc(LinearQueries.list_issue_labels)
    def list_issue_labels(
        self,
        team_id: str,
        first: int = 50,
    ) -> list[IssueLabelRefFields]:
        return self._run(self.list_issue_labels_async(team_id, first=first))

    def iter_issue_labels_async(
        self,
        team_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> AsyncIterator[IssueLabelRefFields]:
        return self._queries.iter_issue_labels(
            team_id,
            page_size=page_size,
            limit=limit,
            include_archived=include_archived,
            order_by=order_by,
        )

    def iter_issue_labels(
        self,
        team_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
        order_by: PaginationOrderBy | None = None,
    ) -> Iterator[IssueLabelRefFields]:
        """Sync iterator over all labels; materializes every page before yielding."""
        async_iterator = self.iter_issue_labels_async(
            team_id,
            page_size=page_size,
            limit=limit,
            include_archived=include_archived,
            order_by=order_by,
        )
        return iter(self._run(self._collect(async_iterator)))

    async def get_workflow_state_by_type_async(
        self,
        team_id: str,
        state_type: str,
        *,
        include_archived: bool = False,
    ) -> WorkflowStateFields:
        return await self._queries.get_workflow_state_by_type(
            team_id,
            state_type,
            include_archived=include_archived,
        )

    @_sync_doc(LinearQueries.get_workflow_state_by_type)
    def get_workflow_state_by_type(
        self,
        team_id: str,
        state_type: str,
        *,
        include_archived: bool = False,
    ) -> WorkflowStateFields:
        return self._run(
            self.get_workflow_state_by_type_async(
                team_id,
                state_type,
                include_archived=include_archived,
            ),
        )

    async def get_workflow_state_by_name_async(
        self,
        team_id: str,
        name: str,
        *,
        include_archived: bool = False,
    ) -> WorkflowStateFields:
        return await self._queries.get_workflow_state_by_name(
            team_id,
            name,
            include_archived=include_archived,
        )

    @_sync_doc(LinearQueries.get_workflow_state_by_name)
    def get_workflow_state_by_name(
        self,
        team_id: str,
        name: str,
        *,
        include_archived: bool = False,
    ) -> WorkflowStateFields:
        return self._run(
            self.get_workflow_state_by_name_async(
                team_id,
                name,
                include_archived=include_archived,
            ),
        )

    async def resolve_workflow_state_async(
        self,
        team_id: str,
        state_type: str,
        name: str | None = None,
        *,
        include_archived: bool = False,
    ) -> WorkflowStateFields:
        return await self._queries.resolve_workflow_state(
            team_id,
            state_type,
            name,
            include_archived=include_archived,
        )

    @_sync_doc(LinearQueries.resolve_workflow_state)
    def resolve_workflow_state(
        self,
        team_id: str,
        state_type: str,
        name: str | None = None,
        *,
        include_archived: bool = False,
    ) -> WorkflowStateFields:
        return self._run(
            self.resolve_workflow_state_async(
                team_id,
                state_type,
                name,
                include_archived=include_archived,
            ),
        )

    async def find_issues_by_attachment_url_async(
        self,
        url: str,
        *,
        include_archived: bool = True,
    ) -> list[AttachmentLookupIssueFields]:
        return await self._queries.find_issues_by_attachment_url(
            url,
            include_archived=include_archived,
        )

    @_sync_doc(LinearQueries.find_issues_by_attachment_url)
    def find_issues_by_attachment_url(
        self,
        url: str,
        *,
        include_archived: bool = True,
    ) -> list[AttachmentLookupIssueFields]:
        return self._run(
            self.find_issues_by_attachment_url_async(
                url,
                include_archived=include_archived,
            ),
        )

    def iter_issues_by_attachment_url_async(
        self,
        url: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = True,
    ) -> AsyncIterator[AttachmentLookupIssueFields]:
        return self._queries.iter_issues_by_attachment_url(
            url,
            page_size=page_size,
            limit=limit,
            include_archived=include_archived,
        )

    def iter_issues_by_attachment_url(
        self,
        url: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = True,
    ) -> Iterator[AttachmentLookupIssueFields]:
        """Sync wrapper that materializes every page before yielding."""
        async_iterator = self.iter_issues_by_attachment_url_async(
            url,
            page_size=page_size,
            limit=limit,
            include_archived=include_archived,
        )
        return iter(self._run(self._collect(async_iterator)))

    async def get_project_by_name_async(
        self,
        name: str,
        team_id: str | None = None,
    ) -> ProjectRefFields | None:
        return await self._queries.get_project_by_name(name, team_id)

    @_sync_doc(LinearQueries.get_project_by_name)
    def get_project_by_name(
        self,
        name: str,
        team_id: str | None = None,
    ) -> ProjectRefFields | None:
        return self._run(self.get_project_by_name_async(name, team_id))

    async def find_user_async(self, query: str) -> list[UserLookupFields]:
        return await self._queries.find_user(query)

    @_sync_doc(LinearQueries.find_user)
    def find_user(self, query: str) -> list[UserLookupFields]:
        return self._run(self.find_user_async(query))

    async def find_issue_labels_async(
        self,
        team_id: str,
        names: list[str],
    ) -> dict[str, list[IssueLabelRefFields]]:
        return await self._queries.find_issue_labels(team_id, names)

    @_sync_doc(LinearQueries.find_issue_labels)
    def find_issue_labels(
        self,
        team_id: str,
        names: list[str],
    ) -> dict[str, list[IssueLabelRefFields]]:
        return self._run(self.find_issue_labels_async(team_id, names))

    async def list_issues_page_async(
        self,
        filter: IssueFilter | None = None,  # noqa: A002
        first: int = 50,
        after: str | None = None,
        order_by: PaginationOrderBy | None = None,
        *,
        include_archived: bool = False,
    ) -> ListIssuesResultIssues:
        return await self._queries.list_issues_page(
            filter,
            first,
            after,
            order_by,
            include_archived=include_archived,
        )

    async def list_comments_page_async(
        self,
        filter: CommentFilter | None = None,  # noqa: A002
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
    ) -> ListCommentsResultComments:
        return await self._queries.list_comments_page(
            filter,
            first,
            after,
            include_archived=include_archived,
        )

    @_sync_doc(LinearQueries.list_comments_page)
    def list_comments_page(
        self,
        filter: CommentFilter | None = None,  # noqa: A002
        first: int = 50,
        after: str | None = None,
        *,
        include_archived: bool = False,
    ) -> ListCommentsResultComments:
        return self._run(
            self.list_comments_page_async(
                filter,
                first,
                after,
                include_archived=include_archived,
            ),
        )

    def iter_comments_async(
        self,
        filter: CommentFilter | None = None,  # noqa: A002
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
    ) -> AsyncIterator[CommentWithIssueFields]:
        return self._queries.iter_comments(
            filter,
            page_size=page_size,
            limit=limit,
            include_archived=include_archived,
        )

    def iter_comments(
        self,
        filter: CommentFilter | None = None,  # noqa: A002
        *,
        page_size: int = 50,
        limit: int | None = None,
        include_archived: bool = False,
    ) -> Iterator[CommentWithIssueFields]:
        """Sync wrapper that materializes every page before yielding."""
        async_iterator = self.iter_comments_async(
            filter,
            page_size=page_size,
            limit=limit,
            include_archived=include_archived,
        )
        return iter(self._run(self._collect(async_iterator)))

    async def list_issue_comments_page_async(
        self,
        issue_id: str,
        first: int = 50,
        after: str | None = None,
        filter: CommentFilter | None = None,  # noqa: A002
    ) -> ListIssueCommentsResultIssueComments:
        return await self._queries.list_issue_comments_page(
            issue_id,
            first=first,
            after=after,
            filter=filter,
        )

    @_sync_doc(LinearQueries.list_issues_page)
    def list_issues_page(
        self,
        filter: IssueFilter | None = None,  # noqa: A002
        first: int = 50,
        after: str | None = None,
        order_by: PaginationOrderBy | None = None,
        *,
        include_archived: bool = False,
    ) -> ListIssuesResultIssues:
        return self._run(
            self.list_issues_page_async(
                filter,
                first,
                after,
                order_by,
                include_archived=include_archived,
            ),
        )

    async def list_open_team_issues_async(
        self,
        team_id: str,
        *,
        first: int = 100,
    ) -> list[IssueFields]:
        """List a team's unfinished issues, newest updated first."""
        page = await self.list_issues_page_async(
            IssueFilter(
                team=TeamFilter(id=IDComparator(eq=team_id)),
                state=WorkflowStateFilter(
                    type=StringComparator(nin=["completed", "canceled"]),
                ),
            ),
            first=first,
            order_by=PaginationOrderBy.updatedAt,
        )
        return list(page.nodes)

    def list_open_team_issues(
        self,
        team_id: str,
        *,
        first: int = 100,
    ) -> list[IssueFields]:
        """List a team's unfinished issues, newest updated first."""
        return self._run(self.list_open_team_issues_async(team_id, first=first))

    async def get_team_async(self, team_id: str) -> TeamFields | None:
        return await self._queries.get_team(team_id)

    @_sync_doc(LinearQueries.get_team)
    def get_team(self, team_id: str) -> TeamFields | None:
        return self._run(self.get_team_async(team_id))

    async def get_team_by_key_async(self, key: str) -> TeamFields | None:
        return await self._queries.get_team_by_key(key)

    @_sync_doc(LinearQueries.get_team_by_key)
    def get_team_by_key(self, key: str) -> TeamFields | None:
        return self._run(self.get_team_by_key_async(key))

    async def search_issues_async(
        self,
        term: str,
        first: int = 50,
        after: str | None = None,
        *,
        filter: IssueFilter | None = None,  # noqa: A002
    ) -> SearchIssuesResultSearchIssues:
        return await self._queries.search_issues(term, first, after, filter=filter)

    @_sync_doc(LinearQueries.search_issues)
    def search_issues(
        self,
        term: str,
        first: int = 50,
        after: str | None = None,
        *,
        filter: IssueFilter | None = None,  # noqa: A002
    ) -> SearchIssuesResultSearchIssues:
        return self._run(self.search_issues_async(term, first, after, filter=filter))

    async def get_user_async(self, user_id: str) -> UserFields | None:
        return await self._queries.get_user(user_id)

    @_sync_doc(LinearQueries.get_user)
    def get_user(self, user_id: str) -> UserFields | None:
        return self._run(self.get_user_async(user_id))

    async def get_viewer_async(self) -> UserFields:
        return await self._queries.get_viewer()

    @_sync_doc(LinearQueries.get_viewer)
    def get_viewer(self) -> UserFields:
        return self._run(self.get_viewer_async())

    def iter_issues_async(
        self,
        filter: IssueFilter | None = None,  # noqa: A002
        *,
        page_size: int = 50,
        limit: int | None = None,
        order_by: PaginationOrderBy | None = None,
        include_archived: bool = False,
    ) -> AsyncIterator[IssueFields]:
        return self._queries.iter_issues(
            filter,
            page_size=page_size,
            limit=limit,
            order_by=order_by,
            include_archived=include_archived,
        )

    def iter_issues(
        self,
        filter: IssueFilter | None = None,  # noqa: A002
        *,
        page_size: int = 50,
        limit: int | None = None,
        order_by: PaginationOrderBy | None = None,
        include_archived: bool = False,
    ) -> Iterator[IssueFields]:
        """Sync wrapper that materializes every page before yielding.

        Unlike :meth:`iter_issues_async`, ``next(...)`` blocks until
        :func:`asyncio.run` has followed every cursor through ``paginate`` and
        held the full result set in memory. Prefer the async iterator for large
        teams.
        """
        async_iterator = self.iter_issues_async(
            filter,
            page_size=page_size,
            limit=limit,
            order_by=order_by,
            include_archived=include_archived,
        )
        return iter(self._run(self._collect(async_iterator)))

    async def list_issue_details_page_async(
        self,
        filter: IssueFilter | None = None,  # noqa: A002
        first: int = 50,
        after: str | None = None,
        order_by: PaginationOrderBy | None = None,
        *,
        include_archived: bool = False,
    ) -> ListIssueDetailsResultIssues:
        return await self._queries.list_issue_details_page(
            filter,
            first,
            after,
            order_by,
            include_archived=include_archived,
        )

    @_sync_doc(LinearQueries.list_issue_details_page)
    def list_issue_details_page(
        self,
        filter: IssueFilter | None = None,  # noqa: A002
        first: int = 50,
        after: str | None = None,
        order_by: PaginationOrderBy | None = None,
        *,
        include_archived: bool = False,
    ) -> ListIssueDetailsResultIssues:
        return self._run(
            self.list_issue_details_page_async(
                filter,
                first,
                after,
                order_by,
                include_archived=include_archived,
            ),
        )

    def iter_issue_details_async(
        self,
        filter: IssueFilter | None = None,  # noqa: A002
        *,
        page_size: int = 50,
        limit: int | None = None,
        order_by: PaginationOrderBy | None = None,
        include_archived: bool = False,
    ) -> AsyncIterator[IssueDetailFields]:
        return self._queries.iter_issue_details(
            filter,
            page_size=page_size,
            limit=limit,
            order_by=order_by,
            include_archived=include_archived,
        )

    def iter_issue_details(
        self,
        filter: IssueFilter | None = None,  # noqa: A002
        *,
        page_size: int = 50,
        limit: int | None = None,
        order_by: PaginationOrderBy | None = None,
        include_archived: bool = False,
    ) -> Iterator[IssueDetailFields]:
        """Sync wrapper that materializes every page before yielding.

        See :meth:`iter_issues` for the materialization caveat.
        """
        async_iterator = self.iter_issue_details_async(
            filter,
            page_size=page_size,
            limit=limit,
            order_by=order_by,
            include_archived=include_archived,
        )
        return iter(self._run(self._collect(async_iterator)))

    def iter_team_issues_async(
        self,
        team_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
    ) -> AsyncIterator[IssueFields]:
        return self._queries.iter_team_issues(team_id, page_size=page_size, limit=limit)

    def iter_team_issues(
        self,
        team_id: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
    ) -> Iterator[IssueFields]:
        """Sync team-issue iterator. See :meth:`iter_issues` for the materialization caveat."""
        return self.iter_issues(
            IssueFilter(team=TeamFilter(id=IDComparator(eq=team_id))),
            page_size=page_size,
            limit=limit,
        )

    def iter_search_issues_async(
        self,
        term: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        filter: IssueFilter | None = None,  # noqa: A002
    ) -> AsyncIterator[IssueSearchResultFields]:
        return self._queries.iter_search_issues(
            term,
            page_size=page_size,
            limit=limit,
            filter=filter,
        )

    def iter_search_issues(
        self,
        term: str,
        *,
        page_size: int = 50,
        limit: int | None = None,
        filter: IssueFilter | None = None,  # noqa: A002
    ) -> Iterator[IssueSearchResultFields]:
        """Sync search wrapper that materializes every page before yielding.

        Unlike :meth:`iter_search_issues_async`, ``next(...)`` blocks until
        :func:`asyncio.run` has followed every cursor through ``paginate`` and
        held the full result set in memory. Prefer the async iterator for large
        result sets.
        """
        async_iterator = self.iter_search_issues_async(
            term,
            page_size=page_size,
            limit=limit,
            filter=filter,
        )
        return iter(self._run(self._collect(async_iterator)))

    async def create_issue_async(self, input_: IssueCreateInput) -> IssueFields:
        return await self._mutations.create_issue(input_)

    @_sync_doc(LinearMutations.create_issue)
    def create_issue(self, input_: IssueCreateInput) -> IssueFields:
        return self._run(self.create_issue_async(input_))

    async def batch_create_issues_async(
        self,
        issues: list[IssueCreateInput],
    ) -> list[IssueFields]:
        return await self._mutations.batch_create_issues(issues)

    @_sync_doc(LinearMutations.batch_create_issues)
    def batch_create_issues(self, issues: list[IssueCreateInput]) -> list[IssueFields]:
        return self._run(self.batch_create_issues_async(issues))

    async def update_issue_async(
        self,
        issue_id: str,
        update: IssueUpdateInput,
    ) -> IssueFields:
        return await self._mutations.update_issue(issue_id, update)

    @_sync_doc(LinearMutations.update_issue)
    def update_issue(self, issue_id: str, update: IssueUpdateInput) -> IssueFields:
        return self._run(self.update_issue_async(issue_id, update))

    async def add_issue_label_async(self, issue_id: str, label_id: str) -> IssueFields:
        return await self._mutations.add_issue_label(issue_id, label_id)

    @_sync_doc(LinearMutations.add_issue_label)
    def add_issue_label(self, issue_id: str, label_id: str) -> IssueFields:
        return self._run(self.add_issue_label_async(issue_id, label_id))

    async def remove_issue_label_async(
        self,
        issue_id: str,
        label_id: str,
    ) -> IssueFields:
        return await self._mutations.remove_issue_label(issue_id, label_id)

    @_sync_doc(LinearMutations.remove_issue_label)
    def remove_issue_label(self, issue_id: str, label_id: str) -> IssueFields:
        return self._run(self.remove_issue_label_async(issue_id, label_id))

    async def delete_attachment_async(self, attachment_id: str) -> bool:
        return await self._mutations.delete_attachment(attachment_id)

    @_sync_doc(LinearMutations.delete_attachment)
    def delete_attachment(self, attachment_id: str) -> bool:
        return self._run(self.delete_attachment_async(attachment_id))

    async def delete_issue_async(
        self,
        issue_id: str,
        *,
        permanently_delete: bool | None = None,
    ) -> bool:
        return await self._mutations.delete_issue(
            issue_id,
            permanently_delete=permanently_delete,
        )

    @_sync_doc(LinearMutations.delete_issue)
    def delete_issue(
        self,
        issue_id: str,
        *,
        permanently_delete: bool | None = None,
    ) -> bool:
        return self._run(
            self.delete_issue_async(issue_id, permanently_delete=permanently_delete),
        )

    async def archive_issue_async(self, issue_id: str) -> bool:
        return await self._mutations.archive_issue(issue_id)

    @_sync_doc(LinearMutations.archive_issue)
    def archive_issue(self, issue_id: str) -> bool:
        return self._run(self.archive_issue_async(issue_id))

    async def unarchive_issue_async(self, issue_id: str) -> bool:
        return await self._mutations.unarchive_issue(issue_id)

    @_sync_doc(LinearMutations.unarchive_issue)
    def unarchive_issue(self, issue_id: str) -> bool:
        return self._run(self.unarchive_issue_async(issue_id))

    async def create_project_async(self, input_: ProjectCreateInput) -> ProjectFields:
        return await self._mutations.create_project(input_)

    @_sync_doc(LinearMutations.create_project)
    def create_project(self, input_: ProjectCreateInput) -> ProjectFields:
        return self._run(self.create_project_async(input_))

    async def delete_project_async(self, project_id: str) -> bool:
        return await self._mutations.delete_project(project_id)

    @_sync_doc(LinearMutations.delete_project)
    def delete_project(self, project_id: str) -> bool:
        return self._run(self.delete_project_async(project_id))

    async def create_comment_async(
        self,
        issue_id: str,
        body: str,
        parent_id: str | None = None,
    ) -> CommentFields:
        return await self._mutations.create_comment(issue_id, body, parent_id)

    @_sync_doc(LinearMutations.create_comment)
    def create_comment(
        self,
        issue_id: str,
        body: str,
        parent_id: str | None = None,
    ) -> CommentFields:
        return self._run(self.create_comment_async(issue_id, body, parent_id))

    async def update_comment_async(self, comment_id: str, body: str) -> CommentFields:
        return await self._mutations.update_comment(comment_id, body)

    @_sync_doc(LinearMutations.update_comment)
    def update_comment(self, comment_id: str, body: str) -> CommentFields:
        return self._run(self.update_comment_async(comment_id, body))

    async def delete_comment_async(self, comment_id: str) -> bool:
        return await self._mutations.delete_comment(comment_id)

    @_sync_doc(LinearMutations.delete_comment)
    def delete_comment(self, comment_id: str) -> bool:
        return self._run(self.delete_comment_async(comment_id))

    async def find_or_create_issue_label_async(
        self,
        team_id: str,
        name: str,
        color: str | None = None,
    ) -> IssueLabelRefFields:
        return await self._mutations.find_or_create_issue_label(
            team_id,
            name,
            color,
        )

    @_sync_doc(LinearMutations.find_or_create_issue_label)
    def find_or_create_issue_label(
        self,
        team_id: str,
        name: str,
        color: str | None = None,
    ) -> IssueLabelRefFields:
        return self._run(self.find_or_create_issue_label_async(team_id, name, color))

    async def create_issue_label_async(
        self,
        team_id: str | None,
        name: str,
        color: str | None = None,
    ) -> IssueLabelRefFields:
        return await self._mutations.create_issue_label(team_id, name, color)

    @_sync_doc(LinearMutations.create_issue_label)
    def create_issue_label(
        self,
        team_id: str | None,
        name: str,
        color: str | None = None,
    ) -> IssueLabelRefFields:
        return self._run(self.create_issue_label_async(team_id, name, color))

    async def update_issue_label_async(
        self,
        label_id: str,
        input_: IssueLabelUpdateInput,
    ) -> IssueLabelRefFields:
        return await self._mutations.update_issue_label(label_id, input_)

    @_sync_doc(LinearMutations.update_issue_label)
    def update_issue_label(
        self,
        label_id: str,
        input_: IssueLabelUpdateInput,
    ) -> IssueLabelRefFields:
        return self._run(self.update_issue_label_async(label_id, input_))

    async def delete_issue_label_async(self, label_id: str) -> bool:
        return await self._mutations.delete_issue_label(label_id)

    @_sync_doc(LinearMutations.delete_issue_label)
    def delete_issue_label(self, label_id: str) -> bool:
        return self._run(self.delete_issue_label_async(label_id))

    async def create_attachment_async(
        self,
        input_: AttachmentCreateInput,
    ) -> AttachmentFields:
        return await self._mutations.create_attachment(input_)

    @_sync_doc(LinearMutations.create_attachment)
    def create_attachment(self, input_: AttachmentCreateInput) -> AttachmentFields:
        return self._run(self.create_attachment_async(input_))

    async def upload_file_async(
        self,
        content: bytes,
        filename: str,
        content_type: str,
        *,
        make_public: bool | None = None,
        extra_headers: Mapping[str, str] | None = None,
        put: StoragePut | None = None,
    ) -> str:
        return await self._mutations.upload_file(
            content,
            filename,
            content_type,
            make_public=make_public,
            extra_headers=extra_headers,
            put=put,
        )

    @_sync_doc(LinearMutations.upload_file)
    def upload_file(
        self,
        content: bytes,
        filename: str,
        content_type: str,
        *,
        make_public: bool | None = None,
        extra_headers: Mapping[str, str] | None = None,
        put: StoragePut | None = None,
    ) -> str:
        return self._run(
            self.upload_file_async(
                content,
                filename,
                content_type,
                make_public=make_public,
                extra_headers=extra_headers,
                put=put,
            ),
        )

    async def create_issue_relation_async(
        self,
        input_: IssueRelationCreateInput,
    ) -> IssueRelationFields:
        return await self._mutations.create_issue_relation(input_)

    @_sync_doc(LinearMutations.create_issue_relation)
    def create_issue_relation(
        self,
        input_: IssueRelationCreateInput,
    ) -> IssueRelationFields:
        return self._run(self.create_issue_relation_async(input_))

    def _run(self, awaitable: Awaitable[T]) -> T:
        """Run one operation and release its async session before closing the loop."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            # Every _run caller passes a coroutine, and asyncio.run would have
            # awaited it — but here it never gets started, so on collection Python
            # emits a "coroutine ... was never awaited" RuntimeWarning on top of the
            # RuntimeError below. Closing the coroutine first suppresses it, leaving
            # one actionable error. getattr keeps this working for any non-coroutine
            # Awaitable (e.g. a Future); see
            # test_sync_method_in_running_loop_emits_no_coroutine_warning.
            close = getattr(awaitable, "close", None)
            if close is not None:
                close()
            msg = "asyncio.run() cannot be called from a running event loop"
            raise RuntimeError(msg)

        async def run_and_close() -> T:
            try:
                return await awaitable
            finally:
                await self._client.aclose()

        return asyncio.run(run_and_close())

    async def _collect(self, iterator: AsyncIterator[T]) -> list[T]:
        """Materialize an async iterator inside one event loop for sync callers."""
        return [item async for item in iterator]

    def close(self) -> None:
        """Close the facade's synchronous client resources."""
        self._client.close()

    async def aclose(self) -> None:
        """Close the facade's asynchronous client resources."""
        await self._client.aclose()
        self._client.close()

    def __enter__(self) -> Self:
        """Enter the synchronous context and return the facade itself."""
        return self

    def __exit__(self, *args: object) -> None:
        """Close the facade's synchronous resources on exit."""
        self.close()

    async def __aenter__(self) -> Self:
        """Enter the asynchronous context and return the facade itself."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Close both async and sync resources on exit."""
        await self.aclose()


__all__ = ["LinearWorkflow"]
