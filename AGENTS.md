# AGENTS.md

## Spec-Driven Development

1. Requirements live in `docs/spec/mini-coding-agent.md` and `specs/SPEC-###-*.md` (one testable behavior per file).
2. Add new specs with:
   `python3 checks/spec.py --root . new "<title>" --source "<source>" --behavior "<behavior>" --test "<test id>" --run "<shell cmd>"`
   Every new spec must start red (its `--run` command fails when created).
3. Never hand-edit `status: done` in a spec file. Mark a spec done only with:
   `python3 checks/spec.py --root . done SPEC-###`
   (which runs its command, refuses unless it exits 0, and records the proof in `checks/spec.done.jsonl`).
4. Do not touch `examples/starter-app/**` directly when developing Patchwright itself; tests clone it into temp directories.

## Checks & Evals (Do Not Claim Done Until Green)

- Run all checks and evals: `bash checks/checks.sh`
- Check full spec completion: `bash checks/checks.sh --ready` (or `python3 checks/spec.py --root . ready`)
- Compare evals against baseline: `python3 checks/evals.py --root . compare`
- Never declare a task or milestone done unless `bash checks/checks.sh` exits 0 (and `bash checks/checks.sh --ready` exits 0 when claiming all specs are complete).
- `.claude/settings.json` runs `checks/stop_gate.py` on `Stop` to block finishing if `checks/checks.sh` fails.
