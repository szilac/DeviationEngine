"""The launcher (start.py at the repository root): install and start as separate commands.

Covers the pure decisions (version checks, stamps, port) and, with the subprocess layer stubbed,
which commands `install` and `start` run.
"""

import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("launcher", ROOT / "start.py")
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)


# --- version checks ---------------------------------------------------------------------------

@pytest.mark.parametrize("version", [(3, 10, 0), (3, 12, 3), (3, 13, 1)])
def test_python_310_and_newer_pass(version):
    assert launcher.python_problem(version) is None


@pytest.mark.parametrize("version", [(3, 9, 18), (3, 8, 0)])
def test_python_below_310_is_refused_with_one_line(version):
    reason = launcher.python_problem(version)
    assert "3.10" in reason and "\n" not in reason


@pytest.mark.parametrize("text", ["v20.19.0", "v20.20.1", "v22.12.0", "v22.17.0", "v23.0.0", "v24.1.0"])
def test_node_versions_vite_supports_pass(text):
    assert launcher.node_problem(text) is None


@pytest.mark.parametrize("text", ["v18.20.4", "v20.18.3", "v21.7.3", "v22.11.0", "v22.0.0"])
def test_node_versions_vite_rejects_are_refused_with_one_line(text):
    reason = launcher.node_problem(text)
    assert "20.19" in reason and "22.12" in reason and text in reason and "\n" not in reason


def test_missing_or_garbled_node_is_refused():
    assert "not found" in launcher.node_problem(None)
    assert launcher.node_problem("banana") is not None


# --- stamps -----------------------------------------------------------------------------------

@pytest.fixture
def lock(tmp_path):
    path = tmp_path / "requirements.lock"
    path.write_text("fastapi==0.137.1\n")
    return path


def test_a_written_stamp_is_current(tmp_path, lock):
    expected = launcher.make_stamp([lock], python="3.12", platform="linux-x86_64")
    launcher.write_stamp(tmp_path / ".install-stamp", expected)
    assert launcher.stamp_state(tmp_path / ".install-stamp", expected) == "current"


def test_no_stamp_is_missing(tmp_path, lock):
    expected = launcher.make_stamp([lock], python="3.12")
    assert launcher.stamp_state(tmp_path / ".install-stamp", expected) == "missing"


def test_a_changed_lock_makes_the_stamp_stale(tmp_path, lock):
    stamp = tmp_path / ".install-stamp"
    launcher.write_stamp(stamp, launcher.make_stamp([lock], python="3.12"))
    lock.write_text("fastapi==0.138.0\n")
    assert launcher.stamp_state(stamp, launcher.make_stamp([lock], python="3.12")) == "stale"


def test_a_changed_version_makes_the_stamp_stale(tmp_path, lock):
    stamp = tmp_path / ".install-stamp"
    launcher.write_stamp(stamp, launcher.make_stamp([lock], python="3.12"))
    assert launcher.stamp_state(stamp, launcher.make_stamp([lock], python="3.13")) == "stale"


def test_a_garbled_stamp_is_stale(tmp_path, lock):
    stamp = tmp_path / ".install-stamp"
    stamp.write_text("not json")
    assert launcher.stamp_state(stamp, launcher.make_stamp([lock], python="3.12")) == "stale"


# --- port decision ----------------------------------------------------------------------------

OUR_HEALTH = b'{"status":"healthy","version":"1.0.0"}'


def test_a_port_where_this_app_answers_is_ours():
    assert launcher.decide_port(health_body=OUR_HEALTH, bindable=False) == "ours"


def test_a_port_nobody_uses_is_free():
    assert launcher.decide_port(health_body=None, bindable=True) == "free"


@pytest.mark.parametrize("body", [None, b"<html>hello</html>", b'{"status":"ok"}'])
def test_a_port_held_by_something_else_is_busy(body):
    assert launcher.decide_port(health_body=body, bindable=False) == "busy"


# --- install and start, subprocess layer stubbed -----------------------------------------------

class FakeSystem:
    """Stands in for every subprocess, the port probe, the server and the browser."""

    def __init__(self, paths):
        self.paths = paths
        self.commands = []
        self.node_version = "v22.17.0"
        self.spacy_model_present = False
        self.spacy_download_works = True
        self.seed_stderr = "INFO: no seed bundle configured\n"
        self.health = None  # body /api/health answers with, None if nothing answers
        self.bindable = True
        self.served_on = None
        self.opened = []

    def run(self, cmd, cwd=None, check=True, *, capture_output=False):
        cmd = [str(part) for part in cmd]
        self.commands.append(cmd)
        code = 0
        if cmd[1:3] == ["-m", "venv"]:
            self.paths.venv_python.parent.mkdir(parents=True, exist_ok=True)
            self.paths.venv_python.write_text("")
        elif "ci" in cmd:
            self.paths.node_modules.mkdir(parents=True, exist_ok=True)
        elif cmd[1] == "-c" and "en_core_web_sm" in cmd[2]:
            code = 0 if self.spacy_model_present else 1
        elif "download" in cmd and "spacy" in cmd:
            code = 0 if self.spacy_download_works else 1
            self.spacy_model_present = self.spacy_download_works
        elif cmd[1:3] == ["-m", "app.seed"]:
            assert cwd == self.paths.backend
            assert capture_output
            return launcher.subprocess.CompletedProcess(cmd, 0, stderr=self.seed_stderr)
        if check and code:
            raise launcher.CalledProcessError(code, cmd)
        return launcher.subprocess.CompletedProcess(cmd, code)

    def tools(self):
        """Which kinds of tool ran: pip, npm, spacy, venv."""
        found = set()
        for cmd in self.commands:
            text = " ".join(cmd)
            for kind in ("pip", "npm", "spacy", "venv"):
                if kind in text:
                    found.add(kind)
        return found


@pytest.fixture
def system(tmp_path, monkeypatch):
    root = tmp_path / "app"
    (root / "backend").mkdir(parents=True)
    (root / "backend" / "requirements.lock").write_text("fastapi==0.137.1\n")
    (root / "backend" / "requirements-dev.txt").write_text("pytest==9.1.0\n")
    (root / "frontend" / "src").mkdir(parents=True)
    (root / "frontend" / "src" / "main.tsx").write_text("")
    (root / "frontend" / "package-lock.json").write_text('{"lockfileVersion": 3}\n')
    (root / "frontend" / "dist").mkdir()
    (root / "frontend" / "dist" / "index.html").write_text("")  # newer than the sources
    paths = launcher.Paths(root)
    fake = FakeSystem(paths)
    monkeypatch.setattr(launcher, "PATHS", paths)
    monkeypatch.setattr(launcher, "run", fake.run)
    monkeypatch.setattr(launcher, "node_version", lambda: fake.node_version)
    monkeypatch.setattr(launcher, "probe_health", lambda port: fake.health)
    monkeypatch.setattr(launcher, "can_bind", lambda port: fake.bindable)
    monkeypatch.setattr(launcher, "who_listens", lambda port: None)
    monkeypatch.setattr(launcher, "serve", lambda port, debug: setattr(fake, "served_on", port))
    monkeypatch.setattr(launcher.webbrowser, "open", fake.opened.append)
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("the launcher prompted"))
    return fake


def test_install_sets_up_both_sides_and_start_then_runs_no_installer(system):
    launcher.main(["install"])
    assert system.tools() == {"venv", "pip", "npm", "spacy"}
    assert (system.paths.venv / ".install-stamp").is_file()
    assert (system.paths.node_modules / ".install-stamp").is_file()

    system.commands.clear()
    launcher.main(["--port", "8012"])
    assert system.commands == []
    assert system.served_on == 8012


def test_install_uses_the_locks(system):
    launcher.main(["install"])
    pip = next(cmd for cmd in system.commands if "pip" in cmd)
    assert str(system.paths.backend / "requirements.lock") in pip
    assert str(system.paths.backend / "requirements-dev.txt") in pip
    assert any("ci" in cmd for cmd in system.commands if "npm" in " ".join(cmd))


def test_start_before_install_exits_naming_install(system, capsys):
    with pytest.raises(SystemExit) as exit_:
        launcher.main([])
    assert exit_.value.code
    assert "install" in capsys.readouterr().out
    assert system.commands == [] and system.served_on is None


def test_a_changed_python_lock_stops_start_and_install_redoes_only_python(system, capsys):
    launcher.main(["install"])
    (system.paths.backend / "requirements.lock").write_text("fastapi==0.138.0\n")
    with pytest.raises(SystemExit):
        launcher.main([])
    assert "Dependencies changed" in capsys.readouterr().out

    system.commands.clear()
    system.spacy_model_present = True
    launcher.main(["install"])
    assert "pip" in system.tools() and "npm" not in system.tools()
    launcher.main([])
    assert system.served_on == 8000


def test_a_changed_python_version_in_the_stamp_recreates_the_venv(system):
    launcher.main(["install"])
    stamp = system.paths.venv / ".install-stamp"
    stamp.write_text(stamp.read_text().replace('"python": "', '"python": "2.'))
    with pytest.raises(SystemExit):
        launcher.main([])
    system.commands.clear()
    launcher.main(["install"])
    venv_cmd = next(cmd for cmd in system.commands if "venv" in cmd)
    assert "--clear" in venv_cmd
    assert "npm" not in system.tools()


def test_a_changed_package_lock_stops_start_and_install_redoes_only_node(system):
    launcher.main(["install"])
    (system.paths.frontend / "package-lock.json").write_text('{"lockfileVersion": 3, "x": 1}\n')
    with pytest.raises(SystemExit):
        launcher.main([])
    system.commands.clear()
    system.spacy_model_present = True
    launcher.main(["install"])
    assert "npm" in system.tools() and "pip" not in system.tools()


def test_a_new_node_version_needs_install(system):
    launcher.main(["install"])
    system.node_version = "v24.1.0"
    with pytest.raises(SystemExit):
        launcher.main([])


def test_a_failed_spacy_download_only_warns(system, capsys):
    system.spacy_download_works = False
    launcher.main(["install"])
    assert "WARN" in capsys.readouterr().out
    launcher.main([])
    assert system.served_on == 8000


def test_seed_failure_warns_and_install_completes(system, capsys):
    system.seed_stderr = "WARNING: seed bundle was not installed: wrong digest\n"
    launcher.install()
    assert "WARN  seed bundle was not installed: wrong digest" in capsys.readouterr().out


def test_install_refuses_an_old_node_before_running_anything(system, capsys):
    system.node_version = "v20.11.1"
    with pytest.raises(SystemExit) as exit_:
        launcher.main(["install"])
    assert exit_.value.code
    assert "v20.11.1" in capsys.readouterr().out
    assert system.commands == []


def test_start_on_a_busy_port_names_it_and_suggests_another(system, capsys):
    launcher.main(["install"])
    capsys.readouterr()
    system.bindable = False
    system.health = b"<html>someone else</html>"
    with pytest.raises(SystemExit) as exit_:
        launcher.main(["--port", "8012"])
    assert exit_.value.code
    out = capsys.readouterr().out
    assert "8012" in out and "--port" in out
    assert system.served_on is None


def test_start_where_the_app_already_runs_opens_the_browser_there(system):
    launcher.main(["install"])
    system.bindable = False
    system.health = OUR_HEALTH
    launcher.main(["--port", "8012"])
    assert system.opened == ["http://localhost:8012"]
    assert system.served_on is None


def test_start_rebuilds_a_stale_frontend(system):
    launcher.main(["install"])
    os.utime(system.paths.dist / "index.html", (0, 0))
    system.commands.clear()
    launcher.main([])
    assert [cmd[-2:] for cmd in system.commands] == [["run", "build"]]


def test_start_without_node_says_so(system, capsys):
    launcher.main(["install"])
    capsys.readouterr()
    system.node_version = None
    with pytest.raises(SystemExit):
        launcher.main([])
    out = capsys.readouterr().out
    assert "Node.js not found" in out and "Dependencies changed" not in out


def test_start_with_a_node_too_old_for_vite_says_so(system, capsys):
    system.node_version = "v22.12.0"
    launcher.main(["install"])
    capsys.readouterr()
    system.node_version = "v22.10.0"  # same major, so the stamp still matches
    with pytest.raises(SystemExit):
        launcher.main([])
    assert "v22.10.0" in capsys.readouterr().out


def test_an_unstamped_venv_from_another_python_is_recreated(system):
    paths = system.paths
    paths.venv_python.parent.mkdir(parents=True)
    paths.venv_python.write_text("")
    (paths.venv / "pyvenv.cfg").write_text("home = /usr/bin\nversion = 3.9.18\n")
    launcher.main(["install"])
    assert "--clear" in next(cmd for cmd in system.commands if "venv" in cmd)


def test_an_unstamped_venv_from_this_python_is_reused(system):
    paths = system.paths
    paths.venv_python.parent.mkdir(parents=True)
    paths.venv_python.write_text("")
    major, minor, micro = launcher.sys.version_info[:3]
    (paths.venv / "pyvenv.cfg").write_text(f"home = /usr/bin\nversion = {major}.{minor}.{micro}\n")
    launcher.main(["install"])
    assert not any("venv" in cmd for cmd in system.commands)
    assert "pip" in system.tools()
