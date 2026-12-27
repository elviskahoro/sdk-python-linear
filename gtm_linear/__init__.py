"""Async-first Python SDK for the Linear GraphQL API.

Types are generated from Linear's published schema (see scripts/codegen.py), so what
the SDK says a field contains is what the schema says it contains. They are plain
Pydantic models: attribute access is fully typed, and responses are validated.

The generated classes are named after the GraphQL fragments that produce them
(``IssueFields``); the aliases below are the intended public spelling.
"""

from importlib.metadata import PackageNotFoundError, version

from ._generated.CreateAttachment import AttachmentCreateInput
from ._generated.CreateComment import CommentCreateInput
from ._generated.CreateIssue import IssueCreateInput
from ._generated.CreateIssueLabel import IssueLabelCreateInput
from ._generated.CreateIssueRelation import (
    IssueRelationCreateInput,
    IssueRelationType,
)
from ._generated.CreateProject import ProjectCreateInput
from ._generated.ListIssueAttachments import (
    ListIssueAttachmentsResultIssueAttachments as IssueAttachmentConnection,
)
from ._generated.ListIssueComments import (
    ListIssueCommentsResultIssueComments as IssueCommentConnection,
)
from ._generated.ListIssueDetails import (
    ListIssueDetailsResultIssues as IssueDetailConnection,
)
from ._generated.ListIssueInverseRelations import (
    ListIssueInverseRelationsResultIssueInverseRelations as IssueInverseRelationConnection,
)
from ._generated.ListIssueRelations import (
    ListIssueRelationsResultIssueRelations as IssueRelationConnection,
)
from ._generated.ListIssues import (
    ListIssuesResultIssues as IssueConnection,
    PaginationOrderBy,
)
from ._generated.ListWorkflowStates import (
    ListWorkflowStatesResultWorkflowStates as WorkflowStateConnection,
)
from ._generated.SearchIssues import (
    SearchIssuesResultSearchIssues as IssueSearchConnection,
)
from ._generated.UpdateIssue import IssueUpdateInput
from ._generated.UpdateIssueLabel import IssueLabelUpdateInput
from ._generated.fragments import (
    AttachmentFields as Attachment,
    AttachmentLookupIssueFields as AttachmentLookupIssue,
    CommentFields as Comment,
    IssueContextAttachmentFields as IssueContextAttachment,
    IssueContextCommentFields as IssueContextComment,
    IssueContextRelationFields as IssueContextRelation,
    IssueDetailFields as IssueDetail,
    IssueFields as Issue,
    IssueLabelRefFields as IssueLabel,
    IssueRelationFields as IssueRelation,
    IssueSearchResultFields as IssueSearchResult,
    IssueStateLabelsFields as IssueStateLabels,
    PageInfoFields as PageInfo,
    ProjectRefFields as ProjectRef,
    ReviewFields as Review,
    TeamFields as Team,
    UserFields as User,
    UserLookupFields as UserLookup,
    WorkflowStateFields as WorkflowState,
)
from .client import LinearClient
from .exceptions import (
    LinearAPIError,
    LinearPaginationError,
    LinearStorageError,
    LinearWorkflowStateLookupError,
)
from .models import LinearModel
from .mutations import LinearMutations
from .queries import LinearQueries
from .workflow import LinearWorkflow

try:
    __version__ = version("gtm-linear")
except PackageNotFoundError:  # running from a source tree without an install
    __version__ = "0.0.0.dev0"

__all__ = [
    "Attachment",
    "AttachmentCreateInput",
    "AttachmentLookupIssue",
    "Comment",
    "CommentCreateInput",
    "Issue",
    "IssueAttachmentConnection",
    "IssueCommentConnection",
    "IssueConnection",
    "IssueContextAttachment",
    "IssueContextComment",
    "IssueContextRelation",
    "IssueCreateInput",
    "IssueDetail",
    "IssueDetailConnection",
    "IssueInverseRelationConnection",
    "IssueLabel",
    "IssueLabelCreateInput",
    "IssueLabelUpdateInput",
    "IssueRelation",
    "IssueRelationConnection",
    "IssueRelationCreateInput",
    "IssueRelationType",
    "IssueSearchConnection",
    "IssueSearchResult",
    "IssueStateLabels",
    "IssueUpdateInput",
    "LinearAPIError",
    "LinearClient",
    "LinearModel",
    "LinearMutations",
    "LinearPaginationError",
    "LinearQueries",
    "LinearStorageError",
    "LinearWorkflow",
    "LinearWorkflowStateLookupError",
    "PageInfo",
    "PaginationOrderBy",
    "ProjectCreateInput",
    "ProjectRef",
    "Review",
    "Team",
    "User",
    "UserLookup",
    "WorkflowState",
    "WorkflowStateConnection",
]
