# Patchwright

Patchwright is a mini coding agent. Give it a local Git repository and a task in plain English. It
reads the code, writes a plan, makes a focused edit, runs the repository's tests, repairs failures within
a fixed bound, and reports what happened using only captured command output.

## Prerequisites
- Python 3.10+ and Git (the target repository must be a Git repository).
- For live runs: an Anthropic API key in `ANTHROPIC_API_KEY` and the `anthropic` package.

## Setup (All-in-One)
Run the single setup script from the repository root — it installs any missing prerequisites (Homebrew/apt/dnf, `curl`, `git`, Python 3.10+), sets up `.venv`, installs dependencies, initializes `examples/starter-app`, installs/starts local Ollama with both planner (`qwen3:8b`) and coder (`qwen2.5-coder`) models (unless `ANTHROPIC_API_KEY` is set), runs verification tests, and starts the local Swarm UI server on `http://127.0.0.1:8765` (with automatic port fallback):
```bash
bash setup.sh
```
Useful flags: `bash setup.sh --setup-only` (skip starting UI), `bash setup.sh --offline --setup-only` (no network), or `bash setup.sh --repo https://github.com/aayushhzz/patchwright.git` (on a brand-new machine).

Offline tests need no key and no packages: `PYTHONPATH=src:tests python3 -m unittest discover -s tests -q`.

## Configuration
- `PATCHWRIGHT_MODEL` or `--model`: default `claude-sonnet-5-5`.
- `--check "<command>"`: check command. Auto-detected when omitted (npm test, or unittest for a `tests/` folder).
- `--max-steps` (30) and `--max-repairs` (2) bound the loop.

## Example
```bash
patchwright examples/starter-app "divide must handle a zero denominator; raise ValueError with a clear message and add a test"
```
Exit code 0 means verified (last check after the final edit passed). Any other result exits 1.

## Demo & Screenshots

### Running Test Video (Live Local Ollama Run)
Full end-to-end run on `examples/starter-app` via the local Swarm UI (`qwen3:8b`, sped up ~3x):

![Patchwright live run demo](docs/media/demo-run.gif)

Full HD video: [docs/media/demo-run.mp4](docs/media/demo-run.mp4)

### Web UI Screenshots

**1. Launch & Task Setup (`http://127.0.0.1:8765`)**
![Patchwright Swarm UI home](docs/media/ui-home.png)

**2. Live Execution (Baseline Check & Repo Inspection)**
![Patchwright Swarm UI running](docs/media/ui-running.png)

**3. Verified Run (Swarm Plan Threads, Code Edit, Passing Tests & Summary)**
![Patchwright Swarm UI verified](docs/media/ui-verified.png)

## Testing
`PYTHONPATH=src:tests python3 -m unittest discover -s tests -q`. The end-to-end test clones
`examples/starter-app` (a separate Git repository, kept out of this repo) into a temp folder.

## Safety
- Only paths inside the repository are read or written. Symlink escapes are rejected.
- Files with uncommitted changes before a run are never overwritten.
- No commands run except the configured check command. No push, no reset.

## Limitations
No sandbox around the check command, a single check command, substring search only, and the model
can still make a wrong fix that passes the tests. Review the diff before you commit.

## Submission Docs & Artifacts
- **Architecture, trade-offs, limitations, improvements & AI disclosure:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- **Requirements & UI specification:** [docs/spec/mini-coding-agent.md](docs/spec/mini-coding-agent.md) and [specs/](specs/) (`22/22` specs passing)
- **Agent instruction files & commentary:** [AGENTS.md](AGENTS.md), [harness/contract.md](harness/contract.md), and [docs/AGENT-SETUP.md](docs/AGENT-SETUP.md)
- **Redacted coding agent chat transcripts (GitHub Gists by purpose):** [docs/agent-transcript.md](docs/agent-transcript.md)
- **Live sample execution log:** [docs/sample-execution.log](docs/sample-execution.log)
- **Separate starter-repo patch:** [docs/starter-app-divide.patch](docs/starter-app-divide.patch)
- **Evaluation & E2E test runner:** [evals/runner.py](evals/runner.py)
- **From-scratch local setup & server launcher:** [setup.sh](setup.sh) (`bash setup.sh`)

## Harness & Checks
Run `bash harness/checks.sh` for the unit test and compile gates. See `AGENTS.md` and `harness/contract.md`.
