#!/usr/bin/env python3
"""All-in-one local setup & launcher for Patchwright (macOS, Linux, Windows).

Sets up everything required to run Patchwright locally:
  1. Checks Python 3.10+ and Git.
  2. Creates .venv and installs Patchwright (+ live Anthropic SDK and pytest, with offline fallback).
  3. Initializes examples/starter-app as a standalone Git repository (if missing).
  4. Ensures Ollama is installed, starts `ollama serve` if not running, and pulls BOTH models:
       - Planner model (thinking ON):  qwen3:8b       (--planner-model / PATCHWRIGHT_PLANNER_MODEL)
       - Coder model   (thinking OFF): qwen2.5-coder  (--coder-model   / PATCHWRIGHT_MODEL)
     (Skipped automatically if ANTHROPIC_API_KEY is set and --force-ollama is not passed.)
  5. Verifies the installation with compile + offline unit tests.
  6. Launches the local Patchwright UI server on http://127.0.0.1:8765 (with port fallback).

Examples:
  python3 scripts/setup_local.py
  python3 scripts/setup_local.py --setup-only
  python3 scripts/setup_local.py --planner-model qwen3:8b --coder-model qwen2.5-coder
  python3 scripts/setup_local.py --offline --setup-only
"""
from __future__ import annotations

import argparse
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

ROOT = Path(__file__).resolve().parent.parent
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
DEFAULT_PLANNER_MODEL = os.environ.get("PATCHWRIGHT_PLANNER_MODEL", "qwen3:8b")
DEFAULT_CODER_MODEL = os.environ.get("PATCHWRIGHT_MODEL", "qwen2.5-coder")
DEFAULT_PORTS = list(range(8765, 8776))

STARTER_FILES = {
    "README.md": (
        "# starter-app\n\n"
        "Tiny arithmetic helpers used as the target repository for Patchwright.\n"
        "Run tests with `python3 -m unittest discover -s tests -q`.\n\n"
        "Known opportunities: `divide` raises ZeroDivisionError for a zero denominator;\n"
        "`average` raises ZeroDivisionError for an empty list.\n"
    ),
    "starter_app/__init__.py": "",
    "starter_app/calc.py": (
        "def add(a, b):\n"
        "    return a + b\n\n\n"
        "def divide(a, b):\n"
        "    return a / b\n\n\n"
        "def average(values):\n"
        "    return sum(values) / len(values)\n"
    ),
    "tests/test_calc.py": (
        "import unittest\n\n"
        "from starter_app.calc import add, average, divide\n\n\n"
        "class AddTests(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(add(2, 3), 5)\n\n\n"
        "class DivideTests(unittest.TestCase):\n"
        "    def test_divide(self):\n"
        "        self.assertEqual(divide(6, 3), 2)\n\n\n"
        "class AverageTests(unittest.TestCase):\n"
        "    def test_average(self):\n"
        "        self.assertEqual(average([1, 2, 3]), 2)\n\n\n"
        'if __name__ == "__main__":\n'
        "    unittest.main()\n"
    ),
}


def step(msg: str) -> None:
    print(f"\n==> {msg}")


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
    print("  $", " ".join(cmd))
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env, check=check)


def venv_python(venv_dir: Path) -> Path:
    return venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def http_get(url: str, timeout: float = 2.0) -> tuple[bool, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200, resp.read()
    except (urllib.error.URLError, TimeoutError, OSError):
        return False, b""


def check_prereqs() -> None:
    step("1/6 Checking prerequisites (Python 3.10+ and Git)")
    if sys.version_info < (3, 10):
        sys.exit(f"ERROR: Python 3.10+ required (found {sys.version.split()[0]}).")
    if not shutil.which("git"):
        hint = {
            "Darwin": "xcode-select --install  (or: brew install git)",
            "Linux": "sudo apt-get install -y git  (or: sudo dnf install -y git)",
            "Windows": "winget install --id Git.Git -e",
        }.get(platform.system(), "Install Git from https://git-scm.com")
        sys.exit(f"ERROR: `git` not found on PATH.\nInstall it first:  {hint}")
    print(f"  OK: Python {sys.version.split()[0]}, Git found")


def setup_venv(offline: bool) -> Path:
    step("2/6 Setting up Python virtualenv & packages")
    venv_dir = ROOT / ".venv"
    py = venv_python(venv_dir)
    if not py.exists():
        run([sys.executable, "-m", "venv", str(venv_dir)])
    if offline:
        print("  --offline: skipping pip network installs (using PYTHONPATH=src)")
        return py
    r = run([str(py), "-m", "pip", "install", "-q", "-e", ".[live]", "pytest"], cwd=ROOT, check=False)
    if r.returncode == 0:
        print("  OK: installed patchwright[live] + pytest")
        return py
    print("  WARN: network install failed; falling back to local editable install")
    r2 = run([str(py), "-m", "pip", "install", "-q", "-e", ".", "--no-deps", "--no-build-isolation"], cwd=ROOT, check=False)
    if r2.returncode != 0:
        print("  WARN: editable install failed; falling back to PYTHONPATH=src (stdlib mode)")
    return py


def setup_starter_app(offline: bool) -> Path:
    step("3/6 Ensuring examples/starter-app target Git repo")
    starter = ROOT / "examples" / "starter-app"
    if not (starter / ".git").exists():
        for rel, content in STARTER_FILES.items():
            dest = starter / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
        git_id = ["-c", "user.name=Patchwright Setup", "-c", "user.email=setup@example.com"]
        run(["git", "init", "-q", "-b", "main"], cwd=starter)
        run(["git", "add", "-A"], cwd=starter)
        run(["git", *git_id, "commit", "-qm", "init starter-app"], cwd=starter)
        print(f"  OK: initialized {starter}")
    else:
        print(f"  OK: {starter} already exists")

    if not offline:
        sv = starter / ".venv"
        spy = venv_python(sv)
        if not spy.exists():
            run([sys.executable, "-m", "venv", str(sv)], check=False)
        if spy.exists():
            r = run([str(spy), "-m", "pip", "install", "-q", "pytest"], check=False)
            if r.returncode != 0:
                print("  WARN: could not install pytest in starter-app; stdlib unittest still works")
    return starter


def install_ollama_if_needed(auto_install: bool, offline: bool) -> str | None:
    ollama_bin = shutil.which("ollama")
    if ollama_bin or not auto_install or offline:
        return ollama_bin
    sys_name = platform.system()
    print("  Ollama not found; attempting automatic install...")
    if sys_name == "Darwin" and shutil.which("brew"):
        run(["brew", "install", "ollama"], check=False)
    elif sys_name == "Linux" and shutil.which("curl"):
        run(["sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"], check=False)
    elif sys_name == "Windows" and shutil.which("winget"):
        run(["winget", "install", "--id", "Ollama.Ollama", "-e"], check=False)
    return shutil.which("ollama")


def setup_models(planner_model: str, coder_model: str, offline: bool, force_ollama: bool, auto_install: bool) -> tuple[str, subprocess.Popen | None]:
    step("4/6 Setting up model server & models (Planner + Qwen Coder)")
    if os.environ.get("ANTHROPIC_API_KEY") and not force_ollama:
        print("  OK: ANTHROPIC_API_KEY is set -> Anthropic API ready")
        return "Anthropic API (ANTHROPIC_API_KEY)", None

    ollama_bin = install_ollama_if_needed(auto_install=auto_install, offline=offline)
    if not ollama_bin:
        print("  WARN: `ollama` not installed and ANTHROPIC_API_KEY is not set.")
        print("  Install Ollama from https://ollama.com/download (or re-run with --install-ollama), or set ANTHROPIC_API_KEY.")
        return "Fallback (no model backend configured yet)", None

    ollama_proc = None
    ok, body = http_get(f"{OLLAMA_HOST}/api/tags")
    if not ok:
        if offline:
            print(f"  WARN: Ollama is not running at {OLLAMA_HOST} (--offline skips starting/pulling)")
            return f"Ollama offline ({OLLAMA_HOST})", None
        print("  Starting local Ollama server in background...")
        ollama_proc = subprocess.Popen([ollama_bin, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(25):
            time.sleep(0.5)
            ok, body = http_get(f"{OLLAMA_HOST}/api/tags")
            if ok:
                break

    if not ok:
        print(f"  WARN: Ollama did not respond at {OLLAMA_HOST}; start `ollama serve` manually")
        return f"Ollama unreachable ({OLLAMA_HOST})", ollama_proc

    installed = [m.get("name", "") for m in json.loads(body.decode() or "{}").get("models", [])]

    def has_model(name: str) -> bool:
        return any(n == name or n.startswith(name + ":") for n in installed)

    needed = []
    for role_name, m in (("planner", planner_model), ("coder", coder_model)):
        if has_model(m):
            print(f"  OK: {role_name} model `{m}` already installed")
        elif offline:
            print(f"  WARN: {role_name} model `{m}` not installed (--offline skips pull)")
        else:
            needed.append((role_name, m))

    for role_name, m in needed:
        print(f"  Pulling {role_name} model `{m}`...")
        r = run([ollama_bin, "pull", m], check=False)
        if r.returncode != 0:
            print(f"  WARN: failed to pull `{m}`; run `ollama pull {m}` manually")

    return f"Local Ollama (planner={planner_model} [think=on], coder={coder_model} [think=off])", ollama_proc


def verify(py: Path, starter: Path, skip_tests: bool) -> None:
    step("5/6 Verifying Patchwright")
    run([str(py), "-m", "compileall", "-q", "src", "tests"], cwd=ROOT)
    if skip_tests:
        print("  --skip-tests: skipping unit test run")
        return
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'src'}{os.pathsep}{ROOT / 'tests'}")
    r = run([str(py), "-m", "unittest", "discover", "-s", "tests", "-q"], cwd=ROOT, env=env, check=False)
    if r.returncode != 0:
        print("  WARN: some tests failed (see output above)")
    run([str(py), "-m", "unittest", "discover", "-s", "tests", "-q"], cwd=starter, check=False)


def pick_free_port(preferred: int) -> int:
    candidates = [preferred] + [p for p in DEFAULT_PORTS if p != preferred] + [0]
    for port in candidates:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("Could not bind any port on 127.0.0.1")


def launch_ui(py: Path, preferred_port: int, open_browser: bool, backend: str, starter: Path,
              planner_model: str, coder_model: str) -> int:
    step("6/6 Starting Patchwright local UI server")
    port = pick_free_port(preferred_port)
    url = f"http://127.0.0.1:{port}"
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT / "src"),
        PATCHWRIGHT_PLANNER_MODEL=planner_model,
        PATCHWRIGHT_MODEL=coder_model,
    )
    proc = subprocess.Popen([str(py), "-m", "patchwright.ui", "--port", str(port)], cwd=str(ROOT), env=env)

    ready = False
    for _ in range(30):
        if proc.poll() is not None:
            break
        ok, _ = http_get(url + "/", timeout=0.5)
        if ok:
            ready = True
            break
        time.sleep(0.25)

    if not ready:
        proc.terminate()
        print("ERROR: Patchwright UI failed to start. CLI fallback:")
        print(f'  PYTHONPATH=src {py} -m patchwright "{starter}" "divide must handle zero"')
        return 1

    print("\n" + "=" * 68)
    print(f"  Patchwright UI:  {url}")
    print(f"  Backend:         {backend}")
    print(f"  Target repo:     {starter}")
    print(f"  CLI command:     {py} -m patchwright \"{starter}\" \"<task>\" --log run.log")
    print("  Press Ctrl+C to stop.")
    print("=" * 68 + "\n")

    if open_browser:
        webbrowser.open(url)
    try:
        return proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        proc.wait(timeout=5)
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Set up everything required to run Patchwright locally.")
    ap.add_argument("--planner-model", default=DEFAULT_PLANNER_MODEL, help="Planning model (default: qwen3:8b)")
    ap.add_argument("--coder-model", default=DEFAULT_CODER_MODEL, help="Coding model (default: qwen2.5-coder)")
    ap.add_argument("--port", type=int, default=8765, help="Preferred UI port (falls back if busy)")
    ap.add_argument("--install-ollama", action="store_true", help="Auto-install Ollama if missing")
    ap.add_argument("--force-ollama", action="store_true", help="Set up Ollama even if ANTHROPIC_API_KEY is set")
    ap.add_argument("--offline", action="store_true", help="Skip network installs and model pulls")
    ap.add_argument("--skip-tests", action="store_true", help="Skip unit tests during setup")
    ap.add_argument("--setup-only", action="store_true", help="Exit after setup without starting the UI server")
    ap.add_argument("--no-open", action="store_true", help="Do not auto-open the browser")
    args = ap.parse_args()

    check_prereqs()
    py = setup_venv(offline=args.offline)
    starter = setup_starter_app(offline=args.offline)
    backend, ollama_proc = setup_models(
        planner_model=args.planner_model,
        coder_model=args.coder_model,
        offline=args.offline,
        force_ollama=args.force_ollama,
        auto_install=args.install_ollama,
    )
    verify(py, starter, skip_tests=args.skip_tests)
    if args.setup_only:
        print(f"\nSetup complete! Backend: {backend}")
        print(f"Start UI anytime:  {py} -m patchwright.ui --port {args.port}")
        print(f'Run CLI anytime:   {py} -m patchwright "{starter}" "<task>" --log run.log')
        if ollama_proc and ollama_proc.poll() is None:
            ollama_proc.terminate()
        return 0
    try:
        return launch_ui(py, args.port, not args.no_open, backend, starter, args.planner_model, args.coder_model)
    finally:
        if ollama_proc and ollama_proc.poll() is None:
            ollama_proc.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
