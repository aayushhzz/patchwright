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

    def test_redaction_covers_env_vars_json_bearer_and_logs(self):
        # SPEC-017 (R14): prefixed env vars, JSON keys, Bearer and provider tokens, private keys,
        # redaction before truncation, and redaction of execution logs as well as check output.
        from patchwright.workspace import redact
        samples = [
            "OPENAI_API_KEY=envsecretvalue1",
            "DB_PASSWORD=envsecretvalue2",
            '{"api_key": "jsonsecretvalue1"}',
            '{"password":"jsonsecretvalue2"}',
            "Authorization: Bearer bearersecretvalue1",
            "token ghp_abcdefghijklmnopqrstuvwxyz0123456789",
            "sk-live-abcdefgh12345678",
            "-----BEGIN RSA PRIVATE KEY-----\nprivkeysecretvalue1\n-----END RSA PRIVATE KEY-----",
        ]
        secrets = ["envsecretvalue1", "envsecretvalue2", "jsonsecretvalue1", "jsonsecretvalue2",
                   "bearersecretvalue1", "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
                   "sk-live-abcdefgh12345678", "privkeysecretvalue1"]
        for text in samples:
            out = redact(text)
            self.assertIn("[REDACTED]", out, text)
            for s in secrets:
                self.assertNotIn(s, out, text)

        # Redaction happens before the output tail is kept: a secret cut by the window must not leak.
        root = make_repo()
        script = os.path.join(tempfile.mkdtemp(prefix="pw-script-"), "print_secret.py")
        code = ("import sys\n"
                "sys.stdout.write('A' * 10 + ' password=hunter2supersecret ' + 'B' * 3983)\n")
        with open(script, "w") as f:
            f.write(code)
        res = Workspace(root, [PY, script]).run_check()
        self.assertNotIn("supersecret", res.output)
        self.assertNotIn("unter2", res.output)

        # Execution log file and console: model text and check output are both redacted.
        logdir = tempfile.mkdtemp(prefix="pw-log-")
        check_script = os.path.join(logdir, "check.py")
        with open(check_script, "w") as f:
            f.write("print('baseline DB_PASSWORD=baselinesecret1 ghp_abcdefghijklmnopqrstuvwxyz0123456789')\n")
        log = os.path.join(logdir, "run.log")
        model = ScriptedModel([[{"type": "text", "text": "I set OPENAI_API_KEY=modelsecret1 and finished."}]])
        main([root, "say nothing", "--check", f"{PY} {check_script}", "--log", log], model=model)
        with open(log, encoding="utf-8") as f:
            logged = f.read()
        self.assertIn("[REDACTED]", logged)
        for s in ["baselinesecret1", "modelsecret1", "ghp_abcdefghijklmnopqrstuvwxyz0123456789"]:
            self.assertNotIn(s, logged)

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
