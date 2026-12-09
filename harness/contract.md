# Contract

goal: Develop and maintain Patchwright features and bugfixes safely on feature branches and git worktrees.
output: Tested code and doc changes on a feature branch with all gates green.

scope:
- src/**
- tests/**
- docs/**
- pyproject.toml
- README.md
- AGENTS.md
- harness/PROGRESS.md
- harness/HARNESS-LOG.md
- harness/PROPOSALS.md

never:
- examples/starter-app/**
- .env
- .env.*
- harness/walls.json
- harness/hooks/**
- .claude/settings.json
- harness/IMPROVE.md
- harness/traces/**
- harness/status.json

done_when:
- [ ] Task-specific unit test added or updated (fails before change, passes after)
- [ ] Bytecode compilation passes (test: python3 -m compileall -q src tests)
- [ ] Full suite green (test: harness/checks.sh)

Each task-specific test above must fail before the change and pass after it (`harness/checks.sh` must already pass before starting).

tools:
- harness/checks.sh (runs unit tests and compile check; exits nonzero with tail on failure)
- PYTHONPATH=src:tests python3 -m unittest discover -s tests -q (targeted or full offline test suite)
- python3 -m compileall -q src tests (syntax/bytecode check)

retry_cap: 2
budget_minutes: 30
budget_tokens: 100000
escalation: project owner (aayush)
