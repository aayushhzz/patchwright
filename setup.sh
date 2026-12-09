#!/usr/bin/env bash
# From-scratch local setup & launcher for Patchwright (macOS & Linux; WSL/Git Bash on Windows).
# Assumes NOTHING is installed yet: installs package manager (Homebrew on macOS), git, curl,
# Python 3.10+ (with venv/pip), Patchwright + dependencies, examples/starter-app Git repo,
# Ollama + both local models (planner: qwen3:8b, coder: qwen2.5-coder), verifies tests,
# and launches the Swarm UI on http://127.0.0.1:8765 (with automatic port fallback).
#
# Usage:
#   bash setup.sh
#   bash setup.sh --repo https://github.com/<you>/patchwright.git
#   bash setup.sh --setup-only
#   bash setup.sh --offline --setup-only
set -euo pipefail

REPO_URL=""
BRANCH=""
TARGET_DIR=""
PORT="${PATCHWRIGHT_PORT:-8765}"
PLANNER_MODEL="${PATCHWRIGHT_PLANNER_MODEL:-qwen3:8b}"
CODER_MODEL="${PATCHWRIGHT_MODEL:-qwen2.5-coder}"
OLLAMA_HOST="${OLLAMA_HOST:-http://127.0.0.1:11434}"
OFFLINE=0
SETUP_ONLY=0
NO_OPEN=0
SKIP_TESTS=0
OLLAMA_PID=""

while [ "$#" -gt 0 ]; do
  case "$1" in
    --repo)          REPO_URL="$2"; shift 2 ;;
    --branch)        BRANCH="$2"; shift 2 ;;
    --dir)           TARGET_DIR="$2"; shift 2 ;;
    --port)          PORT="$2"; shift 2 ;;
    --planner-model) PLANNER_MODEL="$2"; shift 2 ;;
    --coder-model)   CODER_MODEL="$2"; shift 2 ;;
    --offline)       OFFLINE=1; shift ;;
    --setup-only)    SETUP_ONLY=1; shift ;;
    --no-open)       NO_OPEN=1; shift ;;
    --skip-tests)    SKIP_TESTS=1; shift ;;
    -h|--help)
      sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) echo "Unknown flag: $1" >&2; exit 2 ;;
  esac
done

step() { printf '\n==> %s\n' "$1"; }
warn() { printf '  WARN: %s\n' "$1" >&2; }
have() { command -v "$1" >/dev/null 2>&1; }

cleanup() {
  if [ -n "$OLLAMA_PID" ] && kill -0 "$OLLAMA_PID" 2>/dev/null; then
    kill "$OLLAMA_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

OS="$(uname -s)"
SUDO=""
if [ "$(id -u)" -ne 0 ] && have sudo; then SUDO="sudo"; fi

install_pkg() {
  local pkg="$1"
  if [ "$OFFLINE" -eq 1 ]; then
    warn "offline mode: cannot install $pkg"
    return 1
  fi
  if [ "$OS" = "Darwin" ]; then
    if ! have brew; then
      step "Installing Homebrew (macOS package manager)"
      NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
      if [ -x /opt/homebrew/bin/brew ]; then eval "$(/opt/homebrew/bin/brew shellenv)"; fi
      if [ -x /usr/local/bin/brew ]; then eval "$(/usr/local/bin/brew shellenv)"; fi
    fi
    brew install "$pkg"
  elif have apt-get; then
    $SUDO apt-get update -qq
    $SUDO apt-get install -y "$pkg"
  elif have dnf; then
    $SUDO dnf install -y "$pkg"
  elif have yum; then
    $SUDO yum install -y "$pkg"
  elif have pacman; then
    $SUDO pacman -Sy --noconfirm "$pkg"
  elif have apk; then
    $SUDO apk add --no-cache "$pkg"
  else
    warn "No supported package manager found; please install $pkg manually."
    return 1
  fi
}

python_ok() {
  local py="$1"
  have "$py" && "$py" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null
}

find_python() {
  for cand in python3.13 python3.12 python3.11 python3.10 python3 python; do
    if python_ok "$cand"; then
      command -v "$cand"
      return 0
    fi
  done
  return 1
}

# 1. System tools: curl, git, Python 3.10+ (with venv + pip)
step "1/7 Ensuring system tools (curl, git, Python 3.10+)"
if ! have curl; then install_pkg curl; fi
if ! have git; then install_pkg git; fi

PY_BIN="$(find_python || true)"
if [ -z "$PY_BIN" ]; then
  if [ "$OS" = "Darwin" ]; then
    install_pkg python@3.12
    export PATH="/opt/homebrew/opt/python@3.12/bin:/usr/local/opt/python@3.12/bin:$PATH"
  elif have apt-get; then
    install_pkg python3
    install_pkg python3-venv || true
    install_pkg python3-pip || true
  else
    install_pkg python3
  fi
  PY_BIN="$(find_python || true)"
fi
if [ -z "$PY_BIN" ]; then
  echo "ERROR: Python 3.10+ could not be installed automatically. Install Python 3.10+ and re-run." >&2
  exit 1
fi
# Ensure venv + ensurepip work on Debian/Ubuntu where python3-venv is separate
if { ! "$PY_BIN" -m venv --help >/dev/null 2>&1 || ! "$PY_BIN" -c 'import ensurepip' >/dev/null 2>&1; } && have apt-get && [ "$OFFLINE" -eq 0 ]; then
  install_pkg python3-venv || true
fi
printf '  OK: git (%s), python (%s)\n' "$(git --version | awk '{print $3}')" "$("$PY_BIN" --version)"

# 2. Locate or clone Patchwright
step "2/7 Locating or cloning Patchwright"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -n "$TARGET_DIR" ]; then
  ROOT="$TARGET_DIR"
elif [ -f "$SCRIPT_DIR/pyproject.toml" ] && [ -d "$SCRIPT_DIR/src/patchwright" ]; then
  ROOT="$SCRIPT_DIR"
elif [ -f "$SCRIPT_DIR/../pyproject.toml" ] && [ -d "$SCRIPT_DIR/../src/patchwright" ]; then
  ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
elif [ -f "./pyproject.toml" ] && [ -d "./src/patchwright" ]; then
  ROOT="$(pwd)"
else
  ROOT="$(pwd)/patchwright"
fi

if [ ! -f "$ROOT/pyproject.toml" ]; then
  if [ -z "$REPO_URL" ]; then
    echo "ERROR: Not inside a Patchwright checkout. Pass --repo <git-url> to clone it." >&2
    exit 1
  fi
  CLONE_ARGS=(git clone)
  [ -n "$BRANCH" ] && CLONE_ARGS+=(-b "$BRANCH")
  CLONE_ARGS+=("$REPO_URL" "$ROOT")
  "${CLONE_ARGS[@]}"
fi
ROOT="$(cd "$ROOT" && pwd)"
printf '  OK: repo at %s\n' "$ROOT"

# 3. Create .venv & install Patchwright (+ live Anthropic SDK & pytest)
step "3/7 Setting up Python virtualenv & Patchwright packages"
VENV_DIR="$ROOT/.venv"
VENV_PY="$VENV_DIR/bin/python"
[ -x "$VENV_DIR/Scripts/python.exe" ] && VENV_PY="$VENV_DIR/Scripts/python.exe"

if [ ! -x "$VENV_PY" ]; then
  "$PY_BIN" -m venv "$VENV_DIR"
  [ -x "$VENV_DIR/Scripts/python.exe" ] && VENV_PY="$VENV_DIR/Scripts/python.exe"
fi

if [ "$OFFLINE" -eq 1 ]; then
  echo "  --offline: skipping pip installs (stdlib mode via PYTHONPATH=src)"
else
  "$VENV_PY" -m pip install -q --upgrade pip || true
  if "$VENV_PY" -m pip install -q -e "$ROOT[live]" pytest; then
    echo "  OK: installed patchwright[live] + pytest"
  else
    warn "pip install -e .[live] failed; falling back to local editable install"
    "$VENV_PY" -m pip install -q -e "$ROOT" --no-deps --no-build-isolation || warn "falling back to PYTHONPATH=src"
  fi
fi

# 4. Scaffold examples/starter-app standalone Git repo
step "4/7 Setting up examples/starter-app target repository"
STARTER="$ROOT/examples/starter-app"
if [ ! -d "$STARTER/.git" ]; then
  mkdir -p "$STARTER/starter_app" "$STARTER/tests"
  cat >"$STARTER/.gitignore" <<'EOF'
.venv/
__pycache__/
*.pyc
EOF
  cat >"$STARTER/README.md" <<'EOF'
# starter-app

Tiny arithmetic helpers used as the target repository for Patchwright.
Run tests with `python3 -m unittest discover -s tests -q`.

Known opportunities: `divide` raises ZeroDivisionError for a zero denominator;
`average` raises ZeroDivisionError for an empty list.
EOF
  : >"$STARTER/starter_app/__init__.py"
  cat >"$STARTER/starter_app/calc.py" <<'EOF'
def add(a, b):
    return a + b


def divide(a, b):
    return a / b


def average(values):
    return sum(values) / len(values)
EOF
  cat >"$STARTER/tests/test_calc.py" <<'EOF'
import unittest

from starter_app.calc import add, average, divide


class AddTests(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)


class DivideTests(unittest.TestCase):
    def test_divide(self):
        self.assertEqual(divide(6, 3), 2)


class AverageTests(unittest.TestCase):
    def test_average(self):
        self.assertEqual(average([1, 2, 3]), 2)


if __name__ == "__main__":
    unittest.main()
EOF
  (
    cd "$STARTER"
    git init -q -b main
    git add -A
    git -c user.name="Patchwright Setup" -c user.email="setup@example.com" commit -qm "init starter-app"
  )
  echo "  OK: initialized $STARTER"
else
  echo "  OK: $STARTER already exists"
fi

if [ "$OFFLINE" -eq 0 ] && [ ! -d "$STARTER/.venv" ]; then
  if "$PY_BIN" -m venv "$STARTER/.venv"; then
    STARTER_PY="$STARTER/.venv/bin/python"
    [ -x "$STARTER/.venv/Scripts/python.exe" ] && STARTER_PY="$STARTER/.venv/Scripts/python.exe"
    "$STARTER_PY" -m pip install -q pytest || true
  fi
fi

# 5. Model backend: Anthropic if key set, else install/start Ollama & pull planner + coder models
step "5/7 Setting up model server & models (Planner: $PLANNER_MODEL, Coder: $CODER_MODEL)"
BACKEND=""
if [ -n "${ANTHROPIC_API_KEY:-}" ]; then
  BACKEND="Anthropic API (ANTHROPIC_API_KEY)"
  echo "  OK: ANTHROPIC_API_KEY is set"
else
  if ! have ollama && [ "$OFFLINE" -eq 0 ]; then
    echo "  Installing Ollama..."
    if [ "$OS" = "Darwin" ]; then
      install_pkg ollama || warn "Install Ollama manually from https://ollama.com/download"
    else
      curl -fsSL https://ollama.com/install.sh | sh || warn "Install Ollama manually from https://ollama.com/download"
    fi
  fi

  if have ollama; then
    if ! curl -fsS --max-time 2 "$OLLAMA_HOST/api/tags" >/dev/null 2>&1; then
      if [ "$OFFLINE" -eq 0 ]; then
        echo "  Starting local Ollama server..."
        ollama serve >/dev/null 2>&1 &
        OLLAMA_PID=$!
        for _ in $(seq 1 25); do
          curl -fsS --max-time 1 "$OLLAMA_HOST/api/tags" >/dev/null 2>&1 && break
          sleep 0.5
        done
      fi
    fi

    if curl -fsS --max-time 2 "$OLLAMA_HOST/api/tags" >/dev/null 2>&1; then
      if [ "$OFFLINE" -eq 0 ]; then
        for m in "$PLANNER_MODEL" "$CODER_MODEL"; do
          if ! ollama list 2>/dev/null | awk 'NR>1 {print $1}' | grep -Eq "^${m}(:|$)"; then
            echo "  Pulling Ollama model: $m"
            ollama pull "$m" || warn "Failed to pull $m; run 'ollama pull $m' later"
          else
            echo "  OK: Ollama model $m already installed"
          fi
        done
      fi
      BACKEND="Local Ollama (planner=$PLANNER_MODEL [think=on], coder=$CODER_MODEL [think=off])"
    else
      warn "Ollama server not reachable at $OLLAMA_HOST"
      BACKEND="Fallback (Ollama offline — start 'ollama serve' or set ANTHROPIC_API_KEY)"
    fi
  else
    warn "Ollama not installed and ANTHROPIC_API_KEY not set; continuing in fallback mode"
    BACKEND="Fallback (set ANTHROPIC_API_KEY or install Ollama)"
  fi
fi

# 6. Verify installation
step "6/7 Verifying Patchwright"
(cd "$ROOT" && "$VENV_PY" -m compileall -q src tests)
if [ "$SKIP_TESTS" -eq 0 ]; then
  (cd "$ROOT" && PYTHONPATH="$ROOT/src:$ROOT/tests" "$VENV_PY" -m unittest discover -s tests -q) || warn "Some tests failed; continuing"
  (cd "$STARTER" && "$VENV_PY" -m unittest discover -s tests -q) || true
else
  echo "  --skip-tests: skipping unit test run"
fi

if [ "$SETUP_ONLY" -eq 1 ]; then
  printf '\nSetup complete! Backend: %s\n' "$BACKEND"
  if [ -n "$OLLAMA_PID" ]; then
    printf '  Note:      Ollama was started temporarily for setup; run "ollama serve" before starting Patchwright.\n'
  fi
  printf '  Start UI:  PYTHONPATH=%s/src %s -m patchwright.ui --port %s\n' "$ROOT" "$VENV_PY" "$PORT"
  printf '  Run CLI:   PYTHONPATH=%s/src %s -m patchwright "%s" "<task>" --log run.log\n' "$ROOT" "$VENV_PY" "$STARTER"
  exit 0
fi

# 7. Launch local Swarm UI with automatic port fallback
step "7/7 Launching Patchwright Swarm UI"
CHOSEN_PORT="$("$VENV_PY" - "$PORT" <<'PY'
import socket, sys
pref = int(sys.argv[1])
for p in [pref] + [x for x in range(8765, 8776) if x != pref] + [0]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", p))
            print(s.getsockname()[1])
            sys.exit(0)
        except OSError:
            continue
sys.exit(1)
PY
)"

URL="http://127.0.0.1:$CHOSEN_PORT"
(
  cd "$ROOT"
  PYTHONPATH="$ROOT/src" \
  PATCHWRIGHT_PLANNER_MODEL="$PLANNER_MODEL" \
  PATCHWRIGHT_MODEL="$CODER_MODEL" \
  "$VENV_PY" -m patchwright.ui --port "$CHOSEN_PORT"
) &
UI_PID=$!

READY=0
for _ in $(seq 1 30); do
  if ! kill -0 "$UI_PID" 2>/dev/null; then break; fi
  if curl -fsS --max-time 1 "$URL/" >/dev/null 2>&1; then READY=1; break; fi
  sleep 0.25
done

if [ "$READY" -ne 1 ]; then
  kill "$UI_PID" 2>/dev/null || true
  echo "ERROR: Patchwright UI did not start. CLI fallback:" >&2
  printf '  PYTHONPATH=%s/src %s -m patchwright "%s" "divide must handle zero"\n' "$ROOT" "$VENV_PY" "$STARTER" >&2
  exit 1
fi

printf '\n====================================================================\n'
printf '  Patchwright UI:  %s\n' "$URL"
printf '  Backend:         %s\n' "$BACKEND"
printf '  Target repo:     %s\n' "$STARTER"
printf '  CLI fallback:    PYTHONPATH=%s/src %s -m patchwright "%s" "<task>" --log run.log\n' "$ROOT" "$VENV_PY" "$STARTER"
printf '  Press Ctrl+C to stop.\n'
printf '====================================================================\n\n'

if [ "$NO_OPEN" -eq 0 ]; then
  if [ "$OS" = "Darwin" ] && have open; then open "$URL" >/dev/null 2>&1 || true
  elif have xdg-open; then xdg-open "$URL" >/dev/null 2>&1 || true
  fi
fi

trap 'kill "$UI_PID" 2>/dev/null || true; cleanup' INT TERM EXIT
wait "$UI_PID"
