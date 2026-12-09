# SPEC-004: Detect pytest from project configuration

status: done
source: Assignment 3.A: identify the likely language and test command
test: tests/test_requirements.py::test_detect_check_prefers_pytest_when_configured
run: PYTHONPATH=src:tests python3 -m unittest test_requirements.RequirementTests.test_detect_check_prefers_pytest_when_configured
red_when_created: yes (exit 1)

## Behavior
A project configured for pytest gets the pytest check command instead of unittest.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
