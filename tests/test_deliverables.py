import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_LOG = ROOT / "docs" / "sample-execution.log"
STARTER_PATCH = ROOT / "docs" / "starter-app-divide.patch"
ARCH_DOC = ROOT / "docs" / "ARCHITECTURE.md"
STARTER = ROOT / "examples" / "starter-app"

SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9_]{16,})")


class DeliverableTests(unittest.TestCase):
    def test_sample_execution_log_exists_and_shows_full_verified_run(self):
        self.assertTrue(SAMPLE_LOG.is_file(), "docs/sample-execution.log is missing")
        text = SAMPLE_LOG.read_text(encoding="utf-8")
        for marker in ("[baseline]", "[plan]", "[tool]", "## Patchwright run", "Status: **verified**"):
            self.assertIn(marker, text)
        self.assertIsNone(SECRET_RE.search(text), "sample log must not contain secrets")

    def test_limitation_and_improvement_note_exists(self):
        self.assertTrue(ARCH_DOC.is_file())
        text = ARCH_DOC.read_text(encoding="utf-8").lower()
        self.assertIn("limitation", text)
        self.assertIn("failure", text)
        self.assertIn("improvement", text)

    def test_starter_repo_patch_is_separate_and_applies_cleanly(self):
        self.assertTrue(STARTER_PATCH.is_file(), "docs/starter-app-divide.patch is missing")
        patch = STARTER_PATCH.read_text(encoding="utf-8")
        self.assertIn("starter_app/calc.py", patch)
        self.assertIn("tests/test_calc.py", patch)
        self.assertNotIn("src/patchwright/", patch, "starter patch must stay separate from agent code")
        if not (STARTER / ".git").exists():
            self.skipTest("examples/starter-app is not present")
        tmp = Path(tempfile.mkdtemp(prefix="pw-patch-check-"))
        try:
            clone = tmp / "starter-app"
            subprocess.run(["git", "clone", "-q", str(STARTER), str(clone)], check=True)
            r = subprocess.run(
                ["git", "-C", str(clone), "apply", "--check", str(STARTER_PATCH)],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, f"patch failed to apply cleanly: {r.stderr}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
