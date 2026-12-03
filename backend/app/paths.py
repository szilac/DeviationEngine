"""
Where things live, independent of the working directory.

RESOURCES_DIR: shipped with the code (historical sources, example scenarios); read-only.
DATA_DIR:      everything the user creates (database, audio, vector store, logs);
               default backend/data, overridable with the DATA_DIR environment variable.

Importing this module loads backend/.env (app.database imports it first).
"""

import os
from pathlib import Path
from typing import Union

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent

# backend/.env, whatever the working directory; real environment variables win.
load_dotenv(BACKEND_DIR / ".env")

RESOURCES_DIR = BACKEND_DIR / "resources"
GROUND_TRUTH_DIR = RESOURCES_DIR / "ground_truth"


def _resolve(value: str) -> Path:
    """Relative paths count from backend/, so the working directory never matters."""
    path = Path(value).expanduser()
    return (path if path.is_absolute() else BACKEND_DIR / path).resolve()


DATA_DIR = _resolve(os.getenv("DATA_DIR", "data"))
DATABASE_FILE = DATA_DIR / "timelines.db"
AUDIO_DIR = DATA_DIR / "audio"
AGENT_PROMPTS_DIR = DATA_DIR / "agent_prompts"


def vector_store_dir() -> Path:
    """Read when the vector store starts, so tests and tools can point it elsewhere first."""
    value = os.getenv("VECTOR_STORE_PATH")
    return _resolve(value) if value else DATA_DIR / "vector_store"


def to_stored_path(path: Path) -> str:
    """Path to save in the database: relative to DATA_DIR when inside it, so backups move."""
    path = Path(path).resolve()
    try:
        return path.relative_to(DATA_DIR).as_posix()
    except ValueError:
        return str(path)


def from_stored_path(stored: Union[str, Path]) -> Path:
    """Inverse of to_stored_path; absolute paths from older rows are returned unchanged."""
    path = Path(stored)
    return path if path.is_absolute() else DATA_DIR / path
