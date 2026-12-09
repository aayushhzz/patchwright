"""Run manager: starts agent runs in background threads and keeps their state for the UI."""
from __future__ import annotations

import os
import shlex
import threading
import time
import uuid

from ..agent import Agent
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
        self.lock = threading.Lock()
        os.makedirs(runs_dir, exist_ok=True)

    def start(self, repo: str, task: str, check, model: str = "", max_steps: int = 30, max_repairs: int = 2) -> str:
        root = os.path.realpath(repo)
        if not os.path.isdir(root):
            raise ValueError(f"not a directory: {repo}")
        check = shlex.split(check) if isinstance(check, str) else list(check)
        preexisting = dirty_paths(root)  # raises RuntimeError when the path is not a Git repository
        run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        with self.lock:
            for other in self.runs.values():
                if other["state"] in ("queued", "running") and other["root"] == root:
                    raise RepoBusy(f"a run is already in progress on {root}")
            info = {"id": run_id, "root": root, "repo": repo, "task": task, "model": model,
                    "state": "queued", "status": None, "files_changed": [], "checks": [], "stopped": None,
                    "final": "", "log": [], "log_path": os.path.join(self.runs_dir, run_id + ".log")}
            self.runs[run_id] = info
        threading.Thread(target=self._run, daemon=True,
                         args=(info, check, preexisting, model, max_steps, max_repairs)).start()
        return run_id

    def _run(self, info, check, preexisting, model_name, max_steps, max_repairs):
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
                report = Agent(ws, model, max_steps=max_steps, max_repairs=max_repairs, log=log).run(info["task"])
                with self.lock:
                    info.update(status=report.status, files_changed=report.files_changed, stopped=report.stopped,
                                final=report.final_text, checks=[{"command": c.command, "exit_code": c.exit_code,
                                                                  "passed": c.passed} for c in report.checks])
                    info["state"] = "finished"
            except Exception as e:  # keep the server alive; the run shows the error
                log(f"[error] {e}")
                with self.lock:
                    info["state"] = "error"
                    info["status"] = "error"

    def get(self, run_id: str) -> dict:
        with self.lock:
            info = dict(self.runs[run_id])
            # Overview thread cards come from the captured [plan] events, one card per submitted plan.
            plans = [line[len("[plan] "):] for line in info["log"] if line.startswith("[plan] ")]
            info["threads"] = [{"id": f"t{i}", "title": " ".join(p.split()[:8]), "goal": p, "tasks": []}
                               for i, p in enumerate(plans[:6], 1)]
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
