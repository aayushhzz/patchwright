# SPEC-008: R3 refuse all edits before submit_plan succeeds

status: open
source: Assignment 3.B: produce a short plan before making edits
test: tests/test_agent.py::AgentTests.test_plan_required_before_edit_or_write
run: PYTHONPATH=src:tests python3 -m unittest test_agent.AgentTests.test_plan_required_before_edit_or_write
red_when_created: yes (exit 1)

## Behavior
Both edit_file and write_file return is_error=True and leave files untouched until submit_plan succeeds with a non-empty plan.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
