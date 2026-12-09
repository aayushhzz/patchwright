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


def threaded_model(_name):
    threads = [{"title": "Notes outcome", "goal": "notes.txt holds new"},
               {"title": "Check outcome", "goal": "the check passes"}]
    return ScriptedModel([call("submit_plan", "p", plan="Change notes.txt to new.", threads=threads),
                          text("No edit needed for this check.")])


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

    def test_threads_come_from_plan_json_not_the_log(self):
        root = make_repo()
        manager = RunManager(self.runs_dir, model_factory=threaded_model)
        run_id = manager.start(root, "make notes say new", [PY, "-c", "pass"])
        wait_until_done(manager, run_id)
        with open(os.path.join(self.runs_dir, run_id, "plan.json"), encoding="utf-8") as f:
            plan = json.load(f)
        self.assertEqual(plan["goal"]["line"], "make notes say new")
        self.assertEqual(manager.get(run_id)["threads"], plan["threads"])
        self.assertEqual([t["title"] for t in plan["threads"]], ["Notes outcome", "Check outcome"])

        # The served threads follow the file, not the captured [plan] log line.
        plan["threads"] = [{"id": "t1", "title": "From file", "goal": "only in plan.json", "tasks": []}]
        with open(os.path.join(self.runs_dir, run_id, "plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan, f)
        self.assertEqual(manager.get(run_id)["threads"][0]["title"], "From file")
        self.assertNotIn("only in plan.json", manager.get(run_id)["log"])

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

    def test_start_without_check_auto_detects(self):
        root = make_repo()
        os.mkdir(os.path.join(root, "tests"))
        with open(os.path.join(root, "tests", "test_ok.py"), "w", encoding="utf-8") as f:
            f.write("import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): pass\n")
        manager = RunManager(self.runs_dir, model_factory=fixing_model)
        run_id = manager.start(root, "make notes say new", None)
        info = wait_until_done(manager, run_id)
        self.assertEqual(info["status"], "verified")
        self.assertIn("unittest", info["checks"][0]["command"])

    def test_steer_over_http_resumes_and_verifies(self):
        root = make_repo()
        check_cmd = f"{PY} -c \"import sys; sys.exit(0 if open('notes.txt').read().strip()=='new' else 1)\""
        model = ScriptedModel([
            [{"type": "tool_use", "id": "q", "name": "ask_clarification", "input": {"question": "Change notes to new?"}}],
            # After human steers via POST /api/runs/<id>/steer:
            [{"type": "tool_use", "id": "p", "name": "submit_plan", "input": {"plan": "update notes"}}],
            [{"type": "tool_use", "id": "r", "name": "read_file", "input": {"path": "notes.txt"}}],
            [{"type": "tool_use", "id": "e", "name": "edit_file", "input": {"path": "notes.txt", "old": "original", "new": "new"}}],
            [{"type": "tool_use", "id": "c", "name": "run_check", "input": {}}],
            [{"type": "text", "text": "Done after human steering."}],
        ])
        manager = RunManager(self.runs_dir, model_factory=lambda _: model)
        server = make_server(manager, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"

        req = urllib.request.Request(
            base + "/api/runs",
            data=json.dumps({"repo": root, "task": "update notes", "check": check_cmd}).encode(),
            headers={"Content-Type": "application/json"},
        )
        run_id = json.load(urllib.request.urlopen(req))["id"]
        first = wait_until_done(manager, run_id)
        self.assertEqual(first["status"], "needs clarification")
        self.assertTrue(first["needs_intervention"])

        # Invalid permission returns 400
        bad_req = urllib.request.Request(
            f"{base}/api/runs/{run_id}/steer",
            data=json.dumps({"message": "go", "permissions": ["root_access"]}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(bad_req)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        # Valid steer returns 202 and resumes to verified
        steer_req = urllib.request.Request(
            f"{base}/api/runs/{run_id}/steer",
            data=json.dumps({"message": "Yes, change notes.txt to new", "permissions": ["extra_repairs"]}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(steer_req) as resp:
            self.assertEqual(resp.status, 202)
        resumed = wait_until_done(manager, run_id)
        self.assertEqual(resumed["status"], "verified")
        self.assertFalse(resumed["needs_intervention"])
        self.assertIn("[human] Yes, change notes.txt to new", resumed["log"])
        self.assertIn("extra_repairs", resumed["permissions_granted"])

    def test_hitl_pause_permission_and_resume_over_http(self):
        root = make_repo()
        check_cmd = f"{PY} -c \"import sys; sys.exit(0 if open('notes.txt').read().strip()=='new' else 1)\""
        model = ScriptedModel([
            [{"type": "tool_use", "id": "r", "name": "read_file", "input": {"path": "notes.txt"}}],
            [{"type": "tool_use", "id": "p", "name": "submit_plan", "input": {"plan": "update notes"}}],
            # Resumes here after plan approval:
            [{"type": "tool_use", "id": "e", "name": "edit_file", "input": {"path": "notes.txt", "old": "original", "new": "new"}}],
            [{"type": "tool_use", "id": "c", "name": "run_check", "input": {}}],
            [{"type": "text", "text": "Verified after checkpoint resume."}],
        ])
        manager = RunManager(self.runs_dir, model_factory=lambda _: model)
        server = make_server(manager, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"

        req = urllib.request.Request(
            base + "/api/runs",
            data=json.dumps({"repo": root, "task": "update notes", "check": check_cmd, "hitl": True}).encode(),
            headers={"Content-Type": "application/json"},
        )
        run_id = json.load(urllib.request.urlopen(req))["id"]
        deadline = time.time() + 10
        while time.time() < deadline:
            info = manager.get(run_id)
            if info["state"] == "paused":
                break
            time.sleep(0.02)
        self.assertEqual(info["state"], "paused")
        self.assertEqual(info["status"], "awaiting approval")
        self.assertEqual(info["pending_interrupt"]["kind"], "plan_approval")
        self.assertTrue(os.path.isfile(os.path.join(self.runs_dir, run_id, "checkpoint.json")))

        # Approve and resume from checkpoint via POST /api/runs/<id>/resume
        resume_req = urllib.request.Request(
            f"{base}/api/runs/{run_id}/resume",
            data=json.dumps({"approved": True, "message": "Looks good, proceed"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(resume_req) as resp:
            self.assertEqual(resp.status, 202)
        final = wait_until_done(manager, run_id)
        self.assertEqual(final["status"], "verified")
        self.assertEqual(final["files_changed"], ["notes.txt"])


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

    def test_ui_contract_queue_live_log_and_compare(self):
        release = threading.Event()
        root_slow, root_ok, root_bad = make_repo(), make_repo(), make_repo()

        def factory(name):
            return BlockingModel(release) if name == "slow" else fixing_model(name)

        manager = RunManager(tempfile.mkdtemp(prefix="pw-runs-"), model_factory=factory)
        server = make_server(manager, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def post(repo, task, check, model=""):
            body = json.dumps({"repo": repo, "task": task, "check": check, "model": model}).encode()
            req = urllib.request.Request(base + "/api/runs", data=body, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req) as res:
                    return res.status, json.load(res)
            except urllib.error.HTTPError as e:
                return e.code, json.load(e)

        good_check = f"{PY} -c \"import sys; sys.exit(0 if open('notes.txt').read().strip()=='new' else 1)\""

        # Queue: a second run on the same repo is refused with 409 while the first is running.
        code, slow = post(root_slow, "slow task", f"{PY} -c pass", model="slow")
        self.assertEqual(code, 201)
        code, body = post(root_slow, "another task", f"{PY} -c pass")
        self.assertEqual(code, 409)
        self.assertIn("already in progress", body["error"])
        release.set()
        wait_until_done(manager, slow["id"])

        # Live log and honest status: a passing check gives verified, a failing check does not.
        code, ok = post(root_ok, "make notes say new", good_check)
        self.assertEqual(code, 201)
        wait_until_done(manager, ok["id"])
        code, bad = post(root_bad, "make notes say new", f"{PY} -c 'import sys; sys.exit(1)'")
        self.assertEqual(code, 201)
        wait_until_done(manager, bad["id"])
        info_ok = json.load(urllib.request.urlopen(f"{base}/api/runs/{ok['id']}"))
        info_bad = json.load(urllib.request.urlopen(f"{base}/api/runs/{bad['id']}"))
        self.assertEqual(info_ok["status"], "verified")
        self.assertNotEqual(info_bad["status"], "verified")
        self.assertIn("[plan] Change notes.txt to new.", info_ok["log"])
        self.assertEqual(info_ok["threads"][0]["goal"], "Change notes.txt to new.")
        self.assertLessEqual(len(info_ok["threads"]), 6)
        self.assertEqual(info_ok["checks"][0]["passed"], True)

        # Compare: both sides carry goal, status, files, checks and stop reason.
        pair = json.load(urllib.request.urlopen(f"{base}/api/compare?a={ok['id']}&b={bad['id']}"))
        for side in ("a", "b"):
            for key in ("task", "status", "files_changed", "checks", "stopped"):
                self.assertIn(key, pair[side])

        # Overview, queue, event board, screenshot strip, compare view and light/dark themes are served.
        page = urllib.request.urlopen(base + "/").read().decode()
        for marker in ("goal-banner", "thread-card", "state-pill", "event-board", "Screenshot:",
                       "compare-view", "Overview", "prefers-color-scheme: dark", "Checks"):
            self.assertIn(marker, page)
        self.assertRegex(page, r"setInterval\(.*,\s*2000\)")


if __name__ == "__main__":
    unittest.main()
