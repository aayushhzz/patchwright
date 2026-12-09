import os
import sys
import tempfile
import unittest

from helpers import make_repo
from patchwright.cli import detect_check, main
from patchwright.model import ScriptedModel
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

    def test_detect_check_all_backends_and_override(self):
        def repo(files):
            root = make_repo()
            for rel, text in files.items():
                mode, enc = ("wb", None) if isinstance(text, bytes) else ("w", "utf-8")
                with open(os.path.join(root, rel), mode, encoding=enc) as f:
                    f.write(text)
            return root

        self.assertEqual(detect_check(repo({"package.json": '{"scripts": {"test": "jest"}}'})),
                         ["npm", "test", "--silent"])
        for name, text in [("pytest.ini", "[pytest]\n"), ("setup.cfg", "[tool:pytest]\n"),
                           ("tox.ini", "[pytest]\n"), ("pyproject.toml", "[tool.pytest.ini_options]\n")]:
            self.assertIn("pytest", detect_check(repo({name: text})), name)
        root = make_repo()
        os.makedirs(os.path.join(root, "tests"), exist_ok=True)
        self.assertEqual(detect_check(root), [PY, "-m", "unittest", "discover", "-s", "tests", "-q"])
        # malformed configs must not crash detection
        self.assertIsNone(detect_check(repo({"package.json": "{not json"})))
        self.assertIsNone(detect_check(repo({"pyproject.toml": b"\xff\xfe garbage"})))
        self.assertIsNone(detect_check(repo({"setup.cfg": b"\xff\xfe garbage"})))
        # an explicit --check overrides detection
        log = os.path.join(tempfile.mkdtemp(), "run.log")
        main([repo({"package.json": '{"scripts": {"test": "jest"}}'}), "say nothing",
              "--check", f"{PY} -c pass", "--log", log],
             model=ScriptedModel([[{"type": "text", "text": "Nothing to change."}]]))
        with open(log, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(f"{PY} -c pass", text)
        self.assertNotIn("npm", text)


if __name__ == "__main__":
    unittest.main()
