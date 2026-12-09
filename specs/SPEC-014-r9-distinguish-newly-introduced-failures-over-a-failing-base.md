# SPEC-014: R9 distinguish newly introduced failures over a failing baseline

status: open
source: Assignment 3.D: distinguish pre-existing failures from failures introduced by the change
test: tests/test_cli.py::CliTests.test_failure_label_detects_new_failure_over_failing_baseline
run: PYTHONPATH=src:tests python3 -m unittest test_cli.CliTests.test_failure_label_detects_new_failure_over_failing_baseline
red_when_created: yes (exit 1)

## Behavior
When baseline failed, a post-edit failure with a different exit code or changed failure output is flagged as introduced or changed rather than blindly labeled pre-existing.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
