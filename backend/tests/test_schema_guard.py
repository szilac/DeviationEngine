"""Schema version guard: an empty database gets the schema, any other version is refused."""

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app import database


async def _state(conn):
    tables = (await conn.exec_driver_sql("SELECT count(*) FROM sqlite_master WHERE type='table'")).scalar()
    version = (await conn.exec_driver_sql("PRAGMA user_version")).scalar()
    return tables, version


@pytest.mark.asyncio
async def test_empty_database_gets_schema_and_version(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/fresh.db")
    async with engine.begin() as conn:
        await database._check_schema(conn)
        tables, version = await _state(conn)
    async with engine.begin() as conn:  # a second start accepts it
        await database._check_schema(conn)
    await engine.dispose()
    assert tables == len(database.Base.metadata.tables)
    assert version == database.SCHEMA_VERSION


@pytest.mark.asyncio
@pytest.mark.parametrize("version", [0, database.SCHEMA_VERSION + 1])
async def test_other_version_is_refused_and_left_untouched(tmp_path, version):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/old.db")
    async with engine.begin() as conn:
        await conn.exec_driver_sql("CREATE TABLE timelines (id TEXT PRIMARY KEY)")
        await conn.exec_driver_sql("INSERT INTO timelines VALUES ('kept')")
        await conn.exec_driver_sql(f"PRAGMA user_version = {version}")
    async with engine.begin() as conn:
        with pytest.raises(database.SchemaVersionError, match="another version"):
            await database._check_schema(conn)
    async with engine.begin() as conn:
        assert await _state(conn) == (1, version)
        assert (await conn.exec_driver_sql("SELECT id FROM timelines")).scalar() == "kept"
    await engine.dispose()
