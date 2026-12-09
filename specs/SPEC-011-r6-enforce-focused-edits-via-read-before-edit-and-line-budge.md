# SPEC-011: R6 enforce focused edits via read-before-edit and line budget

status: open
source: Assignment 3.C: make focused, minimal edits relevant to the task
test: tests/test_agent.py::AgentTests.test_focused_edit_guards
run: PYTHONPATH=src:tests python3 -m unittest test_agent.AgentTests.test_focused_edit_guards
red_when_created: yes (exit 1)

## Behavior
Editing or overwriting an unread existing file is refused and edits exceeding MAX_DIFF_LINES (1000) are refused and stop the run.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
