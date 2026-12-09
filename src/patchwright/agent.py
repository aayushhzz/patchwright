"""The tool-calling loop: plan, edit, check, repair (bounded), then report from captured results."""
from __future__ import annotations

import difflib
import json
import os
import threading
from dataclasses import dataclass

from .workspace import CheckResult, ToolError, Workspace

MAX_DIFF_LINES = 1000  # total lines added plus removed in one run; the run stops past this

SYSTEM_PROMPT = """You are Patchwright, a coding agent working inside one Git repository.
Workflow: 1) inspect with list_files, search and read_file; 2) call submit_plan before any edit;
3) make the smallest change that addresses the task with edit_file (or write_file for new files);
4) call run_check and read its output; 5) if it fails, repair it; 6) finish with a short text summary:
files changed, checks run and their results, assumptions, and limitations.
Rules: stay inside the repository. Never claim a check passed unless run_check reported it.
Do not touch files that already had uncommitted changes before the run."""

TOOLS = [
    {"name": "list_files", "description": "List repository files, optionally filtered by a glob such as 'src/*.py'.",
     "input_schema": {"type": "object", "properties": {"pattern": {"type": "string"}}}},
    {"name": "search", "description": "Find lines containing this plain, case-sensitive text.",
     "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "read_file", "description": "Read a UTF-8 text file by repository-relative path.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "submit_plan", "description": "Record your plan. Required before edit_file or write_file.",
     "input_schema": {"type": "object", "properties": {
         "plan": {"type": "string"},
         "threads": {"type": "array", "maxItems": 6, "description": "Optional outcome-grouped threads for the UI overview.",
                     "items": {"type": "object", "properties": {"title": {"type": "string"}, "goal": {"type": "string"}},
                               "required": ["title", "goal"]}}},
      "required": ["plan"]}},
    {"name": "edit_file", "description": "Replace one exact occurrence of 'old' with 'new'. 'old' must match exactly once.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "old": {"type": "string"},
                                                       "new": {"type": "string"}},
                      "required": ["path", "old", "new"]}},
    {"name": "write_file", "description": "Create a file or fully replace one. Prefer edit_file for existing files.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                      "required": ["path", "content"]}},
    {"name": "run_check", "description": "Run the repository's check command; returns exit code and output.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "ask_clarification", "description": "Stop and ask the user one question when the task is ambiguous "
                                                 "and a guess could change the result. The run ends after this.",
     "input_schema": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}},
]


@dataclass
class RunReport:
    task: str
    baseline: CheckResult
    files_changed: list[str]
    checks: list[CheckResult]
    status: str  # "verified" | "not verified" | "no changes" | "needs clarification"
    stopped: str  # "model finished" | "step limit" | "repair limit" | "needs clarification"
    final_text: str
    refused_edits: int


def _plan_threads(raw):
    """Return 1-6 valid thread dicts from submit_plan input, or None when absent or malformed."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= 6:
        return None
    out = []
    for t in raw:
        if not isinstance(t, dict) or not str(t.get("title") or "").strip() or not str(t.get("goal") or "").strip():
            return None
        out.append({"title": str(t["title"]).strip(), "goal": str(t["goal"]).strip()})
    return out


MAX_CONTEXT_CHARS = 40_000


def _compact_messages(messages: list[dict], max_chars: int = MAX_CONTEXT_CHARS) -> list[dict]:
    """Keep the initial prompt and recent turns intact; trim older tool results when history gets large."""
    if len(json.dumps(messages, ensure_ascii=False, default=str)) <= max_chars or len(messages) <= 5:
        return messages
    cutoff = len(messages) - 4  # preserve last 2 assistant/user pairs verbatim
    out = []
    for idx, msg in enumerate(messages):
        if idx == 0 or idx >= cutoff or not isinstance(msg.get("content"), list):
            out.append(msg)
            continue
        trimmed = []
        for block in msg["content"]:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                text = str(block.get("content") or "")
                if len(text) > 400:
                    block = {**block, "content": text[:400] + "\n... (older tool result compacted)"}
            trimmed.append(block)
        out.append({**msg, "content": trimmed})
    return out


def _short(value, limit: int = 200) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + "..."


def _indent(text: str, limit: int = 1500) -> str:
    text = text if len(text) <= limit else text[:limit] + "\n... (log truncated)"
    return "\n".join("    " + line for line in text.splitlines()) or "    (empty)"


def _changed_lines(old: str, new: str) -> int:
    """Lines removed plus lines added between two texts (a line-level diff size)."""
    changed = 0
    matcher = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            changed += (i2 - i1) + (j2 - j1)
    return changed


VALID_PERMISSIONS = frozenset({"extra_repairs", "allow_dirty", "expand_diff_budget"})


class Agent:
    def __init__(self, workspace: Workspace, model, *, max_steps: int = 30, max_repairs: int = 2, log=print,
                 max_diff_lines: int = MAX_DIFF_LINES, on_plan=None, planner_model=None,
                 hitl: bool = False, on_checkpoint=None):
        self.ws = workspace
        self.on_plan = on_plan  # called with (plan, threads) when the plan is submitted
        self.on_checkpoint = on_checkpoint  # called with snapshot dict after each step and on pause
        self.hitl = hitl  # when True, pause on plan approval and permission gates (LangGraph-style interrupt)
        self.model = model
        self.planner_model = planner_model or model
        self.max_steps = max_steps
        self.max_repairs = max_repairs
        self.max_diff_lines = max_diff_lines
        self.diff_lines = 0  # lines added plus removed so far in this run
        self.diff_limit = False
        self.read_paths: set[str] = set()  # files read in this run; existing files must be read before edits
        self.log = log
        self.plan_submitted = False
        self.plan_approved = False
        self.edited = False
        self.check_current = False  # the latest check run passed
        self.failed_after_edit = 0
        self.edit_unchecked = False  # an edit happened since the last run_check; a failing check now is a repair cycle
        self.refused_edits = 0
        self.clarification = None  # question the model asked; ends the run
        self.task: str = ""
        self.baseline: CheckResult | None = None
        self.messages: list[dict] = []
        self.pending_interrupt: dict | None = None
        self._pause_requested = threading.Event()

    def request_pause(self) -> None:
        """Ask the loop to pause cleanly at the next step boundary without losing state."""
        self._pause_requested.set()

    def snapshot(self) -> dict:
        """Serialize full resumable checkpoint state (JSON-safe)."""
        return {
            "task": self.task,
            "baseline": None if self.baseline is None else {
                "command": self.baseline.command, "exit_code": self.baseline.exit_code, "output": self.baseline.output,
            },
            "messages": self.messages,
            "plan_submitted": self.plan_submitted,
            "plan_approved": self.plan_approved,
            "edited": self.edited,
            "check_current": self.check_current,
            "failed_after_edit": self.failed_after_edit,
            "edit_unchecked": self.edit_unchecked,
            "refused_edits": self.refused_edits,
            "diff_lines": self.diff_lines,
            "diff_limit": self.diff_limit,
            "read_paths": sorted(self.read_paths),
            "clarification": self.clarification,
            "max_steps": self.max_steps,
            "max_repairs": self.max_repairs,
            "max_diff_lines": self.max_diff_lines,
            "hitl": self.hitl,
            "pending_interrupt": self.pending_interrupt,
            "allow_dirty": self.ws.allow_dirty,
            "changed": sorted(self.ws.changed),
            "checks": [{"command": c.command, "exit_code": c.exit_code, "output": c.output} for c in self.ws.checks],
        }

    @classmethod
    def from_checkpoint(cls, workspace: Workspace, model, data: dict, *, log=print,
                        on_plan=None, planner_model=None, on_checkpoint=None) -> "Agent":
        """Restore an Agent from a saved checkpoint dict without re-running prior steps."""
        workspace.allow_dirty = bool(data.get("allow_dirty", False))
        workspace.changed = set(data.get("changed") or [])
        workspace.checks = [CheckResult(c["command"], int(c["exit_code"]), c["output"]) for c in (data.get("checks") or [])]
        agent = cls(
            workspace, model,
            max_steps=int(data.get("max_steps", 30)),
            max_repairs=int(data.get("max_repairs", 2)),
            log=log,
            max_diff_lines=int(data.get("max_diff_lines", MAX_DIFF_LINES)),
            on_plan=on_plan,
            planner_model=planner_model,
            hitl=bool(data.get("hitl", False)),
            on_checkpoint=on_checkpoint,
        )
        agent.task = data.get("task", "")
        b = data.get("baseline")
        agent.baseline = CheckResult(b["command"], int(b["exit_code"]), b["output"]) if b else None
        agent.messages = list(data.get("messages") or [])
        agent.plan_submitted = bool(data.get("plan_submitted", False))
        agent.plan_approved = bool(data.get("plan_approved", False))
        agent.edited = bool(data.get("edited", False))
        agent.check_current = bool(data.get("check_current", False))
        agent.failed_after_edit = int(data.get("failed_after_edit", 0))
        agent.edit_unchecked = bool(data.get("edit_unchecked", False))
        agent.refused_edits = int(data.get("refused_edits", 0))
        agent.diff_lines = int(data.get("diff_lines", 0))
        agent.diff_limit = bool(data.get("diff_limit", False))
        agent.read_paths = set(data.get("read_paths") or [])
        agent.clarification = data.get("clarification")
        agent.pending_interrupt = data.get("pending_interrupt")
        return agent

    @property
    def repairs_exhausted(self) -> bool:
        # The first failure after an edit is the original attempt; each later failure uses a repair.
        return self.failed_after_edit > self.max_repairs

    def run(self, task: str) -> RunReport:
        self.task = task
        self.baseline = self.ws.run_check()
        self.log(f"[baseline] `{self.baseline.command}` -> exit {self.baseline.exit_code}")
        if self.baseline.output.strip():
            self.log(self.baseline.output.rstrip())
        self.messages = [{"role": "user", "content": (
            f"Task: {task}\nRepository: {self.ws.root}\n"
            f"Baseline check before any edit: exit {self.baseline.exit_code} "
            f"({'PASS' if self.baseline.passed else 'FAIL'}). Failures present before your edits were not caused by you."
        )}]
        return self._loop(self.max_steps)

    def _save_checkpoint(self) -> None:
        if self.on_checkpoint:
            self.on_checkpoint(self.snapshot())

    def resume(self, *, approved: bool = True, instruction: str = "",
               grant_permissions: list[str] | None = None,
               extra_repairs: int = 2, extra_steps: int = 15) -> RunReport:
        """Resume from a HITL interrupt or user pause without re-running prior steps."""
        if self.baseline is None:
            raise ValueError("cannot resume before run() has started")
        self._pause_requested.clear()
        self.pending_interrupt = None
        if not approved:
            self.log("[human] cancelled at checkpoint")
            self._save_checkpoint()
            return RunReport(self.task, self.baseline, sorted(self.ws.changed), list(self.ws.checks[1:]),
                             "cancelled", "cancelled by user", "Cancelled by human at checkpoint.", self.refused_edits)
        perms = [str(p) for p in (grant_permissions or [])]
        bad = [p for p in perms if p not in VALID_PERMISSIONS]
        if bad:
            raise ValueError(f"unknown permission(s): {', '.join(bad)}")
        if "extra_repairs" in perms:
            self.max_repairs += max(1, extra_repairs)
        if "allow_dirty" in perms:
            self.ws.allow_dirty = True
        if "expand_diff_budget" in perms:
            self.max_diff_lines += MAX_DIFF_LINES
            self.diff_limit = False
        self.plan_approved = True
        self.clarification = None
        if perms:
            self.log(f"[permission] granted: {', '.join(perms)}")
        note = str(instruction or "").strip()
        if note:
            self.log(f"[human] {note}")
        else:
            self.log("[human] approved; resuming from checkpoint")
        perm_note = f" Granted permissions: {', '.join(perms)}." if perms else ""
        msg = f"Human guidance: {note}{perm_note}" if note else f"Approved by human; continue from checkpoint.{perm_note}"
        self.messages.append({"role": "user", "content": msg})
        return self._loop(extra_steps)

    def steer(self, instruction: str, *, grant_permissions: list[str] | None = None,
              extra_repairs: int = 2, extra_steps: int = 15) -> RunReport:
        """Resume a paused/unverified run with human steering and optional elevated permissions."""
        instruction = str(instruction or "").strip()
        if not instruction:
            raise ValueError("steering message must not be empty")
        return self.resume(approved=True, instruction=instruction, grant_permissions=grant_permissions,
                           extra_repairs=extra_repairs, extra_steps=extra_steps)

    def _loop(self, steps: int) -> RunReport:
        assert self.baseline is not None
        stopped, final = "step limit", ""
        for _ in range(steps):
            if self._pause_requested.is_set():
                self.pending_interrupt = {"kind": "user_pause", "reason": "Paused by user"}
                stopped, final = "paused by user", "Paused at checkpoint by user."
                self.log("[pause] paused by user at checkpoint")
                break
            active_model = self.model if self.plan_submitted else self.planner_model
            blocks = active_model.respond(SYSTEM_PROMPT, _compact_messages(self.messages), TOOLS)
            self.messages.append({"role": "assistant", "content": blocks})
            for block in blocks:
                if block.get("type") == "text" and block.get("text", "").strip():
                    self.log(f"[model] {block['text'].strip()}")
            uses = [b for b in blocks if b.get("type") == "tool_use"]
            if not uses:
                final = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
                stopped = "model finished"
                self._save_checkpoint()
                break
            results = []
            for use in uses:
                content, is_error = self._dispatch(use.get("name", ""), use.get("input") or {})
                self.log(f"[tool] {use.get('name')} {_short(use.get('input'))} -> {'ERROR' if is_error else 'ok'}\n"
                         f"{_indent(content)}")
                results.append({"type": "tool_result", "tool_use_id": use.get("id"),
                                "content": content, "is_error": is_error})
            self.messages.append({"role": "user", "content": results})
            self._save_checkpoint()
            if self.pending_interrupt is not None:
                stopped = "awaiting approval" if self.pending_interrupt["kind"] != "user_pause" else "paused by user"
                final = self.pending_interrupt["reason"]
                self.log(f"[pause] {final}")
                break
            if self._pause_requested.is_set():
                self.pending_interrupt = {"kind": "user_pause", "reason": "Paused by user"}
                stopped, final = "paused by user", "Paused at checkpoint by user."
                self.log("[pause] paused by user at checkpoint")
                break
            if self.clarification is not None:
                stopped, final = "needs clarification", self.clarification
                self.log(f"[stop] asked the user: {self.clarification}")
                break
            if self.diff_limit:
                if self.hitl:
                    self.pending_interrupt = {
                        "kind": "permission_request",
                        "permission": "expand_diff_budget",
                        "reason": f"Line budget of {self.max_diff_lines} changed lines reached; grant expand_diff_budget to continue",
                    }
                    stopped, final = "awaiting approval", self.pending_interrupt["reason"]
                    self.log(f"[pause] {final}")
                else:
                    stopped = "diff limit"
                    self.log(f"[stop] line budget of {self.max_diff_lines} changed lines reached; no further edits")
                break
            if self.repairs_exhausted:
                if self.hitl:
                    self.pending_interrupt = {
                        "kind": "permission_request",
                        "permission": "extra_repairs",
                        "reason": f"Repair limit of {self.max_repairs} reached; grant extra_repairs to continue",
                    }
                    stopped, final = "awaiting approval", self.pending_interrupt["reason"]
                    self.log(f"[pause] {final}")
                else:
                    stopped = "repair limit"
                    self.log("[stop] repair limit reached; no further edits")
                break

        self._save_checkpoint()
        if self.pending_interrupt is not None:
            status = "paused" if self.pending_interrupt["kind"] == "user_pause" else "awaiting approval"
        elif self.clarification is not None and not self.edited:
            status = "needs clarification"
        elif stopped in ("step limit", "repair limit"):
            status = "not verified"  # hitting either bound never verifies
        elif not self.edited:
            status = "no changes"
        else:
            status = "verified" if self.check_current else "not verified"
        # ws.checks[0] is the baseline, which the report shows separately
        return RunReport(self.task, self.baseline, sorted(self.ws.changed), list(self.ws.checks[1:]),
                         status, stopped, final, self.refused_edits)

    def _preview(self, name: str, args: dict) -> tuple[str, str]:
        """Old and new text an edit would produce, without writing. Invalid edits return (old, old)."""
        full = self.ws.resolve(args["path"])
        old = ""
        if os.path.isfile(full):
            with open(full, encoding="utf-8") as f:
                old = f.read()
        if name == "write_file":
            return old, args["content"]
        if old.count(args["old"]) != 1:
            return old, old  # the workspace reports the exact reason when it applies the edit
        return old, old.replace(args["old"], args["new"], 1)

    def _dispatch(self, name: str, args: dict) -> tuple[str, bool]:
        try:
            if name == "list_files":
                return self.ws.list_files(str(args.get("pattern") or "*")), False
            if name == "search":
                return self.ws.search(str(args.get("text") or "")), False
            if name == "read_file":
                path = str(args.get("path") or "")
                text = self.ws.read_file(path)
                self.read_paths.add(self.ws.rel(self.ws.resolve(path)))
                return text, False
            if name == "submit_plan":
                plan = str(args.get("plan") or "").strip()
                if not plan:
                    raise ToolError("plan must not be empty")
                self.plan_submitted = True
                self.log(f"[plan] {' '.join(plan.split())}")
                threads = _plan_threads(args.get("threads"))
                if threads is None:  # no valid structured threads: one card holding the plan text
                    flat = " ".join(plan.split())
                    threads = [{"title": " ".join(flat.split()[:8]), "goal": flat}]
                if self.on_plan:
                    self.on_plan(plan, threads)
                if self.hitl and not self.plan_approved:
                    self.pending_interrupt = {
                        "kind": "plan_approval",
                        "reason": "Approve plan before editing files",
                        "plan": plan,
                    }
                    return "plan recorded; awaiting human approval before editing", False
                return "plan recorded; editing is now allowed", False
            if name in ("edit_file", "write_file"):
                if not self.plan_submitted:
                    raise ToolError("call submit_plan before editing")
                full = self.ws.resolve(args["path"])
                rel = self.ws.rel(full)
                if self.hitl and not self.ws.allow_dirty and rel.casefold() in {p.casefold() for p in self.ws.preexisting_dirty}:
                    self.pending_interrupt = {
                        "kind": "permission_request",
                        "permission": "allow_dirty",
                        "reason": f"{rel} has uncommitted changes; grant allow_dirty to edit it",
                    }
                    return f"paused: requesting allow_dirty permission to edit {rel}", False
                if os.path.isfile(full) and rel not in self.read_paths:
                    raise ToolError(f"read {args['path']} with read_file before editing or overwriting it")
                if self.repairs_exhausted:
                    self.refused_edits += 1
                    raise ToolError("repair limit reached; no more edits")
                delta = _changed_lines(*self._preview(name, args))
                if self.diff_lines + delta > self.max_diff_lines:
                    self.diff_limit = True
                    return "line budget reached for this run; this edit was not applied and the run stops", False
                if name == "edit_file":
                    out = self.ws.edit_file(args["path"], args["old"], args["new"])
                else:
                    out = self.ws.write_file(args["path"], args["content"])
                self.diff_lines += delta
                self.edited = True
                self.edit_unchecked = True
                self.check_current = False
                return out, False
            if name == "ask_clarification":
                question = str(args.get("question") or "").strip()
                if not question:
                    raise ToolError("question must not be empty")
                self.clarification = question
                return "question recorded; the run stops here", False
            if name == "run_check":
                res = self.ws.run_check()
                self.check_current = res.passed
                if self.edit_unchecked and not res.passed:
                    self.failed_after_edit += 1
                self.edit_unchecked = False
                return f"exit {res.exit_code} ({'PASS' if res.passed else 'FAIL'})\n{res.output}", False
            raise ToolError(f"unknown tool: {name}")
        except (ToolError, KeyError, TypeError, OSError, UnicodeError) as e:
            return f"ERROR: {e}", True
