#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1

FAILED=0

gate() {
  local name="$1" cmd="$2" out
  echo "CHECK $name: RUN"
  if out=$(bash -o pipefail -c "$cmd" 2>&1); then
    echo "CHECK $name: PASS"
  else
    echo "CHECK $name: FAIL" >&2
    printf '%s\n' "$out" | tail -n 40 >&2
    FAILED=1
  fi
}

gate test "PYTHONPATH=src:tests python3 -m unittest discover -s tests -q"
gate compile "python3 -m compileall -q src tests"
gate spec-verify "python3 checks/spec.py --root . verify"
gate evals "python3 checks/evals.py --root . run"

if [ "${1:-}" = "--ready" ] || [ "${CHECK_READY:-0}" = "1" ]; then
  gate spec-ready "python3 checks/spec.py --root . ready"
fi

if [ "$FAILED" -ne 0 ]; then exit 1; fi
echo "ALL CHECKS PASS"
