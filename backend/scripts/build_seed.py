#!/usr/bin/env python3
"""Build a sanitized, installer-verified seed bundle from a stopped profile."""

import argparse
import asyncio
import hashlib
import json
import logging
import mmap
import os
import pickle
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

CLEARED_TABLES = (
    "provider_connections",
    "connection_checks",
    "translation_usage",
    "notebooklm_jobs",
    "generation_jobs",
    "agent_llm_configs",
    "enabled_models",
    "app_settings",
)
GENERATED_COLLECTIONS = {
    "generated_reports",
    "generated_narratives",
    "historical_figures",
}
KEY_PATTERNS = {
    "Google key shape": re.compile(rb"AIza[0-9A-Za-z_-]{35}"),
    "Anthropic key shape": re.compile(rb"sk-ant-[0-9A-Za-z_-]{20,}"),
    "OpenRouter key shape": re.compile(rb"sk-or-[0-9A-Za-z_-]{20,}"),
    "OpenAI key shape": re.compile(rb"sk-(proj-)?[0-9A-Za-z_-]{20,}"),
    "Pollinations key shape": re.compile(rb"pk_[0-9A-Za-z]{20,}"),
    "DeepL key shape": re.compile(rb"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}:fx"),
}


class SeedBuildError(RuntimeError):
    """A safe, actionable error for the CLI."""


class SecretScanner:
    def __init__(self) -> None:
        self.values: dict[bytes, str] = {}

    def add(self, value: str | None, rule: str) -> None:
        if value:
            self.values.setdefault(value.encode("utf-8"), rule)

    def redact(self, text: str) -> str:
        data = text.encode("utf-8", errors="backslashreplace")
        for value in sorted(self.values, key=len, reverse=True):
            data = data.replace(value, b"[redacted]")
        for pattern in KEY_PATTERNS.values():
            data = pattern.sub(b"[redacted]", data)
        return data.decode("utf-8", errors="replace")

    def _rule(self, data: bytes | mmap.mmap) -> str | None:
        for value, rule in self.values.items():
            if data.find(value) != -1:
                return rule
        for rule, pattern in KEY_PATTERNS.items():
            if pattern.search(data):
                return rule
        return None

    def scan(self, root: Path, members: list[Path]) -> None:
        for path in members:
            name = path.relative_to(root).as_posix()
            rule = self._rule(os.fsencode(name))
            if not rule and path.is_file() and path.stat().st_size:
                with (
                    path.open("rb") as stream,
                    mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data,
                ):
                    rule = self._rule(data)
            if rule:
                raise SeedBuildError(f"Secret scan failed in {name}: {rule}.")


@contextmanager
def _step(description: str):
    try:
        yield
    except SeedBuildError:
        raise
    except Exception as exc:  # noqa: BLE001 (CLI boundary for secret-bearing dependency errors)
        # Dependency messages can contain SQL values, paths or vector metadata.
        raise SeedBuildError(f"{description} failed ({type(exc).__name__}).") from None


def _copy_database(source: Path, target: Path) -> None:
    wal = source.with_name(source.name + "-wal")
    if wal.is_file() and wal.stat().st_size:
        # Read-only SQLite can still create or update WAL sidecars. Let it recover
        # a scratch snapshot of the stopped database and WAL instead.
        snapshot = target.parent.parent / "source-snapshot.db"
        shutil.copyfile(source, snapshot)
        shutil.copyfile(wal, snapshot.with_name(snapshot.name + "-wal"))
        uri = snapshot.as_uri() + "?mode=ro"
    else:
        uri = source.as_uri() + "?mode=ro&immutable=1"
    with (
        closing(sqlite3.connect(uri, uri=True)) as src,
        closing(sqlite3.connect(target)) as dst,
    ):
        src.backup(dst)


def _timelines(db: sqlite3.Connection) -> list[dict[str, str | None]]:
    return [
        {"id": timeline_id, "name": name}
        for timeline_id, name in db.execute(
            "SELECT id, timeline_name FROM timelines ORDER BY id"
        )
    ]


def _check_schema(db: sqlite3.Connection, expected: int) -> None:
    (version,) = db.execute("PRAGMA user_version").fetchone()
    if version != expected:
        raise SeedBuildError(
            f"Database schema version is {version}; expected {expected}."
        )


def _clean_database(
    db: sqlite3.Connection,
    defaults: Path,
    profile: Path,
    scanner: SecretScanner,
) -> tuple[list[dict[str, str | None]], set[Path]]:
    for api_key, base_url in db.execute(
        "SELECT api_key, base_url FROM provider_connections"
    ):
        scanner.add(api_key, "source provider api_key")
        scanner.add(base_url, "source provider base_url")

    timelines = _timelines(db)
    if not timelines:
        raise SeedBuildError("The profile needs at least one timeline.")

    audio_paths: set[Path] = set()
    db.execute("ATTACH DATABASE ? AS fresh", (defaults.as_uri() + "?mode=ro",))
    with db:
        for table in CLEARED_TABLES:
            db.execute(f"DELETE FROM main.{table}")
        for table in ("llm_config", "translation_config"):
            db.execute(f"DELETE FROM main.{table}")
            db.execute(f"INSERT INTO main.{table} SELECT * FROM fresh.{table}")
        for file_id, stored_path in db.execute(
            "SELECT id, audio_local_path FROM audio_files"
        ).fetchall():
            source_path = (profile / stored_path).resolve()
            if not source_path.is_relative_to(profile / "audio"):
                raise SeedBuildError(
                    "An audio path points outside the profile's audio directory."
                )
            relative = source_path.relative_to(profile)
            if Path(stored_path).is_absolute():
                db.execute(
                    "UPDATE audio_files SET audio_local_path = ? WHERE id = ?",
                    (relative.as_posix(), file_id),
                )
            else:
                relative = Path(stored_path)
                if relative.parts[0] != "audio" or ".." in relative.parts:
                    raise SeedBuildError("A relative audio path must be under audio/.")
            audio_paths.add(relative)
    db.execute("DETACH DATABASE fresh")
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    db.execute("VACUUM")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise SeedBuildError("The cleaned database failed SQLite integrity_check.")
    return timelines, audio_paths


def _copy_audio(profile: Path, data: Path, audio_paths: set[Path]) -> None:
    for relative in sorted(audio_paths):
        source = profile / relative
        if not source.is_file():
            raise SeedBuildError(
                f"Referenced audio file is missing: {relative.as_posix()}."
            )
        target = data / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


@contextmanager
def _open_chroma(store: Path, *, source: bool = False):
    import chromadb
    from chromadb.config import Settings

    client = chromadb.PersistentClient(
        path=str(store),
        settings=Settings(
            anonymized_telemetry=False,
            migrations="validate" if source else "apply",
        ),
    )
    try:
        yield client
    finally:
        # The pinned Chroma client has no public close method. This CLI owns the
        # system and can stop it and release its cached reference before archiving.
        client._system.stop()
        client._identifier_to_system.pop(client._identifier)


def _write_chroma(store: Path) -> None:
    """Worker entry point. Its stdin is a private stream of retained records."""
    from chromadb.api.collection_configuration import (
        load_collection_configuration_from_json,
    )

    records = sys.stdin.buffer
    with _open_chroma(store) as rebuilt:
        while (definition := pickle.load(records)) is not None:
            name, metadata, configuration = definition
            destination = rebuilt.create_collection(
                name,
                metadata=metadata,
                configuration=load_collection_configuration_from_json(configuration),
                embedding_function=None,
            )
            kept = 0
            while (batch := pickle.load(records)) is not None:
                destination.add(**batch)
                kept += len(batch["ids"])
            if destination.count() != kept:
                raise SeedBuildError(
                    "A rebuilt collection has an unexpected entry count."
                )


def _rebuild_collections(
    source: Path,
    store: Path,
    timeline_ids: set[str | None],
    scanner: SecretScanner,
) -> dict[str, int]:
    from app.services.connections import PROVIDER_ENV
    from app.services.vector_store_service import GROUND_TRUTH_COLLECTION

    counts = {}
    # Some HNSW segment files contain bytes from the writer's process memory.
    # Run the writer in a fresh process that only receives retained records.
    with tempfile.TemporaryFile(dir=source.parent) as records:
        with _open_chroma(source, source=True) as original:
            collections = {
                collection.name: collection
                for collection in original.list_collections()
            }
            unknown = (
                collections.keys() - GENERATED_COLLECTIONS - {GROUND_TRUTH_COLLECTION}
            )
            if unknown:
                raise SeedBuildError(f"Unknown Chroma collection: {min(unknown)}.")
            if GROUND_TRUTH_COLLECTION not in collections:
                raise SeedBuildError(
                    f"The vector store has no {GROUND_TRUTH_COLLECTION} collection."
                )
            batch_size = min(1000, original.get_max_batch_size())
            for name, collection in sorted(collections.items()):
                pickle.dump(
                    (name, collection.metadata, collection.configuration_json), records
                )
                kept = 0
                for offset in range(0, collection.count(), batch_size):
                    batch = collection.get(
                        limit=batch_size,
                        offset=offset,
                        include=["embeddings", "documents", "metadatas"],
                    )
                    selected = []
                    for index, (entry, metadata) in enumerate(
                        zip(batch["ids"], batch["metadatas"])
                    ):
                        timeline_id = (metadata or {}).get("timeline_id")
                        if name == GROUND_TRUTH_COLLECTION or (
                            isinstance(timeline_id, str) and timeline_id in timeline_ids
                        ):
                            selected.append(index)
                        else:
                            scanner.add(entry, "excluded vector entry")
                            if timeline_id is not None:
                                scanner.add(
                                    str(timeline_id), "excluded vector timeline"
                                )
                    if selected:
                        if batch["embeddings"] is None:
                            raise SeedBuildError(
                                f"Collection {name} has entries without stored embeddings."
                            )
                        pickle.dump(
                            {
                                "ids": [batch["ids"][i] for i in selected],
                                "embeddings": batch["embeddings"][selected],
                                "documents": [batch["documents"][i] for i in selected],
                                "metadatas": [batch["metadatas"][i] for i in selected],
                            },
                            records,
                        )
                        kept += len(selected)
                pickle.dump(None, records)
                counts[name] = kept
        pickle.dump(None, records)
        records.seek(0)
        # Refuse known residues in the database or audio before starting the writer.
        data = store.parent
        scanner.scan(
            data.parent, sorted(path for path in data.rglob("*") if path.is_file())
        )
        provider_env = {
            var for fields in PROVIDER_ENV.values() for var in fields.values()
        }
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import sys\n"
                    "from pathlib import Path\n"
                    "sys.path.insert(0, sys.argv[1])\n"
                    "from scripts.build_seed import _write_chroma\n"
                    "_write_chroma(Path(sys.argv[2]))\n"
                ),
                str(BACKEND),
                str(store),
            ],
            cwd=source.parent,
            env={
                **os.environ,
                **dict.fromkeys(provider_env | {"POLLINATIONS_API_KEY"}, ""),
            },
            stdin=records,
            capture_output=True,
            check=False,
        )
        if result.returncode:
            raise SeedBuildError("Could not write the rebuilt Chroma store.")
    return counts


def _require_fresh_index(store: Path) -> None:
    from app.services.rag_index import check_freshness

    freshness = check_freshness(vector_store_dir=store)
    if freshness.state != "fresh":
        raise SeedBuildError(
            f"The ground-truth index is {freshness.state}. Rebuild it before packaging."
        )


def _rebuild_vector_store(
    profile: Path,
    store: Path,
    reader: Path,
    timeline_ids: set[str | None],
    scanner: SecretScanner,
) -> tuple[dict, dict[str, int]]:
    from app.services.rag_index import MANIFEST_NAME
    from app.services.vector_store_service import embedding_settings

    source = profile / "vector_store"
    if not (source / "chroma.sqlite3").is_file():
        raise SeedBuildError("The profile has no Chroma vector store.")
    if not (source / MANIFEST_NAME).is_file():
        raise SeedBuildError(f"The vector store has no {MANIFEST_NAME}.")
    if source.is_symlink():
        raise SeedBuildError(
            "The profile vector store must be a directory, without a symlink."
        )

    manifest_bytes = (source / MANIFEST_NAME).read_bytes()
    gt_manifest = json.loads(manifest_bytes.decode("utf-8"))
    if not isinstance(gt_manifest, dict) or not isinstance(
        gt_manifest.get("files"), dict
    ):
        raise SeedBuildError(f"Invalid {MANIFEST_NAME}: expected a files object.")
    for field, current in embedding_settings().items():
        if gt_manifest.get(field) != current:
            raise SeedBuildError(f"Ground-truth embedding settings mismatch: {field}.")
    _require_fresh_index(source)
    # Chroma 1.4.1 can rewrite HNSW segments while reading stored embeddings,
    # even in migration-validation mode. Keep that reader outside the bundle.
    shutil.copytree(source, reader, symlinks=True)
    for path in reader.rglob("*"):
        _check_member_type(path, reader)
    counts = _rebuild_collections(reader, store, timeline_ids, scanner)
    (store / MANIFEST_NAME).write_bytes(manifest_bytes)
    _require_fresh_index(store)
    return gt_manifest, counts


def _check_member_type(path: Path, root: Path) -> None:
    mode = path.lstat().st_mode
    if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
        raise SeedBuildError(
            f"Unsupported seed member type: {path.relative_to(root).as_posix()}."
        )


def _archive(root: Path, members: list[Path], target: Path) -> str:
    with tarfile.open(target, "w:gz") as archive:
        for path in members:
            member = tarfile.TarInfo(path.relative_to(root).as_posix())
            if path.is_dir():
                member.type = tarfile.DIRTYPE
                member.mode = 0o755
                archive.addfile(member)
            else:
                member.mode = 0o644
                with path.open("rb") as stream:
                    member.size = os.fstat(stream.fileno()).st_size
                    archive.addfile(member, stream)
    digest = hashlib.sha256()
    with target.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _self_check(archive: Path, digest: str, installed: Path, manifest: dict) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.seed",
            "--if-empty",
            "--bundle",
            str(archive),
            "--sha256",
            digest,
        ],
        cwd=BACKEND,
        env={**os.environ, "DATA_DIR": str(installed)},
        capture_output=True,
        check=False,
    )
    db_path = installed / "timelines.db"
    if result.returncode or not db_path.is_file():
        raise SeedBuildError("Self-check failed: app.seed did not install the archive.")
    with closing(
        sqlite3.connect(db_path.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        _check_schema(db, manifest["schema_version"])
        if _timelines(db) != manifest["timelines"]:
            raise SeedBuildError(
                "Self-check failed: installed timelines differ from the manifest."
            )
    with _open_chroma(installed / "vector_store") as client:
        counts = {
            collection.name: collection.count()
            for collection in client.list_collections()
        }
    if counts != manifest["collections"]:
        raise SeedBuildError(
            "Self-check failed: installed collection counts differ from the manifest."
        )


@contextmanager
def _publication_lock(archive: Path):
    # Keep one inode per destination in system scratch. The OS releases the lock
    # when the process exits, including after an interruption.
    lock_id = hashlib.sha256(os.fsencode(os.path.normcase(archive))).hexdigest()
    owner = os.getuid() if hasattr(os, "getuid") else "local"
    lock = Path(tempfile.gettempdir()) / f".deviation-seed-{owner}-{lock_id}.lock"
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "r+b") as handle:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield


def _publish(staged: Path, out: Path, name: str) -> tuple[Path, Path]:
    archive, checksum = out / name, out / f"{name}.sha256"
    with _publication_lock(archive):
        previous_checksum = staged / "previous-checksum"
        if os.path.lexists(checksum):
            os.link(checksum, previous_checksum, follow_symlinks=False)
        staged_checksum = staged / checksum.name
        staged_archive = staged / name
        try:
            staged_checksum.replace(checksum)
            staged_archive.replace(archive)
        except (OSError, KeyboardInterrupt):
            if staged_archive.exists() and not staged_checksum.exists():
                if os.path.lexists(previous_checksum):
                    previous_checksum.replace(checksum)
                else:
                    checksum.unlink()
            raise
    return archive, checksum


def _build(
    profile: Path,
    out: Path,
    port: int,
    scratch: Path,
    scanner: SecretScanner,
    defaults: Path | None,
) -> None:
    from chromadb import __version__ as chroma_version
    from dotenv import dotenv_values

    data = scratch / "bundle" / "data"
    from app import db_models  # noqa: F401 (register the ORM schema for init_db)
    from app.database import SCHEMA_VERSION, init_db
    from app.services.connections import PROVIDER_ENV
    from scripts.backup import _app_running

    dotenv = dotenv_values(BACKEND / ".env")
    for fields in PROVIDER_ENV.values():
        env_var = fields.get("api_key")
        if env_var:
            scanner.add(os.environ.get(env_var), f"process provider key ({env_var})")
            scanner.add(dotenv.get(env_var), f"backend/.env provider key ({env_var})")

    source_db = profile / "timelines.db"
    if not source_db.is_file():
        raise SeedBuildError("The profile has no timelines.db.")
    if _app_running(port):
        raise SeedBuildError(
            f"The app is running on port {port}. Stop it, then build the seed."
        )
    if out.is_relative_to(profile):
        raise SeedBuildError("The output directory must be outside the source profile.")

    root = data.parent
    data.mkdir(parents=True)
    target_db = data / "timelines.db"
    with _step("Copying and sanitizing timelines.db"):
        _copy_database(source_db, target_db)
        with closing(sqlite3.connect(target_db, uri=True)) as db:
            _check_schema(db, SCHEMA_VERSION)
            if defaults is None:
                asyncio.run(init_db())
                defaults = scratch / "defaults" / "timelines.db"
            timelines, audio_paths = _clean_database(db, defaults, profile, scanner)
        for suffix in ("-wal", "-shm"):
            target_db.with_name(target_db.name + suffix).unlink(missing_ok=True)

    with _step("Copying referenced audio"):
        _copy_audio(profile, data, audio_paths)
    with _step("Scanning the profile database and audio for secrets"):
        scanner.scan(root, [target_db, *(data / path for path in sorted(audio_paths))])
    with _step("Rebuilding the Chroma vector store"):
        gt_manifest, counts = _rebuild_vector_store(
            profile,
            data / "vector_store",
            scratch / "chroma-reader",
            {t["id"] for t in timelines},
            scanner,
        )
    now = datetime.now(timezone.utc)
    manifest = {
        "format": 1,
        "schema_version": SCHEMA_VERSION,
        "chroma_version": chroma_version,
        "embedding_model": gt_manifest["embedding_model"],
        "embedding_dimensions": gt_manifest["embedding_dimensions"],
        "source_reports": sorted(gt_manifest["files"]),
        "created_at": now.isoformat(),
        "timelines": timelines,
        "collections": counts,
    }
    manifest_path = root / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    members = [manifest_path, data, *sorted(data.rglob("*"), key=Path.as_posix)]
    for path in members:
        _check_member_type(path, root)
    with _step("Scanning the seed for secrets"):
        scanner.scan(root, members)

    name = f"deviation-seed-{now:%Y%m%d}.tar.gz"
    with _step("Writing and validating the seed archive"):
        out.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".build-seed-", dir=out) as temporary:
            staged = Path(temporary)
            digest = _archive(root, members, staged / name)
            (staged / f"{name}.sha256").write_text(
                f"{digest}  {name}\n", encoding="ascii"
            )
            _self_check(staged / name, digest, scratch / "installed", manifest)
            archive, checksum = _publish(staged, out, name)

    print(
        scanner.redact(f"Archive: {archive}\nChecksum: {checksum}\nSHA-256: {digest}")
    )
    for timeline in timelines:
        print(scanner.redact(f"Timeline: {timeline['name']!r}"))
    for collection, count in counts.items():
        print(f"{collection}: {count}")


def _run_build(
    profile: Path,
    out: Path,
    port: int,
    scratch: Path,
    *,
    defaults: Path | None = None,
) -> int:
    scanner = SecretScanner()
    try:
        with _step("Building the seed"):
            _build(profile.resolve(), out.resolve(), port, scratch, scanner, defaults)
    except SeedBuildError as exc:
        print(scanner.redact(f"Seed build failed: {exc}"), file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile", type=Path, required=True, help="stopped source data folder"
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="destination for the bundle and checksum",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="port to check for a running app (default: 8000)",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory(prefix="deviation-seed-") as temporary:
        scratch = Path(temporary)
        # app.database binds its engine and creates DATA_DIR on import.
        os.environ["DATA_DIR"] = str(scratch / "defaults")
        return _run_build(args.profile, args.out, args.port, scratch)


if __name__ == "__main__":
    sys.exit(main())
