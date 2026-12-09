import unittest

from patchwright.agent import TOOLS
from patchwright.model import OllamaModel, make_model


class FakeOllama:
    """Stands in for POST /api/chat; records the request and replays one reply."""

    def __init__(self, reply):
        self.reply = reply
        self.request = None

    def __call__(self, url, payload):
        self.request = (url, payload)
        return {"message": self.reply}


class OllamaAdapterTests(unittest.TestCase):
    def test_converts_tool_call_reply_to_tool_use_block(self):
        fake = FakeOllama({"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "read_file", "arguments": {"path": "calc.py"}}}]})
        model = OllamaModel("qwen2.5-coder", post=fake)
        blocks = model.respond("sys", [{"role": "user", "content": "task"}], TOOLS)
        self.assertEqual(blocks[0]["type"], "tool_use")
        self.assertEqual(blocks[0]["name"], "read_file")
        self.assertEqual(blocks[0]["input"], {"path": "calc.py"})
        self.assertTrue(blocks[0]["id"])

    def test_text_only_reply_becomes_text_block(self):
        fake = FakeOllama({"role": "assistant", "content": "All done."})
        blocks = OllamaModel("m", post=fake).respond("sys", [{"role": "user", "content": "hi"}], TOOLS)
        self.assertEqual(blocks, [{"type": "text", "text": "All done."}])

    def test_request_carries_system_prompt_and_function_tools(self):
        fake = FakeOllama({"role": "assistant", "content": "ok"})
        OllamaModel("m", post=fake).respond("SYSTEM", [{"role": "user", "content": "task"}], TOOLS)
        url, payload = fake.request
        self.assertEqual(url, "http://127.0.0.1:11434/api/chat")
        self.assertEqual(payload["messages"][0], {"role": "system", "content": "SYSTEM"})
        self.assertFalse(payload["stream"])
        tool = payload["tools"][0]
        self.assertEqual(tool["type"], "function")
        self.assertEqual(tool["function"]["name"], TOOLS[0]["name"])
        self.assertEqual(tool["function"]["parameters"], TOOLS[0]["input_schema"])

    def test_tool_results_map_back_to_tool_role_with_name(self):
        fake = FakeOllama({"role": "assistant", "content": "done"})
        history = [
            {"role": "user", "content": "task"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "read_file",
                                              "input": {"path": "a.py"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                         "content": "print(1)", "is_error": False}]},
        ]
        OllamaModel("m", post=fake).respond("sys", history, TOOLS)
        msgs = fake.request[1]["messages"]
        self.assertEqual(msgs[2]["role"], "assistant")
        self.assertEqual(msgs[2]["tool_calls"][0]["function"], {"name": "read_file", "arguments": {"path": "a.py"}})
        self.assertEqual(msgs[3], {"role": "tool", "content": "print(1)", "tool_name": "read_file"})


class ModelSelectionTests(unittest.TestCase):
    def test_no_key_selects_ollama(self):
        model = make_model("qwen2.5-coder", env={})
        self.assertIsInstance(model, OllamaModel)
        self.assertEqual(model.model, "qwen2.5-coder")

    def test_key_set_selects_anthropic(self):
        from patchwright.model import AnthropicModel
        try:
            import anthropic  # noqa: F401
        except ImportError:
            self.skipTest("anthropic package not installed")
        model = make_model("claude-sonnet-5-5", env={"ANTHROPIC_API_KEY": "x"})
        self.assertIsInstance(model, AnthropicModel)


if __name__ == "__main__":
    unittest.main()
