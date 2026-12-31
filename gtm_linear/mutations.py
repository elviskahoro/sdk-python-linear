"""Typed write operations against the Linear GraphQL API.

Input models are generated from Linear's schema, so they carry every field the API
accepts rather than a hand-picked subset. Variables are serialized with
``model_dump(mode="json", by_alias=True, exclude_unset=True)``:

* ``by_alias`` writes camelCase, which is what Linear expects.
* ``mode="json"`` converts dates, datetimes, and enums to JSON-compatible values.
* ``exclude_unset`` distinguishes "leave this alone" from "set this to null". A field
  you never touched is omitted; a field you explicitly set to None is sent as null.
  ``exclude_none`` — the previous behaviour — could not express the second case, so
  clearing a field was impossible.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING

import httpx2 as httpx

from ._generated.AddIssueLabel import (
    DOCUMENT as ADD_ISSUE_LABEL,
    AddIssueLabelResult,
    AddIssueLabelVariables,
)
from ._generated.ArchiveIssue import (
    DOCUMENT as ARCHIVE_ISSUE,
    ArchiveIssueResult,
    ArchiveIssueVariables,
)
from ._generated.BatchCreateIssues import (
    DOCUMENT as BATCH_CREATE_ISSUES,
    BatchCreateIssuesResult,
    BatchCreateIssuesVariables,
    IssueBatchCreateInput,
    IssueCreateInput as BatchIssueCreateInput,
)
from ._generated.CliResolveLabel import (
    DOCUMENT as RESOLVE_LABEL,
    CliResolveLabelResult,
    CliResolveLabelVariables,
)
from ._generated.CreateAttachment import (
    DOCUMENT as CREATE_ATTACHMENT,
    AttachmentCreateInput,
    CreateAttachmentResult,
    CreateAttachmentVariables,
)
from ._generated.CreateComment import (
    DOCUMENT as CREATE_COMMENT,
    CommentCreateInput,
    CreateCommentResult,
    CreateCommentVariables,
)
from ._generated.CreateIssue import (
    DOCUMENT as CREATE_ISSUE,
    CreateIssueResult,
    CreateIssueVariables,
    IssueCreateInput,
)
from ._generated.CreateIssueLabel import (
    DOCUMENT as CREATE_ISSUE_LABEL,
    CreateIssueLabelResult,
    CreateIssueLabelVariables,
    IssueLabelCreateInput,
)
from ._generated.CreateIssueRelation import (
    DOCUMENT as CREATE_ISSUE_RELATION,
    CreateIssueRelationResult,
    CreateIssueRelationVariables,
    IssueRelationCreateInput,
    IssueRelationType,
)
from ._generated.CreateProject import (
    DOCUMENT as CREATE_PROJECT,
    CreateProjectResult,
    CreateProjectVariables,
    ProjectCreateInput,
)
from ._generated.DeleteAttachment import (
    DOCUMENT as DELETE_ATTACHMENT,
    DeleteAttachmentResult,
    DeleteAttachmentVariables,
)
from ._generated.DeleteComment import (
    DOCUMENT as DELETE_COMMENT,
    DeleteCommentResult,
    DeleteCommentVariables,
)
from ._generated.DeleteIssue import (
    DOCUMENT as DELETE_ISSUE,
    DeleteIssueResult,
    DeleteIssueVariables,
)
from ._generated.DeleteIssueLabel import (
    DOCUMENT as DELETE_ISSUE_LABEL,
    DeleteIssueLabelResult,
    DeleteIssueLabelVariables,
)
from ._generated.DeleteProject import (
    DOCUMENT as DELETE_PROJECT,
    DeleteProjectResult,
    DeleteProjectVariables,
)
from ._generated.FileUpload import (
    DOCUMENT as FILE_UPLOAD,
    FileUploadResult,
    FileUploadVariables,
)
from ._generated.RemoveIssueLabel import (
    DOCUMENT as REMOVE_ISSUE_LABEL,
    RemoveIssueLabelResult,
    RemoveIssueLabelVariables,
)
from ._generated.UnarchiveIssue import (
    DOCUMENT as UNARCHIVE_ISSUE,
    UnarchiveIssueResult,
    UnarchiveIssueVariables,
)
from ._generated.UpdateComment import (
    DOCUMENT as UPDATE_COMMENT,
    CommentUpdateInput,
    UpdateCommentResult,
    UpdateCommentVariables,
)
from ._generated.UpdateIssue import (
    DOCUMENT as UPDATE_ISSUE,
    IssueUpdateInput,
    UpdateIssueResult,
    UpdateIssueVariables,
)
from ._generated.UpdateIssueLabel import (
    DOCUMENT as UPDATE_ISSUE_LABEL,
    IssueLabelUpdateInput,
    UpdateIssueLabelResult,
    UpdateIssueLabelVariables,
)
from ._generated.UpdateIssueStateLabels import (
    DOCUMENT as UPDATE_ISSUE_STATE_LABELS,
    IssueUpdateInput as StateLabelsUpdateInput,
    UpdateIssueStateLabelsResult,
    UpdateIssueStateLabelsVariables,
)
from ._generated_filters import (
    IDComparator,
    IssueLabelFilter,
    NullableTeamFilter,
    StringComparator,
)
from .exceptions import LinearStorageError
from .models import dump_variables

if TYPE_CHECKING:
    from ._generated.fragments import (
        AttachmentFields,
        CommentFields,
        IssueFields,
        IssueLabelRefFields,
        IssueRelationFields,
        IssueStateLabelsFields,
        ProjectFields,
    )
    from .client import LinearClient

StoragePut = Callable[[str, bytes, dict[str, str]], Awaitable[None]]
"""Async storage PUT: ``put(url, content, headers)``; raise on failure."""


class LinearMutations:
    """Typed mutation methods for Linear CRUD operations."""

    def __init__(self, client: LinearClient) -> None:
        """Initialize LinearMutations.

        Args:
            client: LinearClient instance for API access.
        """
        self._client = client

    async def create_issue(self, input_: IssueCreateInput) -> IssueFields:
        """Create a new issue.

        Args:
            input_: The issue to create. ``team_id`` is the only field Linear
                requires.

        Returns:
            The newly created issue.

        Raises:
            ValueError: If the API reports success but returns no issue.
        """
        data = await self._client.execute_async(
            CREATE_ISSUE,
            dump_variables(CreateIssueVariables(input=input_)),
        )
        issue = CreateIssueResult.model_validate(data).issue_create.issue
        if issue is None:
            error_msg = "Failed to create issue: API did not return an issue object"
            raise ValueError(error_msg)
        return issue

    async def batch_create_issues(
        self,
        issues: list[IssueCreateInput],
    ) -> list[IssueFields]:
        """Create up to 50 issues in one transaction."""
        batch_issues = [
            BatchIssueCreateInput.model_validate(
                issue.model_dump(mode="json", by_alias=True, exclude_unset=True),
            )
            for issue in issues
        ]
        data = await self._client.execute_async(
            BATCH_CREATE_ISSUES,
            dump_variables(
                BatchCreateIssuesVariables(
                    input=IssueBatchCreateInput(issues=batch_issues),
                ),
            ),
        )
        payload = BatchCreateIssuesResult.model_validate(data).issue_batch_create
        if not payload.success or not payload.issues:
            error_msg = "Failed to batch-create issues: API did not return issues"
            raise ValueError(error_msg)
        return payload.issues

    async def update_issue(
        self,
        issue_id: str,
        update: IssueUpdateInput,
    ) -> IssueFields:
        """Update an existing issue.

        Only fields you actually set are sent, so a partially-populated input will
        not blank out the rest of the issue. Setting a field to None explicitly
        clears it.

        Args:
            issue_id: The ID of the issue to update.
            update: The fields to change.

        Returns:
            The updated issue.

        Raises:
            ValueError: If the API reports success but returns no issue.
        """
        data = await self._client.execute_async(
            UPDATE_ISSUE,
            dump_variables(UpdateIssueVariables(id=issue_id, input=update)),
        )
        issue = UpdateIssueResult.model_validate(data).issue_update.issue
        if issue is None:
            error_msg = (
                f"Failed to update issue {issue_id}: API did not return an issue object"
            )
            raise ValueError(error_msg)
        return issue

    async def update_issue_state_and_labels(
        self,
        issue_id: str,
        *,
        state_id: str | None = None,
        label_ids: list[str] | None = None,
    ) -> IssueStateLabelsFields:
        """Set an issue's workflow state and/or labels and read both back.

        Only the arguments you pass are sent. ``label_ids`` replaces the
        issue's whole label set (an empty list clears it).

        Args:
            issue_id: The ID of the issue to update.
            state_id: The workflow state ID to move the issue to.
            label_ids: The full set of label IDs the issue should have.

        Returns:
            The issue's resulting state and labels.

        Raises:
            ValueError: If the API reports success but returns no issue.
        """
        fields: dict[str, object] = {}
        if state_id is not None:
            fields["stateId"] = state_id
        if label_ids is not None:
            fields["labelIds"] = label_ids
        data = await self._client.execute_async(
            UPDATE_ISSUE_STATE_LABELS,
            dump_variables(
                UpdateIssueStateLabelsVariables(
                    id=issue_id,
                    input=StateLabelsUpdateInput.model_validate(fields),
                ),
            ),
        )
        issue = UpdateIssueStateLabelsResult.model_validate(data).issue_update.issue
        if issue is None:
            error_msg = (
                f"Failed to update issue {issue_id}: API did not return an issue object"
            )
            raise ValueError(error_msg)
        return issue

    async def add_issue_label(self, issue_id: str, label_id: str) -> IssueFields:
        """Add one label to an issue without touching its other labels.

        Args:
            issue_id: The ID of the issue.
            label_id: The ID of the label to add.

        Returns:
            The updated issue.

        Raises:
            ValueError: If the API reports success but returns no issue.
        """
        data = await self._client.execute_async(
            ADD_ISSUE_LABEL,
            dump_variables(AddIssueLabelVariables(id=issue_id, label_id=label_id)),
        )
        issue = AddIssueLabelResult.model_validate(data).issue_add_label.issue
        if issue is None:
            error_msg = (
                f"Failed to add label to issue {issue_id}: "
                "API did not return an issue object"
            )
            raise ValueError(error_msg)
        return issue

    async def remove_issue_label(self, issue_id: str, label_id: str) -> IssueFields:
        """Remove one label from an issue without touching its other labels.

        Args:
            issue_id: The ID of the issue.
            label_id: The ID of the label to remove.

        Returns:
            The updated issue.

        Raises:
            ValueError: If the API reports success but returns no issue.
        """
        data = await self._client.execute_async(
            REMOVE_ISSUE_LABEL,
            dump_variables(RemoveIssueLabelVariables(id=issue_id, label_id=label_id)),
        )
        issue = RemoveIssueLabelResult.model_validate(data).issue_remove_label.issue
        if issue is None:
            error_msg = (
                f"Failed to remove label from issue {issue_id}: "
                "API did not return an issue object"
            )
            raise ValueError(error_msg)
        return issue

    async def delete_attachment(self, attachment_id: str) -> bool:
        """Delete an issue attachment.

        Args:
            attachment_id: The ID of the attachment to delete.

        Returns:
            True if Linear reported success.
        """
        data = await self._client.execute_async(
            DELETE_ATTACHMENT,
            dump_variables(DeleteAttachmentVariables(id=attachment_id)),
        )
        return DeleteAttachmentResult.model_validate(data).attachment_delete.success

    async def delete_issue(
        self,
        issue_id: str,
        *,
        permanently_delete: bool | None = None,
    ) -> bool:
        """Archive an issue, or permanently delete it.

        Args:
            issue_id: The ID of the issue to delete.
            permanently_delete: When True, skip Linear's 30-day grace period and
                delete the issue permanently (admins only). Omitted when None.

        Returns:
            True if Linear reported success.
        """
        variables = DeleteIssueVariables(id=issue_id)
        if permanently_delete is not None:
            variables.permanently_delete = permanently_delete
        data = await self._client.execute_async(
            DELETE_ISSUE,
            dump_variables(variables),
        )
        return DeleteIssueResult.model_validate(data).issue_delete.success

    async def archive_issue(self, issue_id: str) -> bool:
        """Archive an issue without going through the trash/30-day delete path.

        Args:
            issue_id: The ID of the issue to archive.

        Returns:
            True if Linear reported success.
        """
        data = await self._client.execute_async(
            ARCHIVE_ISSUE,
            dump_variables(ArchiveIssueVariables(id=issue_id)),
        )
        return ArchiveIssueResult.model_validate(data).issue_archive.success

    async def unarchive_issue(self, issue_id: str) -> bool:
        """Restore a previously archived issue.

        Args:
            issue_id: The ID of the issue to unarchive.

        Returns:
            True if Linear reported success.
        """
        data = await self._client.execute_async(
            UNARCHIVE_ISSUE,
            dump_variables(UnarchiveIssueVariables(id=issue_id)),
        )
        return UnarchiveIssueResult.model_validate(data).issue_unarchive.success

    async def create_project(self, input_: ProjectCreateInput) -> ProjectFields:
        """Create a new project.

        Args:
            input_: The project to create. ``name`` and ``team_ids`` are required
                by Linear.

        Returns:
            The newly created project.

        Raises:
            ValueError: If the API reports success but returns no project.
        """
        data = await self._client.execute_async(
            CREATE_PROJECT,
            dump_variables(CreateProjectVariables(input=input_)),
        )
        project = CreateProjectResult.model_validate(data).project_create.project
        if project is None:
            error_msg = "Failed to create project: API did not return a project object"
            raise ValueError(error_msg)
        return project

    async def delete_project(self, project_id: str) -> bool:
        """Delete (trash) a project; Linear can restore it later.

        Args:
            project_id: The ID of the project to delete.

        Returns:
            True if Linear reported success.
        """
        data = await self._client.execute_async(
            DELETE_PROJECT,
            dump_variables(DeleteProjectVariables(id=project_id)),
        )
        return DeleteProjectResult.model_validate(data).project_delete.success

    async def create_comment(
        self,
        issue_id: str,
        body: str,
        parent_id: str | None = None,
    ) -> CommentFields:
        """Comment on an issue.

        Args:
            issue_id: The ID of the issue to comment on.
            body: The comment body, as markdown.
            parent_id: Optional ID of the comment to reply to (threads the reply).

        Returns:
            The newly created comment.

        Raises:
            ValidationError: If Linear violates its own schema —
                ``CommentPayload.comment`` is ``Comment!`` (non-null), so a null
                comment fails model validation rather than reaching this code.
        """
        comment_input = CommentCreateInput(issue_id=issue_id, body=body)
        if parent_id is not None:
            comment_input.parent_id = parent_id
        data = await self._client.execute_async(
            CREATE_COMMENT,
            dump_variables(CreateCommentVariables(input=comment_input)),
        )
        return CreateCommentResult.model_validate(data).comment_create.comment

    async def update_comment(self, comment_id: str, body: str) -> CommentFields:
        """Edit a comment's body.

        Args:
            comment_id: The ID of the comment to update.
            body: The new comment body, as markdown.

        Returns:
            The updated comment.
        """
        data = await self._client.execute_async(
            UPDATE_COMMENT,
            dump_variables(
                UpdateCommentVariables(
                    id=comment_id,
                    input=CommentUpdateInput(body=body),
                ),
            ),
        )
        return UpdateCommentResult.model_validate(data).comment_update.comment

    async def delete_comment(self, comment_id: str) -> bool:
        """Delete a comment.

        Args:
            comment_id: The ID of the comment to delete.

        Returns:
            True if Linear reported success.
        """
        data = await self._client.execute_async(
            DELETE_COMMENT,
            dump_variables(DeleteCommentVariables(id=comment_id)),
        )
        return DeleteCommentResult.model_validate(data).comment_delete.success

    async def find_or_create_issue_label(
        self,
        team_id: str,
        name: str,
        color: str | None = None,
    ) -> IssueLabelRefFields:
        """Return the team's (or workspace's) label called ``name``, creating it if absent.

        Matching is case-insensitive, like the CLI's label resolution, and
        considers both labels scoped to ``team_id`` and workspace-level labels.
        If nothing matches, a new label is created on the team.

        Args:
            team_id: The ID of the team the label belongs to.
            name: The label name.
            color: Optional hex color (e.g. ``"#ff0000"``) used only when the
                label is created; an existing label is returned unchanged.

        Returns:
            The existing or newly created label (``id`` and ``name``).
        """
        data = await self._client.execute_async(
            RESOLVE_LABEL,
            dump_variables(
                CliResolveLabelVariables(
                    filter=IssueLabelFilter(
                        and_=[
                            IssueLabelFilter(
                                name=StringComparator(eq_ignore_case=name),
                            ),
                            IssueLabelFilter(
                                or_=[
                                    IssueLabelFilter(
                                        team=NullableTeamFilter(
                                            id=IDComparator(eq=team_id),
                                        ),
                                    ),
                                    IssueLabelFilter(
                                        team=NullableTeamFilter(null=True),
                                    ),
                                ],
                            ),
                        ],
                    ),
                    first=50,
                ),
            ),
        )
        nodes = CliResolveLabelResult.model_validate(data).issue_labels.nodes
        if nodes:
            return nodes[0]
        return await self.create_issue_label(team_id, name, color=color)

    async def create_issue_label(
        self,
        team_id: str | None,
        name: str,
        color: str | None = None,
    ) -> IssueLabelRefFields:
        """Create a team or workspace label (no existence check).

        Args:
            team_id: The ID of the team the label belongs to, or ``None`` to
                create a workspace-level label.
            name: The label name.
            color: Optional hex color, e.g. ``"#ff0000"``.

        Returns:
            The created label (``id`` and ``name``).
        """
        label_input = IssueLabelCreateInput(name=name)
        if team_id is not None:
            label_input.team_id = team_id
        if color is not None:
            label_input.color = color
        created = await self._client.execute_async(
            CREATE_ISSUE_LABEL,
            dump_variables(CreateIssueLabelVariables(input=label_input)),
        )
        return CreateIssueLabelResult.model_validate(
            created,
        ).issue_label_create.issue_label

    async def update_issue_label(
        self,
        label_id: str,
        input_: IssueLabelUpdateInput,
    ) -> IssueLabelRefFields:
        """Update a label (rename, recolor, ...).

        Args:
            label_id: The ID of the label to update.
            input_: Only the fields set on the input are sent.

        Returns:
            The updated label (``id`` and ``name``).
        """
        data = await self._client.execute_async(
            UPDATE_ISSUE_LABEL,
            dump_variables(UpdateIssueLabelVariables(id=label_id, input=input_)),
        )
        return UpdateIssueLabelResult.model_validate(
            data,
        ).issue_label_update.issue_label

    async def delete_issue_label(self, label_id: str) -> bool:
        """Delete a label.

        Args:
            label_id: The ID of the label to delete.

        Returns:
            Linear's ``success`` flag; ``False`` is not raised as an exception.
        """
        data = await self._client.execute_async(
            DELETE_ISSUE_LABEL,
            dump_variables(DeleteIssueLabelVariables(id=label_id)),
        )
        return DeleteIssueLabelResult.model_validate(data).issue_label_delete.success

    async def create_attachment(
        self,
        input_: AttachmentCreateInput,
    ) -> AttachmentFields:
        """Create or update an issue attachment for an external URL.

        Linear treats the URL as unique within the issue, so an existing
        attachment with the same URL is updated rather than duplicated.

        Args:
            input_: The issue ID, URL, and title are required by Linear. The
                generated input model validates those fields before the request.

        Returns:
            The created or updated attachment.
        """
        data = await self._client.execute_async(
            CREATE_ATTACHMENT,
            dump_variables(CreateAttachmentVariables(input=input_)),
        )
        return CreateAttachmentResult.model_validate(data).attachment_create.attachment

    async def upload_file(
        self,
        content: bytes,
        filename: str,
        content_type: str,
        *,
        make_public: bool | None = None,
        extra_headers: Mapping[str, str] | None = None,
        put: StoragePut | None = None,
    ) -> str:
        """Upload a file to Linear storage and return its permanent asset URL.

        Requests a pre-signed upload URL via ``fileUpload``, then PUTs the bytes
        there with the headers Linear requires. The PUT goes to cloud storage, so
        it uses a separate HTTP client that never carries the Linear API key.

        Args:
            content: The raw file bytes.
            filename: Filename Linear should record.
            content_type: MIME type of the file.
            make_public: Whether the asset should be publicly accessible.
            extra_headers: Additional headers for the storage PUT, such as
                ``Cache-Control``. They replace same-named (case-insensitive)
                headers Linear signed, so avoid overriding signed ones.
            put: Optional async callable ``put(url, content, headers)`` that
                performs the storage PUT instead of the built-in HTTP client,
                so callers can inject a fake or custom transport. It should
                raise on failure; its exceptions propagate unchanged.

        Returns:
            The asset URL, usable in markdown or as an attachment URL.

        Raises:
            ValueError: If Linear did not return upload details.
            LinearStorageError: If the storage PUT fails.
        """
        variables = FileUploadVariables(
            content_type=content_type,
            filename=filename,
            size=len(content),
        )
        if make_public is not None:
            variables.make_public = make_public
        data = await self._client.execute_async(
            FILE_UPLOAD,
            dump_variables(variables),
        )
        upload = FileUploadResult.model_validate(data).file_upload.upload_file
        if upload is None:
            error_msg = f"Failed to upload {filename}: API returned no upload details"
            raise ValueError(error_msg)
        headers = {h.key: h.value for h in upload.headers}
        if not any(name.lower() == "content-type" for name in headers):
            headers["Content-Type"] = content_type
        for name, value in (extra_headers or {}).items():
            for existing in [k for k in headers if k.lower() == name.lower()]:
                del headers[existing]
            headers[name] = value
        if put is not None:
            await put(upload.upload_url, content, headers)
            return upload.asset_url
        async with httpx.AsyncClient(timeout=self._client.timeout) as storage:
            try:
                response = await storage.put(
                    upload.upload_url,
                    content=content,
                    headers=headers,
                )
                response.raise_for_status()
            except httpx.HTTPError as exc:
                status_code = (
                    exc.response.status_code
                    if isinstance(exc, httpx.HTTPStatusError)
                    else None
                )
                message = "File storage upload failed"
                if status_code is not None:
                    message += f" with HTTP status {status_code}"
                raise LinearStorageError(message, status_code=status_code) from exc
        return upload.asset_url

    async def create_issue_relation(
        self,
        input_: IssueRelationCreateInput,
    ) -> IssueRelationFields:
        """Create a typed relationship between two issues.

        Args:
            input_: The source issue, related issue, and relation type. The
                generated input model validates the required fields.

        Returns:
            The created issue relation, including both related issue identifiers.
        """
        data = await self._client.execute_async(
            CREATE_ISSUE_RELATION,
            dump_variables(CreateIssueRelationVariables(input=input_)),
        )
        return CreateIssueRelationResult.model_validate(
            data,
        ).issue_relation_create.issue_relation


__all__ = [
    "AttachmentCreateInput",
    "CommentCreateInput",
    "IssueCreateInput",
    "IssueLabelCreateInput",
    "IssueLabelUpdateInput",
    "IssueRelationCreateInput",
    "IssueRelationType",
    "IssueUpdateInput",
    "LinearMutations",
]
