# SPEC-017: R14 hardened secret redaction across check output and logs

status: done
source: Assignment 5: do not expose secrets in logs, source code, or submission
test: tests/test_requirements.py::RequirementTests.test_redaction_covers_env_vars_json_bearer_and_logs
run: PYTHONPATH=src:tests python3 -m unittest test_requirements.RequirementTests.test_redaction_covers_env_vars_json_bearer_and_logs
red_when_created: yes (exit 1)

## Behavior
redact() redacts prefixed env vars, JSON keys, Bearer and provider tokens, and private keys before truncation, and redacts secrets in execution logs as well as check output.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
