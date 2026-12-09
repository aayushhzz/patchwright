# Patchwright architecture

Loop: `Agent.run` records a baseline check, then the model calls tools until it stops.
Tools (src/patchwright/agent.py, TOOLS) are list_files, search, read_file, submit_plan,
edit_file, write_file, run_check. Each returns text; errors return `is_error` so the model can recover.

Guards:
- Path confinement: every path is realpath-resolved and must stay inside the repository (workspace.py `resolve`).
- Plan first: edit tools are refused until submit_plan succeeds.
- Protected changes: files already dirty before the run are refused for writes (`dirty_paths`).
- Bounded repairs: failures after an edit count against `max_repairs` (default 2); then the loop stops.
- Honest status: "verified" only when the last run_check after the final edit passed. The status and
  check list are rendered from captured results, not from the model's summary.

Model: Anthropic Messages API with tool use (default `claude-sonnet-5-5`, override with --model or
PATCHWRIGHT_MODEL). The loop depends only on `respond()`, so ScriptedModel drives the offline tests.

Limitations: no OS sandbox around check commands; one check command per run; no semantic index.
