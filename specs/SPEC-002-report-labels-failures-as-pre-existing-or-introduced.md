# SPEC-002: Report labels failures as pre-existing or introduced

status: done
source: Assignment 3.D: distinguish failures that existed beforehand from failures introduced by the change
test: tests/test_cli.py::test_report_labels_failures
run: PYTHONPATH=src:tests python3 -m unittest test_cli.CliTests.test_report_labels_failures
red_when_created: yes (exit 1)

## Behavior
Each failing check in the report says whether the baseline already failed or the run introduced the failure.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
