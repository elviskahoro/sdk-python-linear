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

from typing import TYPE_CHECKING

import httpx2 as httpx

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
from ._generated.DeleteIssue import (
    DOCUMENT as DELETE_ISSUE,
    DeleteIssueResult,
    DeleteIssueVariables,
)
from ._generated.FileUpload import (
    DOCUMENT as FILE_UPLOAD,
    FileUploadResult,
    FileUploadVariables,
)
from ._generated.UpdateIssue import (
    DOCUMENT as UPDATE_ISSUE,
    IssueUpdateInput,
    UpdateIssueResult,
    UpdateIssueVariables,
)
from .models import dump_variables

if TYPE_CHECKING:
    from ._generated.fragments import (
        AttachmentFields,
        CommentFields,
        IssueFields,
        IssueLabelRefFields,
        IssueRelationFields,
    )
    from .client import LinearClient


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

    async def delete_issue(self, issue_id: str) -> bool:
        """Archive an issue.

        Args:
            issue_id: The ID of the issue to delete.

        Returns:
            True if Linear reported success.
        """
        data = await self._client.execute_async(
            DELETE_ISSUE,
            dump_variables(DeleteIssueVariables(id=issue_id)),
        )
        return DeleteIssueResult.model_validate(data).issue_delete.success

    async def create_comment(self, issue_id: str, body: str) -> CommentFields:
        """Comment on an issue.

        Args:
            issue_id: The ID of the issue to comment on.
            body: The comment body, as markdown.

        Returns:
            The newly created comment.

        Raises:
            ValidationError: If Linear violates its own schema —
                ``CommentPayload.comment`` is ``Comment!`` (non-null), so a null
                comment fails model validation rather than reaching this code.
        """
        comment_input = CommentCreateInput(issue_id=issue_id, body=body)
        data = await self._client.execute_async(
            CREATE_COMMENT,
            dump_variables(CreateCommentVariables(input=comment_input)),
        )
        return CreateCommentResult.model_validate(data).comment_create.comment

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
                    filter={
                        "and": [
                            {"name": {"eqIgnoreCase": name}},
                            {
                                "or": [
                                    {"team": {"id": {"eq": team_id}}},
                                    {"team": {"null": True}},
                                ],
                            },
                        ],
                    },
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
        team_id: str,
        name: str,
        color: str | None = None,
    ) -> IssueLabelRefFields:
        """Create a team label (no existence check).

        Args:
            team_id: The ID of the team the label belongs to.
            name: The label name.
            color: Optional hex color, e.g. ``"#ff0000"``.

        Returns:
            The created label (``id`` and ``name``).
        """
        label_input = IssueLabelCreateInput(team_id=team_id, name=name)
        if color is not None:
            label_input.color = color
        created = await self._client.execute_async(
            CREATE_ISSUE_LABEL,
            dump_variables(CreateIssueLabelVariables(input=label_input)),
        )
        return CreateIssueLabelResult.model_validate(
            created,
        ).issue_label_create.issue_label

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

        Returns:
            The asset URL, usable in markdown or as an attachment URL.

        Raises:
            ValueError: If Linear did not return upload details.
            httpx.HTTPStatusError: If the storage PUT fails.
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
        headers.setdefault("Content-Type", content_type)
        async with httpx.AsyncClient(timeout=self._client.timeout) as storage:
            response = await storage.put(
                upload.upload_url,
                content=content,
                headers=headers,
            )
            response.raise_for_status()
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
    "IssueRelationCreateInput",
    "IssueRelationType",
    "IssueUpdateInput",
    "LinearMutations",
]
