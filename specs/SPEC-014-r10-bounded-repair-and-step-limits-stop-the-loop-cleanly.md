# SPEC-014: R10 bounded repair and step limits stop the loop cleanly

status: done
source: Assignment 3.D: repair failures within a fixed bound and stop cleanly
test: tests/test_agent.py::AgentTests.test_bounds_stop_loop_and_validate_limits
run: PYTHONPATH=src:tests python3 -m unittest test_agent.AgentTests.test_bounds_stop_loop_and_validate_limits
red_when_created: yes (exit 1)

## Behavior
max_repairs counts failed check-after-edit repair cycles without double-counting duplicate run_check calls, max_steps caps turns, invalid limits exit 2, and hitting either bound reports not verified.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
