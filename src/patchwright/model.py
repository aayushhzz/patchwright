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


class ScriptedModel:
    """Test double that replays canned turns (each turn is a list of content blocks)."""

    def __init__(self, turns: list[list[dict]]):
        self.turns = list(turns)

    def respond(self, system: str, messages: list, tools: list) -> list[dict]:
        if not self.turns:
            return [{"type": "text", "text": "No more scripted turns."}]
        return self.turns.pop(0)
