# SPEC-021: OPT-2 local Orchestration UI queue live log honest status and compare

status: done
source: docs/spec/mini-coding-agent.md Section 12
test: tests/test_ui.py::ServerTests.test_ui_contract_queue_live_log_and_compare
run: PYTHONPATH=src:tests python3 -m unittest test_ui.ServerTests.test_ui_contract_queue_live_log_and_compare
red_when_created: yes (exit 1)

## Behavior
Stdlib-only 127.0.0.1 Swarm-style Orchestration UI (light & dark themes) with a split-pane Overview (goal banner, 1-6 outcome-grouped thread cards from structured plan.json, and live roster/run queue) and Event Board (live structured feed from captured execution logs, optional screenshot timeline for visual tasks, and side-by-side compare). Starts Agent runs, rejects concurrent runs on the same repo (HTTP 409), derives status/blockers/asks strictly from captured logs, and never fabricates verified status.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
- [ ] Overview renders goal banner, outcome-grouped thread cards from plan.json, and live roster/queue with honest state pills
- [ ] Concurrent run on the same repo path returns HTTP 409
- [ ] Live Event Board polls updates within 5s, renders optional flagged screenshots (`Screenshot: <path> | <caption <=10 words>`), and never shows `verified` unless present in captured check results
- [ ] Compare view displays two selected runs side by side (goal, status, files changed, checks, stop reason)
