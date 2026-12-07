"""Shared revision checks for draft approval and generation."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions import DraftChangedError


def require_approval(revision: int, approved_revision: int | None, requested_revision: int | None) -> None:
    if approved_revision != revision or requested_revision not in (None, revision):
        raise DraftChangedError()


async def approve_draft(
    db: AsyncSession, model, draft_id: UUID, status: str, expected_revision: int | None,
) -> bool:
    """Approve the saved revision in a single write, optionally matching the editor's revision."""
    row_id = model.id == str(draft_id)
    statement = update(model).where(row_id)
    if expected_revision is not None:
        statement = statement.where(model.revision == expected_revision)

    now = datetime.now(timezone.utc)
    result = await db.execute(statement.values(
        status=status, approved_revision=model.revision, approved_at=now, updated_at=now,
    ))
    if result.rowcount:
        return True
    if expected_revision is not None and await db.scalar(select(model.id).where(row_id)):
        raise DraftChangedError()
    return False
