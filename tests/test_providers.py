"""The OpenAI and Claude adapters against a local server that records the request. No call leaves this computer."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from case_assistant.llm import ClaudeModel, ModelError, OpenAIModel, get_model
from case_assistant.schemas import Answer

ANSWER = {"answered": True, "statements": [{"text": "It is missing.", "evidence": ["E1"]}]}


@pytest.fixture
def server(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        reply, request, status = {}, {}, 200

        def do_POST(self):
            Handler.request = {"path": self.path, "headers": dict(self.headers),
                               "body": json.loads(self.rfile.read(int(self.headers["Content-Length"])))}
            body = json.dumps(Handler.reply).encode()
            self.send_response(Handler.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{http.server_port}"
    for name, value in {"OPENAI_API_KEY": "test", "OPENAI_BASE_URL": url, "ANTHROPIC_API_KEY": "test",
                        "ANTHROPIC_BASE_URL": url}.items():
        monkeypatch.setenv(name, value)
    yield Handler
    http.shutdown()


def openai_reply(status="completed", text=None):
    return {"id": "r", "object": "response", "created_at": 0, "status": status, "model": "m", "parallel_tool_calls": True,
            "tool_choice": "auto", "tools": [], "output": [] if text is None else [
                {"id": "o", "type": "message", "role": "assistant", "status": "completed",
                 "content": [{"type": "output_text", "text": text, "annotations": []}]}],
            "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                      "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}}


def claude_reply(stop="end_turn", text=None):
    return {"id": "m", "type": "message", "role": "assistant", "model": "m", "stop_reason": stop, "stop_sequence": None,
            "content": [] if text is None else [{"type": "text", "text": text}],
            "usage": {"input_tokens": 100, "output_tokens": 20}}


def test_openai(server):
    server.reply = openai_reply(text=json.dumps(ANSWER))
    answer, usage = OpenAIModel("gpt-6.1-terra").generate("rules", "question", Answer)
    assert answer.statements[0].evidence == ["E1"]
    assert (usage.input_tokens, usage.output_tokens) == (100, 20) and usage.cost_usd == pytest.approx(0.0002)
    body = server.request["body"]
    assert server.request["path"] == "/responses" and body["store"] is False
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["strict"] is True


def test_claude(server):
    server.reply = claude_reply(text=json.dumps(ANSWER))
    answer, usage = ClaudeModel("claude-opus-5-6").generate("rules", "question", Answer)
    assert answer.answered and usage.cost_usd == pytest.approx(0.0008)
    body = server.request["body"]
    assert body["fallbacks"] == "default" and body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["type"] == "json_schema"


@pytest.mark.parametrize("make, model, reply", [
    (OpenAIModel, "gpt-6.1-terra", openai_reply("incomplete")),
    (ClaudeModel, "claude-opus-5-6", claude_reply("refusal")),
    (ClaudeModel, "claude-opus-5-6", claude_reply("schema_enforcement_failed")),
])
def test_an_unusable_answer_is_an_error_with_its_cost(server, make, model, reply):
    server.reply = reply
    with pytest.raises(ModelError) as error:
        make(model).generate("rules", "question", Answer)
    assert error.value.usage.input_tokens == 100


@pytest.mark.parametrize("make, model", [(OpenAIModel, "gpt-6.1-terra"), (ClaudeModel, "claude-opus-5-6")])
def test_a_refused_request_does_not_show_the_reply(server, make, model):
    server.status, server.reply = 401, {"error": {"type": "authentication_error", "message": "secret detail"}}
    with pytest.raises(ModelError) as error:
        make(model).generate("rules", "question", Answer)
    server.status = 200
    assert "secret" not in str(error.value) and "AuthenticationError" in str(error.value)


@pytest.mark.parametrize("provider, key, expected", [("", "", "offline"), ("", "a-key", "openai"), ("claude", "a-key", "claude")])
def test_default_provider(monkeypatch, provider, key, expected):
    from case_assistant import config
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv("OPENAI_API_KEY", key)
    settings = {"__file__": config.__file__, "__name__": "settings"}
    exec(open(config.__file__, encoding="utf-8").read(), settings)
    assert settings["PROVIDER"] == expected


def test_unknown_provider():
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        get_model("other")
