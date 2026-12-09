"""Command-line entry point: patchwright <repo> "<task>"."""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys

from .agent import Agent, RunReport
from .workspace import Workspace, dirty_paths, redact

DEFAULT_MODEL = "claude-sonnet-5-5"


def _read_config(path: str) -> str:
    """Config text, or '' when the file is missing or not UTF-8 (malformed configs must not crash detection)."""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ""


def detect_check(root: str) -> list[str] | None:
    """Pick a check command from repo files. Returns None when nothing is recognised."""
    try:
        scripts = json.loads(_read_config(os.path.join(root, "package.json"))).get("scripts") or {}
        if "test" in scripts:
            return ["npm", "test", "--silent"]
    except (ValueError, AttributeError):
        pass
    pytest_configured = (
        os.path.isfile(os.path.join(root, "pytest.ini"))
        or "[tool.pytest" in _read_config(os.path.join(root, "pyproject.toml"))
        or "[tool:pytest]" in _read_config(os.path.join(root, "setup.cfg"))
        or "[pytest]" in _read_config(os.path.join(root, "tox.ini"))
    )
    if pytest_configured:
        for rel in (".venv/bin/python", "venv/bin/python", ".venv/Scripts/python.exe", "venv/Scripts/python.exe"):
            venv_py = os.path.join(root, rel)
            if os.path.isfile(venv_py):
                return [venv_py, "-m", "pytest", "-q"]
        return ["python3", "-m", "pytest", "-q"]
    if os.path.isdir(os.path.join(root, "tests")):
        return [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"]
    return None


def render(report: RunReport) -> str:
    def mark(res) -> str:
        return "PASS" if res.passed else "FAIL"

    def check_label(res) -> str:
        if res.passed:
            return "PASS"
        if report.baseline.passed:
            return "FAIL, introduced by this run"
        base = report.baseline
        if res.exit_code != base.exit_code or res.output != base.output:
            return "FAIL, changed from failing baseline: introduced or changed by this run"
        return "FAIL, pre-existing: baseline also failed"

    lines = [
        "## Patchwright run",
        f"Task: {report.task}",
        f"Status: **{report.status}**",
        f"Stopped: {report.stopped}",
        "",
        "### Files changed",
        *([f"- {p}" for p in report.files_changed] or ["- none"]),
        "",
        "### Checks",
        f"- baseline before edits: `{report.baseline.command}` exit {report.baseline.exit_code} ({mark(report.baseline)})",
        *[f"- `{c.command}`: exit {c.exit_code} ({check_label(c)})" for c in report.checks],
        "",
        "### Agent summary",
        report.final_text or "(no summary: the run stopped before the model finished)",
        "",
        f"Refused edits after repair limit: {report.refused_edits}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None, model=None) -> int:
    parser = argparse.ArgumentParser(prog="patchwright", description="Mini coding agent for one Git repository.")
    parser.add_argument("repo", help="path to the Git repository to work on")
    parser.add_argument("task", help="natural-language change request")
    parser.add_argument("--check", help="check command, e.g. 'python3 -m unittest discover -s tests -q' "
                                        "(auto-detected when omitted)")
    parser.add_argument("--model", default=os.environ.get("PATCHWRIGHT_MODEL", DEFAULT_MODEL))
    parser.add_argument("--planner-model", default=os.environ.get("PATCHWRIGHT_PLANNER_MODEL", ""))
    parser.add_argument("--max-steps", type=int, default=30)
    parser.add_argument("--max-repairs", type=int, default=2)
    parser.add_argument("--log", help="also write the execution log to this file")
    args = parser.parse_args(argv)
    if args.max_steps < 1 or args.max_repairs < 0:
        print("patchwright: --max-steps must be at least 1 and --max-repairs at least 0", file=sys.stderr)
        return 2

    root = os.path.realpath(args.repo)
    if not os.path.isdir(root):
        print(f"patchwright: not a directory: {args.repo}", file=sys.stderr)
        return 2
    try:
        preexisting = dirty_paths(root)
    except RuntimeError as e:
        print(f"patchwright: {e}", file=sys.stderr)
        return 2
    check = shlex.split(args.check) if args.check else detect_check(root)
    if not check:
        print("patchwright: could not detect a check command; pass --check", file=sys.stderr)
        return 2
    planner_model = None
    if model is None:
        from .model import make_model

        model = make_model(args.model, role="coder")  # Qwen Coder (think=False) on Ollama; Anthropic if key set
        planner_arg = args.planner_model or (args.model if os.environ.get("ANTHROPIC_API_KEY") else "")
        planner_model = make_model(planner_arg, role="planner")  # better model (think=True) for planning

    if args.log:
        os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
    log_file = open(args.log, "w", encoding="utf-8") if args.log else None

    def log(msg: str) -> None:
        msg = redact(msg)
        print(msg)
        if log_file:
            log_file.write(msg + "\n")
            log_file.flush()

    try:
        log(f"Working in {root}; {len(preexisting)} pre-existing changed path(s) will be protected.")
        protected = set()
        if args.log:
            log_full = os.path.realpath(args.log)
            if os.path.commonpath([root, log_full]) == root:
                protected.add(os.path.relpath(log_full, root).replace(os.sep, "/"))
        ws = Workspace(root, check, preexisting_dirty=preexisting, protected=protected)
        agent = Agent(ws, model, max_steps=args.max_steps, max_repairs=args.max_repairs, log=log,
                      planner_model=planner_model)
        from .model import ModelUnavailableError

        try:
            report = agent.run(args.task)
        except ModelUnavailableError as e:
            log(f"patchwright: {e}")
            return 2
        log("")
        log(render(report))
    finally:
        if log_file:
            log_file.close()
    return 0 if report.status == "verified" else 1
