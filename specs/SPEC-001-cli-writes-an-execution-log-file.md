# SPEC-001: CLI writes an execution log file

status: done
source: Assignment 3.E and 7: a sample execution log showing task, plan, tool actions, test output and summary
test: tests/test_cli.py::test_log_file_records_steps
run: PYTHONPATH=src:tests python3 -m unittest test_cli.CliTests.test_log_file_records_steps
red_when_created: yes (exit 1)

## Behavior
patchwright --log FILE writes the baseline, model and tool steps and the final report to FILE.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
