"""backend/.env.example lists exactly the environment variables the backend reads.

The "read" set is derived by scanning backend/app and backend/scripts for os.getenv / os.environ
reads, so a new variable that is not documented (or a documented one nobody reads) fails here.
"""

import re
from pathlib import Path

from app.services.connections import PROVIDER_ENV

BACKEND = Path(__file__).resolve().parents[1]
TEMPLATE = BACKEND / ".env.example"

# Read by the code today but deliberately left out of the template.
NOT_IN_TEMPLATE = {
    # Read today, removed by item 7 (Ollama support goes).
    "OLLAMA_BASE_URL",
    # Read only by the unused app/core/ package, deleted by item 20.
    "API_HOST",
    "API_PORT",
    "MAX_TOKENS",
    "TEMPERATURE",
}

# os.getenv("X"  |  os.environ.get("X"  |  os.environ["X"] (not followed by "=", which is a write)
_READ = re.compile(
    r"""os\.(?:getenv|environ\.get)\(\s*["']([A-Z][A-Z0-9_]*)["']"""
    r"""|os\.environ\[\s*["']([A-Z][A-Z0-9_]*)["']\s*\](?!\s*=[^=])"""
)
_TEMPLATE_LINE = re.compile(r"^#\s?([A-Z][A-Z0-9_]*)=")


def _read_in_code() -> set[str]:
    # The connection resolver reads these names through its provider-to-env mapping.
    names = {name for fields in PROVIDER_ENV.values() for name in fields.values()}
    for folder in ("app", "scripts"):
        for path in (BACKEND / folder).rglob("*.py"):
            for match in _READ.finditer(path.read_text(encoding="utf-8")):
                names.add(match.group(1) or match.group(2))
    return names


def _in_template() -> set[str]:
    lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
    return {m.group(1) for line in lines if (m := _TEMPLATE_LINE.match(line))}


def test_scanner_finds_known_reads():
    read = _read_in_code()
    # Plain, defaulted and multi-line calls (EMBEDDING_MODEL spans two lines).
    assert {"GEMINI_API_KEY", "LOG_LEVEL", "DATA_DIR", "EMBEDDING_MODEL"} <= read


def test_every_variable_read_is_in_the_template():
    missing = _read_in_code() - _in_template() - NOT_IN_TEMPLATE
    assert not missing, f"read by the backend but not in backend/.env.example: {sorted(missing)}"


def test_every_template_variable_is_read():
    unused = _in_template() - _read_in_code()
    assert not unused, f"in backend/.env.example but never read: {sorted(unused)}"


def test_left_out_variables_stay_out_of_the_template():
    assert not (_in_template() & NOT_IN_TEMPLATE)


def test_every_line_is_a_comment_or_blank():
    """A live placeholder (KEY=your_key_here) would look like a configured key."""
    for number, line in enumerate(TEMPLATE.read_text(encoding="utf-8").splitlines(), 1):
        assert not line.strip() or line.lstrip().startswith("#"), f"line {number} is live: {line!r}"
