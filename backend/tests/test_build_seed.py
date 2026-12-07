"""Offline release-seed tests and a scratch profile for the runtime smoke check."""

import asyncio
import hashlib
import io
import json
import os
import shutil
import socket
import sqlite3
import struct
import subprocess
import tarfile
import wave
from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

import chromadb
import pytest
from chromadb.config import Settings
from scripts import build_seed
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

BACKEND = Path(__file__).resolve().parents[1]
TIMELINE = "a3301fb8-817b-4069-8c82-c09ae15cb411"
GENERATION = "b3301fb8-817b-4069-8c82-c09ae15cb411"
CHARACTER = "c3301fb8-817b-4069-8c82-c09ae15cb411"
SCRIPT = "d3301fb8-817b-4069-8c82-c09ae15cb411"
CHAT = "e3301fb8-817b-4069-8c82-c09ae15cb411"
TITLE = "Seed Example"
WAL_TITLE = "Committed WAL example"
AUDIO = "audio/example/clip.wav"
FAKE_KEY = "AIza" + "X" * 35
FAKE_URL = "https://example.invalid/fixture-endpoint"
GENERATED = ("generated_reports", "generated_narratives", "historical_figures")
FOREIGN_ENTRY = "release-test-foreign-entry"
FOREIGN_TIMELINE = "a6204561-a22d-49b3-ac74-d75c19875afe"
UNOWNED_ENTRY = "release-test-unowned-entry"
DELETED_ENTRY = "release-test-deleted-entry"
DELETED_TIMELINE = "8d2954e9-bfa0-487c-9f8d-43e69ec82a31"
DELETED_DOCUMENT = "release test distinct deleted vector document"
DELETED_MARKERS = (DELETED_ENTRY, DELETED_TIMELINE, DELETED_DOCUMENT)


async def create_profile(data_dir: Path, defaults: Path | None = None) -> None:
    from app import db_models as db
    from app.database import AsyncSessionLocal, init_db
    from app.paths import GROUND_TRUTH_DIR
    from app.services import rag_index

    await init_db()
    if defaults is not None:
        shutil.copyfile(data_dir / "timelines.db", defaults)
    audio = data_dir / AUDIO
    audio.parent.mkdir(parents=True)
    with wave.open(str(audio), "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        stream.writeframes(struct.pack("<800h", *([0] * 800)))
    (audio.parent / "stray.wav").write_bytes(b"stray")
    for folder in ("eval", "agent_prompts"):
        (data_dir / folder).mkdir()
        (data_dir / folder / "private.txt").write_text("private", encoding="utf-8")

    async with AsyncSessionLocal() as session:
        session.add(
            db.TimelineDB(
                id=TIMELINE,
                timeline_name=TITLE,
                root_deviation_date="1914-06-28",
                root_deviation_description="A scratch example",
                scenario_type="local_deviation",
            )
        )
        await session.flush()
        session.add_all(
            [
                db.GenerationDB(
                    id=GENERATION,
                    timeline_id=TIMELINE,
                    generation_order=1,
                    generation_type="initial",
                    start_year=1914,
                    end_year=1915,
                    period_years=1,
                    executive_summary="Example report",
                    political_changes="Politics",
                    conflicts_and_wars="Conflicts",
                    economic_impacts="Economy",
                    social_developments="Society",
                    technological_shifts="Technology",
                    key_figures="Figures",
                    long_term_implications="Implications",
                    narrative_prose="Example narrative",
                ),
                db.CharacterDB(
                    id=CHARACTER, timeline_id=TIMELINE, name="Example Character"
                ),
                db.AudioScriptDB(
                    id=SCRIPT,
                    generation_ids=[GENERATION],
                    title="Example script",
                    script_content="Example narration.",
                    script_structure="single_voice",
                    word_count=2,
                    estimated_duration_seconds=1,
                ),
                db.RippleMapDB(
                    timeline_id=TIMELINE, included_generation_ids=[GENERATION]
                ),
                db.VectorStoreIndexDB(
                    content_type="report",
                    content_id=GENERATION,
                    timeline_id=TIMELINE,
                    chunk_count=1,
                    source_hash="test",
                ),
                db.ProviderConnectionDB(provider="google", api_key=FAKE_KEY),
                db.ProviderConnectionDB(provider="cliproxy", base_url=FAKE_URL),
                db.ConnectionCheckDB(
                    provider="google", checked_at=datetime.now(timezone.utc), ok=True
                ),
                db.GenerationJobDB(
                    kind="timeline",
                    label="Owner job",
                    status="completed",
                    request={},
                    stages=[],
                    stage_outputs={},
                    created_at=datetime.now(timezone.utc),
                ),
                db.NotebookLMJobDB(
                    timeline_id=TIMELINE,
                    generation_ids=[GENERATION],
                    nlm_format="deep_dive",
                    nlm_length="default",
                ),
                db.TranslationUsageDB(year_month="2026-01", characters_used=10),
                db.AgentLLMConfigDB(
                    agent_type="historian", provider="google", model_name="owner-model"
                ),
                db.EnabledModelDB(
                    provider="google", model_id="owner-model", source="manual"
                ),
                db.AppSettingDB(key="rag_auto_update", value="true"),
            ]
        )
        await session.flush()
        model = await session.get(db.LLMConfigDB, 1)
        model.provider, model.model_name = "google", "owner-model"
        translation = await session.get(db.TranslationConfigDB, 1)
        translation.api_tier, translation.enabled = "pro", 1
        session.add_all(
            [
                db.ChatSessionDB(
                    id=CHAT,
                    character_id=CHARACTER,
                    timeline_id=TIMELINE,
                    character_year_context=1915,
                ),
                db.CharacterChunkDB(
                    character_id=CHARACTER,
                    chunk_type="biography",
                    content="Example biography",
                ),
                db.AudioFileDB(
                    script_id=SCRIPT,
                    source_type="original",
                    language_code="en",
                    audio_local_path=str(audio),
                    audio_url=f"/{AUDIO}",
                    file_size_bytes=audio.stat().st_size,
                    duration_seconds=1,
                    format="wav",
                    voice_model="fixture",
                    model_provider="google",
                    model_name="fixture",
                ),
            ]
        )
        await session.flush()
        session.add(
            db.ChatMessageDB(session_id=CHAT, role="user", content="Example chat")
        )
        await session.commit()

    store = data_dir / "vector_store"
    client = chromadb.PersistentClient(
        path=str(store), settings=Settings(anonymized_telemetry=False)
    )
    files = sorted(
        path
        for path in GROUND_TRUTH_DIR.glob("*.md")
        if rag_index.SOURCE_NAME.match(path.stem)
    )
    manifest_files = {
        path.stem: {
            "md5": rag_index.content_hash(path.read_text(encoding="utf-8")),
            "chunks": int(index < 2),
        }
        for index, path in enumerate(files)
    }
    truth = client.create_collection(
        "ground_truth_events", metadata={"description": "Collection for ground_truth"}
    )
    embedding = [0.1] * rag_index.current_settings()["embedding_dimensions"]
    truth.add(
        ids=["truth-1", "truth-2"],
        embeddings=[embedding] * 2,
        metadatas=[{"source_file": path.stem} for path in files[:2]],
    )
    for name in GENERATED:
        collection = client.create_collection(
            name,
            metadata={"description": f"Fixture collection {name}"},
            configuration={"hnsw": {"space": "cosine", "ef_search": 71}},
        )
        collection.add(
            ids=["example", FOREIGN_ENTRY, UNOWNED_ENTRY, DELETED_ENTRY],
            embeddings=[embedding] * 4,
            documents=["Kept vector document", "Foreign prose", None, DELETED_DOCUMENT],
            metadatas=[
                {"timeline_id": TIMELINE},
                {"timeline_id": FOREIGN_TIMELINE},
                {"kind": "test"},
                {"timeline_id": DELETED_TIMELINE},
            ],
        )
        collection.delete(ids=[DELETED_ENTRY])
    rag_index.write_manifest(rag_index.new_manifest(manifest_files), directory=store)
    client._system.stop()
    client._identifier_to_system.pop(client._identifier)


@contextmanager
def scratch_database(data_dir):
    from app import database

    data_dir.mkdir(parents=True)
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{data_dir / 'timelines.db'}",
        poolclass=NullPool,
    )
    event.listen(engine.sync_engine, "connect", database.set_sqlite_pragma)
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(database, "engine", engine)
            patch.setattr(
                database,
                "AsyncSessionLocal",
                async_sessionmaker(engine, expire_on_commit=False),
            )
            yield
    finally:
        asyncio.run(engine.dispose())


@pytest.fixture(scope="module")
def fixture_environment(tmp_path_factory):
    from app import paths
    from app.config import get_config

    corpus = tmp_path_factory.mktemp("seed-corpus")
    (corpus / "1910-1914.md").write_text(
        "First fixture ground-truth report.\n", encoding="utf-8"
    )
    (corpus / "1915-1919.md").write_text(
        "Second fixture ground-truth report.\n", encoding="utf-8"
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(paths, "GROUND_TRUTH_DIR", corpus)
        patch.setenv("EMBEDDING_DIMENSIONS", "8")
        # Small local batches do not need a full pool of BLAS or Tokio workers.
        patch.setenv("OPENBLAS_NUM_THREADS", "1")
        patch.setenv("OMP_NUM_THREADS", "1")
        patch.setenv("TOKIO_WORKER_THREADS", "2")
        get_config.cache_clear()
        yield
    get_config.cache_clear()


@pytest.fixture(scope="module")
def seed_fixture(tmp_path_factory, fixture_environment):
    from app.config import get_config

    root = tmp_path_factory.mktemp("seed-fixture")
    source, defaults = root / "source", root / "defaults.db"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DEEPL_API_TIER", "free")
        patch.setenv("DEEPL_ENABLED", "false")
        get_config.cache_clear()
        with scratch_database(source):
            asyncio.run(create_profile(source, defaults))
    get_config.cache_clear()
    return source, defaults


@pytest.fixture(scope="module")
def base_profile(seed_fixture):
    return seed_fixture[0]


@pytest.fixture(scope="module")
def fresh_defaults(seed_fixture):
    return seed_fixture[1]


def copy_profile(base_profile, destination):
    source = shutil.copytree(base_profile, destination)
    with closing(sqlite3.connect(source / "timelines.db")) as db, db:
        db.execute(
            "UPDATE audio_files SET audio_local_path = ?", (str(source / AUDIO),)
        )
    return source


@pytest.fixture
def profile(base_profile, tmp_path):
    return copy_profile(base_profile, tmp_path / "source")


def invoke_build(profile, out, defaults, scratch):
    """Run the CLI's build in-process using the fixture's initialized defaults."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    stdout, stderr = io.StringIO(), io.StringIO()
    scratch.mkdir()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = build_seed._run_build(profile, out, port, scratch, defaults=defaults)
    return subprocess.CompletedProcess([], status, stdout.getvalue(), stderr.getvalue())


@pytest.fixture
def build(fresh_defaults, tmp_path):
    return partial(invoke_build, defaults=fresh_defaults, scratch=tmp_path / "builder")


@pytest.fixture(scope="module")
def built_bundle(base_profile, fresh_defaults, tmp_path_factory):
    from app.config import get_config

    root = tmp_path_factory.mktemp("seed-bundle")
    source = copy_profile(base_profile, root / "source")
    out, scratch = root / "out", root / "builder"
    with closing(sqlite3.connect(source / "timelines.db")) as db:
        with db:
            db.execute("UPDATE timelines SET timeline_name = ?", (WAL_TITLE,))
        assert (source / "timelines.db-wal").stat().st_size > 0
        before = file_hashes(source)
        result = invoke_build(source, out, fresh_defaults, scratch)
        assert result.returncode == 0, result.stderr
        assert file_hashes(source) == before
    get_config.cache_clear()
    return out, result, scratch / "installed"


@pytest.fixture
def reuse_rebuilt_store(built_bundle, monkeypatch):
    """Reuse the verified writer output for tests of the later build stages."""
    out, _, installed = built_bundle
    rebuilt = installed.parent / "bundle" / "data" / "vector_store"
    counts = {"ground_truth_events": 2, **dict.fromkeys(GENERATED, 1)}

    def reuse(source, store, timeline_ids, scanner):
        shutil.copytree(rebuilt, store)
        return counts

    monkeypatch.setattr(build_seed, "_rebuild_collections", reuse)
    return out


def file_hashes(directory):
    return {
        path.relative_to(directory): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in directory.rglob("*")
        if path.is_file()
    }


def test_build_seed_round_trip(base_profile, built_bundle, tmp_path):
    profile = base_profile
    source_db = profile / "vector_store" / "chroma.sqlite3"
    with closing(
        sqlite3.connect(source_db.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        (queued_metadata,) = db.execute(
            "SELECT metadata FROM embeddings_queue WHERE id = ? AND metadata IS NOT NULL LIMIT 1",
            (DELETED_ENTRY,),
        ).fetchone()
        assert (
            DELETED_TIMELINE in queued_metadata and DELETED_DOCUMENT in queued_metadata
        )
    out, result, installed = built_bundle
    (archive,) = out.glob("deviation-seed-????????.tar.gz")
    sidecar = archive.with_suffix(".gz.sha256")
    assert set(out.iterdir()) == {archive, sidecar}
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert sidecar.read_text() == f"{digest}  {archive.name}\n"
    assert all(
        value in result.stdout
        for value in (str(archive), str(sidecar), digest, WAL_TITLE)
    )

    extracted = tmp_path / "extracted"
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getmembers()
        assert members[0].name == "manifest.json"
        assert [m.name for m in members[1:]] == sorted(m.name for m in members[1:])
        assert all(m.uid == m.gid == 0 and not m.uname and not m.gname for m in members)
        assert all(m.mode == (0o755 if m.isdir() else 0o644) for m in members)
        assert all(m.isdir() or m.isfile() for m in members)
        assert not any(m.name.endswith(("-wal", "-shm", ".seed.lock")) for m in members)
        bundle.extractall(extracted, filter="data")
    for name in file_hashes(extracted):
        data = (extracted / name).read_bytes()
        for value in (
            FAKE_KEY,
            FOREIGN_ENTRY,
            FOREIGN_TIMELINE,
            UNOWNED_ENTRY,
            *DELETED_MARKERS,
        ):
            assert value.encode() not in data

    assert (installed / AUDIO).read_bytes() == (profile / AUDIO).read_bytes()
    assert {
        path.relative_to(installed).as_posix()
        for path in (installed / "audio").rglob("*")
        if path.is_file()
    } == {AUDIO}
    assert sorted(path.name for path in installed.iterdir()) == [
        ".seed.lock",
        "audio",
        "timelines.db",
        "vector_store",
    ]
    store = installed / "vector_store"
    gt_manifest = "ground_truth_manifest.json"
    assert (store / gt_manifest).read_bytes() == (
        profile / "vector_store" / gt_manifest
    ).read_bytes()

    from app.database import SCHEMA_VERSION

    with closing(sqlite3.connect(installed / "timelines.db")) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
        for table in (
            "provider_connections",
            "connection_checks",
            "translation_usage",
            "notebooklm_jobs",
            "generation_jobs",
            "agent_llm_configs",
            "enabled_models",
            "app_settings",
        ):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        for table, field, value in (
            ("llm_config", "provider", None),
            ("llm_config", "model_name", None),
            ("translation_config", "api_tier", "free"),
            ("translation_config", "enabled", 0),
            ("timelines", "timeline_name", WAL_TITLE),
            ("generations", "executive_summary", "Example report"),
            ("characters", "name", "Example Character"),
            ("character_chunks", "content", "Example biography"),
            ("chat_messages", "content", "Example chat"),
            ("ripple_maps", "timeline_id", TIMELINE),
            ("audio_scripts", "title", "Example script"),
            ("audio_files", "audio_local_path", AUDIO),
            ("vector_store_index", "content_id", GENERATION),
        ):
            assert db.execute(f"SELECT {field} FROM {table}").fetchall() == [(value,)]

    counts = {"ground_truth_events": 2, **dict.fromkeys(GENERATED, 1)}
    client = chromadb.PersistentClient(
        path=str(store), settings=Settings(anonymized_telemetry=False)
    )
    assert {
        collection.name: collection.count() for collection in client.list_collections()
    } == counts
    for name in GENERATED:
        collection = client.get_or_create_collection(
            name, metadata={"description": "app default"}
        )
        assert collection.metadata == {"description": f"Fixture collection {name}"}
        assert collection.configuration["hnsw"]["space"] == "cosine"
        assert collection.configuration["hnsw"]["ef_search"] == 71
        vector = collection.get(include=["embeddings", "documents", "metadatas"])
        assert vector["ids"] == ["example"]
        assert vector["documents"] == ["Kept vector document"]
        assert vector["metadatas"] == [{"timeline_id": TIMELINE}]
        assert vector["embeddings"][0].tolist() == pytest.approx(
            [0.1]
            * json.loads((store / gt_manifest).read_text())["embedding_dimensions"]
        )

    manifest = json.loads((extracted / "manifest.json").read_text())
    ground_truth = json.loads((store / gt_manifest).read_text())
    assert (
        datetime.fromisoformat(manifest.pop("created_at")).utcoffset().total_seconds()
        == 0
    )
    assert manifest == {
        "format": 1,
        "schema_version": SCHEMA_VERSION,
        "chroma_version": chromadb.__version__,
        "embedding_model": ground_truth["embedding_model"],
        "embedding_dimensions": ground_truth["embedding_dimensions"],
        "source_reports": sorted(ground_truth["files"]),
        "timelines": [{"id": TIMELINE, "name": WAL_TITLE}],
        "collections": counts,
    }


@pytest.mark.parametrize(
    ("statement", "key", "rule"),
    [
        (
            "UPDATE chat_messages SET content = ?",
            "sk-ant-" + "Q" * 24,
            "Anthropic key shape",
        ),
        (
            "UPDATE generations SET executive_summary = ?",
            FAKE_URL,
            "source provider base_url",
        ),
    ],
    ids=["key-shape", "source-base-url"],
)
def test_build_seed_refuses_secrets_in_kept_content(
    profile, tmp_path, build, statement, key, rule
):
    with closing(sqlite3.connect(profile / "timelines.db")) as db, db:
        db.execute(statement, (key,))
    result = build(profile, tmp_path / "out")
    assert result.returncode != 0
    assert f"data/timelines.db: {rule}" in result.stderr
    leaked = key in result.stderr + result.stdout
    assert not leaked
    assert not list((tmp_path / "out").glob("*"))


def test_build_seed_scans_vector_store_binary_files(
    profile, tmp_path, monkeypatch, build
):
    key = "test-provider-value-that-does-not-look-like-a-key"
    monkeypatch.setenv("OPENAI_API_KEY", key)
    with build_seed._open_chroma(profile / "vector_store") as client:
        reports = client.get_collection("generated_reports", embedding_function=None)
        stored = reports.get(ids=["example"], include=["embeddings"])
        reports.update(
            ids=["example"], embeddings=stored["embeddings"], documents=[key]
        )
    result = build(profile, tmp_path / "out")
    assert result.returncode != 0
    assert (
        "data/vector_store/chroma.sqlite3: process provider key (OPENAI_API_KEY)"
        in result.stderr
    )
    leaked = key in result.stderr + result.stdout
    assert not leaked
    assert not list((tmp_path / "out").glob("*"))


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        (FOREIGN_ENTRY, "excluded vector entry"),
        (FOREIGN_TIMELINE, "excluded vector timeline"),
    ],
    ids=["entry-id", "timeline-id"],
)
def test_build_seed_refuses_excluded_vector_values_in_kept_files(
    profile, tmp_path, build, value, rule
):
    with closing(sqlite3.connect(profile / "timelines.db")) as db, db:
        db.execute("UPDATE chat_messages SET content = ?", (value,))
    result = build(profile, tmp_path / "out")
    assert result.returncode == 1
    assert f"data/timelines.db: {rule}" in result.stderr
    leaked = value in result.stderr + result.stdout
    assert not leaked
    assert not list((tmp_path / "out").glob("*"))


@pytest.mark.parametrize(
    ("condition", "message"),
    [
        ("missing database", "no timelines.db"),
        ("wrong schema", "Database schema version is 0"),
        ("missing vector store", "no Chroma vector store"),
        ("missing manifest", "no ground_truth_manifest.json"),
        ("unknown collection", "Unknown Chroma collection: private_collection"),
        ("missing ground truth", "no ground_truth_events collection"),
        ("missing audio", "Referenced audio file is missing"),
        ("external audio", "outside the profile's audio directory"),
        ("embedding mismatch", "embedding settings mismatch: embedding_dimensions"),
        ("stale index", "ground-truth index is stale"),
        ("incompatible Chroma", "ground-truth index is incompatible"),
        ("empty profile", "at least one timeline"),
    ],
)
def test_build_seed_refusals(
    profile, base_profile, tmp_path, monkeypatch, build, request, condition, message
):
    db_path = profile / "timelines.db"
    store = profile / "vector_store"
    manifest_path = store / "ground_truth_manifest.json"
    match condition:
        case "missing database":
            db_path.unlink()
        case "wrong schema":
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("PRAGMA user_version=0")
        case "missing vector store":
            shutil.rmtree(store)
        case "missing manifest":
            manifest_path.unlink()
        case "unknown collection" | "missing ground truth":
            with build_seed._open_chroma(store) as client:
                if condition == "unknown collection":
                    client.create_collection(
                        "private_collection", embedding_function=None
                    )
                else:
                    client.delete_collection("ground_truth_events")
        case "missing audio":
            (profile / AUDIO).unlink()
        case "external audio":
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute(
                    "UPDATE audio_files SET audio_local_path = ?",
                    (str(tmp_path / "clip.wav"),),
                )
        case "embedding mismatch" | "stale index" | "incompatible Chroma":
            from app.config import get_config
            from app.services.rag_index import check_freshness

            other_store = base_profile / "vector_store"
            monkeypatch.setenv("VECTOR_STORE_PATH", str(other_store))
            get_config.cache_clear()
            assert get_config().vector_store_path == other_store
            assert check_freshness().state == "fresh"
            if condition == "stale index":
                request.getfixturevalue("reuse_rebuilt_store")
                # The input and ambient manifests are fresh. Only damage the
                # manifest written by the builder into the newly created store.
                write_bytes = Path.write_bytes

                def write_stale_manifest(path, contents):
                    if path.name == manifest_path.name:
                        manifest = json.loads(contents)
                        manifest["files"].pop(next(iter(manifest["files"])))
                        contents = json.dumps(manifest).encode("utf-8")
                    return write_bytes(path, contents)

                monkeypatch.setattr(Path, "write_bytes", write_stale_manifest)
            else:
                manifest = json.loads(manifest_path.read_text())
                if condition == "embedding mismatch":
                    manifest["embedding_dimensions"] += 1
                else:
                    manifest["chroma_version"] = "0.0.0"
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        case "empty profile":
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute("DELETE FROM timelines")
    out = tmp_path / "out"
    result = build(profile, out)
    assert result.returncode != 0
    assert message in result.stderr
    assert not list(out.glob("*"))


def test_build_seed_reads_committed_wal_without_changing_source(built_bundle):
    _, result, _ = built_bundle
    assert f"Timeline: {WAL_TITLE!r}" in result.stdout


@pytest.mark.skipif(
    os.name == "nt", reason="needs a name accepted locally but rejected by app.seed"
)
def test_installer_rejection_preserves_an_existing_bundle(
    profile, reuse_rebuilt_store, tmp_path, build
):
    out = shutil.copytree(reuse_rebuilt_store, tmp_path / "out")
    before = file_hashes(out)
    invalid = profile / "audio" / "CON.wav"
    shutil.copyfile(profile / AUDIO, invalid)
    with closing(sqlite3.connect(profile / "timelines.db")) as db, db:
        db.execute("UPDATE audio_files SET audio_local_path = ?", (str(invalid),))
    result = build(profile, out)
    assert result.returncode != 0
    assert "app.seed did not install the archive" in result.stderr
    assert file_hashes(out) == before


if __name__ == "__main__":
    scratch = os.environ.get("DATA_DIR")
    if (
        not scratch
        or not Path(scratch).is_absolute()
        or (Path(scratch) / "timelines.db").exists()
    ):
        raise SystemExit("Set DATA_DIR to a new absolute scratch directory.")
    asyncio.run(create_profile(Path(scratch)))
