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

    def test_exit_code_is_zero_only_when_verified_after_final_edit(self):
        # SPEC-012: the CLI exits 0 iff status is verified, whatever the model's final text claims.
        check = f"{PY} -c \"import sys; sys.exit(0 if 'good' in open('notes.txt').read() else 1)\""
        def call(name, tool_id, **inputs):
            return [{"type": "tool_use", "id": tool_id, "name": name, "input": inputs}]
        good = {"path": "notes.txt", "old": "original", "new": "good"}
        bad = {"path": "notes.txt", "old": "good", "new": "bad"}
        head = [call("submit_plan", "p", plan="Make notes.txt good."),
                call("read_file", "r", path="notes.txt"),
                call("edit_file", "e1", **good),
                call("run_check", "c1")]
        # Passing check, then an edit with no later passing check: exit 1 despite "verified" text.
        root = make_repo()
        model = ScriptedModel(head + [call("edit_file", "e2", **bad),
                                      [{"type": "text", "text": "All checks pass, verified."}]])
        self.assertEqual(main([root, "make it good", "--check", check], model=model), 1)
        # Same run, ending with a passing check after the final edit: exit 0.
        root = make_repo()
        model = ScriptedModel(head + [call("edit_file", "e2", **bad), call("run_check", "c2"),
                                      call("edit_file", "e3", path="notes.txt", old="bad", new="good"),
                                      call("run_check", "c3"),
                                      [{"type": "text", "text": "Done."}]])
        self.assertEqual(main([root, "make it good", "--check", check], model=model), 0)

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

    def test_report_contains_required_sections(self):
        # SPEC-015 (R12): the final report shows task, status, stop reason, changed files,
        # baseline and every post-edit check with a pass/fail label, and the agent summary.
        out = render(RunReport("fix the typo", CheckResult("c", 0, ""), ["a.py", "b.py"],
                               [CheckResult("c", 0, ""), CheckResult("c", 1, "boom")],
                               "not verified", "model finished", "Changed a.py.", 0))
        self.assertIn("Task: fix the typo", out)
        self.assertIn("Status: **not verified**", out)
        self.assertIn("Stopped: model finished", out)
        self.assertIn("### Files changed\n- a.py\n- b.py", out)
        self.assertIn("baseline before edits: `c` exit 0 (PASS)", out)
        self.assertIn("- `c`: exit 0 (PASS)", out)
        self.assertIn("- `c`: exit 1 (FAIL, introduced by this run)", out)
        self.assertIn("### Agent summary\nChanged a.py.", out)
        # no summary: the early-stop fallback replaces the agent text, and no files means "none"
        out = render(RunReport("t", CheckResult("c", 0, ""), [], [], "no changes", "step limit", "", 0))
        self.assertIn("### Files changed\n- none", out)
        self.assertIn("(no summary: the run stopped before the model finished)", out)

    def test_failure_label_detects_new_failure_over_failing_baseline(self):
        # SPEC-013 (R9): with a failing baseline, a changed exit code or output is not labeled pre-existing.
        def report(post):
            return RunReport("t", CheckResult("c", 1, "boom"), ["a.py"], [post],
                             "not verified", "repair limit", "", 0)
        same = render(report(CheckResult("c", 1, "boom")))
        self.assertIn("pre-existing", same)
        new_exit = render(report(CheckResult("c", 2, "boom")))
        self.assertNotIn("pre-existing", new_exit)
        self.assertIn("introduced or changed by this run", new_exit)
        new_output = render(report(CheckResult("c", 1, "boom\nnew TypeError")))
        self.assertNotIn("pre-existing", new_output)
        self.assertIn("introduced or changed by this run", new_output)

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
