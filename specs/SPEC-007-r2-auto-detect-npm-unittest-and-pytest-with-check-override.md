# SPEC-007: R2 auto-detect npm unittest and pytest with check override

status: open
source: Assignment 3.A: identify language and test command; allow explicit override
test: tests/test_requirements.py::RequirementTests.test_detect_check_all_backends_and_override
run: PYTHONPATH=src:tests python3 -m unittest test_requirements.RequirementTests.test_detect_check_all_backends_and_override
red_when_created: yes (exit 1)

## Behavior
detect_check detects npm, pytest (pytest.ini/pyproject.toml/setup.cfg/tox.ini), and unittest using sys.executable without crashing on malformed configs, and --check overrides detection.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
