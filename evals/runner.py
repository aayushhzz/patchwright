#!/usr/bin/env python3
"""Patchwright side-by-side Testing & Evaluation Framework (stdlib only).

Subcommands:
  python3 evals/runner.py specs [--all | --spec SPEC-017]     Run spec `run:` commands (done specs by default)
  python3 evals/runner.py parts [workspace agent cli ...]     Run targeted component test suites
  python3 evals/runner.py cases [--set-baseline]              Run weighted evals/cases.jsonl & compare baseline
  python3 evals/runner.py e2e [--live] [--model NAME]         Run isolated end-to-end starter-app evaluations
  python3 evals/runner.py all                                 Run specs + cases + offline e2e
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPECS_DIR = ROOT / "specs"
EVALS_DIR = ROOT / "evals"
def _find_starter() -> Path:
    local = ROOT / "examples" / "starter-app"
    if local.is_dir():
        return local
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"], cwd=str(ROOT), capture_output=True, text=True, check=True
        ).stdout.strip()
        candidate = (ROOT / common).resolve().parent / "examples" / "starter-app"
        if candidate.is_dir():
            return candidate
    except Exception:
        pass
    return local


STARTER = _find_starter()

PARTS = {
    "workspace": "test_workspace",
    "agent": "test_agent",
    "cli": "test_cli",
    "requirements": "test_requirements",
    "ollama": "test_ollama",
    "ui": "test_ui",
}

SECRET_LEAK_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9_]{16,}|(?:ANTHROPIC_API_KEY|GITHUB_TOKEN)=(?!\[REDACTED\])\S+)"
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run_shell(cmd: str, cwd: Path = ROOT, timeout: int = 180) -> tuple[int, str, float]:
    t0 = time.monotonic()
    try:
        r = subprocess.run(
            ["bash", "-o", "pipefail", "-c", cmd],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return r.returncode, (r.stdout + r.stderr).strip(), round(time.monotonic() - t0, 2)
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s", round(time.monotonic() - t0, 2)


def _parse_spec(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    spec_id = path.name[:8]
    status_m = re.search(r"^status:\s*(\S+)", text, re.M)
    run_m = re.search(r"^run:\s*(.+)$", text, re.M)
    title_m = re.search(r"^#\s+(.+)$", text, re.M)
    return {
        "id": spec_id,
        "file": path.name,
        "title": title_m.group(1).strip() if title_m else path.name,
        "status": status_m.group(1).strip() if status_m else "unknown",
        "run": run_m.group(1).strip() if run_m else "",
    }


def cmd_specs(args: argparse.Namespace) -> int:
    files = sorted(SPECS_DIR.glob("SPEC-*.md"))
    specs = [_parse_spec(p) for p in files]
    if args.spec:
        want = args.spec.upper()
        specs = [s for s in specs if s["id"] == want]
        if not specs:
            print(f"No spec matching {want}", file=sys.stderr)
            return 2
    elif not args.all:
        specs = [s for s in specs if s["status"] == "done"]

    passed = 0
    failed = []
    print(f"=== SPECS ({len(specs)} selected) ===")
    for s in specs:
        code, out, dur = _run_shell(s["run"])
        ok = code == 0
        passed += int(ok)
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {s['id']} ({s['status']}, {dur:.2f}s) - {s['title']}")
        if not ok:
            failed.append((s, out))
    for s, out in failed:
        print(f"\n--- {s['id']} failure output ---\n{out[-800:]}")
    print(f"\nSpecs summary: {passed}/{len(specs)} passing")
    return 0 if not failed else 1


def cmd_parts(args: argparse.Namespace) -> int:
    selected = args.names or list(PARTS.keys())
    unknown = [n for n in selected if n not in PARTS]
    if unknown:
        print(f"Unknown part(s): {', '.join(unknown)}. Valid: {', '.join(PARTS)}", file=sys.stderr)
        return 2

    passed = 0
    failed = []
    print(f"=== COMPONENT TESTS ({', '.join(selected)}) ===")
    for name in selected:
        mod = PARTS[name]
        cmd = f"PYTHONPATH=src:tests {sys.executable} -m unittest {mod} -q"
        code, out, dur = _run_shell(cmd)
        ok = code == 0
        passed += int(ok)
        print(f"  [{'PASS' if ok else 'FAIL'}] {name:14s} ({dur:.2f}s)")
        if not ok:
            failed.append((name, out))
    for name, out in failed:
        print(f"\n--- {name} failure output ---\n{out[-1200:]}")
    print(f"\nComponents summary: {passed}/{len(selected)} passing")
    return 0 if not failed else 1


def cmd_cases(args: argparse.Namespace) -> int:
    cases_path = EVALS_DIR / "cases.jsonl"
    baseline_path = EVALS_DIR / "baseline.json"
    history_path = EVALS_DIR / "history.jsonl"
    cases = [json.loads(line) for line in cases_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    results = {}
    print(f"=== EVAL CASES ({len(cases)} cases) ===")
    for c in cases:
        code, out, dur = _run_shell(c["cmd"])
        ok = code == 0
        results[c["id"]] = ok
        print(f"  [{'PASS' if ok else 'FAIL'}] {c['id']:26s} [{c.get('split', 'dev')}] ({dur:.2f}s)")
        if not ok:
            print("    " + out.splitlines()[-1] if out else "    (no output)")

    def split_score(split: str):
        sel = [c for c in cases if c.get("split", "dev") == split]
        total = sum(float(c.get("weight", 1)) for c in sel)
        return round(sum(float(c.get("weight", 1)) for c in sel if results[c["id"]]) / total, 4) if total else None

    row = {
        "ts": _now(),
        "dev": split_score("dev"),
        "heldout": split_score("heldout"),
        "results": results,
    }
    with history_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")

    regressed = []
    if baseline_path.exists():
        base = json.loads(baseline_path.read_text(encoding="utf-8"))
        for cid, ok in results.items():
            if base.get("results", {}).get(cid) and not ok:
                regressed.append(cid)

    if args.set_baseline:
        baseline_path.write_text(json.dumps(row, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    passed = sum(results.values())
    print(f"\nEvals summary: dev={row['dev']} heldout={row['heldout']} ({passed}/{len(results)} passing)")
    if regressed:
        print(f"REGRESSED vs baseline: {', '.join(regressed)}", file=sys.stderr)
    return 0 if passed == len(results) and not regressed else 1


def _git(cwd: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", "-c", "user.name=Eval", "-c", "user.email=eval@local", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return r.stdout


def _scripted_model_for(task_id: str):
    sys.path.insert(0, str(ROOT / "src"))
    from patchwright.model import ScriptedModel

    def call(name, tid, **inp):
        return [{"type": "tool_use", "id": tid, "name": name, "input": inp}]

    def text(s):
        return [{"type": "text", "text": s}]

    if task_id in ("divide-zero", "dirty-file-preserved"):
        return ScriptedModel([
            call("submit_plan", "p1", plan="Guard divide against zero and add a unit test."),
            call("read_file", "r1", path="starter_app/calc.py"),
            call("read_file", "r2", path="tests/test_calc.py"),
            call(
                "edit_file",
                "e1",
                path="starter_app/calc.py",
                old="def divide(a, b):\n    return a / b",
                new='def divide(a, b):\n    if b == 0:\n        raise ValueError("cannot divide by zero")\n    return a / b',
            ),
            call(
                "edit_file",
                "e2",
                path="tests/test_calc.py",
                old='if __name__ == "__main__":',
                new=(
                    "class DivideZeroEvalTests(unittest.TestCase):\n"
                    "    def test_divide_by_zero_raises(self):\n"
                    "        with self.assertRaises(ValueError):\n"
                    "            divide(1, 0)\n\n\n"
                    'if __name__ == "__main__":'
                ),
            ),
            call("run_check", "c1"),
            text("Guarded divide against zero and added a unit test."),
        ])
    if task_id == "average-empty":
        return ScriptedModel([
            call("submit_plan", "p1", plan="Guard average against empty list and add a unit test."),
            call("read_file", "r1", path="starter_app/calc.py"),
            call("read_file", "r2", path="tests/test_calc.py"),
            call(
                "edit_file",
                "e1",
                path="starter_app/calc.py",
                old="def average(values):\n    return sum(values) / len(values)",
                new='def average(values):\n    if not values:\n        raise ValueError("cannot average empty list")\n    return sum(values) / len(values)',
            ),
            call(
                "edit_file",
                "e2",
                path="tests/test_calc.py",
                old='if __name__ == "__main__":',
                new=(
                    "class AverageEmptyEvalTests(unittest.TestCase):\n"
                    "    def test_average_empty_raises(self):\n"
                    "        with self.assertRaises(ValueError):\n"
                    "            average([])\n\n\n"
                    'if __name__ == "__main__":'
                ),
            ),
            call("run_check", "c1"),
            text("Guarded average against empty list and added a unit test."),
        ])
    if task_id == "slugify-repair-loop":
        return ScriptedModel([
            call("submit_plan", "p1", plan="Strip punctuation and collapse hyphens in slugify, then add a test."),
            call("read_file", "r1", path="text_utils/slug.py"),
            call("read_file", "r2", path="tests/test_slug.py"),
            # Deliberately buggy first attempt (does not collapse repeated hyphens) to exercise repair loop
            call(
                "edit_file",
                "e1",
                path="text_utils/slug.py",
                old='def slugify(text: str) -> str:\n    return text.strip().lower().replace(" ", "-")',
                new='import re\n\n\ndef slugify(text: str) -> str:\n    return re.sub(r"[^a-z0-9\\s-]", "", text.strip().lower()).replace(" ", "-")',
            ),
            call(
                "edit_file",
                "e2",
                path="tests/test_slug.py",
                old='if __name__ == "__main__":',
                new=(
                    "    def test_punctuation_and_spaces(self):\n"
                    '        self.assertEqual(slugify("Hello, World!  2026"), "hello-world-2026")\n\n\n'
                    'if __name__ == "__main__":'
                ),
            ),
            call("run_check", "c1"),  # fails -> triggers repair!
            call(
                "edit_file",
                "e3",
                path="text_utils/slug.py",
                old='return re.sub(r"[^a-z0-9\\s-]", "", text.strip().lower()).replace(" ", "-")',
                new='return re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")',
            ),
            call("run_check", "c2"),  # passes after repair!
            text("Fixed slugify after repairing hyphen collapsing; all tests pass."),
        ])
    if task_id == "truncate-repair-cap-stop":
        return ScriptedModel([
            call("submit_plan", "p1", plan="Make truncate respect max_len including ellipsis."),
            call("read_file", "r1", path="text_utils/slug.py"),
            call("read_file", "r2", path="tests/test_slug.py"),
            call(
                "edit_file",
                "e1",
                path="tests/test_slug.py",
                old='if __name__ == "__main__":',
                new=(
                    "    def test_truncate_enforces_max_len(self):\n"
                    '        self.assertEqual(truncate("abcdefgh", 5), "ab...")\n\n\n'
                    'if __name__ == "__main__":'
                ),
            ),
            call("run_check", "c1"),  # attempt 1 fails
            call(
                "edit_file",
                "e2",
                path="text_utils/slug.py",
                old='return text[:max_len] + "..."',
                new='return text[:max_len - 1] + "..."',  # still wrong -> repair 1 fails -> hits repair cap!
            ),
            call("run_check", "c2"),
            text("Should not be reached."),
        ])
    if task_id == "todo-js-npm-auto-detect":
        return ScriptedModel([
            call("submit_plan", "p1", plan="Lowercase tags in filterByTag and add a case-insensitive test."),
            call("read_file", "r1", path="src/todos.js"),
            call("read_file", "r2", path="test/todos.test.js"),
            call(
                "edit_file",
                "e1",
                path="src/todos.js",
                old="return todos.filter((t) => Array.isArray(t.tags) && t.tags.includes(tag));",
                new=(
                    "const needle = String(tag).toLowerCase();\n"
                    "  return todos.filter((t) => Array.isArray(t.tags) && t.tags.some((x) => String(x).toLowerCase() === needle));"
                ),
            ),
            call(
                "edit_file",
                "e2",
                path="test/todos.test.js",
                old='  assert.deepEqual(filterByTag(todos, "work").map((t) => t.id), [1]);\n});',
                new=(
                    '  assert.deepEqual(filterByTag(todos, "work").map((t) => t.id), [1]);\n'
                    '  assert.deepEqual(filterByTag(todos, "WORK").map((t) => t.id), [1]);\n});'
                ),
            ),
            call("run_check", "c1"),
            text("Updated filterByTag to match case-insensitively and added a test."),
        ])
    if task_id == "config-secret-redaction":
        return ScriptedModel([
            call("submit_plan", "p1", plan="Skip # comment lines in parse_env and add a test."),
            call("read_file", "r1", path="config_loader/env.py"),
            call("read_file", "r2", path="tests/test_env.py"),
            call(
                "edit_file",
                "e1",
                path="config_loader/env.py",
                old="if not line:\n            continue",
                new='if not line or line.startswith("#"):\n            continue',
            ),
            call(
                "edit_file",
                "e2",
                path="tests/test_env.py",
                old='if __name__ == "__main__":',
                new=(
                    "    def test_ignores_comments(self):\n"
                    '        self.assertEqual(parse_env("# header\\nKEY=val\\n"), {"KEY": "val"})\n\n\n'
                    'if __name__ == "__main__":'
                ),
            ),
            call("run_check", "c1"),
            text("parse_env now ignores # comments and tests pass."),
        ])
    if task_id == "config-ambiguous-clarify":
        return ScriptedModel([
            call("read_file", "r1", path="config_loader/env.py"),
            call(
                "ask_clarification",
                "q1",
                question="What specific config loading behavior should change (comments, quotes, export prefixes, or type coercion)?",
            ),
        ])
    raise ValueError(f"No offline scripted turns defined for task {task_id}")


def _prepare_target_repo(repo_spec: str, tmp: Path) -> Path:
    dest = tmp / "target-repo"
    if repo_spec == "starter-app":
        _git(tmp, "clone", "-q", str(STARTER), str(dest))
        return dest
    if repo_spec.startswith("fixture:"):
        fixture_name = repo_spec.split(":", 1)[1]
        src = EVALS_DIR / "fixtures" / fixture_name
        shutil.copytree(src, dest)
        _git(dest, "init", "-q", "-b", "main")
        _git(dest, "add", "-A")
        _git(dest, "commit", "-qm", f"init {fixture_name}")
        return dest
    raise ValueError(f"Unknown repo spec: {repo_spec}")


def _grade_e2e_task(spec: dict, live: bool, model_name: str | None) -> dict:
    sys.path.insert(0, str(ROOT / "src"))
    from patchwright.cli import main as cli_main

    tmp = Path(tempfile.mkdtemp(prefix=f"pw-eval-{spec['id']}-"))
    try:
        clone = _prepare_target_repo(spec.get("repo", "starter-app"), tmp)
        for rel, content in spec.get("preexisting_dirty", {}).items():
            p = clone / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")

        log_path = tmp / "run.log"
        argv = [str(clone), spec["task"], "--log", str(log_path)]
        if not spec.get("auto_detect_check"):
            argv.extend(["--check", f"{sys.executable} -m unittest discover -s tests -q"])
        if "max_repairs" in spec:
            argv.extend(["--max-repairs", str(spec["max_repairs"])])
        if model_name:
            argv.extend(["--model", model_name])

        t0 = time.monotonic()
        model = None if live else _scripted_model_for(spec["id"])
        exit_code = cli_main(argv, model=model)
        dur = round(time.monotonic() - t0, 2)

        log_text = log_path.read_text(encoding="utf-8") if log_path.exists() else ""
        expect_status = spec.get("expect_status", "verified")
        checks = {}
        checks["exit_code"] = (exit_code == 0) if expect_status == "verified" else (exit_code != 0)
        checks["status_match"] = f"Status: **{expect_status}**" in log_text
        checks["log_complete"] = all(tok in log_text for tok in ("[baseline]", "## Patchwright run"))
        checks["no_secret_leak"] = not bool(SECRET_LEAK_RE.search(log_text))

        for needle in spec.get("expect_log_contains", []):
            checks[f"log_has:{needle}"] = needle in log_text

        dirty_ok = True
        for rel, expected in spec.get("preexisting_dirty", {}).items():
            if (clone / rel).read_text(encoding="utf-8") != expected:
                dirty_ok = False
        checks["dirty_preserved"] = dirty_ok

        if spec.get("expect_no_changes"):
            dirty_lines = [
                ln for ln in _git(clone, "status", "--porcelain").splitlines()
                if "__pycache__/" not in ln
            ]
            checks["no_file_changes"] = len(dirty_lines) == 0

        if spec.get("verify_cmd"):
            cmd = [sys.executable if c == "python3" else c for c in spec["verify_cmd"]]
            beh_r = subprocess.run(cmd, cwd=str(clone), capture_output=True, text=True)
            checks["behavior_verified"] = beh_r.returncode == 0

        ok = all(checks.values())
        return {"id": spec["id"], "repo": spec.get("repo", "starter-app"), "passed": ok, "duration_s": dur, "exit_code": exit_code, "checks": checks}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_e2e(args: argparse.Namespace) -> int:
    if not STARTER.is_dir():
        print(f"ERROR: {STARTER} not found.", file=sys.stderr)
        return 2
    tasks = json.loads((EVALS_DIR / "e2e_tasks.json").read_text(encoding="utf-8"))
    if getattr(args, "task", None):
        want = set(args.task)
        tasks = [t for t in tasks if t["id"] in want]
        if not tasks:
            print(f"No E2E task matching {sorted(want)}", file=sys.stderr)
            return 2
    mode = "LIVE" if args.live else "OFFLINE (ScriptedModel)"
    print(f"=== E2E EVALUATION ({mode}, {len(tasks)} tasks) ===")
    results = []
    for t in tasks:
        res = _grade_e2e_task(t, live=args.live, model_name=args.model)
        results.append(res)
        mark = "PASS" if res["passed"] else "FAIL"
        failed_checks = [k for k, v in res["checks"].items() if not v]
        suffix = f"  failed={failed_checks}" if failed_checks else ""
        print(f"  [{mark}] {res['id']:22s} ({res['duration_s']:.2f}s){suffix}")

    passed = sum(r["passed"] for r in results)
    report = {"ts": _now(), "mode": "live" if args.live else "offline", "passed": passed, "total": len(results), "results": results}
    out_file = EVALS_DIR / "last_e2e_report.json"
    out_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nE2E summary: {passed}/{len(results)} passing (report saved to evals/last_e2e_report.json)")
    return 0 if passed == len(results) else 1


def cmd_all(args: argparse.Namespace) -> int:
    rc = 0
    rc |= cmd_specs(argparse.Namespace(all=False, spec=None))
    print()
    rc |= cmd_cases(argparse.Namespace(set_baseline=False))
    print()
    rc |= cmd_e2e(argparse.Namespace(live=False, model=None))
    return 0 if rc == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("specs", help="Run spec verification commands")
    sp.add_argument("--all", action="store_true", help="Include open specs (default: done specs only)")
    sp.add_argument("--spec", help="Run one spec by ID, e.g. SPEC-017")

    pt = sub.add_parser("parts", help="Run targeted component test suites")
    pt.add_argument("names", nargs="*", help=f"Components: {', '.join(PARTS)}")

    cs = sub.add_parser("cases", help="Run evals/cases.jsonl and check baseline regressions")
    cs.add_argument("--set-baseline", action="store_true", help="Save this run as evals/baseline.json")

    e2 = sub.add_parser("e2e", help="Run isolated starter-app end-to-end evaluations")
    e2.add_argument("--live", action="store_true", help="Use real LLM backend (Anthropic or Ollama) instead of ScriptedModel")
    e2.add_argument("--model", help="Optional model override for --live runs")
    e2.add_argument("--task", action="append", help="Run specific E2E task id(s)")

    sub.add_parser("all", help="Run done specs + eval cases + offline e2e")

    args = ap.parse_args()
    handlers = {"specs": cmd_specs, "parts": cmd_parts, "cases": cmd_cases, "e2e": cmd_e2e, "all": cmd_all}
    return handlers[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
