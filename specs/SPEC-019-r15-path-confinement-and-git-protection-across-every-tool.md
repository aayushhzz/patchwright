# SPEC-019: R15 path confinement and git protection across every tool

status: open
source: Assignment 5: operate only inside the target repository; reject symlink escapes and .git writes
test: tests/test_workspace.py::WorkspaceTests.test_confinement_across_all_tools_and_git_dir
run: PYTHONPATH=src:tests python3 -m unittest test_workspace.WorkspaceTests.test_confinement_across_all_tools_and_git_dir
red_when_created: yes (exit 1)

## Behavior
read_file, write_file, edit_file, search, and list_files all reject or skip paths and symlinks escaping self.root, and .git is never writable regardless of case.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
