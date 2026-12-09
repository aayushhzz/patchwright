# SPEC-010: R5 tool errors return is_error without crashing the loop

status: open
source: Assignment 3.C and 4: explicit tools return captured results and recoverable errors
test: tests/test_agent.py::AgentTests.test_tool_errors_recover_cleanly
run: PYTHONPATH=src:tests python3 -m unittest test_agent.AgentTests.test_tool_errors_recover_cleanly
red_when_created: yes (exit 1)

## Behavior
All required tools return is_error=True on misuse including non-UTF-8 files in edit_file, missing or duplicate matches, malformed inputs, and unknown tools without crashing.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
