# SPEC-005: R1 inspect repository files without hard-coded paths

status: open
source: Assignment 3.A: inspect repository structure, source files, tests, README, and instructions
test: tests/test_workspace.py::WorkspaceTests.test_inspect_lists_searches_and_reads_repo
run: PYTHONPATH=src:tests python3 -m unittest test_workspace.WorkspaceTests.test_inspect_lists_searches_and_reads_repo
red_when_created: yes (exit 1)

## Behavior
list_files, search, and read_file discover repo structure, README, tests, and instructions dynamically while skipping VCS/cache dirs and capping output size.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
