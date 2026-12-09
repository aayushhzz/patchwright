# SPEC-022: R17 submission artifacts exist: sample execution log, limitation note, separate starter-repo patch

status: done
source: Assignment 7: What to submit
test: tests/test_deliverables.py
run: PYTHONPATH=src:tests python3 -m unittest test_deliverables -q
red_when_created: yes (exit 1)

## Behavior
The submission contains a sample execution log, a limitation note with a failure and an improvement, and a starter-repo patch kept apart from agent code

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
