"""Model adapters. The loop only needs `respond(system, messages, tools) -> content blocks`."""
from __future__ import annotations


class AnthropicModel:
    """Live model via the Anthropic Messages API. Needs the `anthropic` package and ANTHROPIC_API_KEY."""

    def __init__(self, model: str, max_tokens: int = 4096):
        import anthropic  # imported here so the tests and offline use need no SDK

        self.client = anthropic.Anthropic()
        self.model = model
        self.max_tokens = max_tokens

    def respond(self, system: str, messages: list, tools: list) -> list[dict]:
        resp = self.client.messages.create(
            model=self.model, max_tokens=self.max_tokens, system=system, tools=tools, messages=messages,
        )
        blocks = []
        for block in resp.content:
            blocks.append(block.model_dump(exclude_none=True) if hasattr(block, "model_dump") else dict(block))
        return blocks


OLLAMA_HOST = "http://127.0.0.1:11434"
OLLAMA_DEFAULT_MODEL = "qwen2.5-coder"
OLLAMA_PLANNER_MODEL = "qwen3:8b"


class ModelUnavailableError(RuntimeError):
    """The local Ollama server is unreachable, returned an HTTP error, or sent a non-JSON reply."""


def _post_json(url: str, payload: dict) -> dict:
    """POST JSON to a local Ollama server (standard library only)."""
    import json
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:  # local server only; host is fixed to 127.0.0.1
            body = resp.read().decode()
    except urllib.error.HTTPError as e:  # e.g. 404 when the model is not pulled
        detail = e.read().decode(errors="replace")[:200]
        raise ModelUnavailableError(f"Ollama returned HTTP {e.code}: {detail}") from None
    except OSError as e:  # URLError (connection refused), timeouts
        raise ModelUnavailableError(f"Ollama is not reachable at {url}: {getattr(e, 'reason', e)}") from None
    try:
        return json.loads(body)
    except ValueError:
        raise ModelUnavailableError("Ollama sent a reply that is not JSON") from None


class OllamaModel:
    """Local model via Ollama's /api/chat. Converts to and from the Anthropic-style blocks the loop uses."""

    def __init__(self, model: str, host: str = OLLAMA_HOST, post=_post_json, *, think: bool | None = None):
        self.model = model
        self.url = host.rstrip("/") + "/api/chat"
        self.post = post
        self.think = think
        self.calls = 0

    def respond(self, system: str, messages: list, tools: list) -> list[dict]:
        payload = {
            "model": self.model,
            "stream": False,
            "messages": [{"role": "system", "content": system}] + self._convert(messages),
            "tools": [{"type": "function", "function": {
                "name": t["name"], "description": t.get("description", ""), "parameters": t["input_schema"]}}
                for t in tools],
        }
        if self.think is not None:
            payload["think"] = self.think
        reply = self.post(self.url, payload).get("message", {})
        blocks = []
        if reply.get("content"):
            blocks.append({"type": "text", "text": reply["content"]})
        for call in reply.get("tool_calls") or []:
            fn = call.get("function", {})
            self.calls += 1
            blocks.append({"type": "tool_use", "id": f"ollama_{self.calls}", "name": fn.get("name", ""),
                           "input": fn.get("arguments") or {}})
        return blocks

    @staticmethod
    def _convert(messages: list) -> list[dict]:
        names: dict[str, str] = {}  # tool_use id -> tool name, so results can name their tool
        out = []
        for msg in messages:
            content = msg["content"]
            if isinstance(content, str):
                out.append({"role": msg["role"], "content": content})
                continue
            if msg["role"] == "assistant":
                text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
                calls = []
                for b in content:
                    if b.get("type") == "tool_use":
                        names[b["id"]] = b["name"]
                        calls.append({"function": {"name": b["name"], "arguments": b.get("input") or {}}})
                entry = {"role": "assistant", "content": text}
                if calls:
                    entry["tool_calls"] = calls
                out.append(entry)
            else:
                for b in content:
                    if b.get("type") == "tool_result":
                        out.append({"role": "tool", "content": b.get("content", ""),
                                    "tool_name": names.get(b.get("tool_use_id"), "")})
        return out


def make_model(model: str, env=None, *, role: str = "coder"):
    """Anthropic when ANTHROPIC_API_KEY is set; otherwise local Ollama (planner thinks, coder uses Qwen Coder)."""
    import os

    env = os.environ if env is None else env
    if env.get("ANTHROPIC_API_KEY"):
        chosen = env.get("PATCHWRIGHT_PLANNER_MODEL") or model if role == "planner" else model
        return AnthropicModel(chosen)
    if role == "planner":
        name = env.get("PATCHWRIGHT_PLANNER_MODEL") or (
            OLLAMA_PLANNER_MODEL if not model or model.startswith("claude-") else model
        )
        return OllamaModel(name, think=True)
    # A Claude model name means "no Ollama model chosen"; use Qwen Coder with thinking off.
    name = OLLAMA_DEFAULT_MODEL if not model or model.startswith("claude-") else model
    return OllamaModel(name, think=False)


class ScriptedModel:
    """Test double that replays canned turns (each turn is a list of content blocks)."""

    def __init__(self, turns: list[list[dict]]):
        self.turns = list(turns)

    def respond(self, system: str, messages: list, tools: list) -> list[dict]:
        if not self.turns:
            return [{"type": "text", "text": "No more scripted turns."}]
        return self.turns.pop(0)
