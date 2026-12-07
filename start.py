#!/usr/bin/env python3
"""
Deviation Engine launcher.

    python3 start.py install             install or update the dependencies (first time, after updates)
    python3 start.py [--port N] [--debug] start the app (offline; --debug: detailed log)
    python3 start.py backup [--out DIR]  zip the data folder
    python3 start.py restore <zip>       replace the data folder with a backup (app must be stopped)

`install.sh` / `install.bat` and `start.sh` / `start.bat` run the first two. `install` needs
Python 3.10+ and Node 20.19+ or 22.12+, and the network; `start` needs neither network nor npm,
except to rebuild the frontend after its sources changed.
"""

from __future__ import annotations  # so Python < 3.10 reaches the version check

import argparse
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from subprocess import CalledProcessError

_WIN = sys.platform == "win32"
INSTALL_CMD = "install.bat" if _WIN else "./install.sh"
START_CMD = "start.bat" if _WIN else "./start.sh"
DEFAULT_PORT = 8000


class Paths:
    """Where everything lives, relative to the repository root."""

    def __init__(self, root: Path):
        self.root = root
        self.backend = root / "backend"
        self.frontend = root / "frontend"
        self.venv = self.backend / "venv"
        self.venv_python = self.venv / ("Scripts/python.exe" if _WIN else "bin/python")
        self.python_locks = [self.backend / "requirements.lock", self.backend / "requirements-dev.txt"]
        self.python_stamp = self.venv / ".install-stamp"
        self.node_modules = self.frontend / "node_modules"
        self.package_lock = self.frontend / "package-lock.json"
        self.node_stamp = self.node_modules / ".install-stamp"
        self.src = self.frontend / "src"
        self.dist = self.frontend / "dist"


PATHS = Paths(Path(__file__).parent.resolve())


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def header(text: str) -> None:
    print(f"\n{'=' * 60}", flush=True)
    print(f"  {text}")
    print(f"{'=' * 60}", flush=True)


def step(text: str) -> None:
    print(f"\n[*] {text}", flush=True)


def ok(text: str) -> None:
    print(f"    OK  {text}", flush=True)


def warn(text: str) -> None:
    print(f"   WARN  {text}", flush=True)


def fail(text: str) -> None:
    """Print a one-line reason and exit."""
    print(f"\n  ERROR: {text}\n", flush=True)
    sys.exit(1)


# ---------------------------------------------------------------------------
# The outside world (replaced in the tests)
# ---------------------------------------------------------------------------

def run(
    cmd: list, cwd: Path | None = None, check: bool = True, *, capture_output: bool = False,
) -> subprocess.CompletedProcess:
    """Run an installer or build subprocess."""
    return subprocess.run(
        [str(part) for part in cmd], cwd=cwd, check=check, shell=_WIN,
        capture_output=capture_output, text=capture_output,
    )


def npm() -> str:
    return shutil.which("npm") or "npm"


def node_version() -> str | None:
    """`node --version` output, or None if Node is not installed."""
    node = shutil.which("node")
    if not node:
        return None
    try:
        return subprocess.check_output([node, "--version"], text=True, shell=_WIN).strip()
    except (OSError, CalledProcessError):
        return None


def probe_health(port: int) -> bytes | None:
    """The body /api/health answers with on this port, or None if nothing answers."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as response:
            return response.read()
    except (urllib.error.URLError, OSError, ValueError):
        return None


def can_bind(port: int) -> bool:
    """Whether the server could listen on 127.0.0.1:port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if not _WIN:  # as uvicorn does; on Windows the flag would let us take a port in use
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def who_listens(port: int) -> str | None:
    """Best effort: the program listening on the port (needs lsof; None if unknown)."""
    lsof = shutil.which("lsof")
    if not lsof:
        return None
    try:
        out = subprocess.run([lsof, "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fpc"],
                             capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    fields = {line[0]: line[1:] for line in out.splitlines() if line}
    if "c" not in fields:
        return None
    return f"{fields['c']} (pid {fields['p']})" if "p" in fields else fields["c"]


# ---------------------------------------------------------------------------
# Version checks, stamps, port decision (pure)
# ---------------------------------------------------------------------------

def python_problem(version: tuple) -> str | None:
    """One-line reason this Python cannot run the app, or None."""
    if tuple(version[:2]) < (3, 10):
        found = ".".join(str(part) for part in version[:3])
        return f"Python 3.10 or newer is needed, found {found}. Get it from https://python.org"
    return None


def node_problem(text: str | None) -> str | None:
    """One-line reason this Node (`node --version` output, None if absent) cannot build the
    frontend, or None. Vite 7 needs Node 20.19+ on the 20 line, or 22.12+."""
    if text is None:
        return "Node.js not found. Install Node 22 LTS from https://nodejs.org"
    try:
        major, minor = (int(part) for part in text.strip().lstrip("v").split(".")[:2])
    except ValueError:
        return f"Could not read the Node.js version ({text.strip()!r}). Install Node 22 LTS from https://nodejs.org"
    if (major == 20 and minor >= 19) or (major == 22 and minor >= 12) or major >= 23:
        return None
    return (f"Node.js 20.19+ or 22.12+ is needed, found {text.strip()}. "
            "Install Node 22 LTS from https://nodejs.org")


# ---------------------------------------------------------------------------
# Install stamps: what each side was installed from
# ---------------------------------------------------------------------------

def make_stamp(files: list[Path], **facts: str) -> dict:
    """The stamp for an install from these lock files under these facts (versions, platform)."""
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return {"locks": digest.hexdigest(), **facts}


def write_stamp(path: Path, stamp: dict) -> None:
    path.write_text(json.dumps(stamp, indent=2) + "\n", encoding="utf-8")


def stamp_state(path: Path, expected: dict) -> str:
    """'current' if the stamp at `path` matches `expected`, 'missing' if there is none,
    otherwise 'stale'."""
    if not path.is_file():
        return "missing"
    return "current" if read_stamp(path) == expected else "stale"


def read_stamp(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def python_stamp() -> dict:
    # Minor version and platform: a venv breaks when either changes; a patch release does not.
    return make_stamp(PATHS.python_locks, python=f"{sys.version_info.major}.{sys.version_info.minor}",
                      platform=f"{sys.platform}-{platform.machine().lower()}")


def node_stamp(version: str) -> dict:
    # Major version: native modules are built per major (ABI); a minor update does not need npm ci.
    return make_stamp([PATHS.package_lock], node=version.strip().lstrip("v").split(".")[0])


def facts_changed(recorded: dict, expected: dict) -> bool:
    """Whether the versions or platform differ (as opposed to only the lock files)."""
    return any(recorded.get(key) != value for key, value in expected.items() if key != "locks")


def python_state() -> str:
    return stamp_state(PATHS.python_stamp, python_stamp()) if PATHS.venv_python.exists() else "missing"


def node_state(version: str) -> str:
    return stamp_state(PATHS.node_stamp, node_stamp(version)) if PATHS.node_modules.is_dir() else "missing"


def venv_made_with_another_python() -> bool:
    """Whether backend/venv was created by another Python minor version than this one, going by
    its stamp or, for a venv without one (made by an older launcher), by its pyvenv.cfg."""
    recorded = read_stamp(PATHS.python_stamp)
    if recorded:
        return facts_changed(recorded, python_stamp())
    try:
        cfg = (PATHS.venv / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        return False
    for line in cfg.splitlines():
        key, _, value = line.partition("=")
        if key.strip() in ("version", "version_info"):
            return value.strip().split(".")[:2] != [str(sys.version_info.major), str(sys.version_info.minor)]
    return False


# ---------------------------------------------------------------------------
# Port
# ---------------------------------------------------------------------------

def is_our_health(body: bytes | None) -> bool:
    """Whether a /api/health response body is this app's."""
    try:
        data = json.loads(body) if body else None
    except ValueError:
        return False
    return isinstance(data, dict) and data.get("status") == "healthy" and "version" in data


def decide_port(health_body: bytes | None, bindable: bool) -> str:
    """'ours' if this app already answers on the port, 'free' if we can listen on it,
    otherwise 'busy' (something else holds it)."""
    if is_our_health(health_body):
        return "ours"
    return "free" if bindable else "busy"


# ---------------------------------------------------------------------------
# install
# ---------------------------------------------------------------------------

def install() -> None:
    header("Installing Deviation Engine dependencies")
    problem = python_problem(sys.version_info)
    if problem:
        fail(problem)
    version = node_version()
    problem = node_problem(version)
    if problem:
        fail(problem)
    ok(f"Python {platform.python_version()}, Node.js {version}")

    if python_state() == "current":
        ok("Python packages are up to date")
    else:
        install_python()

    if node_state(version) == "current":
        ok("Frontend packages are up to date")
    else:
        install_node(version)

    install_spacy_model()
    fetch_seed_bundle()

    print(f"\n  Installed. Start the app with {START_CMD}\n")


def install_python() -> None:
    # Another Python or platform than the venv was made with: start it afresh.
    recreate = PATHS.venv_python.exists() and venv_made_with_another_python()
    if recreate or not PATHS.venv_python.exists():
        step("Creating the virtual environment (backend/venv)...")
        run([sys.executable, "-m", "venv", *(["--clear"] if recreate else []), PATHS.venv])

    step("Installing Python packages from requirements.lock (takes a few minutes the first time)...")
    locks = [arg for lock in PATHS.python_locks for arg in ("-r", lock)]
    try:
        run([PATHS.venv_python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *locks])
    except CalledProcessError:
        fail("Installing the Python packages failed. Check your internet connection and run the installer again.")
    write_stamp(PATHS.python_stamp, python_stamp())
    ok("Python packages installed")


def install_node(version: str) -> None:
    step("Installing frontend packages from package-lock.json (npm ci)...")
    try:
        run([npm(), "ci", "--no-audit", "--no-fund"], cwd=PATHS.frontend)
    except CalledProcessError:
        fail("npm ci failed. Check your internet connection and run the installer again.")
    write_stamp(PATHS.node_stamp, node_stamp(version))
    ok("Frontend packages installed")


SPACY_MODEL_CHECK = "import importlib.util, sys; sys.exit(importlib.util.find_spec('en_core_web_sm') is None)"


def install_spacy_model() -> None:
    """Optional: without the model, Scan Timeline falls back to a simpler pattern match."""
    if run([PATHS.venv_python, "-c", SPACY_MODEL_CHECK], check=False).returncode == 0:
        ok("spaCy language model present")
        return
    step("Downloading the spaCy language model (en_core_web_sm)...")
    if run([PATHS.venv_python, "-m", "spacy", "download", "en_core_web_sm"], check=False).returncode:
        warn("The spaCy model could not be downloaded; Scan Timeline will use its simpler fallback.")
        warn(f"Run {INSTALL_CMD} again later to retry.")
    else:
        ok("spaCy language model installed")


def fetch_seed_bundle() -> None:
    try:
        result = run(
            [PATHS.venv_python, "-m", "app.seed", "--if-empty"],
            cwd=PATHS.backend, check=False, capture_output=True,
        )
    except OSError as exc:
        warn(f"Could not run the seed installer: {exc}")
        return
    if result.returncode:
        warn("The seed installer did not complete. You can still start Deviation Engine.")
    for line in (result.stderr or "").splitlines():
        level, _, message = line.partition(": ")
        if level == "INFO" and message:
            ok(message)
        else:
            warn(message or line)


# ---------------------------------------------------------------------------
# start
# ---------------------------------------------------------------------------

def check_installed() -> None:
    """Exit, naming the installer, unless both sides were installed from the current locks."""
    version = node_version()
    problem = node_problem(version)  # Node removed or downgraded since the install
    if problem:
        fail(problem)
    states = [python_state(), node_state(version)]
    if states == ["missing", "missing"]:
        fail(f"Not installed yet — run {INSTALL_CMD}")
    if states != ["current", "current"]:
        fail(f"Dependencies changed — run {INSTALL_CMD}")


def needs_rebuild() -> bool:
    index_html = PATHS.dist / "index.html"
    if not index_html.exists():
        return True
    dist_mtime = index_html.stat().st_mtime

    # Watch source files
    for src_file in PATHS.src.rglob("*"):
        if src_file.is_file() and src_file.stat().st_mtime > dist_mtime:
            return True

    # Watch root config files
    for name in ("package.json", "package-lock.json", "index.html"):
        f = PATHS.frontend / name
        if f.is_file() and f.stat().st_mtime > dist_mtime:
            return True
    for f in PATHS.frontend.glob("*.config.*"):
        if f.is_file() and f.stat().st_mtime > dist_mtime:
            return True

    return False


def build_frontend() -> None:
    if not needs_rebuild():
        ok("Frontend is up to date")
        return
    step("Building the frontend (about 30 seconds)...")
    try:
        run([npm(), "run", "build"], cwd=PATHS.frontend)
    except CalledProcessError:
        fail("The frontend build failed. Run 'npm run build' in frontend/ to see details.")
    ok("Frontend built")


def free_port_near(port: int) -> int:
    for candidate in range(port + 1, port + 21):
        if can_bind(candidate):
            return candidate
    return port + 1


def start(port: int, debug: bool) -> None:
    header("Starting Deviation Engine")
    check_installed()
    build_frontend()

    url = f"http://localhost:{port}"
    health = probe_health(port)
    decision = decide_port(health, bindable=False if health else can_bind(port))
    if decision == "ours":
        print(f"\n  Deviation Engine is already running at {url} — opening it.\n")
        webbrowser.open(url)
        return
    if decision == "busy":
        holder = who_listens(port) or "another program"
        fail(f"Port {port} is in use by {holder}. Start on another port: {START_CMD} --port {free_port_near(port)}")
    serve(port, debug)


def serve(port: int, debug: bool) -> None:
    url = f"http://localhost:{port}"
    print(f"\n  Application will open at: {url}\n")
    cmd = [str(PATHS.venv_python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)]
    env = {**os.environ, "LOG_LEVEL": "DEBUG"} if debug else None
    proc = subprocess.Popen(cmd, cwd=PATHS.backend, env=env)

    print("  Waiting for the server to start...")
    for _ in range(60):  # up to 30 seconds
        time.sleep(0.5)
        if proc.poll() is not None:
            fail(f"The server stopped (exit code {proc.returncode}). See the output above.")
        if is_our_health(probe_health(port)):
            break
    else:
        proc.terminate()
        fail("The server did not become ready within 30 seconds. See the output above.")

    webbrowser.open(url)
    print(f"  Opened {url} in your browser.\n")
    print("  Press Ctrl+C to stop.\n")
    try:
        proc.wait()
    except KeyboardInterrupt:
        print("\n\n  Shutting down...")
        proc.terminate()
        proc.wait()


# ---------------------------------------------------------------------------
# backup / restore
# ---------------------------------------------------------------------------

def data_command(args: list[str]) -> None:
    """backup / restore run in the app's own environment (backend/scripts/backup.py)."""
    if not PATHS.venv_python.exists():
        fail(f"Install first ({INSTALL_CMD}).")
    # The script runs from backend/; paths the user typed are relative to where they are.
    resolved = [str(Path(a).resolve()) if a.endswith(".zip") or (i and args[i - 1] == "--out") else a
                for i, a in enumerate(args)]
    if args[0] == "backup" and "--out" not in args:
        resolved += ["--out", os.getcwd()]
    result = subprocess.run([str(PATHS.venv_python), "scripts/backup.py", *resolved], cwd=PATHS.backend)
    sys.exit(result.returncode)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv: list[str]) -> None:
    if argv and argv[0] in ("backup", "restore"):
        data_command(argv)
    parser = argparse.ArgumentParser(prog="start.py", description="Install or start Deviation Engine.")
    parser.add_argument("command", nargs="?", choices=["install", "start"], default="start")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port to serve on (default {DEFAULT_PORT})")
    parser.add_argument("--debug", action="store_true", help="detailed terminal log (LOG_LEVEL=DEBUG)")
    args = parser.parse_args(argv)
    if args.command == "install":
        install()
    else:
        start(args.port, args.debug)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        print("\n\nCancelled.")
        sys.exit(0)
