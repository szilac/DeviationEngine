"""Data and resource locations do not depend on the working directory."""

import json
import os
import subprocess
import sys
from pathlib import Path

from app import paths

BACKEND = Path(__file__).resolve().parents[1]
PROBE = (
    "import json; from app import paths; print(json.dumps({'data': str(paths.DATA_DIR), "
    "'db': str(paths.DATABASE_FILE), 'vs': str(paths.vector_store_dir()), 'gt': str(paths.GROUND_TRUTH_DIR)}))"
)


def _locations(cwd, **env):
    # Empty values block backend/.env from supplying them (load_dotenv never overrides).
    full_env = {**os.environ, "PYTHONPATH": str(BACKEND), "DATA_DIR": "data", "VECTOR_STORE_PATH": "", **env}
    out = subprocess.run([sys.executable, "-c", PROBE], cwd=cwd, env=full_env, capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_same_locations_from_repo_root_and_backend():
    from_root = _locations(BACKEND.parent)
    from_backend = _locations(BACKEND)
    assert from_root == from_backend
    assert from_root["data"] == str(BACKEND / "data")
    assert from_root["vs"] == str(BACKEND / "data" / "vector_store")
    assert from_root["gt"] == str(BACKEND / "resources" / "ground_truth")


def test_data_dir_override_moves_every_store(tmp_path):
    loc = _locations(BACKEND.parent, DATA_DIR=str(tmp_path))
    assert loc["data"] == str(tmp_path)
    assert loc["db"] == str(tmp_path / "timelines.db")
    assert loc["vs"] == str(tmp_path / "vector_store")
    assert loc["gt"] == str(BACKEND / "resources" / "ground_truth")


def test_relative_vector_store_path_counts_from_backend():
    loc = _locations(BACKEND.parent, VECTOR_STORE_PATH="data/other_store")
    assert loc["vs"] == str(BACKEND / "data" / "other_store")


def test_stored_paths_are_relative_inside_data_dir():
    inside = paths.AUDIO_DIR / "abc.wav"
    assert paths.to_stored_path(inside) == "audio/abc.wav"
    assert paths.from_stored_path("audio/abc.wav") == inside
    # Rows written before this change hold absolute paths; they still resolve.
    assert paths.from_stored_path("/elsewhere/abc.wav") == Path("/elsewhere/abc.wav")
    assert paths.to_stored_path(Path("/elsewhere/abc.wav")) == "/elsewhere/abc.wav"
