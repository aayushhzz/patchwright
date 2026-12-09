"""Run manager: starts agent runs in background threads and keeps their state for the UI."""
from __future__ import annotations

import json
import os
import shlex
import threading
import time
import uuid

from ..agent import VALID_PERMISSIONS, Agent
from ..cli import detect_check
from ..model import make_model
from ..workspace import Workspace, dirty_paths


class RepoBusy(Exception):
    """A run is already in progress on this repository."""


def _model_factory(name):
    return make_model(name)


class RunManager:
    def __init__(self, runs_dir: str, model_factory=_model_factory):
        self.runs_dir = runs_dir
        self.model_factory = model_factory
        self.runs: dict[str, dict] = {}
        self.agents: dict[str, Agent] = {}
        self.lock = threading.Lock()
        os.makedirs(runs_dir, exist_ok=True)

    def start(self, repo: str, task: str, check, model: str = "", max_steps: int = 30, max_repairs: int = 2,
              hitl: bool = False) -> str:
        root = os.path.realpath(repo)
        if not os.path.isdir(root):
            raise ValueError(f"not a directory: {repo}")
        if not check:
            check = detect_check(root)
            if not check:
                raise ValueError("could not detect a check command; pass check")
        else:
            check = shlex.split(check) if isinstance(check, str) else list(check)
        preexisting = dirty_paths(root)  # raises RuntimeError when the path is not a Git repository
        run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        with self.lock:
            for other in self.runs.values():
                if other["state"] in ("queued", "running") and other["root"] == root:
                    raise RepoBusy(f"a run is already in progress on {root}")
            info = {"id": run_id, "root": root, "repo": repo, "task": task, "model": model,
                    "state": "queued", "status": None, "files_changed": [], "checks": [], "stopped": None,
                    "final": "", "hitl": bool(hitl), "pending_interrupt": None,
                    "needs_intervention": False, "permissions_granted": [],
                    "log": [], "log_path": os.path.join(self.runs_dir, run_id + ".log")}
            self.runs[run_id] = info
        os.makedirs(os.path.join(self.runs_dir, run_id), exist_ok=True)
        threading.Thread(target=self._run, daemon=True,
                         args=(info, check, preexisting, model, max_steps, max_repairs, bool(hitl))).start()
        return run_id

    def _checkpoint_path(self, run_id: str) -> str:
        return os.path.join(self.runs_dir, run_id, "checkpoint.json")

    def _write_checkpoint(self, run_id: str, snap: dict) -> None:
        tmp = self._checkpoint_path(run_id) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self._checkpoint_path(run_id))

    def _apply_report(self, info: dict, agent: Agent, report) -> None:
        paused = agent.pending_interrupt is not None
        with self.lock:
            info.update(
                status=report.status,
                files_changed=report.files_changed,
                stopped=report.stopped,
                final=report.final_text,
                pending_interrupt=agent.pending_interrupt,
                needs_intervention=(report.status != "verified") and (report.status != "cancelled"),
                checks=[{"command": c.command, "exit_code": c.exit_code, "passed": c.passed} for c in report.checks],
            )
            info["state"] = "paused" if paused else "finished"

    def _run(self, info, check, preexisting, model_name, max_steps, max_repairs, hitl=False):
        with open(info["log_path"], "w", encoding="utf-8") as log_file:
            def log(msg: str) -> None:
                with self.lock:
                    info["log"].append(msg)
                log_file.write(msg + "\n")
                log_file.flush()

            try:
                with self.lock:
                    info["state"] = "running"
                model = self.model_factory(model_name)
                ws = Workspace(info["root"], check, preexisting_dirty=preexisting)

                def on_plan(plan, threads):
                    self._write_plan(info, threads)

                def on_checkpoint(snap):
                    self._write_checkpoint(info["id"], snap)

                agent = Agent(ws, model, max_steps=max_steps, max_repairs=max_repairs, log=log,
                              on_plan=on_plan, hitl=hitl, on_checkpoint=on_checkpoint)
                with self.lock:
                    self.agents[info["id"]] = agent
                report = agent.run(info["task"])
                self._apply_report(info, agent, report)
            except Exception as e:  # keep the server alive; the run shows the error
                log(f"[error] {e}")
                with self.lock:
                    info["state"] = "error"
                    info["status"] = "error"
                    info["needs_intervention"] = True

    def pause(self, run_id: str) -> dict:
        """Request a clean mid-run pause at the next step boundary."""
        with self.lock:
            info = self.runs[run_id]  # raises KeyError if unknown
            agent = self.agents.get(run_id)
            if info["state"] != "running" or agent is None:
                raise RepoBusy(f"run {run_id} is not currently running")
            agent.request_pause()
        return {"id": run_id, "state": "pausing"}

    def resume(self, run_id: str, *, approved: bool = True, message: str = "",
               permissions: list[str] | None = None) -> dict:
        """Resume a paused or awaiting-approval run from its exact checkpoint."""
        perms = [str(p) for p in (permissions or [])]
        bad = [p for p in perms if p not in VALID_PERMISSIONS]
        if bad:
            raise ValueError(f"unknown permission(s): {', '.join(bad)}")
        with self.lock:
            info = self.runs[run_id]  # raises KeyError if unknown
            agent = self.agents.get(run_id)
            if agent is None:
                raise ValueError("run cannot be resumed (agent not initialized)")
            if info["state"] in ("queued", "running"):
                raise RepoBusy(f"run {run_id} is already in progress")
            for other in self.runs.values():
                if other["id"] != run_id and other["state"] in ("queued", "running") and other["root"] == info["root"]:
                    raise RepoBusy(f"a run is already in progress on {info['root']}")
            info["state"] = "running"
            info["pending_interrupt"] = None
            info["needs_intervention"] = False
            for p in perms:
                if p not in info["permissions_granted"]:
                    info["permissions_granted"].append(p)
        threading.Thread(
            target=self._resume_run, daemon=True, args=(info, agent, bool(approved), message, perms)
        ).start()
        return {"id": run_id, "state": "running"}

    def _resume_run(self, info: dict, agent: Agent, approved: bool, message: str, perms: list[str]) -> None:
        with open(info["log_path"], "a", encoding="utf-8") as log_file:
            def log(msg: str) -> None:
                with self.lock:
                    info["log"].append(msg)
                log_file.write(msg + "\n")
                log_file.flush()

            agent.log = log
            try:
                report = agent.resume(approved=approved, instruction=message, grant_permissions=perms)
                self._apply_report(info, agent, report)
            except Exception as e:
                log(f"[error] {e}")
                with self.lock:
                    info["state"] = "error"
                    info["status"] = "error"
                    info["needs_intervention"] = True

    def steer(self, run_id: str, message: str, permissions: list[str] | None = None) -> dict:
        """Steer a finished/unverified run with human guidance and optional granted permissions."""
        message = str(message or "").strip()
        if not message:
            raise ValueError("steering message must not be empty")
        return self.resume(run_id, approved=True, message=message, permissions=permissions)

    def _plan_path(self, run_id: str) -> str:
        return os.path.join(self.runs_dir, run_id, "plan.json")

    def _write_plan(self, info: dict, threads: list[dict]) -> None:
        """Write the run's plan.json: goal plus 1-6 outcome-grouped threads, for the Overview."""
        task = " ".join(info["task"].split())
        plan = {"goal": {"title": " ".join(task.split()[:8]), "line": task},
                "threads": [{"id": f"t{i}", **t, "tasks": []} for i, t in enumerate(threads, 1)]}
        with open(self._plan_path(info["id"]), "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False, indent=2)

    def get(self, run_id: str) -> dict:
        with self.lock:
            info = dict(self.runs[run_id])
            # Overview thread cards are served from the run's plan.json, not from the log.
            try:
                with open(self._plan_path(run_id), encoding="utf-8") as f:
                    info["threads"] = json.load(f)["threads"][:6]
            except (OSError, ValueError, KeyError, TypeError):
                info["threads"] = []
            info["log"] = "\n".join(info["log"])
            return info

    def list(self) -> list[dict]:
        with self.lock:
            ids = sorted(self.runs, reverse=True)
        return [self.summary(i) for i in ids]

    def summary(self, run_id: str) -> dict:
        info = self.get(run_id)
        info.pop("log")
        return info

    def compare(self, a: str, b: str) -> dict:
        return {"a": self.summary(a), "b": self.summary(b)}
