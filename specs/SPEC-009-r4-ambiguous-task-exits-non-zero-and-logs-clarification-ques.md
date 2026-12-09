# SPEC-009: R4 ambiguous task exits non-zero and logs clarification question

status: open
source: Assignment 3.B: if a task is ambiguous, state assumptions or ask for clarification
test: tests/test_cli.py::CliTests.test_ambiguous_task_exits_nonzero_and_logs_question
run: PYTHONPATH=src:tests python3 -m unittest test_cli.CliTests.test_ambiguous_task_exits_nonzero_and_logs_question
red_when_created: yes (exit 1)

## Behavior
Calling ask_clarification stops the run before any edit, sets status to needs clarification, writes the question to report and log, and exits non-zero.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
