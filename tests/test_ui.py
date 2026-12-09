import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

from helpers import git, make_repo
from patchwright.model import ScriptedModel
from patchwright.ui.runs import RepoBusy, RunManager
from patchwright.ui.server import make_server

PY = sys.executable
CHECK = f"{PY} -c \"import sys; sys.exit(0 if open('notes.txt').read().strip() == 'new' else 1)\""


def call(name, tool_id, **inputs):
    return [{"type": "tool_use", "id": tool_id, "name": name, "input": inputs}]


def text(s):
    return [{"type": "text", "text": s}]


def fixing_model(_name):
    return ScriptedModel([
        call("submit_plan", "p", plan="Change notes.txt to new."),
        call("read_file", "r", path="notes.txt"),
        call("write_file", "w", path="notes.txt", content="new\n"),
        call("run_check", "c"),
        text("Changed notes.txt."),
    ])


def talking_model(_name):
    return ScriptedModel([call("submit_plan", "p", plan="Nothing to do."), text("No change needed.")])


class BlockingModel:
    """Waits until released, so a run stays 'running' while the test makes another request."""

    def __init__(self, release):
        self.release = release

    def respond(self, system, messages, tools):
        self.release.wait(10)
        return text("stopped")


def wait_until_done(manager, run_id, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        info = manager.get(run_id)
        if info["state"] in ("finished", "error"):
            return info
        time.sleep(0.02)
    raise AssertionError("run did not finish")


class RunManagerTests(unittest.TestCase):
    def setUp(self):
        self.runs_dir = tempfile.mkdtemp(prefix="pw-runs-")

    def test_finished_run_reports_verified_only_when_check_passed(self):
        root = make_repo()
        manager = RunManager(self.runs_dir, model_factory=fixing_model)
        run_id = manager.start(root, "make notes say new", [PY, "-c", "import sys; sys.exit(0 if open('notes.txt').read().strip()=='new' else 1)"])
        info = wait_until_done(manager, run_id)
        self.assertEqual(info["state"], "finished")
        self.assertEqual(info["status"], "verified")
        self.assertEqual(info["files_changed"], ["notes.txt"])
        self.assertIn("[tool] write_file", info["log"])
        with open(os.path.join(self.runs_dir, run_id + ".log")) as f:
            self.assertIn("[tool] write_file", f.read())

    def test_no_edits_is_never_reported_as_verified(self):
        root = make_repo()
        manager = RunManager(self.runs_dir, model_factory=talking_model)
        run_id = manager.start(root, "do nothing", [PY, "-c", "pass"])
        info = wait_until_done(manager, run_id)
        self.assertEqual(info["status"], "no changes")

    def test_second_run_on_same_repo_is_refused_while_first_runs(self):
        root = make_repo()
        release = threading.Event()
        manager = RunManager(self.runs_dir, model_factory=lambda _n: BlockingModel(release))
        first = manager.start(root, "slow task", [PY, "-c", "pass"])
        try:
            with self.assertRaises(RepoBusy):
                manager.start(root, "another task", [PY, "-c", "pass"])
        finally:
            release.set()
        wait_until_done(manager, first)

    def test_compare_returns_both_runs(self):
        root_a, root_b = make_repo(), make_repo()
        manager = RunManager(self.runs_dir, model_factory=fixing_model)
        a = manager.start(root_a, "task a", [PY, "-c", "import sys; sys.exit(0 if open('notes.txt').read().strip()=='new' else 1)"])
        b = manager.start(root_b, "task b", [PY, "-c", "pass"])
        wait_until_done(manager, a)
        wait_until_done(manager, b)
        pair = manager.compare(a, b)
        self.assertEqual({pair["a"]["id"], pair["b"]["id"]}, {a, b})
        self.assertEqual(pair["a"]["status"], "verified")


class ServerTests(unittest.TestCase):
    def test_start_poll_and_compare_over_http(self):
        root = make_repo()
        manager = RunManager(tempfile.mkdtemp(prefix="pw-runs-"), model_factory=fixing_model)
        server = make_server(manager, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        self.assertEqual(server.server_address[0], "127.0.0.1")

        body = json.dumps({"repo": root, "task": "make notes say new",
                           "check": f"{PY} -c \"import sys; sys.exit(0 if open('notes.txt').read().strip()=='new' else 1)\""}).encode()
        req = urllib.request.Request(base + "/api/runs", data=body, headers={"Content-Type": "application/json"})
        run_id = json.load(urllib.request.urlopen(req))["id"]
        deadline = time.time() + 10
        while True:
            info = json.load(urllib.request.urlopen(f"{base}/api/runs/{run_id}"))
            if info["state"] == "finished" or time.time() > deadline:
                break
            time.sleep(0.02)
        self.assertEqual(info["status"], "verified")
        self.assertEqual(json.load(urllib.request.urlopen(base + "/api/runs"))[0]["id"], run_id)
        with urllib.request.urlopen(base + "/") as page:
            self.assertIn(b"Patchwright", page.read())


if __name__ == "__main__":
    unittest.main()
