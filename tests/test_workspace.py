import os
import sys
import tempfile
import unittest

from helpers import make_repo, git
from patchwright.workspace import ToolError, Workspace, dirty_paths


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


if __name__ == "__main__":
    unittest.main()
