"""Schema version guard: an empty database gets the schema, any other version is refused."""

from unittest.mock import AsyncMock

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
    assert version == database.SCHEMA_VERSION == 10


@pytest.mark.asyncio
@pytest.mark.parametrize("version", [0, 1, 2, 3, 4, 5, 6, 9, database.SCHEMA_VERSION + 1])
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
async def test_fresh_profile_starts_without_a_global_model_or_saved_environment_credentials(
    tmp_path, monkeypatch
):
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app import main
    from app.db_models import ProviderConnectionDB, TranslationConfigDB
    from app.exceptions import NotConnectedError
    from app.services import generation_jobs
    from app.services.llm_service import resolve_model

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/settings.db")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "AsyncSessionLocal", session_factory)
    monkeypatch.setattr(main, "AsyncSessionLocal", session_factory)
    monkeypatch.setattr(main.capabilities, "recheck_notebooklm", AsyncMock())
    monkeypatch.setattr(generation_jobs, "AsyncSessionLocal", session_factory)
    monkeypatch.setenv("VECTOR_STORE_ENABLED", "false")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "")  # Unused tuning cannot block disabled RAG.
    monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "openai")
    monkeypatch.setenv("DEFAULT_LLM_MODEL", "ignored-model")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-env-key")
    monkeypatch.setenv("DEEPL_API_KEY", "deepl-env-key")
    monkeypatch.setenv("DEEPL_API_TIER", "pro")
    monkeypatch.setenv("DEEPL_ENABLED", "true")

    try:
        async with main.app.router.lifespan_context(main.app):
            async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
                selection = (await client.get("/api/llm-config")).json()
                assert (selection["provider"], selection["model_name"]) == (None, None)
                response = await client.post("/api/novellas/example/continue", json={"generation_ids": ["example"]})
                assert response.status_code == 409
                assert response.json()["code"] == "not_connected"
                assert "provider" not in response.json()
                response = await client.post("/api/generate-timeline", json={
                    "deviation_date": "1914-06-28",
                    "deviation_description": "Franz Ferdinand escapes unharmed in Sarajevo.",
                    "simulation_years": 10,
                    "scenario_type": "local_deviation",
                    "context_mode": "full",
                })
                assert response.status_code == 409, response.text
                assert response.json()["code"] == "not_connected"
                assert (await client.get("/api/jobs")).json() == []
                health = await client.get("/api/health")
                assert health.status_code == 200
                assert health.json()["status"] == "healthy"
                monkeypatch.setenv("VECTOR_STORE_ENABLED", "true")
                settings = await client.get("/api/debug-settings")
                assert settings.json()["vector_store_enabled"] is False
                timelines = await client.get("/api/timelines")
                assert timelines.status_code == 200

            async with session_factory() as session:
                with pytest.raises(NotConnectedError, match="No model selected"):
                    await resolve_model(session)
                translation = await session.get(TranslationConfigDB, 1)
                assert (translation.api_tier, translation.enabled) == ("pro", 1)
                assert (await session.scalars(select(ProviderConnectionDB))).all() == []
    finally:
        await engine.dispose()
