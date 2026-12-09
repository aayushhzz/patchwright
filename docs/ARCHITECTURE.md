# Patchwright architecture

## Components

```
cli.py ──────────────┐
                     ├─→ Agent.run (agent.py) ─→ Workspace (workspace.py) ─→ target Git repo
ui/ (RunManager, ─────┘        │                    (guards, check runs)
     HTTP server, page)        └─→ model (model.py): Anthropic API or Ollama
```

- `agent.py`: the loop and the tool definitions (`TOOLS`).
- `workspace.py`: path confinement, dirty-file detection, check command execution and redaction.
- `model.py`: model adapters. `AnthropicModel`, `OllamaModel`, `ScriptedModel` (tests), and `make_model` to choose one.
- `cli.py`: `patchwright <repo> "<task>"`. Renders the report and writes the optional log file.
- `ui/`: local orchestration UI. `runs.py` (`RunManager`) runs agents in background threads; `server.py` is a standard-library HTTP server bound to 127.0.0.1; `page.html` is the single-page front end.

## Agent loop

`Agent.run` records a baseline check, then the model calls tools until it stops or a bound is hit.
Tools are list_files, search, read_file, submit_plan, edit_file, write_file, run_check. Each returns text;
errors return `is_error` so the model can recover.

Guards:
- Path confinement: every path is realpath-resolved and must stay inside the repository (`workspace.py` `resolve`). Symlink escapes are rejected.
- Plan first: edit tools are refused until `submit_plan` succeeds.
- Protected changes: files already dirty before the run are refused for writes (`dirty_paths`).
- Bounded loop: at most `max_steps` model turns (default 30) and `max_repairs` failed checks after an edit (default 2).
- Honest status: "verified" only when the last `run_check` after the final edit passed. The status and check list come from captured results, not from the model's summary.

## Model selection

- `ANTHROPIC_API_KEY` set: `AnthropicModel` (Messages API with tool use). Default model `claude-sonnet-5-5`.
- Key not set: `OllamaModel` at `http://127.0.0.1:11434` (`/api/chat`, tools as functions). Default model `qwen2.5-coder`. Its replies are converted into the same content-block shape the loop uses, so the loop does not change.
- Model name from `--model` or `PATCHWRIGHT_MODEL`. A Claude model name with no key falls back to the Ollama default.
- The loop depends only on `respond(system, messages, tools)`, so `ScriptedModel` drives the offline tests.

## Orchestration UI

- `RunManager.start` checks the repo is a Git repository, refuses a second run on the same repo while one is queued or running (`RepoBusy`, HTTP 409), and starts a daemon thread.
- Each run writes its own log file to the runs directory (default `~/.patchwright/runs`). The UI reads the in-memory log for polling.
- API: `GET /` (page), `GET /api/runs`, `POST /api/runs`, `GET /api/runs/<id>`, `GET /api/compare?a=&b=`.
- The UI only shows a status the agent reported. Runs are not persisted beyond their log files; there are no accounts and no hosted service.
- Start it with `python3 -m patchwright.ui [--port 8765] [--runs-dir DIR]`.

## Limitations

- No OS sandbox around check commands; one check command per run.
- No semantic index; search is substring only.
- The UI keeps run state in memory; restarting it loses the list, though log files remain.
- Ollama tool calling depends on the model; a model without tool support will not work.
- The UI page is not yet tested in a browser.
