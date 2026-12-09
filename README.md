# Patchwright

Patchwright is a mini coding agent. Give it a local Git repository and a task in plain English. It
reads the code, writes a plan, makes a focused edit, runs the repository's tests, repairs failures within
a fixed bound, and reports what happened using only captured command output.

## Prerequisites
- Python 3.10+ and Git (the target repository must be a Git repository).
- For live runs: an Anthropic API key in `ANTHROPIC_API_KEY` and the `anthropic` package.

## Setup
```bash
cd patchwright
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[live]"
export ANTHROPIC_API_KEY=...   # never commit this
```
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

## Specs, Checks & Evals
Specs live in `specs/` (`python3 checks/spec.py --root . list`). Run `bash checks/checks.sh` for unit tests, compile check, spec verification, and `evals/cases.jsonl` (add `--ready` to require every spec to be `done` and passing). See `AGENTS.md`.
