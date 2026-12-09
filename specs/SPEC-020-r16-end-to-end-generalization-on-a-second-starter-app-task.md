# SPEC-020: R16 end-to-end generalization on a second starter-app task

status: open
source: Assignment 2: runs on starter repo without hard-coding the divide example
test: tests/test_agent.py::AgentTests.test_end_to_end_second_task_average_empty
run: PYTHONPATH=src:tests python3 -m unittest test_agent.AgentTests.test_end_to_end_second_task_average_empty
red_when_created: yes (exit 1)

## Behavior
Running the agent on a fresh clone of examples/starter-app for a second task (average([]) raising ValueError with a test) completes verified with only expected files changed.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
