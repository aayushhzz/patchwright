import os
import sys
import tempfile
import unittest

from helpers import make_repo
from patchwright.agent import RunReport
from patchwright.cli import main, render
from patchwright.model import ScriptedModel
from patchwright.workspace import CheckResult

PY = sys.executable


class CliTests(unittest.TestCase):
    def test_log_file_records_steps(self):
        root = make_repo()
        log = os.path.join(tempfile.mkdtemp(), "run.log")
        model = ScriptedModel([[{"type": "text", "text": "Nothing to change."}]])
        code = main([root, "say nothing", "--check", f"{PY} -c pass", "--log", log], model=model)
        self.assertEqual(code, 1)  # no edits means "no changes", which is not verified
        with open(log, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("[baseline]", text)
        self.assertIn("Nothing to change.", text)
        self.assertIn("## Patchwright run", text)

    def test_log_creates_parent_dirs_and_records_baseline_output(self):
        # SPEC-011 (R7): --log creates missing parent dirs and the baseline check output is logged.
        root = make_repo()
        log = os.path.join(tempfile.mkdtemp(), "nested", "deeper", "run.log")
        check = f"{PY} -c \"print('BASELINE-OUTPUT-MARK')\""
        model = ScriptedModel([[{"type": "text", "text": "Nothing to change."}]])
        code = main([root, "say nothing", "--check", check, "--log", log], model=model)
        self.assertEqual(code, 1)
        with open(log, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("BASELINE-OUTPUT-MARK", text)

    def test_agent_cannot_overwrite_log_inside_repo(self):
        # SPEC-011 (R7): a --log file placed inside the repo is protected from agent edits.
        root = make_repo()
        log = os.path.join(root, "logs", "run.log")
        model = ScriptedModel([
            [{"type": "tool_use", "id": "p", "name": "submit_plan", "input": {"plan": "overwrite the log"}}],
            [{"type": "tool_use", "id": "r", "name": "read_file", "input": {"path": "logs/run.log"}}],
            [{"type": "tool_use", "id": "w", "name": "write_file",
              "input": {"path": "logs/run.log", "content": "AGENT-OVERWRITE\n"}}],
            [{"type": "text", "text": "done"}],
        ])
        code = main([root, "overwrite log", "--check", f"{PY} -c pass", "--log", log], model=model)
        self.assertEqual(code, 1)
        with open(log, encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("Working in"))  # the log was not replaced by the agent's content
        self.assertIn("the agent may not edit it", text)  # the refusal is reported as an error result

    def test_report_labels_failures(self):
        out = render(RunReport("t", CheckResult("c", 1, ""), [], [CheckResult("c", 1, "")],
                               "not verified", "repair limit", "", 0))
        self.assertIn("pre-existing", out)
        out = render(RunReport("t", CheckResult("c", 0, ""), ["a.py"], [CheckResult("c", 1, "")],
                               "not verified", "step limit", "", 0))
        self.assertIn("introduced by this run", out)

    def test_ambiguous_task_exits_nonzero_and_logs_question(self):
        # R4: ask_clarification stops the run before any edit, reports the question, and exits non-zero.
        root = make_repo()
        log = os.path.join(tempfile.mkdtemp(), "run.log")
        question = "Should the helper go in utils.py or strings.py?"
        model = ScriptedModel([
            [{"type": "tool_use", "id": "q", "name": "ask_clarification", "input": {"question": question}}],
            [{"type": "text", "text": "never reached"}],
        ])
        code = main([root, "add a helper", "--check", f"{PY} -c pass", "--log", log], model=model)
        self.assertNotEqual(code, 0)
        with open(log, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(f"[stop] asked the user: {question}", text)
        self.assertIn("**needs clarification**", text)
        self.assertIn(question, text)
        self.assertNotIn("never reached", text)
        with open(os.path.join(root, "notes.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "original\n")


if __name__ == "__main__":
    unittest.main()
