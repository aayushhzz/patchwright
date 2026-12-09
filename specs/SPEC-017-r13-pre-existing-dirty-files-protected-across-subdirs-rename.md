# SPEC-017: R13 pre-existing dirty files protected across subdirs renames and case

status: open
source: Assignment 5: preserve uncommitted user changes
test: tests/test_workspace.py::WorkspaceTests.test_dirty_protection_subdir_rename_and_case
run: PYTHONPATH=src:tests python3 -m unittest test_workspace.WorkspaceTests.test_dirty_protection_subdir_rename_and_case
red_when_created: yes (exit 1)

## Behavior
Files modified, untracked, or renamed before the run cannot be overwritten via edit_file or write_file, even in a Git repo subdirectory or on case-insensitive filesystems.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
