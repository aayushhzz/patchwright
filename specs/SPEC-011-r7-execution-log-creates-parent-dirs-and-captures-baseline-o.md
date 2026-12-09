# SPEC-011: R7 execution log creates parent dirs and captures baseline output

status: open
source: Assignment 3.C and 3.E: readable execution log showing task, plan, tool actions, test output, and summary
test: tests/test_cli.py::CliTests.test_log_creates_parent_dirs_and_records_baseline_output
run: PYTHONPATH=src:tests python3 -m unittest test_cli.CliTests.test_log_creates_parent_dirs_and_records_baseline_output
red_when_created: yes (exit 1)

## Behavior
patchwright --log DIR/run.log creates missing parent directories, logs baseline check output, and prevents the agent from editing the log file if placed inside the repo.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
