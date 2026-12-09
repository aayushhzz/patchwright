# SPEC-020: OPT-1 local Ollama adapter fallback handles errors cleanly

status: open
source: docs/spec/mini-coding-agent.md Assumption 9
test: tests/test_ollama.py::OllamaTests.test_unreachable_ollama_fails_cleanly_with_exit_2
run: PYTHONPATH=src:tests python3 -m unittest test_ollama.OllamaTests.test_unreachable_ollama_fails_cleanly_with_exit_2
red_when_created: yes (exit 1)

## Behavior
When ANTHROPIC_API_KEY is unset, Patchwright uses the local Ollama adapter translating tool calls and text blocks, and exits 2 cleanly without traceback when Ollama is unreachable or missing a model.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
