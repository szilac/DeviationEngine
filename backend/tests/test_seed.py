"""The seed CLI installs only verified bundles into an empty profile."""

import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile

import pytest

from app.database import SCHEMA_VERSION

BACKEND = Path(__file__).resolve().parents[1]


def run_python(data_dir, *args):
    return subprocess.run(
        [sys.executable, *args], cwd=BACKEND,
        env={**os.environ, "DATA_DIR": str(data_dir)},
        capture_output=True, text=True, timeout=30,
    )


@pytest.fixture(scope="module")
def seed_data(tmp_path_factory):
    data = tmp_path_factory.mktemp("seed-source")
    result = run_python(
        data, "-c",
        "import asyncio; from app import db_models; from app.database import init_db; asyncio.run(init_db())",
    )
    assert result.returncode == 0, result.stderr
    (data / "audio").mkdir()
    (data / "audio" / "sample.wav").write_bytes(b"fixture audio")
    return data


@pytest.fixture
def make_bundle(tmp_path, seed_data):
    def make(*, schema=SCHEMA_VERSION, extra=None):
        manifest = json.dumps({
            "format": 1,
            "schema_version": schema,
            "chroma_version": "fixture",
            "embedding_model": "fixture",
            "embedding_dimensions": 768,
            "source_reports": [],
            "created_at": "2026-01-01T00:00:00Z",
        }).encode()
        bundle = tmp_path / "seed.tar.gz"
        with tarfile.open(bundle, "w:gz") as archive:
            info = tarfile.TarInfo("./manifest.json")
            info.size = len(manifest)
            archive.addfile(info, io.BytesIO(manifest))
            archive.add(seed_data, arcname="data")
            if extra is not None:
                archive.addfile(extra)
        return bundle, hashlib.sha256(bundle.read_bytes()).hexdigest()

    return make


def install(data, bundle, digest):
    return run_python(data, "-m", "app.seed", "--if-empty", "--bundle", str(bundle), "--sha256", digest)


def test_installs_seed_then_skips_existing_profile(tmp_path, make_bundle):
    data = tmp_path / "profile"
    bundle, digest = make_bundle()
    result = install(data, bundle, digest)
    assert result.returncode == 0, result.stderr
    db = data / "timelines.db"
    stamp = db.stat().st_mtime_ns
    with sqlite3.connect(f"{db.as_uri()}?mode=ro&immutable=1", uri=True) as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
    assert (data / "audio" / "sample.wav").read_bytes() == b"fixture audio"

    # Existing profiles skip before even opening a bundle.
    bundle.unlink()
    result = install(data, bundle, digest)
    assert result.returncode == 0, result.stderr
    assert "profile exists" in result.stderr
    assert db.stat().st_mtime_ns == stamp


@pytest.mark.parametrize("problem", ["digest", "schema", "parent path", "symlink"])
def test_rejected_bundle_does_not_install_data(tmp_path, make_bundle, problem):
    data = tmp_path / "profile"
    extra = None
    if problem == "parent path":
        extra = tarfile.TarInfo("../outside-fixture")
    elif problem == "symlink":
        extra = tarfile.TarInfo("data/alias")
        extra.type = tarfile.SYMTYPE
        extra.linkname = "audio"
    bundle, digest = make_bundle(schema=-1 if problem == "schema" else SCHEMA_VERSION, extra=extra)

    result = install(data, bundle, "0" * 64 if problem == "digest" else digest)

    assert result.returncode == 0, result.stderr
    assert "WARNING" in result.stderr
    assert not list(data.glob("*"))
    assert not (tmp_path / "outside-fixture").exists()


def test_unconfigured_seed_is_a_no_op(tmp_path, monkeypatch, caplog):
    # In-process with blank constants: the released SEED_URL must never be downloaded here.
    from app import seed

    data = tmp_path / "profile"
    monkeypatch.setattr(seed, "SEED_URL", "")
    monkeypatch.setattr(seed, "SEED_SHA256", "")
    monkeypatch.setattr(seed, "DATA_DIR", data)
    monkeypatch.setattr(seed, "DATABASE_FILE", data / "timelines.db")
    monkeypatch.setattr("sys.argv", ["app.seed", "--if-empty"])
    with caplog.at_level("INFO", logger="app.seed"):
        seed.main()
    assert "no seed bundle configured" in caplog.text
    assert not data.exists()


@pytest.mark.parametrize("args", [(), ("--if-empty", "--bundle", "seed.tar.gz")])
def test_bad_arguments_are_refused(tmp_path, args):
    data = tmp_path / "profile"
    result = run_python(data, "-m", "app.seed", *args)
    assert result.returncode == 2, result.stderr
    assert not data.exists()
