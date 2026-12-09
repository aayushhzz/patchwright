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

    def test_report_labels_failures(self):
        out = render(RunReport("t", CheckResult("c", 1, ""), [], [CheckResult("c", 1, "")],
                               "not verified", "repair limit", "", 0))
        self.assertIn("pre-existing", out)
        out = render(RunReport("t", CheckResult("c", 0, ""), ["a.py"], [CheckResult("c", 1, "")],
                               "not verified", "step limit", "", 0))
        self.assertIn("introduced by this run", out)


if __name__ == "__main__":
    unittest.main()
