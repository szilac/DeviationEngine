"""Ground truth index freshness: manifest, freshness check, background rebuild. No real embeddings."""

import asyncio
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from app import paths
from app.config import get_config
from app.services import rag_index, vector_store_service
from app.services.vector_store_service import VectorStoreService

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _report(name: str, *sections: str) -> str:
    body = "\n\n".join(f"## {title}\n\n{text}" for title, text in sections)
    return f"# Period {name}\n\n{body}\n"


def _write_source(directory: Path, name: str, *sections: str) -> str:
    content = _report(name, *(sections or (("Politics", f"{name} politics"), ("Economy", f"{name} economy"))))
    (directory / f"{name}.md").write_text(content, encoding="utf-8")
    return hashlib.md5(content.encode()).hexdigest()


class FakeEmbeddings:
    """Stands in for the Gemini call; counts texts and can fail on the Nth one."""

    def __init__(self):
        self.calls = 0
        self.fail_at: int | None = None

    def __call__(self, texts, task_type=None, max_retries=5):
        vectors = []
        for text in texts:
            self.calls += 1
            if self.fail_at is not None and self.calls >= self.fail_at:
                raise RuntimeError("quota exhausted")
            digest = hashlib.md5(text.encode()).digest()
            vectors.append([b / 255 for b in digest[:8]])
        return vectors


@pytest.fixture
def sources(tmp_path, monkeypatch):
    directory = tmp_path / "ground_truth"
    directory.mkdir()
    monkeypatch.setattr(paths, "GROUND_TRUTH_DIR", directory)
    return directory


@pytest.fixture
def embeddings(monkeypatch):
    fake = FakeEmbeddings()
    monkeypatch.setattr(VectorStoreService, "_embed_texts", lambda self, *a, **k: fake(*a, **k))
    return fake


@pytest.fixture
def service(tmp_path, monkeypatch, sources, embeddings):
    store = tmp_path / "vector"
    monkeypatch.setenv("VECTOR_STORE_PATH", str(store))
    monkeypatch.setenv("VECTOR_STORE_ENABLED", "true")
    for name in ("EMBEDDING_MODEL", "EMBEDDING_DIMENSIONS", "EMBEDDING_TASK_TYPE", "RAG_CHUNK_SIZE", "RAG_CHUNK_OVERLAP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(vector_store_service, "INDEXING_DELAY_SECONDS", 0)
    created = VectorStoreService()
    monkeypatch.setattr(vector_store_service, "_vector_store_service", created)
    monkeypatch.setattr(rag_index, "_rebuild", rag_index.RebuildState())
    monkeypatch.setattr(rag_index, "_task", None)
    return created


def _chunks(service) -> list[dict]:
    result = service.collections["ground_truth"].get(include=["metadatas"])
    return result["metadatas"]


def _sources_in_index(service) -> set[str]:
    return {meta["source_file"] for meta in _chunks(service)}


def _manifest() -> dict:
    return json.loads(rag_index.manifest_path().read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Freshness check
# ---------------------------------------------------------------------------


def test_no_manifest_means_missing(service, sources):
    _write_source(sources, "1900-1909")
    freshness = rag_index.check_freshness()
    assert freshness.state == "missing"
    assert freshness.new == ["1900-1909"]


def test_manifest_without_a_store_means_missing(tmp_path, monkeypatch, sources):
    monkeypatch.setenv("VECTOR_STORE_PATH", str(tmp_path / "empty-vector"))
    (tmp_path / "empty-vector").mkdir()
    rag_index.write_manifest(rag_index.new_manifest())
    assert rag_index.check_freshness().state == "missing"


@pytest.mark.asyncio
async def test_rebuild_from_nothing_ends_fresh_and_writes_the_manifest(service, sources, embeddings):
    _write_source(sources, "1900-1909")
    _write_source(sources, "1910-1919", ("Only", "one section"))

    result = await rag_index.run_rebuild(service)

    assert result.error is None
    assert result.files_indexed == 2 and result.chunks_indexed == 3
    freshness = rag_index.check_freshness()
    assert freshness.state == "fresh"
    manifest = _manifest()
    assert manifest["embedding_model"] == "gemini-embedding-001"
    assert manifest["embedding_dimensions"] == 768
    assert manifest["embedding_task_type"] == "RETRIEVAL_DOCUMENT"
    assert (manifest["chunk_size"], manifest["chunk_overlap"]) == (800, 50)
    assert manifest["chroma_version"]
    assert manifest["files"]["1900-1909"]["chunks"] == 2
    assert manifest["files"]["1910-1919"]["chunks"] == 1
    assert len(_chunks(service)) == 3 == freshness.chunks


@pytest.mark.asyncio
async def test_adding_changing_and_removing_files_mark_the_index_stale_and_a_rebuild_fixes_it(
    service, sources, embeddings
):
    for name in ("1900-1909", "1910-1919", "1920-1929"):
        _write_source(sources, name)
    await rag_index.run_rebuild(service)
    assert rag_index.check_freshness().state == "fresh"

    _write_source(sources, "1930-1939")
    freshness = rag_index.check_freshness()
    assert (freshness.state, freshness.new, freshness.changed, freshness.removed) == ("stale", ["1930-1939"], [], [])

    _write_source(sources, "1910-1919", ("Politics", "rewritten"))
    freshness = rag_index.check_freshness()
    assert (freshness.new, freshness.changed, freshness.removed) == (["1930-1939"], ["1910-1919"], [])

    (sources / "1920-1929.md").unlink()
    freshness = rag_index.check_freshness()
    assert (freshness.state, freshness.new, freshness.changed, freshness.removed) == (
        "stale", ["1930-1939"], ["1910-1919"], ["1920-1929"],
    )

    result = await rag_index.run_rebuild(service)

    assert result.error is None
    assert (result.files_indexed, result.files_removed) == (2, 1)
    assert rag_index.check_freshness().state == "fresh"
    assert _sources_in_index(service) == {"1900-1909", "1910-1919", "1930-1939"}
    assert set(_manifest()["files"]) == {"1900-1909", "1910-1919", "1930-1939"}
    # the changed file now holds exactly its new chunks
    assert len([m for m in _chunks(service) if m["source_file"] == "1910-1919"]) == 1


@pytest.mark.asyncio
async def test_unchanged_files_cost_no_embedding_calls(service, sources, embeddings):
    _write_source(sources, "1900-1909")
    await rag_index.run_rebuild(service)
    calls = embeddings.calls

    await rag_index.run_rebuild(service)

    assert embeddings.calls == calls


@pytest.mark.asyncio
async def test_leftover_chunks_of_a_file_without_a_manifest_entry_do_not_survive(service, sources, embeddings):
    _write_source(sources, "2024-2025")
    collection = service.collections["ground_truth"]
    collection.add(
        ids=[f"gt_2024-2025_{i}" for i in range(12)] + ["gt_2024-2025_9_3"],
        embeddings=[[0.1] * 8] * 13,
        documents=["leftover"] * 13,
        metadatas=[{"source_file": "2024-2025"}] * 13,
    )

    await rag_index.run_rebuild(service)

    metas = _chunks(service)
    assert len(metas) == 2 == _manifest()["files"]["2024-2025"]["chunks"]
    documents = collection.get()["documents"]
    assert "leftover" not in documents


@pytest.mark.asyncio
async def test_chunks_of_files_nobody_lists_are_removed_even_without_a_manifest(service, sources, embeddings):
    _write_source(sources, "1900-1909")
    service.collections["ground_truth"].add(
        ids=["gt_1800-1809_0"], embeddings=[[0.1] * 8], documents=["gone"], metadatas=[{"source_file": "1800-1809"}],
    )

    await rag_index.run_rebuild(service)

    assert _sources_in_index(service) == {"1900-1909"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "setting, value, reason",
    [
        ("EMBEDDING_MODEL", "other-model", "model"),
        ("EMBEDDING_DIMENSIONS", "256", "dimensions"),
        ("EMBEDDING_TASK_TYPE", "SEMANTIC_SIMILARITY", "task type"),
    ],
)
async def test_changed_embedding_settings_are_incompatible_and_a_rebuild_starts_over(
    service, sources, embeddings, monkeypatch, setting, value, reason
):
    _write_source(sources, "1900-1909")
    await rag_index.run_rebuild(service)
    first_calls = embeddings.calls

    monkeypatch.setenv(setting, value)
    get_config.cache_clear()  # Simulate restarting with the new setting.
    freshness = rag_index.check_freshness()
    assert freshness.state == "incompatible"
    assert reason in freshness.reason.lower()

    result = await rag_index.run_rebuild(service)

    assert result.error is None
    assert embeddings.calls == first_calls * 2  # everything embedded again
    assert rag_index.check_freshness().state == "fresh"
    assert len(_chunks(service)) == 2


def test_a_new_chroma_minor_version_is_incompatible_but_a_patch_is_not(service, sources, monkeypatch):
    _write_source(sources, "1900-1909")
    manifest = rag_index.new_manifest()
    manifest["files"]["1900-1909"] = {"md5": _write_source(sources, "1900-1909"), "chunks": 2}
    rag_index.write_manifest(manifest)

    monkeypatch.setattr(rag_index, "_chroma_version", lambda: "1.4.9")
    assert rag_index.check_freshness().state == "fresh"
    monkeypatch.setattr(rag_index, "_chroma_version", lambda: "1.5.0")
    freshness = rag_index.check_freshness()
    assert freshness.state == "incompatible" and "Chroma" in freshness.reason


def test_a_damaged_manifest_counts_as_missing(service, sources):
    _write_source(sources, "1900-1909")
    rag_index.manifest_path().write_text("{not json", encoding="utf-8")
    assert rag_index.check_freshness().state == "missing"


def test_manifest_is_written_atomically(service, sources, monkeypatch):
    rag_index.write_manifest(rag_index.new_manifest())
    before = rag_index.manifest_path().read_text(encoding="utf-8")

    def broken_replace(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(rag_index.os, "replace", broken_replace)
    manifest = rag_index.new_manifest()
    manifest["files"]["x"] = {"md5": "0", "chunks": 1}
    with pytest.raises(OSError):
        rag_index.write_manifest(manifest)

    assert rag_index.manifest_path().read_text(encoding="utf-8") == before


@pytest.mark.asyncio
async def test_an_unreadable_source_is_not_treated_as_removed(service, sources, embeddings):
    _write_source(sources, "1900-1909")
    _write_source(sources, "1910-1919")
    await rag_index.run_rebuild(service)

    (sources / "1910-1919.md").write_bytes(b"\xff\xfe broken")
    freshness = rag_index.check_freshness()
    assert freshness.state == "fresh" and freshness.removed == []

    await rag_index.run_rebuild(service)
    assert _sources_in_index(service) == {"1900-1909", "1910-1919"}
    assert "1910-1919" in _manifest()["files"]


@pytest.mark.asyncio
async def test_a_missing_sources_directory_never_empties_the_index(service, sources, embeddings):
    _write_source(sources, "1900-1909")
    await rag_index.run_rebuild(service)
    for path in sources.iterdir():
        path.unlink()
    sources.rmdir()

    result = await rag_index.run_rebuild(service)

    assert result.error
    assert _sources_in_index(service) == {"1900-1909"} and "1900-1909" in _manifest()["files"]


@pytest.mark.asyncio
async def test_a_forced_rebuild_is_not_usable_meanwhile(service, sources, embeddings, monkeypatch):
    _write_source(sources, "1900-1909")
    await rag_index.run_rebuild(service)
    gate = asyncio.Event()
    original = VectorStoreService.index_ground_truth_file

    async def slow(self, *args, **kwargs):
        await gate.wait()
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(VectorStoreService, "index_ground_truth_file", slow)

    rag_index.start_rebuild(service, force=True)
    await asyncio.sleep(0)
    status = rag_index.to_capability(rag_index.check_freshness(), auto_update=False)
    assert status.state == "rebuilding" and not status.usable
    gate.set()
    await rag_index.wait_for_rebuild()
    assert rag_index.check_freshness().state == "fresh"


# ---------------------------------------------------------------------------
# Interrupted and concurrent rebuilds, retrieval during and after
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_interrupted_rebuild_keeps_finished_files_and_the_next_one_resumes(service, sources, embeddings):
    for name in ("1900-1909", "1910-1919", "1920-1929", "1930-1939"):
        _write_source(sources, name)
    embeddings.fail_at = 6  # two chunks per file: files 1 and 2 finish, file 3 dies on its second chunk

    result = await rag_index.run_rebuild(service)

    assert result.error and "1920-1929" in result.error
    manifest = _manifest()
    assert set(manifest["files"]) == {"1900-1909", "1910-1919"}
    freshness = rag_index.check_freshness()
    assert freshness.state == "stale" and freshness.new == ["1920-1929", "1930-1939"]
    status = rag_index.to_capability(freshness, auto_update=False)
    assert status.last_error == result.error and status.state == "stale" and status.usable

    embeddings.fail_at = None
    calls = embeddings.calls
    result = await rag_index.run_rebuild(service)

    assert result.error is None
    assert embeddings.calls - calls == 4  # only files 3 and 4
    assert rag_index.check_freshness().state == "fresh"
    assert rag_index.to_capability(rag_index.check_freshness(), auto_update=False).last_error is None
    assert len(_chunks(service)) == 8


@pytest.mark.asyncio
async def test_only_one_rebuild_runs_at_a_time(service, sources, embeddings, monkeypatch):
    _write_source(sources, "1900-1909")
    gate = asyncio.Event()
    original = VectorStoreService.index_ground_truth_file

    async def slow(self, *args, **kwargs):
        await gate.wait()
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(VectorStoreService, "index_ground_truth_file", slow)

    assert rag_index.start_rebuild(service) is True
    assert rag_index.start_rebuild(service) is False  # reports the running one instead of starting another
    with pytest.raises(rag_index.RebuildInProgress):
        await rag_index.run_rebuild(service)
    assert rag_index.rebuild_in_progress()

    await asyncio.sleep(0)
    status = rag_index.to_capability(rag_index.check_freshness(), auto_update=False)
    assert status.state == "rebuilding"
    assert status.progress.total == 1 and status.progress.done == 0 and status.progress.current == "1900-1909"

    gate.set()
    await rag_index.wait_for_rebuild()
    assert not rag_index.rebuild_in_progress()
    assert rag_index.check_freshness().state == "fresh"


@pytest.mark.asyncio
async def test_retrieval_works_during_a_rebuild_and_after_a_failed_one(service, sources, embeddings, monkeypatch):
    from datetime import date

    from app.services.history_service import HistoryService

    for name in ("1900-1909", "1910-1919"):
        _write_source(sources, name)
    await rag_index.run_rebuild(service)

    _write_source(sources, "1920-1929")
    _write_source(sources, "1900-1909", ("Politics", "rewritten"))
    gate = asyncio.Event()
    original = VectorStoreService.index_ground_truth_file

    async def slow(self, *args, **kwargs):
        await gate.wait()
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(VectorStoreService, "index_ground_truth_file", slow)
    history = HistoryService()

    async def retrieve():
        return await history.get_context_for_deviation(
            deviation_date=date(1905, 1, 1), simulation_years=10,
            deviation_description="The treaty is signed", context_mode="rag",
        )

    rag_index.start_rebuild(service)
    await asyncio.sleep(0)
    status = rag_index.to_capability(rag_index.check_freshness(), auto_update=False)
    assert status.state == "rebuilding" and status.usable  # an existing stale index keeps serving

    during = await retrieve()
    assert "1910-1919 politics" in during  # served by the existing chunks, not the legacy fallback

    gate.set()
    await rag_index.wait_for_rebuild()

    _write_source(sources, "1930-1939")
    embeddings.fail_at = embeddings.calls + 1
    result = await rag_index.run_rebuild(service)
    assert result.error
    embeddings.fail_at = None  # only the rebuild's embedding quota ran out
    after = await retrieve()
    assert "1910-1919 politics" in after


@pytest.mark.asyncio
async def test_rebuild_of_an_incompatible_index_is_not_usable_meanwhile(service, sources, embeddings, monkeypatch):
    _write_source(sources, "1900-1909")
    await rag_index.run_rebuild(service)
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "256")
    get_config.cache_clear()  # Simulate restarting with the new setting.
    gate = asyncio.Event()
    original = VectorStoreService.index_ground_truth_file

    async def slow(self, *args, **kwargs):
        await gate.wait()
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(VectorStoreService, "index_ground_truth_file", slow)

    rag_index.start_rebuild(service)
    await asyncio.sleep(0)
    status = rag_index.to_capability(rag_index.check_freshness(), auto_update=False)
    assert status.state == "rebuilding" and not status.usable
    gate.set()
    await rag_index.wait_for_rebuild()


# ---------------------------------------------------------------------------
# Automatic option
# ---------------------------------------------------------------------------


@pytest.fixture
def google(monkeypatch):
    from app.services import connections

    monkeypatch.setattr(connections, "_saved", {})
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-key")


async def _connect_google(db_session):
    from datetime import datetime, timezone

    from app.db_models import ConnectionCheckDB

    db_session.add(ConnectionCheckDB(provider="google", ok=True, checked_at=datetime.now(timezone.utc)))
    await db_session.commit()


@pytest.mark.asyncio
async def test_automatic_update_is_off_by_default(db_session, service, sources, embeddings, google):
    _write_source(sources, "1900-1909")
    await _connect_google(db_session)

    assert await rag_index.auto_update_enabled(db_session) is False
    assert await rag_index.maybe_start_auto_rebuild(db_session) is False
    assert not rag_index.rebuild_in_progress()
    assert embeddings.calls == 0


@pytest.mark.asyncio
async def test_automatic_update_starts_one_rebuild_when_connected_and_stale(
    db_session, service, sources, embeddings, google
):
    _write_source(sources, "1900-1909")
    await _connect_google(db_session)
    await rag_index.set_auto_update(db_session, True)

    assert await rag_index.maybe_start_auto_rebuild(db_session) is True
    assert await rag_index.maybe_start_auto_rebuild(db_session) is False  # one at a time
    await rag_index.wait_for_rebuild()

    assert rag_index.check_freshness().state == "fresh"
    # fresh now: nothing more to do
    assert await rag_index.maybe_start_auto_rebuild(db_session) is False


@pytest.mark.asyncio
async def test_automatic_update_needs_a_connected_google_provider(db_session, service, sources, embeddings, google):
    _write_source(sources, "1900-1909")
    await rag_index.set_auto_update(db_session, True)  # saved, but never tested: not connected

    assert await rag_index.maybe_start_auto_rebuild(db_session) is False
    assert embeddings.calls == 0


@pytest.mark.asyncio
async def test_automatic_update_leaves_incompatible_indexes_to_the_user(
    db_session, service, sources, embeddings, google, monkeypatch
):
    _write_source(sources, "1900-1909")
    await rag_index.run_rebuild(service)
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "256")
    get_config.cache_clear()  # Simulate restarting with the new setting.
    await _connect_google(db_session)
    await rag_index.set_auto_update(db_session, True)

    assert await rag_index.maybe_start_auto_rebuild(db_session) is False


@pytest.mark.asyncio
async def test_automatic_update_setting_is_stored_in_app_settings(db_session):
    from app.db_models import AppSettingDB

    await rag_index.set_auto_update(db_session, True)
    assert (await db_session.get(AppSettingDB, rag_index.AUTO_UPDATE_KEY)).value == "true"
    assert await rag_index.auto_update_enabled(db_session) is True
    await rag_index.set_auto_update(db_session, False)
    assert await rag_index.auto_update_enabled(db_session) is False


# ---------------------------------------------------------------------------
# Carry-over of the owner's index
# ---------------------------------------------------------------------------


def _old_database(path: Path, rows: list[tuple]) -> None:
    with sqlite3.connect(path) as db:
        db.execute(
            """CREATE TABLE vector_store_index (
                id VARCHAR(36) PRIMARY KEY, content_type VARCHAR(20) NOT NULL, content_id VARCHAR(255),
                timeline_id VARCHAR(36), indexed_at DATETIME NOT NULL, chunk_count INTEGER NOT NULL,
                embedding_model VARCHAR(100) NOT NULL, source_hash VARCHAR(32) NOT NULL)"""
        )
        for n, (kind, content_id, chunks, model, md5) in enumerate(rows):
            db.execute(
                "INSERT INTO vector_store_index VALUES (?, ?, ?, NULL, '2026-01-01 00:00:00', ?, ?, ?)",
                (f"id{n}", kind, content_id, chunks, model, md5),
            )


def _export_module():
    sys.path.insert(0, str(SCRIPTS))
    try:
        import export_gt_manifest
    finally:
        sys.path.remove(str(SCRIPTS))
    return export_gt_manifest


def test_export_writes_a_manifest_the_freshness_check_calls_fresh_without_any_embedding(
    tmp_path, service, sources, embeddings
):
    md5_a = _write_source(sources, "1900-1909")
    md5_b = _write_source(sources, "1910-1919")
    old = tmp_path / "old-timelines.db"
    _old_database(old, [
        ("ground_truth", "1900-1909", 2, "gemini-embedding-001", md5_a),
        ("ground_truth", "1910-1919", 2, "gemini-embedding-001", md5_b),
        ("report", "some-generation", 8, "gemini-embedding-001", "x" * 32),
    ])
    store = tmp_path / "vector"  # created by the service fixture: it holds chroma.sqlite3
    assert not rag_index.manifest_path().exists()
    before = old.read_bytes()

    code = _export_module().main(["--db", str(old), "--vector-store", str(store)])

    assert code == 0
    manifest = json.loads((store / rag_index.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["files"] == {"1900-1909": {"md5": md5_a, "chunks": 2}, "1910-1919": {"md5": md5_b, "chunks": 2}}
    assert manifest["embedding_model"] == "gemini-embedding-001"
    freshness = rag_index.check_freshness()
    assert freshness.state == "fresh" and freshness.chunks == 4
    assert embeddings.calls == 0
    assert old.read_bytes() == before  # the old database is only read


def test_export_reports_what_changed_since_the_old_index_and_keeps_an_old_embedding_model(
    tmp_path, service, sources, embeddings
):
    md5_a = _write_source(sources, "1900-1909")
    _write_source(sources, "1910-1919")
    old = tmp_path / "old.db"
    _old_database(old, [
        ("ground_truth", "1900-1909", 2, "old-embedding-model", md5_a),
        ("ground_truth", "1910-1919", 2, "old-embedding-model", "0" * 32),
    ])

    assert _export_module().main(["--db", str(old), "--vector-store", str(tmp_path / "vector")]) == 0

    freshness = rag_index.check_freshness()
    assert freshness.state == "incompatible" and "old-embedding-model" in freshness.reason
    assert freshness.changed == ["1910-1919"]
    assert embeddings.calls == 0


def test_export_refuses_without_ground_truth_rows_a_store_or_to_overwrite(tmp_path, service, sources, capsys):
    mod = _export_module()
    empty = tmp_path / "empty.db"
    _old_database(empty, [("report", "g", 1, "m", "0" * 32)])
    assert mod.main(["--db", str(empty), "--vector-store", str(tmp_path / "vector")]) == 1

    old = tmp_path / "old.db"
    _old_database(old, [("ground_truth", "1900-1909", 1, "gemini-embedding-001", "0" * 32)])
    assert mod.main(["--db", str(old), "--vector-store", str(tmp_path / "no-store")]) == 1
    assert not (tmp_path / "no-store" / rag_index.MANIFEST_NAME).exists()

    assert mod.main(["--db", str(old), "--vector-store", str(tmp_path / "vector")]) == 0
    assert mod.main(["--db", str(old), "--vector-store", str(tmp_path / "vector")]) == 1
    assert mod.main(["--db", str(old), "--vector-store", str(tmp_path / "vector"), "--overwrite"]) == 0


def test_export_accepts_a_relative_database_path(tmp_path, service, sources, monkeypatch):
    md5 = _write_source(sources, "1900-1909")
    _old_database(tmp_path / "old.db", [("ground_truth", "1900-1909", 2, "gemini-embedding-001", md5)])
    monkeypatch.chdir(tmp_path)

    assert _export_module().main(["--db", "old.db", "--vector-store", str(tmp_path / "vector")]) == 0


def test_export_refuses_a_database_with_two_embedding_models(tmp_path, service, sources):
    old = tmp_path / "old.db"
    _old_database(old, [
        ("ground_truth", "1900-1909", 1, "model-a", "0" * 32),
        ("ground_truth", "1910-1919", 1, "model-b", "0" * 32),
    ])
    assert _export_module().main(["--db", str(old), "--vector-store", str(tmp_path / "vector")]) == 1


# ---------------------------------------------------------------------------
# Static guarantees
# ---------------------------------------------------------------------------


def test_no_ground_truth_rows_and_no_chroma_sqlite_read_remain():
    app = Path(__file__).resolve().parent.parent / "app"
    text = "\n".join(path.read_text(encoding="utf-8") for path in app.rglob("*.py"))
    assert "ground_truth_chunk_count" not in text
    assert "chroma.sqlite3" in (app / "services" / "rag_index.py").read_text(encoding="utf-8")  # existence check only
    assert "sqlite3.connect" not in (app / "services" / "rag_index.py").read_text(encoding="utf-8")
    assert 'content_type == "ground_truth"' not in text
    assert "all-MiniLM" not in text
    assert "fully offline" not in text
    from app.db_models import VectorStoreIndexDB

    assert "ground_truth" not in str(VectorStoreIndexDB.__table__.constraints)
