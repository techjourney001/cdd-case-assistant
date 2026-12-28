"""The OpenAI and Claude adapters against a local server that records the request. No call leaves this computer."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from case_assistant import llm
from case_assistant.llm import ClaudeModel, LocalModel, ModelError, OpenAIModel, get_model
from case_assistant.schemas import Answer

ANSWER = {"answered": True, "statements": [{"text": "It is missing.", "evidence": ["E1"]}]}


@pytest.fixture
def server(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        reply, replies, request, requests, status = {}, [], {}, [], 200

        def do_POST(self):
            Handler.request = {"path": self.path, "headers": dict(self.headers),
                               "body": json.loads(self.rfile.read(int(self.headers["Content-Length"])))}
            Handler.requests.append(Handler.request["body"])
            body = json.dumps(Handler.replies.pop(0) if Handler.replies else Handler.reply).encode()
            self.send_response(Handler.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, args=(0.05,), daemon=True).start()
    url = f"http://127.0.0.1:{http.server_port}"
    for name, value in {"OPENAI_API_KEY": "test", "OPENAI_BASE_URL": url, "ANTHROPIC_API_KEY": "test",
                        "ANTHROPIC_BASE_URL": url}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(llm, "LOCAL_URL", url)
    monkeypatch.setitem(llm.PRICES, "small-model", (0.0, 0.0))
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


# ---------- The investigation agent ----------

SEARCH = {"direction": None, "country": "Country C", "min_amount": None, "max_amount": None, "from_date": None, "to_date": None}
FOUND = {"answered": True, "statements": [{"text": "One payment of £315.85.", "evidence": ["T1"]}]}


class Meter:
    def __init__(self):
        self.checks, self.cost = [], 0

    def check(self, characters):
        self.checks.append(characters)

    def add(self, usage):
        self.cost += usage.cost_usd


def investigate(model, cases):
    from case_assistant.tools import Toolbox
    tools, meter = Toolbox(cases["CUS-000664"], cases), Meter()
    return model.investigate("rules", "question", tools, meter, question="question"), tools, meter


def openai_call():
    reply = openai_reply()
    reply["output"] = [{"id": "rs", "type": "reasoning", "summary": [], "encrypted_content": "abc"},
                       {"id": "f", "type": "function_call", "call_id": "c1", "name": "search_payments", "status": "completed",
                        "arguments": json.dumps(SEARCH)}]
    return reply


def claude_call():
    return {**claude_reply("tool_use"), "content": [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "tool_use", "id": "c1", "name": "search_payments", "input": SEARCH}]}


def test_openai_agent(server, cases):
    server.replies = [openai_call(), openai_reply(text=json.dumps(FOUND))]
    answer, tools, meter = investigate(OpenAIModel("gpt-6.1-terra"), cases)
    assert answer.answered and tools.calls[0]["id"] == "T1" and meter.cost == pytest.approx(0.0004)
    first, second = server.requests
    assert len(first["tools"]) == 5 and all(t["strict"] for t in first["tools"]) and first["store"] is False
    kinds = [i.get("type", i.get("role")) for i in second["input"]]
    assert kinds == ["user", "reasoning", "function_call", "function_call_output"]
    assert second["input"][1]["encrypted_content"] == "abc" and "£315.85" in second["input"][3]["output"]
    assert meter.checks[1] > meter.checks[0]


def test_claude_agent(server, cases):
    server.replies = [claude_call(), claude_reply(text=json.dumps(FOUND))]
    answer, tools, _ = investigate(ClaudeModel("claude-opus-5-6"), cases)
    assert answer.answered and tools.calls[0]["id"] == "T1"
    first, second = server.requests
    assert len(first["tools"]) == 5 and all(t["strict"] for t in first["tools"])
    assert [b["type"] for b in second["messages"][1]["content"]] == ["thinking", "tool_use"]
    assert second["messages"][1]["content"][0]["signature"] == "sig"
    assert "£315.85" in second["messages"][2]["content"][0]["content"]


@pytest.mark.parametrize("make, model, call", [
    (OpenAIModel, "gpt-6.1-terra", openai_call), (ClaudeModel, "claude-opus-5-6", claude_call)])
def test_an_agent_that_never_stops_is_stopped(server, cases, make, model, call):
    server.reply = call()
    with pytest.raises(ModelError):
        investigate(make(model), cases)
    assert len(server.requests) == 5
    choice = server.requests[-1]["tool_choice"]
    assert (choice if isinstance(choice, str) else choice["type"]) == "none"


def test_calls_of_a_refused_answer_do_not_run(server, cases):
    from case_assistant.tools import Toolbox
    server.reply = {**claude_call(), "stop_reason": "refusal"}
    tools = Toolbox(cases["CUS-000664"], cases)
    with pytest.raises(ModelError):
        ClaudeModel("claude-opus-5-6").investigate("rules", "question", tools, Meter(), question="")
    assert not tools.calls


# ---------- A model on your own server ----------

def local_reply(text=None, calls=None, finish="stop"):
    return {"id": "c", "object": "chat.completion", "created": 0, "model": "m", "choices": [
        {"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": text, "tool_calls": calls}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}}


def local_call():
    return local_reply(calls=[{"id": "c1", "type": "function", "function": {
        "name": "search_payments", "arguments": json.dumps(SEARCH)}}], finish="tool_calls")


def test_local(server):
    server.reply = local_reply(json.dumps(ANSWER))
    answer, usage = LocalModel("small-model").generate("rules", "question", Answer)
    assert answer.answered and usage.input_tokens == 100 and usage.cost_usd == 0
    assert server.request["path"] == "/chat/completions"
    assert server.request["body"]["response_format"]["type"] == "json_schema"


def test_local_agent(server, cases):
    server.replies = [local_call(), local_reply(json.dumps(FOUND))]
    answer, tools, _ = investigate(LocalModel("small-model"), cases)
    assert answer.answered and tools.calls[0]["id"] == "T1"
    second = server.requests[1]["messages"]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "tool"] and "£315.85" in second[3]["content"]


@pytest.mark.parametrize("reply", [local_reply("not json"), local_reply("{", finish="length"), local_reply(None)])
def test_a_local_model_that_ignores_the_format_is_an_error(server, reply):
    server.reply = reply
    with pytest.raises(ModelError):
        LocalModel("small-model").generate("rules", "question", Answer)


def test_a_local_agent_that_never_stops_is_stopped(server, cases):
    server.reply = local_call()
    with pytest.raises(ModelError):
        investigate(LocalModel("small-model"), cases)
    assert len(server.requests) == 5 and server.requests[-1]["tool_choice"] == "none"


def test_a_local_model_needs_a_name():
    with pytest.raises(ValueError, match="LOCAL_MODEL"):
        get_model("local")
