# AGENTS.md

## Project Notes
- Requirements and architecture live in `docs/spec/mini-coding-agent.md` and `docs/ARCHITECTURE.md` (reference specs in `specs/`).
- Do not touch `examples/starter-app/**` directly when developing Patchwright itself; tests clone it into temp directories.

## Harness

### Start here
1. Read `harness/contract.md` and `harness/PROGRESS.md`.
2. At run start, read `harness/IMPROVE.md` and follow it if any trace in `harness/traces/` has a `failure` or `escalate` event.
3. Work only inside the contract scope.

### Layout
- Architecture: `docs/ARCHITECTURE.md` | Rules: `docs/spec/mini-coding-agent.md` | Testing: `README.md` (`PYTHONPATH=src:tests python3 -m unittest discover -s tests -q`)
- Harness: `harness/contract.md`, `harness/PROGRESS.md`, `harness/checks.sh`, `harness/walls.json`, `harness/IMPROVE.md`, `harness/traces/`, `harness/HARNESS-LOG.md`, `harness/PROPOSALS.md`

### Never touch
- `examples/starter-app/**`, `.env`, `.env.*`
- `harness/walls.json`, `harness/hooks/**`, `.claude/settings.json`, `harness/IMPROVE.md`, `harness/traces/**`, `harness/status.json`
- `harness/checks.sh` gate lines (add only; never edit or delete)
- `harness/HARNESS-LOG.md` rows (append only)

### Commands
- Run all gates: `bash harness/checks.sh` (after every finished unit; commit after every green unit)

### Stop rules
- Do not edit `harness/walls.json`. Propose changes in `harness/PROPOSALS.md`.
- Do not edit a gate to pass it.
- Stop at the retry cap (2 per unit) or budget (30 minutes or 100000 tokens), or on the same error twice. Write state to `harness/PROGRESS.md`, notify project owner (aayush), and stop (runner hooks emit `escalate`).
- Irreversible actions require human approval: deploy, delete, migrate, send, publish, force-push.
- Commit after each completed unit. Message: `unit <id>: <summary>`.
- Record every decision, dead end, and blocker in `harness/PROGRESS.md`.
- Never declare done unless every `done_when` item is checked and `harness/checks.sh` is green.
