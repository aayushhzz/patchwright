import os
import sys
import tempfile
import unittest

from helpers import make_repo, git
from patchwright.workspace import MAX_READ_CHARS, ToolError, Workspace, dirty_paths


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.root = make_repo()
        self.ws = Workspace(self.root, [sys.executable, "-c", "pass"])

    def test_resolve_rejects_path_escape(self):
        for bad in ["../outside.txt", "/etc/passwd", ""]:
            with self.assertRaises(ToolError):
                self.ws.resolve(bad)

    def test_resolve_rejects_symlink_escape(self):
        outside = tempfile.mkdtemp()
        os.symlink(outside, os.path.join(self.root, "link"))
        with self.assertRaises(ToolError):
            self.ws.resolve("link/x.txt")

    def test_timed_out_check_keeps_partial_output(self):
        # SPEC-015 (R12): a timed-out check reports exit 124 and keeps the output it printed before the timeout.
        from unittest import mock
        import patchwright.workspace as workspace
        ws = Workspace(self.root, [sys.executable, "-c",
                                   "import time, sys; print('partial line', flush=True); time.sleep(30)"])
        with mock.patch.object(workspace, "CHECK_TIMEOUT_S", 1):
            res = ws.run_check()
        self.assertEqual(res.exit_code, 124)
        self.assertIn("partial line", res.output)
        self.assertIn("timed out after 1s", res.output)

    def test_edit_requires_unique_match(self):
        with open(os.path.join(self.root, "dup.txt"), "w") as f:
            f.write("a a")
        with self.assertRaises(ToolError):
            self.ws.edit_file("dup.txt", "a", "b")
        self.assertIn("edited", self.ws.edit_file("dup.txt", "a a", "b"))

    def test_refuses_preexisting_dirty_file(self):
        ws = Workspace(self.root, [sys.executable, "-c", "pass"], preexisting_dirty={"notes.txt"})
        with self.assertRaises(ToolError):
            ws.write_file("notes.txt", "overwrite")

    def test_dirty_protection_subdir_rename_and_case(self):
        # SPEC-016 (R13): files modified, untracked or renamed before the run are refused by
        # write_file and edit_file, including files in subdirectories and case-variant names.
        from unittest import mock
        import patchwright.workspace as workspace
        os.makedirs(os.path.join(self.root, "sub"))
        with open(os.path.join(self.root, "sub", "a.txt"), "w") as f:
            f.write("one\n")
        with open(os.path.join(self.root, "sub", "b.txt"), "w") as f:
            f.write("two\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "subdir")
        with open(os.path.join(self.root, "sub", "a.txt"), "w") as f:      # modified in a subdir
            f.write("mine\n")
        with open(os.path.join(self.root, "sub", "new.txt"), "w") as f:   # untracked in a subdir
            f.write("new\n")
        git(self.root, "mv", "sub/b.txt", "sub/renamed.txt")               # renamed in a subdir
        with open(os.path.join(self.root, "notes.txt"), "w") as f:        # modified at the root
            f.write("local edit\n")
        ws = Workspace(self.root, [sys.executable, "-c", "pass"], preexisting_dirty=dirty_paths(self.root))
        for path in ["sub/a.txt", "sub/new.txt", "sub/renamed.txt", "sub/b.txt", "notes.txt", "NOTES.txt"]:
            with self.assertRaises(ToolError, msg=path):
                ws.write_file(path, "overwrite")
        with self.assertRaises(ToolError):
            ws.edit_file("sub/renamed.txt", "two", "x")
        with self.assertRaises(ToolError):
            ws.edit_file("Sub/A.txt", "mine", "x")
        # an untouched committed file is still writable
        with open(os.path.join(self.root, "sub", "clean.txt"), "w") as f:
            f.write("clean\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "clean")
        self.assertIn("wrote", ws.write_file("sub/fresh.txt", "ok"))

    def test_dirty_paths_reports_modified_and_untracked(self):
        with open(os.path.join(self.root, "notes.txt"), "w") as f:
            f.write("changed\n")
        with open(os.path.join(self.root, "new.txt"), "w") as f:
            f.write("new\n")
        self.assertEqual(dirty_paths(self.root), {"notes.txt", "new.txt"})

    def test_dirty_paths_raises_outside_git(self):
        with self.assertRaises(RuntimeError):
            dirty_paths(tempfile.mkdtemp())

    def test_run_check_captures_exit_code(self):
        ws = Workspace(self.root, [sys.executable, "-c", "import sys; print('boom'); sys.exit(3)"])
        res = ws.run_check()
        self.assertEqual(res.exit_code, 3)
        self.assertIn("boom", res.output)
        self.assertFalse(res.passed)

    def test_inspect_lists_searches_and_reads_repo(self):
        def write(rel, text):
            full = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text)
        write("README.md", "# Demo\nRun the tests with pytest\n")
        write("AGENTS.md", "Keep edits small\n")
        write("tests/test_app.py", "def test_app():\n    pass\n")
        write("node_modules/pkg/index.js", "module.exports = 1\n")
        write("big.txt", "x" * (MAX_READ_CHARS + 100))
        listing = self.ws.list_files()
        self.assertIn("README.md", listing)
        self.assertIn("tests/test_app.py", listing)
        self.assertNotIn("node_modules", listing)
        self.assertIn("README.md", self.ws.search("pytest"))
        self.assertIn("Run the tests with pytest", self.ws.read_file("README.md"))
        self.assertIn("Keep edits small", self.ws.read_file("AGENTS.md"))
        big = self.ws.read_file("big.txt")
        self.assertTrue(big.endswith("... truncated"))
        self.assertLess(len(big), MAX_READ_CHARS + 50)


if __name__ == "__main__":
    unittest.main()
