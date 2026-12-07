"""Context mode has one source of truth: nothing else reads the variable, writes it, or takes `use_rag`."""

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
CONFIGURED_MODE_FUNCTION = BACKEND / "app" / "services" / "context_mode.py"


def _sources(root: Path, suffixes: tuple[str, ...]):
    for path in root.rglob("*"):
        if path.suffix in suffixes and not {"node_modules", "venv", "dist", "__pycache__"} & set(path.parts):
            yield path


def test_only_the_configured_mode_function_reads_the_environment_variable():
    readers = [path.relative_to(BACKEND) for folder in ("app", "scripts")
               for path in _sources(BACKEND / folder, (".py",))
               if path != CONFIGURED_MODE_FUNCTION and "CONTEXT_RETRIEVAL_MODE" in path.read_text(encoding="utf-8")]
    assert not readers, f"read CONTEXT_RETRIEVAL_MODE outside context_mode.py: {readers}"


def test_the_environment_variable_is_never_written():
    write = re.compile(r"""environ\[\s*["']CONTEXT_RETRIEVAL_MODE["']\s*\]\s*=[^=]""")
    writers = [path.relative_to(BACKEND) for folder in ("app", "scripts")
               for path in _sources(BACKEND / folder, (".py",)) if write.search(path.read_text(encoding="utf-8"))]
    assert not writers, f"write the context mode to os.environ: {writers}"


def test_use_rag_is_gone_from_the_backend_the_frontend_and_the_parity_harness():
    leftovers = [path for root in (BACKEND / "app", BACKEND / "scripts", REPO / "frontend" / "src")
                 for path in _sources(root, (".py", ".ts", ".tsx"))
                 if re.search(r"use_rag|useRag", path.read_text(encoding="utf-8"))]
    assert not leftovers, f"still mention use_rag: {leftovers}"
