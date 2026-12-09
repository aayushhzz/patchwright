# SPEC-003: Check output secrets are redacted

status: done
source: Assignment 5: do not expose secrets in logs, source code or the submission
test: tests/test_requirements.py::test_run_check_redacts_secrets
run: PYTHONPATH=src:tests python3 -m unittest test_requirements.RequirementTests.test_run_check_redacts_secrets
red_when_created: yes (exit 1)

## Behavior
Secrets printed by the check command are replaced with [REDACTED] before they reach the report or log.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
