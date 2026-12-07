"""
Freshness and rebuilds of the ground truth (RAG) index.

The index keeps its own bookkeeping in <vector store dir>/ground_truth_manifest.json: the
Chroma version, the embedding and chunking settings, and for each source file its MD5 and chunk
count. The manifest is rewritten (atomically) after every finished file, so an interrupted
rebuild keeps its progress and the next one resumes.

check_freshness() compares the bundled sources and the current settings with the manifest. It is
local only (no embedding or network call). run_rebuild() brings the index up to date, indexing
new and changed files and deleting the chunks of removed ones; the CLI and the Settings button
share it, and only one rebuild runs at a time.
"""

import asyncio
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import chromadb
from sqlalchemy.ext.asyncio import AsyncSession

from app import models, paths
from app.config import get_config
from app.services import app_settings, connections
from app.services.vector_store_service import (
    VectorStoreService,
    embedding_settings,
    get_vector_store_service,
    vector_store_is_enabled,
)

logger = logging.getLogger(__name__)

MANIFEST_NAME = "ground_truth_manifest.json"
AUTO_UPDATE_KEY = "rag_auto_update"
SOURCE_NAME = re.compile(r"(\d{4})-(\d{4})")
USABLE_STATES = ("fresh", "stale")


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


def _chroma_version() -> str:
    return chromadb.__version__


def current_settings() -> dict:
    """What a new manifest records, and what an existing one is compared with."""
    return {"chroma_version": _chroma_version(), **embedding_settings()}


def manifest_path(directory: Optional[Path] = None) -> Path:
    return Path(directory or get_config().vector_store_path) / MANIFEST_NAME


def new_manifest(files: Optional[dict] = None) -> dict:
    return {
        "version": 1,
        **current_settings(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "files": files or {},
    }


def read_manifest(directory: Optional[Path] = None) -> Optional[dict]:
    try:
        manifest = json.loads(manifest_path(directory).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.warning("Cannot read the ground truth manifest", exc_info=True)
        return None
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        logger.warning("The ground truth manifest has an unexpected shape")
        return None
    return manifest


def write_manifest(manifest: dict, directory: Optional[Path] = None) -> None:
    """Write beside the old one and swap it in, so a crash never leaves half a manifest."""
    path = manifest_path(directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


# ---------------------------------------------------------------------------
# Freshness
# ---------------------------------------------------------------------------

_hashes: dict[Path, tuple[int, int, str]] = {}  # path -> (mtime_ns, size, md5), so polling stays cheap


def content_hash(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()


def _source_hashes(directory: Path) -> tuple[dict[str, str], set[str]]:
    """MD5 (of the decoded text, as indexing computed it) of each source file, by file stem.

    Also returns the stems of files that exist but cannot be read: those are neither removed nor changed.
    """
    hashes, unreadable = {}, set()
    for path in sorted(directory.glob("*.md")):
        if not SOURCE_NAME.match(path.stem):
            continue
        try:
            stat = path.stat()
            cached = _hashes.get(path)
            if cached and cached[:2] == (stat.st_mtime_ns, stat.st_size):
                digest = cached[2]
            else:
                digest = content_hash(path.read_text(encoding="utf-8"))
                _hashes[path] = (stat.st_mtime_ns, stat.st_size, digest)
        except (OSError, UnicodeError):
            logger.warning("Cannot read historical report %s", path.name)
            unreadable.add(path.stem)
            continue
        hashes[path.stem] = digest
    return hashes, unreadable


@dataclass
class Freshness:
    state: str  # missing | fresh | stale | incompatible
    new: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    manifest: Optional[dict] = None
    reason: Optional[str] = None
    sources: dict[str, str] = field(default_factory=dict)
    unreadable: set[str] = field(default_factory=set)
    directory: Path = field(default_factory=lambda: Path(paths.GROUND_TRUTH_DIR))

    @property
    def chunks(self) -> int:
        files = self.manifest["files"].values() if self.manifest else ()
        return sum(entry.get("chunks", 0) for entry in files)


def _minor(version: object) -> str:
    return ".".join(str(version).split(".")[:2])


def _incompatibility(manifest: dict) -> Optional[str]:
    now = current_settings()
    for key, label in (
        ("embedding_model", "embedding model"),
        ("embedding_dimensions", "embedding dimensions"),
        ("embedding_task_type", "embedding task type"),
    ):
        if manifest.get(key) != now[key]:
            return f"The {label} changed ({manifest.get(key)} to {now[key]})."
    if _minor(manifest.get("chroma_version")) != _minor(now["chroma_version"]):
        return f"Chroma changed ({manifest.get('chroma_version')} to {now['chroma_version']})."
    return None


def check_freshness(
    ground_truth_dir: Optional[Path] = None, *, vector_store_dir: Optional[Path] = None,
) -> Freshness:
    """Compare the sources and settings with the manifest. Local only."""
    directory = Path(ground_truth_dir or paths.GROUND_TRUTH_DIR)
    sources, unreadable = _source_hashes(directory)
    store = vector_store_dir if vector_store_dir is not None else get_config().vector_store_path
    manifest = read_manifest(store) if (store / "chroma.sqlite3").is_file() else None
    files = manifest["files"] if manifest else {}
    new = sorted(name for name in sources if name not in files)
    changed = sorted(name for name in sources if name in files and files[name].get("md5") != sources[name])
    removed = sorted(name for name in files if name not in sources and name not in unreadable)

    if manifest is None:
        return Freshness("missing", new=new, sources=sources, unreadable=unreadable, directory=directory)
    reason = _incompatibility(manifest)
    if reason:
        return Freshness("incompatible", new, changed, removed, manifest, reason, sources, unreadable, directory)
    state = "stale" if new or changed or removed else "fresh"
    return Freshness(state, new, changed, removed, manifest, None, sources, unreadable, directory)


# ---------------------------------------------------------------------------
# Rebuild
# ---------------------------------------------------------------------------


class RebuildInProgress(Exception):
    """A rebuild is already running."""


@dataclass
class RebuildState:
    running: bool = False
    start_usable: bool = False  # whether the index could serve retrieval when the rebuild began
    done: int = 0
    total: int = 0
    current: Optional[str] = None
    last_error: Optional[str] = None


@dataclass
class RebuildResult:
    files_indexed: int = 0
    files_removed: int = 0
    chunks_indexed: int = 0
    error: Optional[str] = None


_rebuild = RebuildState()
_task: Optional[asyncio.Task] = None

Progress = Callable[[int, int, Optional[str]], None]


def rebuild_in_progress() -> bool:
    return _rebuild.running


def _claim(ground_truth_dir: Optional[Path], force: bool = False) -> Freshness:
    global _rebuild
    if _rebuild.running:
        raise RebuildInProgress()
    freshness = check_freshness(ground_truth_dir)
    # A forced or incompatible rebuild empties the collection first, so nothing can be served meanwhile
    _rebuild = RebuildState(running=True, start_usable=freshness.state in USABLE_STATES and not force)
    return freshness


async def _execute(
    service: VectorStoreService, freshness: Freshness, force: bool, on_progress: Optional[Progress],
) -> RebuildResult:
    state = _rebuild
    result = RebuildResult()
    name = None
    try:
        if not service.enabled:
            raise RuntimeError("The vector store is disabled.")
        if not freshness.directory.is_dir() or not freshness.sources:
            raise RuntimeError("No readable historical reports were found; the index was left as it is.")

        if force or freshness.state == "incompatible":
            manifest = new_manifest()
            write_manifest(manifest)  # first, so a crash never leaves an old manifest over an emptied collection
            service.clear_ground_truth()
            todo = sorted(freshness.sources)
        else:
            manifest = freshness.manifest if freshness.state != "missing" else new_manifest()
            # Chunks of removed files, and of files no manifest vouches for, must not linger
            stale_sources = set(freshness.removed) | (service.ground_truth_source_files() - set(freshness.sources) - freshness.unreadable)
            for removed in sorted(stale_sources):
                service.delete_ground_truth_chunks(removed)
                manifest["files"].pop(removed, None)
            result.files_removed = len(stale_sources)
            todo = sorted(set(freshness.new) | set(freshness.changed))
        write_manifest(manifest)

        state.total = len(todo)
        for name in todo:
            state.current = name
            if on_progress:
                on_progress(state.done, state.total, name)
            content = await asyncio.to_thread((freshness.directory / f"{name}.md").read_text, encoding="utf-8")
            chunks = await service.index_ground_truth_file(name, content)
            manifest["files"][name] = {"md5": content_hash(content), "chunks": chunks}
            manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
            write_manifest(manifest)
            state.done += 1
            result.files_indexed += 1
            result.chunks_indexed += chunks
        if on_progress:
            on_progress(state.done, state.total, None)
    except Exception as error:
        logger.error("Ground truth rebuild stopped%s: %s", f" at {name}" if name else "", error, exc_info=True)
        result.error = f"{name}: {error}" if name else str(error)
        state.last_error = result.error
    finally:
        state.running = False
        state.current = None
    return result


async def run_rebuild(
    service: VectorStoreService,
    force: bool = False,
    ground_truth_dir: Optional[Path] = None,
    on_progress: Optional[Progress] = None,
) -> RebuildResult:
    """Rebuild in the foreground (the CLI). Raises RebuildInProgress if one is running."""
    freshness = _claim(ground_truth_dir, force)
    return await _execute(service, freshness, force, on_progress)


def start_rebuild(
    service: VectorStoreService, force: bool = False, ground_truth_dir: Optional[Path] = None,
) -> bool:
    """Rebuild in the background. False when one is already running (nothing new starts)."""
    global _task
    try:
        freshness = _claim(ground_truth_dir, force)
    except RebuildInProgress:
        return False
    _task = asyncio.create_task(_execute(service, freshness, force, None))
    return True


async def wait_for_rebuild() -> None:
    if _task:
        await asyncio.gather(_task, return_exceptions=True)


async def cancel_rebuild() -> None:
    """Stop a running background rebuild (shutdown). Finished files stay in the manifest."""
    if _task and not _task.done():
        _task.cancel()
        await asyncio.gather(_task, return_exceptions=True)


# ---------------------------------------------------------------------------
# What capabilities reports
# ---------------------------------------------------------------------------


def to_capability(freshness: Freshness, auto_update: bool) -> models.RagCapability:
    rebuild = _rebuild
    try:
        info = models.RagManifestInfo(
            **{key: freshness.manifest.get(key) for key in models.RagManifestInfo.model_fields if key != "files"},
            files=len(freshness.manifest["files"]),
        ) if freshness.manifest else None
    except ValueError:
        logger.warning("The ground truth manifest is incomplete", exc_info=True)
        info = None

    if rebuild.running:
        state, usable = "rebuilding", rebuild.start_usable
        progress = models.RagProgress(done=rebuild.done, total=rebuild.total, current=rebuild.current)
    else:
        state, usable, progress = freshness.state, freshness.state in USABLE_STATES, None
    listed = state in ("stale", "rebuilding")
    return models.RagCapability(
        state=state,
        chunks=freshness.chunks,
        usable=usable,
        reason=freshness.reason,
        new=freshness.new if listed else [],
        changed=freshness.changed if listed else [],
        removed=freshness.removed if listed else [],
        manifest=info,
        progress=progress,
        last_error=rebuild.last_error,
        auto_update=auto_update,
    )


# ---------------------------------------------------------------------------
# Automatic update
# ---------------------------------------------------------------------------


async def auto_update_enabled(db: AsyncSession) -> bool:
    return await app_settings.get_setting(db, AUTO_UPDATE_KEY) == "true"


async def set_auto_update(db: AsyncSession, enabled: bool) -> None:
    await app_settings.set_setting(db, AUTO_UPDATE_KEY, "true" if enabled else "false")


async def maybe_start_auto_rebuild(db: AsyncSession) -> bool:
    """After startup: one background rebuild if the option is on, Google is connected and the index is behind."""
    if not vector_store_is_enabled() or not await auto_update_enabled(db):
        return False
    if (await connections.get_connection_status(db)).providers["google"].state != "connected":
        return False
    if (await asyncio.to_thread(check_freshness)).state not in ("stale", "missing"):
        return False
    return start_rebuild(get_vector_store_service())
