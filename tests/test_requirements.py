import os
import sys
import tempfile
import unittest

from helpers import make_repo
from patchwright.cli import detect_check
from patchwright.workspace import Workspace

PY = sys.executable


class RequirementTests(unittest.TestCase):
    def test_run_check_redacts_secrets(self):
        root = make_repo()
        ws = Workspace(root, [PY, "-c", "print('key sk-live-abcdefgh12345678 api_key=hunter2')"])
        res = ws.run_check()
        self.assertNotIn("sk-live-abcdefgh12345678", res.output)
        self.assertNotIn("hunter2", res.output)
        self.assertIn("[REDACTED]", res.output)

    def test_detect_check_prefers_pytest_when_configured(self):
        root = tempfile.mkdtemp()
        os.mkdir(os.path.join(root, "tests"))
        with open(os.path.join(root, "pyproject.toml"), "w") as f:
            f.write("[tool.pytest.ini_options]\ntestpaths = ['tests']\n")
        self.assertEqual(detect_check(root), ["python3", "-m", "pytest", "-q"])


if __name__ == "__main__":
    unittest.main()
