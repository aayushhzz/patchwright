# Agent Instruction Files & Setup Commentary

This repository was developed with coding-agent assistance under explicit, version-controlled instruction files and automated verification gates. Below is an overview of each file included in the submission and why it is structured this way.

## 1. `AGENTS.md` (Repository Agent Instructions)
- **Role:** Primary entry point read by coding agents at session start.
- **Why it works:**
  - Points directly to `docs/ARCHITECTURE.md`, `README.md`, `specs/SPEC-*.md`, and `harness/checks.sh` so the agent does not guess project layout or test commands.
  - Enforces **stop rules** (retry cap, budget limits, no editing gates to pass them, no destructive git operations) and keeps `examples/starter-app/**` untouched as an isolated target repository.
- **Trade-off / reflection:** Strict write walls (`harness/walls.json`) prevented accidental edits to specs and hooks, though during rapid prototyping we had to loosen permissions and rely on `checks.sh` + `evals/runner.py` as the objective source of truth.

## 2. `specs/SPEC-001` through `SPEC-022` (Spec-Driven Development)
- **Role:** One markdown file per testable requirement (`R1–R17` + Ollama fallback + Swarm UI + deliverables), each binding a one-sentence behavior to an executable `run:` test command.
- **Why it works:** Prevents the agent from declaring "done" without proof—every spec starts red and is marked `done` only when its `run:` command exits `0`. All 22/22 specs pass via `python3 evals/runner.py specs --all`.

## 3. `evals/` (`runner.py`, `cases.jsonl`, `e2e_tasks.json`, `fixtures/`)
- **Role:** Independent verification and regression framework kept separate from `src/patchwright/`.
- **Why it works:** Supports targeted component tests (`parts`), spec verification (`specs`), weighted regression checks (`cases`), and 8 isolated multi-language E2E tasks (`starter-app`, `text-utils`, Node.js `todo-api`, `config-loader`) in both offline (`ScriptedModel`) and live (`--live`) modes.

## 4. `harness/` (`contract.md`, `checks.sh`, `walls.json`, `hooks/`)
- **Role:** Lightweight contract, gate script (`bash harness/checks.sh`), and Claude Code hooks (`gate.py` stop-hook prevents claiming done when checks fail).
- **Personal data redaction:** All local home paths, usernames, and secrets have been stripped from the committed instruction files, sample execution log (`docs/sample-execution.log`), and chat transcript (`docs/agent-transcript.md`).
