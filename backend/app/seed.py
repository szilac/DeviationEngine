"""Install a verified release seed before the app creates a local profile."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import tarfile
import tempfile
from urllib.request import urlopen

from app.paths import DATABASE_FILE, DATA_DIR

SEED_URL = "https://github.com/szilac/DeviationEngine/releases/download/seed-v1/deviation-seed-20261207.tar.gz"
SEED_SHA256 = "e07992760d4d552a1ad4a8c9aa8690df46936767db2b3024af5a1d10a96933ad"

logger = logging.getLogger(__name__)


def _member_path(member: tarfile.TarInfo) -> PurePosixPath:
    path = PurePosixPath(member.name)
    if path.is_absolute() or ":" in member.name or "\\" in member.name or any(
        part.endswith((".", " ")) or PureWindowsPath(part).is_reserved() for part in path.parts
    ):
        raise ValueError(f"unsafe seed member: {member.name!r}")
    if not (member.isdir() or member.isfile()):
        raise ValueError(f"unsupported seed member type: {member.name!r}")
    if path.parts and path != PurePosixPath("manifest.json") and path.parts[0] != "data":
        raise ValueError(f"unexpected seed member: {member.name!r}")
    if not path.parts and not member.isdir():
        raise ValueError("the archive root must be a directory")
    return path


def _stage_bundle(bundle: Path, sha256: str, staging: Path) -> None:
    from app.database import SCHEMA_VERSION

    with bundle.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        if digest.hexdigest() != sha256.lower():
            raise ValueError("seed bundle SHA-256 does not match")

        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:gz") as archive:
            members = [(_member_path(member), member) for member in archive.getmembers()]
            manifests = [member for path, member in members if path == PurePosixPath("manifest.json")]
            if len(manifests) != 1 or not manifests[0].isfile():
                raise ValueError("seed needs one manifest.json file")
            with archive.extractfile(manifests[0]) as manifest_file:
                manifest = json.load(manifest_file)
            if type(manifest["format"]) is not int or manifest["format"] != 1:
                raise ValueError("unsupported seed format")
            if type(manifest["schema_version"]) is not int or manifest["schema_version"] != SCHEMA_VERSION:
                raise ValueError(f"seed needs schema version {SCHEMA_VERSION}")

            # Write only regular files and directories, without archive owners or permissions.
            for path, member in members:
                if not path.parts or path == PurePosixPath("manifest.json"):
                    continue
                target = staging.joinpath(*path.parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(member) as source, target.open("xb") as output:
                        shutil.copyfileobj(source, output)


@contextmanager
def profile_install_lock():
    """Serialize publication across installers, releasing the lock on process exit."""
    # Keep the file so later installers always lock the same inode.
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with (DATA_DIR / ".seed.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _move_entry(source: Path, target: Path) -> None:
    if target.is_symlink():
        raise ValueError(f"seed destination is a symlink: {target.name!r}")
    if source.is_dir() and target.is_dir():
        for child in source.iterdir():
            _move_entry(child, target / child.name)
    else:
        source.replace(target)


def _publish(staged_data: Path) -> None:
    db = staged_data / DATABASE_FILE.name
    if not db.is_file():
        raise ValueError("seed bundle has no data/timelines.db")

    sidecars = [db.with_name(f"{db.name}{suffix}") for suffix in ("-wal", "-shm")]
    if any(sidecar.exists() and not sidecar.is_file() for sidecar in sidecars):
        raise ValueError("invalid seed database sidecar")
    if (staged_data / ".seed.lock").exists():
        raise ValueError("seed bundle contains the installer lock")
    database_entries = {db, *sidecars}
    with profile_install_lock():
        if DATABASE_FILE.exists():
            logger.info("seed skipped: profile exists")
            return
        for entry in staged_data.iterdir():
            if entry not in database_entries:
                _move_entry(entry, DATA_DIR / entry.name)
        for sidecar in sidecars:
            target = DATA_DIR / sidecar.name
            if sidecar.exists():
                _move_entry(sidecar, target)
            else:
                target.unlink(missing_ok=True)
        # Publish this last so a partial install never looks like a profile.
        DATABASE_FILE.hardlink_to(db)
    logger.info("seed bundle installed")


def _install(bundle: str, sha256: str) -> None:
    if DATABASE_FILE.exists():
        logger.info("seed skipped: profile exists")
        return
    if not bundle or not sha256:
        logger.info("no seed bundle configured")
        return

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".seed-", dir=DATA_DIR, ignore_cleanup_errors=True) as scratch:
        staging = Path(scratch)
        if bundle.startswith(("https://", "http://")):
            archive = staging / "seed.tar.gz"
            with urlopen(bundle, timeout=30) as source, archive.open("wb") as target:
                shutil.copyfileobj(source, target)
        else:
            archive = Path(bundle)
        _stage_bundle(archive, sha256, staging)
        _publish(staging / "data")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--if-empty", action="store_true", required=True, help="skip existing profiles")
    parser.add_argument("--bundle", help="local path or HTTP(S) URL")
    parser.add_argument("--sha256", help="expected SHA-256 of the bundle")
    args = parser.parse_args()
    if (args.bundle is None) != (args.sha256 is None):
        parser.error("--bundle and --sha256 must be provided together")
    if args.sha256 is not None and not re.fullmatch(r"[a-fA-F0-9]{64}", args.sha256):
        parser.error("--sha256 must be 64 hexadecimal characters")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        if args.bundle is None:
            _install(SEED_URL, SEED_SHA256)
        else:
            _install(args.bundle, args.sha256)
    except Exception as exc:
        logger.warning("seed bundle was not installed: %s", exc)


if __name__ == "__main__":
    main()
