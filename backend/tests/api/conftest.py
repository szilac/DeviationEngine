"""
Pytest configuration and fixtures for API endpoint tests.

Provides FastAPI TestClient and mock services for testing routers.
"""

from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from httpx import AsyncClient, ASGITransport
from pydantic_ai.models.test import TestModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

from app.main import app
from app.database import get_db
from app.services import llm_service, vector_store_service
from tests.api.generation_helpers import OUTPUTS


@pytest_asyncio.fixture
async def async_engine(async_engine, tmp_path, request):
    """Use a file database so API requests can overlap generation tasks."""
    if "job_db" not in request.fixturenames:
        yield async_engine
        return

    from app.database import Base

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/api.db", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
def job_db(async_engine, monkeypatch):
    """Keep the request session separate from the generation worker's session."""
    from app.services import generation_jobs

    factory = async_sessionmaker(async_engine, expire_on_commit=False)
    monkeypatch.setattr(generation_jobs, "AsyncSessionLocal", factory)

    async def request_db():
        async with factory() as session:
            yield session
            await session.commit()

    app.dependency_overrides[get_db] = request_db
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def job_client(job_db, monkeypatch):
    from app.services.generation_jobs import stop_jobs

    monkeypatch.setattr(app.router, "on_startup", [])
    monkeypatch.setattr(app.router, "on_shutdown", [stop_jobs])
    with TestClient(app) as client:
        yield client


@pytest_asyncio.fixture
async def async_job_client(job_db):
    from app.services.generation_jobs import stop_jobs

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        try:
            yield client
        finally:
            await stop_jobs()


# ============================================================================
# FastAPI TestClient Fixtures
# ============================================================================


@pytest.fixture
def override_get_db(db_session: AsyncSession):
    """Override get_db dependency to use test database."""
    async def _override_get_db():
        yield db_session
    return _override_get_db


@pytest.fixture
def test_client(override_get_db, monkeypatch):
    """
    Create FastAPI TestClient with test database.

    Uses dependency override to inject test database session.
    """
    app.dependency_overrides[get_db] = override_get_db

    monkeypatch.setattr(app.router, "on_startup", [])
    monkeypatch.setattr(app.router, "on_shutdown", [])
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def async_test_client(override_get_db) -> AsyncGenerator[AsyncClient, None]:
    """
    Create async FastAPI test client for async operations.

    Useful for testing async endpoints with streaming responses.
    """
    app.dependency_overrides[get_db] = override_get_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


# ============================================================================
# Mock Service Fixtures
# ============================================================================


@pytest.fixture
def mocked_agents(monkeypatch):
    async def model_for(db, agent_type, *args, **kwargs):
        return TestModel(custom_output_args=OUTPUTS[getattr(agent_type, "value", agent_type)])

    monkeypatch.setattr(llm_service, "resolve_model", model_for)
    monkeypatch.setattr(llm_service, "validate_model_connection", AsyncMock())
    store = SimpleNamespace(enabled=False)
    monkeypatch.setattr(vector_store_service, "get_vector_store_service", lambda: store)


@pytest.fixture
def mock_historian_agent():
    """Mock Historian Agent responses with predictable output."""
    with patch("app.agents.historian_agent.generate_report_from_deviation") as mock:
        mock.return_value = {
            "executive_summary": "Test executive summary from mock",
            "political_changes": "Test political changes from mock",
            "economic_impacts": "Test economic impacts from mock",
            "social_developments": "Test social developments from mock",
            "technological_shifts": "Test technological shifts from mock",
            "conflicts_and_wars": "Test conflicts from mock",
            "key_figures": "Test key figures from mock",
            "long_term_implications": "Test implications from mock",
        }
        yield mock


@pytest.fixture
def mock_storyteller_agent():
    """Mock Storyteller Agent responses with predictable narrative."""
    with patch("app.agents.storyteller_agent.generate_narrative") as mock:
        mock.return_value = "This is a test narrative generated by the mock storyteller agent."
        yield mock


@pytest.fixture
def mock_skeleton_agent():
    """Mock Skeleton Agent responses with predictable events."""
    with patch("app.agents.skeleton_agent.generate_skeleton_events") as mock:
        mock.return_value = [
            {
                "event_date": "1914-06-28",
                "event_year": 0,
                "location": "Sarajevo",
                "description": "Mock event 1",
                "event_order": 0,
            },
            {
                "event_date": "1914-08-01",
                "event_year": 0,
                "location": "Vienna",
                "description": "Mock event 2",
                "event_order": 1,
            },
        ]
        yield mock


@pytest.fixture
def mock_illustrator_agent():
    """Mock Illustrator Agent responses with predictable image prompts."""
    with patch("app.agents.illustrator_agent.generate_image_prompts") as mock:
        mock.return_value = [
            {
                "prompt_text": "Mock image prompt 1",
                "event_year": 0,
                "title": "Mock Image 1",
                "description": "Description for mock image 1",
            },
            {
                "prompt_text": "Mock image prompt 2",
                "event_year": 5,
                "title": "Mock Image 2",
                "description": "Description for mock image 2",
            },
        ]
        yield mock


@pytest.fixture
def mock_script_writer_agent():
    """Mock Script Writer Agent responses with predictable audio scripts."""
    with patch("app.agents.script_writer_agent.generate_script") as mock:
        mock.return_value = "This is a mock audio script generated for testing."
        yield mock


@pytest.fixture
def mock_translator_agent():
    """Mock Translator Agent responses with predictable translations."""
    with patch("app.agents.translator_agent.translate_content") as mock:
        mock.return_value = "Ez egy teszt fordítás a mock ügynöktől."
        yield mock


@pytest.fixture
def mock_deepl_service():
    """Mock DeepL API calls for translation tests."""
    with patch("app.services.deepl_service.translate_text") as mock:
        mock.return_value = "Mock DeepL translation"
        yield mock


@pytest.fixture
def mock_llm_service():
    """Mock LLM service for predictable API responses."""
    with patch("app.services.llm_service.get_completion") as mock:
        mock.return_value = "Mock LLM completion response"
        yield mock


@pytest.fixture
def mock_pollinations_api():
    """Mock Pollinations.ai image generation API."""
    with patch("app.services.media_service.generate_image_url") as mock:
        mock.return_value = "https://mock-pollinations.ai/image123.jpg"
        yield mock


@pytest.fixture
def mock_google_tts():
    """Mock Google TTS API for audio generation."""
    with patch("app.services.audio_service.generate_audio_file") as mock:
        mock.return_value = {
            "file_path": "/data/audio/mock_audio_123.mp3",
            "duration_seconds": 180,
        }
        yield mock


@pytest.fixture
def mock_orchestrator():
    """Mock Orchestrator for workflow testing."""
    with patch("app.agents.orchestrator.run_workflow") as mock:
        mock.return_value = {
            "status": "completed",
            "result": "Mock workflow result",
        }
        yield mock


# ============================================================================
# Helper Fixtures for Common Test Scenarios
# ============================================================================


@pytest.fixture
def sample_deviation_request():
    """Sample deviation request for timeline generation tests."""
    return {
        "deviation_date": "1914-06-28",
        "deviation_description": "Franz Ferdinand survives the assassination attempt",
        "simulation_years": 10,
        "scenario_type": "local_deviation",
        "narrative_mode": "basic",
    }


@pytest.fixture
def sample_skeleton_request():
    """Sample skeleton generation request."""
    return {
        "deviation_date": "1914-06-28",
        "deviation_description": "Franz Ferdinand survives the assassination attempt",
        "simulation_years": 10,
        "scenario_type": "local_deviation",
    }


@pytest.fixture
def sample_extension_request(timeline_db):
    """Sample timeline extension request."""
    return {
        "timeline_id": timeline_db.id,
        "additional_years": 10,
        "context": "Focus on economic development",
        "narrative_mode": "basic",
    }


@pytest.fixture
def sample_image_generation_request(timeline_db):
    """Sample image generation request."""
    return {
        "timeline_id": timeline_db.id,
        "num_images": 5,
        "focus_areas": ["political", "economic"],
    }


@pytest.fixture
def sample_audio_script_request(timeline_db):
    """Sample audio script generation request."""
    return {
        "generation_ids": [timeline_db.generations[0].id],
        "preset_id": "preset-documentary",
        "custom_instructions": "Focus on key events",
    }


# ============================================================================
# Utility Fixtures
# ============================================================================


@pytest.fixture
def assert_response_model():
    """Helper function to assert response matches Pydantic model."""
    def _assert_response_model(response_data: dict, model_class):
        """Validate response data against Pydantic model."""
        try:
            model_instance = model_class(**response_data)
            return model_instance
        except Exception as e:
            pytest.fail(f"Response does not match {model_class.__name__}: {e}")

    return _assert_response_model


@pytest.fixture
def assert_db_count():
    """Helper function to assert database record count."""
    async def _assert_db_count(db_session: AsyncSession, model_class, expected_count: int):
        """Count records of given model in database."""
        from sqlalchemy import select, func
        result = await db_session.execute(select(func.count()).select_from(model_class))
        actual_count = result.scalar()
        assert actual_count == expected_count, (
            f"Expected {expected_count} {model_class.__name__} records, "
            f"found {actual_count}"
        )

    return _assert_db_count
