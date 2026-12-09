import os
import sys
import unittest

from helpers import STARTER, git, make_repo
from patchwright.agent import Agent
from patchwright.model import ScriptedModel
from patchwright.workspace import Workspace

PY = sys.executable


def call(name, tool_id, **inputs):
    return [{"type": "tool_use", "id": tool_id, "name": name, "input": inputs}]


def text(s):
    return [{"type": "text", "text": s}]


class AgentTests(unittest.TestCase):
    def test_edit_before_plan_is_refused(self):
        root = make_repo()
        agent = Agent(Workspace(root, [PY, "-c", "pass"]), ScriptedModel([]), log=lambda *_: None)
        msg, is_error = agent._dispatch("write_file", {"path": "new.txt", "content": "x"})
        self.assertTrue(is_error)
        self.assertFalse(os.path.exists(os.path.join(root, "new.txt")))

    def test_repair_limit_stops_the_loop(self):
        root = make_repo()
        fail = [PY, "-c", "raise SystemExit(1)"]
        model = ScriptedModel([
            call("submit_plan", "p", plan="try a change"),
            call("write_file", "w1", path="a.txt", content="1"),
            call("run_check", "c1"),
            call("write_file", "w2", path="a.txt", content="2"),
            call("run_check", "c2"),
            text("never reached"),
        ])
        agent = Agent(Workspace(root, fail), model, max_repairs=1, log=lambda *_: None)
        report = agent.run("make a change")
        self.assertEqual(report.stopped, "repair limit")
        self.assertEqual(report.status, "not verified")
        self.assertEqual(len(report.checks), 2)

    def test_end_to_end_fixes_divide_and_is_verified(self):
        if not os.path.isdir(STARTER):
            self.skipTest("examples/starter-app is not present")
        root = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "examples", "starter-app"))
        import tempfile
        clone = os.path.join(tempfile.mkdtemp(prefix="pw-e2e-"), "starter")
        git(os.path.dirname(clone), "clone", "-q", root, clone)
        check = [PY, "-m", "unittest", "discover", "-s", "tests", "-q"]
        model = ScriptedModel([
            call("submit_plan", "p", plan="Guard divide against zero; add a test."),
            call("read_file", "r", path="starter_app/calc.py"),
            call("edit_file", "e1", path="starter_app/calc.py", old="def divide(a, b):\n    return a / b",
                 new="def divide(a, b):\n    if b == 0:\n        raise ValueError(\"cannot divide by zero\")\n"
                     "    return a / b"),
            call("edit_file", "e2", path="tests/test_calc.py", old='if __name__ == "__main__":',
                 new="class DivideZeroTests(unittest.TestCase):\n    def test_divide_by_zero_raises(self):\n"
                     "        with self.assertRaises(ValueError):\n            divide(1, 0)\n\n\n"
                     'if __name__ == "__main__":'),
            call("run_check", "c"),
            text("Guarded divide and added a test."),
        ])
        ws = Workspace(clone, check)
        report = Agent(ws, model, log=lambda *_: None).run("divide must handle a zero denominator")
        self.assertEqual(report.status, "verified")
        self.assertEqual(report.files_changed, ["starter_app/calc.py", "tests/test_calc.py"])
        self.assertTrue(report.checks[-1].passed)


if __name__ == "__main__":
    unittest.main()
