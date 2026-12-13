"""Cloud providers: streaming and JSON answers parsed right for each API shape (no network, no keys)."""
import json

from backend.providers import cloud, ollama


class FakeResp:
    def __init__(self, lines=None, data=None):
        self.lines, self.data = lines or [], data

    def iter_lines(self, decode_unicode=True):
        yield from self.lines

    def json(self):
        return self.data

    def close(self):
        pass


def _setup(monkeypatch, resp, seen):
    monkeypatch.setattr(cloud, "_key", lambda pid: "k")

    def post(pid, url, key, body, stream):
        seen.append((pid, url, body))
        return resp
    monkeypatch.setattr(cloud, "_post", post)


def test_openai_stream_and_routing(monkeypatch):
    seen = []
    lines = [f"data: {json.dumps({'choices': [{'delta': {'content': w}}]})}" for w in ("Ala ", "ma ", "kota")] + ["data: [DONE]"]
    _setup(monkeypatch, FakeResp(lines), seen)
    out = "".join(ollama.stream([{"role": "user", "content": "x"}], model="openai:gpt-5-mini", max_tokens=50))
    assert out == "Ala ma kota"
    assert seen[0][2]["max_completion_tokens"] == 50 and "temperature" not in seen[0][2]


def test_anthropic_stream(monkeypatch):
    seen = []
    ev = [{"type": "content_block_delta", "delta": {"type": "text_delta", "text": t}} for t in ("Hej", "!")]
    _setup(monkeypatch, FakeResp([f"data: {json.dumps(e)}" for e in ev]), seen)
    msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "U"}]
    assert cloud.complete("anthropic:claude-haiku-5-5", msgs) == "Hej!"
    body = seen[0][2]
    assert body["system"] == "S" and body["messages"] == [{"role": "user", "content": "U"}]


def test_json_answers(monkeypatch):
    seen = []
    _setup(monkeypatch, FakeResp(data={"content": [{"type": "tool_use", "input": {"a": 1}}], "usage": {}}), seen)
    assert cloud.complete_json("anthropic:claude-haiku-5-5", [{"role": "system", "content": "S"}], {"type": "object"}) == {"a": 1}
    _setup(monkeypatch, FakeResp(data={"choices": [{"message": {"content": '{"b": 2}'}}], "usage": {}}), seen)
    assert ollama.complete_json([{"role": "system", "content": "S"}], {"type": "object"}, model="deepseek:deepseek-v4-flash") == {"b": 2}
    body = seen[-1][2]
    assert body["response_format"] == {"type": "json_object"} and "JSON" in body["messages"][0]["content"]
    assert body["max_tokens"] == 2000


def test_names():
    assert cloud.is_cloud("deepseek:x") and not cloud.is_cloud("gemma4:12b") and not cloud.is_cloud("deepseek-r1:8b")
    assert ollama.frugal("openai:gpt-5-mini") and not ollama.frugal("gemma4:12b")
    assert ollama.source_budget("openai:gpt-5-mini") < ollama.source_budget("gemma4:12b")
