import os
import sys
import unittest

from helpers import STARTER, git, make_repo
from patchwright.agent import Agent
from patchwright.cli import main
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

    def test_plan_required_before_edit_or_write(self):
        # SPEC-007: edit_file and write_file are refused, and leave files untouched, until submit_plan succeeds.
        root = make_repo()
        target = os.path.join(root, "notes.txt")
        with open(target, "w") as f:
            f.write("original\n")
        agent = Agent(Workspace(root, [PY, "-c", "pass"]), ScriptedModel([]), log=lambda *_: None)
        for name, args in [("edit_file", {"path": "notes.txt", "old": "original", "new": "changed"}),
                           ("write_file", {"path": "new.txt", "content": "x"})]:
            msg, is_error = agent._dispatch(name, args)
            self.assertTrue(is_error, name)
            self.assertIn("submit_plan", msg)
        # An empty plan does not count as a successful submit_plan.
        msg, is_error = agent._dispatch("submit_plan", {"plan": "   "})
        self.assertTrue(is_error)
        msg, is_error = agent._dispatch("edit_file", {"path": "notes.txt", "old": "original", "new": "changed"})
        self.assertTrue(is_error)
        with open(target) as f:
            self.assertEqual(f.read(), "original\n")
        self.assertFalse(os.path.exists(os.path.join(root, "new.txt")))
        # Once a non-empty plan is recorded, editing is allowed.
        _, is_error = agent._dispatch("submit_plan", {"plan": "Change notes.txt."})
        self.assertFalse(is_error)
        _, is_error = agent._dispatch("read_file", {"path": "notes.txt"})
        self.assertFalse(is_error)
        _, is_error = agent._dispatch("edit_file", {"path": "notes.txt", "old": "original", "new": "changed"})
        self.assertFalse(is_error)

    def test_ambiguous_task_stops_with_a_clarification_question(self):
        # R4: when the task is ambiguous the agent asks instead of guessing; it edits nothing and stops.
        root = make_repo()
        model = ScriptedModel([
            call("ask_clarification", "q", question="Should the new helper go in utils.py or strings.py?"),
            text("never reached"),
        ])
        report = Agent(Workspace(root, [PY, "-c", "pass"]), model, log=lambda *_: None).run("add a helper")
        self.assertEqual(report.stopped, "needs clarification")
        self.assertEqual(report.status, "needs clarification")
        self.assertEqual(report.files_changed, [])
        self.assertIn("utils.py or strings.py", report.final_text)

    def test_many_small_files_are_allowed_within_the_line_budget(self):
        # R6: no file-count limit; the budget is total changed lines per run (default 1000).
        root = make_repo()
        body = "".join(f"line {i}\n" for i in range(300))
        turns = [call("submit_plan", "p", plan="Add three generated files.")]
        for i in range(3):
            turns.append(call("write_file", f"w{i}", path=f"gen{i}.txt", content=body))
        turns += [call("run_check", "c"), text("Added three files.")]
        report = Agent(Workspace(root, [PY, "-c", "pass"]), ScriptedModel(turns), log=lambda *_: None).run("add files")
        self.assertEqual(report.stopped, "model finished")
        self.assertEqual(len(report.files_changed), 3)
        self.assertEqual(report.status, "verified")

    def test_editing_an_existing_file_without_reading_it_is_refused(self):
        # R6: a file must be read in this run before it is edited or overwritten.
        root = make_repo()
        model = ScriptedModel([
            call("submit_plan", "p", plan="Change notes."),
            call("edit_file", "e", path="notes.txt", old="original", new="changed"),
            call("write_file", "w", path="notes.txt", content="overwritten\n"),
            text("done"),
        ])
        report = Agent(Workspace(root, [PY, "-c", "pass"]), model, log=lambda *_: None).run("change notes")
        self.assertEqual(report.files_changed, [])
        with open(os.path.join(root, "notes.txt")) as f:
            self.assertEqual(f.read(), "original\n")

    def test_reading_then_editing_is_allowed(self):
        root = make_repo()
        model = ScriptedModel([
            call("submit_plan", "p", plan="Change notes."),
            call("read_file", "r", path="notes.txt"),
            call("edit_file", "e", path="notes.txt", old="original", new="changed"),
            text("done"),
        ])
        report = Agent(Workspace(root, [PY, "-c", "pass"]), model, log=lambda *_: None).run("change notes")
        self.assertEqual(report.files_changed, ["notes.txt"])

    def test_run_stops_when_the_line_budget_would_be_exceeded(self):
        # R6: an edit that would push the run past 1000 changed lines is not applied; the run stops.
        root = make_repo()
        big = "".join(f"line {i}\n" for i in range(1100))
        model = ScriptedModel([
            call("submit_plan", "p", plan="Write a big file."),
            call("write_file", "w", path="big.txt", content=big),
            text("never reached"),
        ])
        report = Agent(Workspace(root, [PY, "-c", "pass"]), model, log=lambda *_: None).run("big change")
        self.assertEqual(report.stopped, "diff limit")
        self.assertFalse(os.path.exists(os.path.join(root, "big.txt")))
        self.assertEqual(report.files_changed, [])

    def test_focused_edit_guards(self):
        # SPEC-010 (R6): an unread existing file is not edited, and a run past the line budget stops.
        root = make_repo()
        model = ScriptedModel([
            call("submit_plan", "p", plan="Change notes."),
            call("edit_file", "e", path="notes.txt", old="original", new="changed"),
            text("done"),
        ])
        report = Agent(Workspace(root, [PY, "-c", "pass"]), model, log=lambda *_: None).run("change notes")
        self.assertEqual(report.files_changed, [])
        with open(os.path.join(root, "notes.txt")) as f:
            self.assertEqual(f.read(), "original\n")

        root = make_repo()
        big = "".join(f"line {i}\n" for i in range(1100))
        model = ScriptedModel([
            call("submit_plan", "p", plan="Write a big file."),
            call("write_file", "w", path="big.txt", content=big),
            text("never reached"),
        ])
        report = Agent(Workspace(root, [PY, "-c", "pass"]), model, log=lambda *_: None).run("big change")
        self.assertEqual(report.stopped, "diff limit")
        self.assertFalse(os.path.exists(os.path.join(root, "big.txt")))

    def test_repair_limit_stops_the_loop(self):
        root = make_repo()
        fail = [PY, "-c", "raise SystemExit(1)"]
        model = ScriptedModel([
            call("submit_plan", "p", plan="try a change"),
            call("write_file", "w1", path="a.txt", content="1"),
            call("run_check", "c1"),
            call("read_file", "r2", path="a.txt"),
            call("write_file", "w2", path="a.txt", content="2"),
            call("run_check", "c2"),
            text("never reached"),
        ])
        agent = Agent(Workspace(root, fail), model, max_repairs=1, log=lambda *_: None)
        report = agent.run("make a change")
        self.assertEqual(report.stopped, "repair limit")
        self.assertEqual(report.status, "not verified")
        self.assertEqual(len(report.checks), 2)

    def test_bounds_stop_loop_and_validate_limits(self):
        # SPEC-014: max_repairs counts failed check cycles after an edit (duplicate run_checks do not add up),
        # max_steps caps turns, hitting either bound reports "not verified", and invalid limits exit 2.
        fail = [PY, "-c", "raise SystemExit(1)"]
        # Two failing run_checks with no edit between them are one repair cycle, so max_repairs=1 must not stop.
        model = ScriptedModel([
            call("submit_plan", "p", plan="try a change"),
            call("write_file", "w1", path="a.txt", content="1"),
            call("run_check", "c1"),
            call("run_check", "c2"),
            text("gave up"),
        ])
        report = Agent(Workspace(make_repo(), fail), model, max_repairs=1, log=lambda *_: None).run("change")
        self.assertEqual(report.stopped, "model finished")
        self.assertEqual(report.status, "not verified")
        self.assertEqual(len(report.checks), 2)
        # Each new edit followed by a failing check is a new repair cycle, so max_repairs=1 stops on the second.
        model = ScriptedModel([
            call("submit_plan", "p", plan="try a change"),
            call("write_file", "w1", path="a.txt", content="1"),
            call("run_check", "c1"),
            call("read_file", "r2", path="a.txt"),
            call("write_file", "w2", path="a.txt", content="2"),
            call("run_check", "c2"),
            call("run_check", "c3"),
            text("never reached"),
        ])
        report = Agent(Workspace(make_repo(), fail), model, max_repairs=1, log=lambda *_: None).run("change")
        self.assertEqual(report.stopped, "repair limit")
        self.assertEqual(report.status, "not verified")
        self.assertEqual(len(report.checks), 2)
        # max_steps caps the number of model turns; hitting it reports not verified, even with no edits.
        model = ScriptedModel([call("list_files", str(i), pattern="*") for i in range(5)] + [text("never reached")])
        report = Agent(Workspace(make_repo(), fail), model, max_steps=2, log=lambda *_: None).run("look around")
        self.assertEqual(report.stopped, "step limit")
        self.assertEqual(report.status, "not verified")
        # Invalid limits exit 2 before any work starts.
        root = make_repo()
        self.assertEqual(main([root, "t", "--check", f"{PY} -c pass", "--max-steps", "0"], model=ScriptedModel([])), 2)
        self.assertEqual(main([root, "t", "--check", f"{PY} -c pass", "--max-repairs", "-1"], model=ScriptedModel([])), 2)

    def test_edit_after_passing_check_invalidates_verified(self):
        # SPEC-012: an edit after a passing run_check clears verification until a new run_check exits 0.
        root = make_repo()
        check = [PY, "-c", "import sys; sys.exit(0 if 'good' in open('notes.txt').read() else 1)"]
        edit_good = ("edit_file", {"path": "notes.txt", "old": "original", "new": "good"})
        edit_bad = ("edit_file", {"path": "notes.txt", "old": "good", "new": "bad"})
        steps = [call("submit_plan", "p", plan="Make notes.txt good."),
                 call("read_file", "r", path="notes.txt"),
                 call("edit_file", "e1", **edit_good[1]),
                 call("run_check", "c1"),
                 call("edit_file", "e2", **edit_bad[1]),
                 text("All checks pass, verified.")]
        report = Agent(Workspace(root, check), ScriptedModel(steps), log=lambda *_: None).run("make it good")
        self.assertEqual(report.status, "not verified")
        self.assertTrue(report.checks[0].passed is True)
        # A new run_check that exits 0 after the final edit restores verified.
        steps = [call("submit_plan", "p", plan="Make notes.txt good."),
                 call("read_file", "r", path="notes.txt"),
                 call("edit_file", "e1", **edit_good[1]),
                 call("run_check", "c1"),
                 call("edit_file", "e2", **edit_bad[1]),
                 call("run_check", "c2"),
                 call("edit_file", "e3", path="notes.txt", old="bad", new="good"),
                 call("run_check", "c3"),
                 text("Done.")]
        root = make_repo()
        report = Agent(Workspace(root, check), ScriptedModel(steps), log=lambda *_: None).run("make it good")
        self.assertEqual(report.status, "verified")

    def test_end_to_end_fixes_divide_and_is_verified(self):
        # Runs only on the assignment's starter (starter_app/calc.py), not on any other clone in examples/.
        if not os.path.isfile(os.path.join(STARTER, "starter_app", "calc.py")):
            self.skipTest("assignment starter (examples/starter-app/starter_app/calc.py) is not present")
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
            call("read_file", "r2", path="tests/test_calc.py"),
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

    def test_end_to_end_second_task_average_empty(self):
        # SPEC-019: a second starter task (average([]) raises ValueError) completes verified, only expected files changed.
        if not os.path.isfile(os.path.join(STARTER, "starter_app", "calc.py")):
            self.skipTest("assignment starter (examples/starter-app/starter_app/calc.py) is not present")
        import tempfile
        clone = os.path.join(tempfile.mkdtemp(prefix="pw-e2e-"), "starter")
        git(os.path.dirname(clone), "clone", "-q", os.path.realpath(STARTER), clone)
        check = [PY, "-m", "unittest", "discover", "-s", "tests", "-q"]
        model = ScriptedModel([
            call("submit_plan", "p", plan="Make average([]) raise ValueError; add a test."),
            call("read_file", "r", path="starter_app/calc.py"),
            call("edit_file", "e1", path="starter_app/calc.py", old="def average(values):\n    return sum(values) / len(values)",
                 new="def average(values):\n    if not values:\n        raise ValueError(\"cannot average an empty list\")\n"
                     "    return sum(values) / len(values)"),
            call("read_file", "r2", path="tests/test_calc.py"),
            call("edit_file", "e2", path="tests/test_calc.py", old='if __name__ == "__main__":',
                 new="class AverageEmptyTests(unittest.TestCase):\n    def test_average_empty_raises(self):\n"
                     "        with self.assertRaises(ValueError):\n            average([])\n\n\n"
                     'if __name__ == "__main__":'),
            call("run_check", "c"),
            text("Made average([]) raise ValueError and added a test."),
        ])
        report = Agent(Workspace(clone, check), model, log=lambda *_: None).run("average of an empty list must raise ValueError")
        self.assertEqual(report.status, "verified")
        self.assertEqual(report.files_changed, ["starter_app/calc.py", "tests/test_calc.py"])
        self.assertTrue(report.checks[-1].passed)

    def test_planner_model_used_before_submit_plan_and_coder_after(self):
        root = make_repo()
        planner = ScriptedModel([
            call("read_file", "r1", path="notes.txt"),
            call("submit_plan", "p1", plan="update notes"),
        ])
        coder = ScriptedModel([
            call("edit_file", "e1", path="notes.txt", old="original", new="updated"),
            call("run_check", "c1"),
            text("Updated notes."),
        ])
        report = Agent(Workspace(root, [PY, "-c", "pass"]), coder, planner_model=planner, log=lambda *_: None).run("update notes")
        self.assertEqual(report.status, "verified")
        self.assertEqual(planner.turns, [])
        self.assertEqual(coder.turns, [])

    def test_steer_resumes_unverified_run_with_granted_permissions(self):
        root = make_repo()
        check = [PY, "-c", "import sys; sys.exit(0 if open('notes.txt').read().strip() == 'fixed' else 1)"]
        ws = Workspace(root, check, preexisting_dirty={"notes.txt"})
        model = ScriptedModel([
            call("submit_plan", "p", plan="edit notes"),
            call("read_file", "r", path="notes.txt"),
            call("edit_file", "e1", path="notes.txt", old="original", new="fixed"),  # refused: dirty!
            text("Could not edit dirty file."),
            # After human steers with allow_dirty permission:
            call("edit_file", "e2", path="notes.txt", old="original", new="fixed"),
            call("run_check", "c1"),
            text("Edited notes after human granted allow_dirty."),
        ])
        agent = Agent(ws, model, log=lambda *_: None)
        first = agent.run("change notes to fixed")
        self.assertEqual(first.status, "no changes")
        with self.assertRaises(ValueError):
            agent.steer("fix it", grant_permissions=["bogus_perm"])
        second = agent.steer("You may overwrite notes.txt now", grant_permissions=["allow_dirty", "extra_repairs"])
        self.assertEqual(second.status, "verified")
        self.assertEqual(second.files_changed, ["notes.txt"])

    def test_hitl_checkpoint_pause_and_resume_from_snapshot(self):
        root = make_repo()
        check = [PY, "-c", "import sys; sys.exit(0 if open('notes.txt').read().strip() == 'done' else 1)"]
        saved = []
        ws1 = Workspace(root, check, preexisting_dirty={"notes.txt"})
        m1 = ScriptedModel([
            call("read_file", "r1", path="notes.txt"),
            call("submit_plan", "p1", plan="update notes to done"),
        ])
        agent1 = Agent(ws1, m1, log=lambda *_: None, hitl=True, on_checkpoint=lambda s: saved.append(s))
        r1 = agent1.run("update notes")
        # 1) Paused on plan approval before any edit
        self.assertEqual(r1.status, "awaiting approval")
        self.assertEqual(agent1.pending_interrupt["kind"], "plan_approval")
        self.assertTrue(saved)

        # 2) Restore from disk-compatible snapshot into a brand-new Agent without re-running prior steps
        ws2 = Workspace(root, check, preexisting_dirty={"notes.txt"})
        m2 = ScriptedModel([
            call("edit_file", "e1", path="notes.txt", old="original", new="done"),  # triggers allow_dirty interrupt!
            call("edit_file", "e2", path="notes.txt", old="original", new="done"),  # runs after allow_dirty granted
            call("run_check", "c1"),
            text("Completed after HITL approvals."),
        ])
        agent2 = Agent.from_checkpoint(ws2, m2, saved[-1], log=lambda *_: None, on_checkpoint=lambda s: saved.append(s))
        r2 = agent2.resume(approved=True)
        self.assertEqual(r2.status, "awaiting approval")
        self.assertEqual(agent2.pending_interrupt["permission"], "allow_dirty")

        # 3) Grant allow_dirty and resume from exact checkpoint -> verified!
        r3 = agent2.resume(approved=True, grant_permissions=["allow_dirty"])
        self.assertEqual(r3.status, "verified")
        self.assertEqual(r3.files_changed, ["notes.txt"])

    def test_different_feature_task_is_verified_without_starter_app(self):
        # R16: the agent must not depend on the divide example; a different feature in other files works too.
        root = make_repo()
        with open(os.path.join(root, "text_utils.py"), "w") as f:
            f.write("def title_case(s):\n    return s.title()\n")
        os.mkdir(os.path.join(root, "tests"))
        with open(os.path.join(root, "tests", "test_text_utils.py"), "w") as f:
            f.write("import unittest\n\nfrom text_utils import title_case\n\n\n"
                    "class TitleCaseTests(unittest.TestCase):\n"
                    "    def test_title_case(self):\n"
                    "        self.assertEqual(title_case('hello world'), 'Hello World')\n")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "add text utils")
        check = [PY, "-m", "unittest", "discover", "-s", "tests", "-q"]
        model = ScriptedModel([
            call("submit_plan", "p", plan="Add slugify() to text_utils.py and cover it with a test."),
            call("read_file", "r", path="text_utils.py"),
            call("edit_file", "e1", path="text_utils.py", old="def title_case(s):\n    return s.title()\n",
                 new="def title_case(s):\n    return s.title()\n\n\n"
                     "def slugify(s):\n    return '-'.join(s.lower().split())\n"),
            call("write_file", "w", path="tests/test_slugify.py",
                 content="import unittest\n\nfrom text_utils import slugify\n\n\n"
                         "class SlugifyTests(unittest.TestCase):\n"
                         "    def test_slugify(self):\n"
                         "        self.assertEqual(slugify('Hello  Big World'), 'hello-big-world')\n\n\n"
                         "if __name__ == '__main__':\n    unittest.main()\n"),
            call("run_check", "c"),
            text("Added slugify() and a test."),
        ])
        report = Agent(Workspace(root, check), model, log=lambda *_: None).run("add a slugify() helper")
        self.assertEqual(report.status, "verified")
        self.assertEqual(report.files_changed, ["tests/test_slugify.py", "text_utils.py"])
        self.assertTrue(report.checks[-1].passed)

    def test_tool_errors_recover_cleanly(self):
        # SPEC-009: misuse returns is_error=True to the model instead of raising out of the loop.
        root = make_repo()
        with open(os.path.join(root, "latin.txt"), "wb") as f:
            f.write(b"caf\xe9 au lait\nduplicate\nduplicate\n")
        with open(os.path.join(root, "notes.txt"), "w") as f:
            f.write("original\n")
        agent = Agent(Workspace(root, [PY, "-c", "pass"]), ScriptedModel([]), log=lambda *_: None)
        agent._dispatch("submit_plan", {"plan": "Edit the notes."})
        agent._dispatch("read_file", {"path": "latin.txt"})
        agent._dispatch("read_file", {"path": "notes.txt"})
        cases = [
            ("edit_file", {"path": "latin.txt", "old": "au", "new": "x"}),        # non-UTF-8 file
            ("edit_file", {"path": "notes.txt", "old": "missing", "new": "x"}),   # no match
            ("edit_file", {"path": "latin.txt", "old": "duplicate", "new": "x"}),  # two matches
            ("edit_file", {"path": "notes.txt"}),                                  # missing keys
            ("write_file", {"path": "new.txt"}),                                   # missing content
            ("read_file", {"path": "nope.txt"}),                                   # missing file
            ("search", {"text": ""}),                                              # empty search
            ("no_such_tool", {}),                                                  # unknown tool
        ]
        for name, args in cases:
            with self.subTest(name=name, args=args):
                msg, is_error = agent._dispatch(name, args)
                self.assertTrue(is_error)
                self.assertTrue(msg.startswith("ERROR"), msg)
        with open(os.path.join(root, "notes.txt")) as f:
            self.assertEqual(f.read(), "original\n")
        self.assertFalse(os.path.exists(os.path.join(root, "new.txt")))


if __name__ == "__main__":
    unittest.main()
