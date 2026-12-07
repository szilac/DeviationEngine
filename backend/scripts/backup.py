#!/usr/bin/env python3
"""
Back up and restore the data folder (database, audio, vector store, logs).

    python scripts/backup.py backup [--out DIR]
    python scripts/backup.py restore <backup.zip> [--port 8000]

Normally run through the launcher: `python start.py backup`, `python start.py restore <zip>`.

SQLite files (the database and the vector store's chroma.sqlite3) are copied with SQLite's
backup API, so a backup taken while the app runs is consistent. Restore refuses while the app
runs, refuses a backup from another schema version, and moves the current data folder aside
(nothing is deleted).
"""

import argparse
import json
import shutil
import sqlite3
import sys
import tempfile
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SCHEMA_VERSION  # noqa: E402
from app.paths import DATA_DIR, DATABASE_FILE  # noqa: E402

MANIFEST = "backup-manifest.json"
SQLITE_SIDECARS = ("-wal", "-shm", "-journal")


def _sqlite_copy(src: Path, dst: Path) -> None:
    source, target = sqlite3.connect(src), sqlite3.connect(dst)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def _schema_version(db: Path) -> int:
    con = sqlite3.connect(db)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def _is_sqlite(path: Path) -> bool:
    with path.open("rb") as f:
        return f.read(16) == b"SQLite format 3\x00"


def backup(out_dir: Path) -> Path:
    if not DATABASE_FILE.exists():
        sys.exit(f"No database at {DATABASE_FILE}: nothing to back up.")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = out_dir.resolve() / f"deviation-engine-backup-{stamp}.zip"
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(DATA_DIR.rglob("*")):
            if not path.is_file() or path.name.endswith(SQLITE_SIDECARS):
                continue
            rel = path.relative_to(DATA_DIR).as_posix()
            if _is_sqlite(path):
                copy = Path(tmp) / f"{len(zf.namelist())}.sqlite"
                _sqlite_copy(path, copy)
                zf.write(copy, rel)
            else:
                zf.write(path, rel)
        zf.writestr(MANIFEST, json.dumps({"schema_version": _schema_version(DATABASE_FILE), "created": stamp}, indent=2))
    print(f"Backup written: {target}")
    return target


def _app_running(port: int) -> bool:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2)
        return True
    except OSError:
        return False


def restore(archive: Path, port: int) -> Path:
    archive = archive.resolve()
    if _app_running(port):
        sys.exit(f"The app is running on port {port}. Stop it, then restore.")
    with zipfile.ZipFile(archive) as zf:
        try:
            manifest = json.loads(zf.read(MANIFEST))
        except KeyError:
            sys.exit(f"{archive.name} is not a Deviation Engine backup (no {MANIFEST}).")
        if manifest["schema_version"] != SCHEMA_VERSION:
            sys.exit(
                f"{archive.name} is from another version (schema {manifest['schema_version']}, this version "
                f"needs {SCHEMA_VERSION}). Restore it with the version that made it, export its timelines as "
                f".devtl, and import them here."
            )
        aside = None
        if DATA_DIR.exists() and any(DATA_DIR.iterdir()):
            aside = DATA_DIR.with_name(f"{DATA_DIR.name}.before-restore-{datetime.now():%Y%m%d-%H%M%S}")
            shutil.move(str(DATA_DIR), aside)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        members = [m for m in zf.namelist() if m != MANIFEST]
        for m in members:  # refuse paths that would land outside the data folder
            if not (DATA_DIR / m).resolve().is_relative_to(DATA_DIR):
                sys.exit(f"Unsafe path in backup: {m}")
        zf.extractall(DATA_DIR, members)
    print(f"Restored {archive.name} into {DATA_DIR}")
    if aside:
        print(f"The previous data folder was moved to {aside} (delete it once you are happy).")
    return DATA_DIR


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("backup", help="zip the data folder")
    b.add_argument("--out", type=Path, default=Path.cwd(), help="folder for the zip (default: current)")
    r = sub.add_parser("restore", help="replace the data folder with a backup")
    r.add_argument("archive", type=Path)
    r.add_argument("--port", type=int, default=8000, help="port the app would be running on")
    args = ap.parse_args()
    if args.command == "backup":
        backup(args.out)
    else:
        restore(args.archive, args.port)


if __name__ == "__main__":
    main()
