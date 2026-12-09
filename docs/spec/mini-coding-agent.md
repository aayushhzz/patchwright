# Spec: Mini Coding Agent (Patchwright)

Source: "Take-Home Assignment: Build a Mini Coding Agent" (Live2.ai, `Live2ai_Mini_Coding_Agent_Assignment.docx`).
Status: DRAFT, awaiting human review. No plan, tasks or implementation changes beyond this file until approved.

## Assumptions (correct these before approval)

1. The agent is a command-line tool in Python 3.10+, using the Anthropic Messages API with tool use, with a loop written in this repo (no agent framework, no off-the-shelf coding-agent CLI).
2. The target is a local Git repository. The starter repo lives at `examples/starter-app`, a separate Git repository that is not tracked by this repo.
3. "Ask for clarification" means the agent stops before editing and reports the open question in its output and log. It does not wait for interactive input.
4. "Keep usage modest" is met by the loop bounds (max steps, max repairs). No token or cost budget is enforced.
5. Only the three existing check commands are in play: the configured `--check` command or an auto-detected one (npm test, unittest, or pytest). No linter or type-checker is required.
6. The agent itself is still the hand-written loop: no headless Claude Code or other off-the-shelf coding CLI does the coding work (assignment §10).
7. An orchestration UI sits on top of the agent. It starts, watches and compares runs. It is not graded as the agent, and it is optional under the assignment (§4). It lives under `src/patchwright/ui/` because `src/**` is the only allowed write path for code.
8. The UI runs a local web server bound to 127.0.0.1. It uses the standard library only (no new dependency), with a page that polls a JSON API.
9. Model backend: when `ANTHROPIC_API_KEY` is set, the agent uses the Anthropic adapter. When it is not set, the agent uses a local Ollama adapter (`http://127.0.0.1:11434`, Ollama `/api/chat` with tools). The adapter converts Ollama's replies to the same content-block shape `respond()` returns today, so the loop does not change. The Ollama model name comes from `--model` or `PATCHWRIGHT_MODEL`; its default is a tool-capable model the user has pulled (name to confirm). No key is read or logged in either case. Offline tests keep using `ScriptedModel`.

## 12. Orchestration UI (Swarm UI Design — proposed)

Follows the Google Antigravity **Swarm UI** architecture: a local, stdlib-only web UI bound to `127.0.0.1` that builds its **Overview** directly from live run state (plan + roster + event board) rather than a separate narrator.

### Layout & Views (Light & Dark Themes)
- **Header & Goal Banner:** Compact top bar with the active run's `goal.title` (4–8 words), `goal.line` (≤ 12 words), model backend badge, and a collapsible **New Run** launcher (repo path, task, optional `--check` and model; calls the same `Agent` code as the CLI).
- **Split-Pane Workspace (single card per pane, clean headers):**
  - **Left Pane — Overview & Roster:**
    - **Outcome-Grouped Threads (`threads`):** 1–6 cards grouped by the *outcome* delivered (never by agent), each showing `title`, `goal`, and the tasks/steps belonging to it (sourced from the run's structured `plan.json` / `submit_plan`).
    - **Roster / Run Queue:** Lists active and past runs (and specialist workers when multi-role is enabled), showing name, model, one-line task description, and live state pill (`queued`, `running`, `awaiting_approval`, `verified`, `not verified`, `needs clarification`, `error`). Refuses to start two concurrent runs on the same repo path (HTTP 409).
  - **Right Pane — Live Board & Inspector:**
    - **Event Board:** Chronological, structured feed derived from the run's execution log (`[baseline]`, `[plan]`, `[tool]`, `[check]`, `[blocker/ask]`, `[summary]`), updated by polling the JSON API within 5 seconds. Status, blockers, and clarification asks come strictly from captured events, never static plan metadata.
    - **Visual Timeline (optional):** When a run touches UI/visual files and flags screenshots (`Screenshot: <path> | what changed, ≤ 10 words`), renders a compact step-by-step screenshot strip; hidden for backend/CLI/docs tasks.
    - **Compare View:** Side-by-side comparison card for any two selected runs (goal, status, files changed, baseline vs post-edit checks, stop reason).

### Data Contract & Constraints
- **Plan artifact (`plan.json` shape):** `{"goal": {"title": "...", "line": "..."}, "tasks": {"<id>": "..."}, "threads": [{"id": "...", "title": "...", "goal": "...", "tasks": ["..."]}]}` — rewritten only when scope/tasks change; never stores mutable status or blockers.
- **Local only & stdlib only:** Runs on `127.0.0.1` with Python's standard library (no frontend build step, no accounts, no hosted service; assignment §6). Runs are not persisted beyond their local log/plan files.
- **Honest status guarantee:** Never displays `"verified"` unless the captured execution log / `RunReport` contains a passing check after the final edit.
- **Success criteria:** Starts a run, renders the Swarm-style Overview (goal, outcome threads, roster, live board) within 5 seconds of a log change, enforces one active run per repo, supports side-by-side compare, and never fabricates `"verified"`.

## 1. Objective

Given (a) a path to a local Git repository and (b) a natural-language task, the agent:

1. Inspects the repository: structure, source files, tests, README, repository-level instructions.
2. Identifies the language, test command and files relevant to the task.
3. Writes a short plan before any edit. If the task is ambiguous, it states the assumption or asks for clarification.
4. Makes a focused edit using explicit tools.
5. Runs the relevant check command and captures its output.
6. Repairs a failure it caused, within a bounded number of attempts.
7. Reports only what captured output supports: files changed, commands run with pass/fail, and unresolved issues.

Users: a reviewer who wants to see a working, verifiable agent loop. Success means the reviewer can run one command on the starter repo and see a verified, honest result with a readable log.

Explicitly not a goal: production-grade autonomy, multi-agent orchestration, embeddings or semantic indexing, a hosted service, or a sandbox.

## 2. Commands

```
Install:  python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[live]"
Run:      patchwright examples/starter-app "<task>" [--check "<cmd>"] [--max-steps 30] [--max-repairs 2] [--log <file>]
Test:     PYTHONPATH=src:tests python3 -m unittest discover -s tests -q
Live key: export ANTHROPIC_API_KEY=...   (never committed)
Lint:     none defined (open question)
Dev:      none defined
```

## 3. Project Structure

```
src/patchwright/
  agent.py       → agent loop and tool definitions (TOOLS)
  workspace.py   → path confinement, dirty-file detection, edit guards
  model.py       → model adapters (Anthropic live, scripted for tests)
  cli.py         → command-line entry point and report rendering
tests/           → unit and end-to-end tests (end-to-end clones examples/starter-app)
docs/            → ARCHITECTURE.md; this spec lives in docs/spec/
examples/        → starter-app target repo (separate Git repo, not tracked here)
harness/, specs/ → development harness (see AGENTS.md); not part of the agent
```

## 4. Code Style

Keep the agent loop small and readable. Tools return text, and errors use `is_error` so the model can recover. Example of the pattern to follow:

```python
def read_file(workspace: Workspace, path: str) -> ToolResult:
    target = workspace.resolve(path)          # raises if outside the repo
    return ToolResult(text=target.read_text(encoding="utf-8"))
```

Conventions: standard library first; no new dependency without asking; one-line comments that explain why; no abstraction for a single use.

## 5. Tools (required by assignment §4)

| Tool | Purpose | Guard |
|---|---|---|
| `list_files` | Directory structure within the repo | Repo-confined paths only |
| `search` | Substring search across repo files | Repo-confined; result size capped |
| `read_file` | Read a file's contents | Repo-confined; symlink escapes rejected |
| `submit_plan` | Record the plan before editing | Edit tools refused until it succeeds |
| `edit_file` | Replace text in a file | Refused for files already dirty before the run |
| `write_file` | Create or overwrite a file | Same dirty-file guard |
| `run_check` | Run the configured check command, capture output | Only the configured command runs |

## 6. Testing Strategy

- Framework: `unittest`, offline by default (scripted model, no key needed).
- Location: `tests/`. Unit tests per module; one end-to-end test against a cloned starter repo.
- Required coverage: every guard in §8 has a test that fails without the guard.
- Live model behavior is verified by manual runs, recorded in the sample execution log (see §9).
- Gate: the full test suite passes before any commit.

## 7. Boundaries

- **Always:** check `git status` before editing; keep pre-existing user changes; capture the exit code and output of every check run; keep loop bounds; keep secrets out of logs and source.
- **Ask first:** new runtime dependencies; changing the default model; changing the bounds (30 steps, 2 repairs); adding a second check command; changing the starter repo's source.
- **Never:** commit or print API keys; read, write or delete files outside the target repo; run destructive commands (reset, force-push, rm -rf) or commands unrelated to the task; claim "verified" without a passing check after the final edit; loop without a bound.

## 8. Requirements to success criteria

Each criterion is testable. "Covered" means a test exists; "gap" means no test or code yet, to be confirmed in the plan phase.

| ID | Requirement (assignment section) | Success criterion | Status |
|---|---|---|---|
| R1 | Inspect repo (§3A) | `list_files` and `read_file` work; README, tests and repo instructions are read when present; no hard-coded file paths | Likely covered; confirm by test |
| R2 | Detect language, test command, relevant files (§3A) | Test command auto-detected for npm, unittest and pytest; `--check` overrides it | pytest detection added in SPEC-004; confirm others |
| R3 | Plan before editing (§3B) | Edit tools refused before `submit_plan` succeeds | Covered (README/ARCHITECTURE say so) |
| R4 | Ambiguity handling (§3B) | If the task is ambiguous, the plan states the assumption or the run stops with a clarification question in the report | Covered: `ask_clarification` ends the run with status "needs clarification" and no edits (test_ambiguous_task_stops_with_a_clarification_question) |
| R5 | Tools for read, search, edit/write, run check (§3C, §4) | All seven tools in §5 exist and return captured results | Covered |
| R6 | Focused change (§3C) | Edits touch only files relevant to the task; no unrelated edits | Partly covered: a run stops when its changed lines (added plus removed) would exceed 1000 (`MAX_DIFF_LINES`; tests `test_run_stops_when_the_line_budget_would_be_exceeded`, `test_many_small_files_are_allowed_within_the_line_budget`). Existing files must be read with read_file in the run before any edit or overwrite (test_editing_an_existing_file_without_reading_it_is_refused). Relevance of each file is still only reviewed by a human; no file-count limit by design |
| R7 | Readable execution log (§3C) | `--log` writes each action, tool result and check output | SPEC-001 |
| R8 | Run checks after a change (§3D) | `run_check` runs after the final edit before reporting "verified" | Covered |
| R9 | Pre-existing vs introduced failures (§3D) | Report labels each failure as pre-existing or introduced, using a baseline run | SPEC-002 |
| R10 | Bounded repair (§3D) | Repairs capped at `--max-repairs`; steps capped at `--max-steps`; loop stops with status "not verified" | Covered |
| R11 | Success only with evidence (§3D, §5) | Status "verified" is rendered only from a passing captured check after the last edit | Covered |
| R12 | Summary: files changed, commands with pass/fail, limitations (§3E) | Report lists changed files, each command with its result, and unresolved issues | Covered; confirm format |
| R13 | Preserve user changes (§5) | Files dirty before the run are never written | Covered |
| R14 | No secrets in logs or source (§5) | Check output is redacted for API keys and tokens | SPEC-003 |
| R15 | Operate only in the repo (§5) | Path escapes, including symlinks, are rejected | Covered |
| R16 | Runs on the starter repo without hard-coding the example (§2) | Works on a different small bug-fix or feature task, not only `divide` | Gap: needs a second test task |
| R17 | Submission: README, architecture note, sample log, limitation note, starter-repo diff (§7) | Each artifact exists in the repo or the submission folder, and the diff is separate from agent code | README and ARCHITECTURE exist; sample log, limitation note and starter diff are gaps |

Known target behavior (from the starter repo notes, not a requirement by itself): `divide(1, 0)` and `average([])` raise `ZeroDivisionError`. The example task (§2) asks for `divide` to raise a clear error and for a test to cover it. The starter repo itself is not changed by this spec.

## 9. Deliverables (from assignment §7)

1. Agent source code in `src/` (this repo).
2. README: prerequisites, install, configuration, example command. Exists; update if commands change.
3. Architecture note: loop, tools, model choice, design decisions. `docs/ARCHITECTURE.md` exists.
4. Sample execution log for one full run: task, plan, tool actions, test output, summary. Gap.
5. One failure or limitation and how to improve it. Gap (a short note in the README or ARCHITECTURE).
6. Final git diff or patch for the starter repo, kept separate from agent code. Gap.

## 10. Open Questions

1. Should the starter repo's changes live in a separate patch file, or be committed in `examples/starter-app`? (Assumed: separate patch file.)
2. Is a second target task needed to prove R16 before the live review? (Proposed: yes, one small feature task.)
3. Is the live review demo expected to use a live API key, or is an offline `ScriptedModel` run acceptable as evidence? (Assumed: live run for the sample log.)
4. Should a lint command be defined for the agent repo? (Assumed: no.)
5. Does the assignment's "small change during review" need a configuration knob, or only a code change? (Open.)

## 11. Next steps (after human approval only)

1. Human reviews this spec; answers the assumptions and open questions.
2. Plan phase: order the gaps R4, R6, R16 and R17 before anything else, since R1–R15 are mostly covered.
3. Task phase: one task per gap, each with a failing test first.
