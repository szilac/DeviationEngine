"""Persisted application settings: a small key/value table."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import AppSettingDB


async def get_setting(db: AsyncSession, key: str) -> str | None:
    row = await db.get(AppSettingDB, key)
    return row.value if row else None


async def set_setting(db: AsyncSession, key: str, value: str) -> None:
    row = await db.get(AppSettingDB, key)
    if row:
        row.value = value
    else:
        db.add(AppSettingDB(key=key, value=value))
    await db.commit()
