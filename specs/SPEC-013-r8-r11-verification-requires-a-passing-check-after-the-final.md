# SPEC-013: R8 R11 verification requires a passing check after the final edit

status: open
source: Assignment 3.D and 5: run checks after changes; claim verified only with captured passing evidence
test: tests/test_agent.py::AgentTests.test_edit_after_passing_check_invalidates_verified
run: PYTHONPATH=src:tests python3 -m unittest test_agent.AgentTests.test_edit_after_passing_check_invalidates_verified
red_when_created: yes (exit 1)

## Behavior
Any edit after a passing run_check clears verification until a new run_check exits 0; CLI exits 0 if and only if status is verified regardless of model text.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
