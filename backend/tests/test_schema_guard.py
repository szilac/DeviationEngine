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
    assert version == database.SCHEMA_VERSION == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("version", [0, 1, database.SCHEMA_VERSION + 1])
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


@pytest.mark.asyncio
async def test_initialization_seeds_model_defaults_without_saving_environment_credentials(
    tmp_path, monkeypatch
):
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.db_models import LLMConfigDB, ProviderConnectionDB, TranslationConfigDB

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/settings.db")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "AsyncSessionLocal", session_factory)
    monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "openai")
    monkeypatch.setenv("DEFAULT_LLM_MODEL", "ignored-model")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-env-key")
    monkeypatch.setenv("DEEPL_API_KEY", "deepl-env-key")
    monkeypatch.setenv("DEEPL_API_TIER", "pro")
    monkeypatch.setenv("DEEPL_ENABLED", "true")

    try:
        await database.init_db()
        async with session_factory() as session:
            model = await session.get(LLMConfigDB, 1)
            translation = await session.get(TranslationConfigDB, 1)
            assert (model.provider, model.model_name) == ("google", "gemini-2.5-flash")
            assert (translation.api_tier, translation.enabled) == ("pro", 1)
            assert (await session.scalars(select(ProviderConnectionDB))).all() == []
    finally:
        await engine.dispose()
