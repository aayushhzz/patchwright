# SPEC-022: OPT-2 local Orchestration UI queue live log honest status and compare

status: open
source: docs/spec/mini-coding-agent.md Section 12
test: tests/test_ui.py::ServerTests.test_ui_contract_queue_live_log_and_compare
run: PYTHONPATH=src:tests python3 -m unittest test_ui.ServerTests.test_ui_contract_queue_live_log_and_compare
red_when_created: yes (exit 1)

## Behavior
Stdlib-only 127.0.0.1 server starts Agent runs, rejects concurrent runs on the same repo (HTTP 409), streams live logs, compares two finished runs side by side, and never fabricates verified status.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
