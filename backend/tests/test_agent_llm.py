"""LLM backends against a mocked loopback HTTP server: Ollama /api/chat and llama.cpp /v1/chat/completions."""
from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from b_fixtures import S, conn, demo  # noqa: F401
from thadayam import agent, analysis
from thadayam.agent import LLMClient, LLMUnavailable
from thadayam.agent import llm as llm_mod


class Mock:
    """Scripted server. `script` is a list of callables(request_json) -> response dict, consumed in order (last one repeats)."""

    def __init__(self, flavour: str):
        self.flavour, self.script, self.requests = flavour, [], []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                if self.path in ("/api/tags", "/v1/models"):
                    self._send(200, {"models": [{"name": "qwen2.5:7b-instruct", "digest": "sha256:abc"}], "data": []})
                else:
                    self._send(404, {})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append((self.path, body))
                step = outer.script[min(len(outer.requests) - 1, len(outer.script) - 1)]
                self._send(200, step(body))

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}" + ("/v1" if self.flavour == "llamacpp" else "")

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    # ---- response builders
    def tool_call(self, name, args):
        if self.flavour == "ollama":
            return {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}}
        return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}]}

    def text(self, t):
        if self.flavour == "ollama":
            return {"message": {"role": "assistant", "content": t}}
        return {"choices": [{"message": {"role": "assistant", "content": t}}]}


@pytest.fixture(params=["ollama", "llamacpp"])
def mock(request):
    m = Mock(request.param)
    yield m
    m.close()


def client(m: Mock, **kw):
    return LLMClient(m.flavour, model="qwen2.5:7b-instruct", base_url=m.url, **kw)


def tool_msgs(body):
    return [x for x in body["messages"] if x["role"] == "tool"]


def good_script(m, final):
    def step1(b):
        return m.tool_call("top_contacts", {"number": S, "limit": 3})

    def step2(b):
        return m.text(final)
    m.script = [step1, step2]


def test_round_trip_tool_calling(conn, demo, mock):
    good_script(mock, "The most frequent contact of 9840011122 is 9444400001 with 41 calls [1].")
    user = {"id": demo.user_id, "username": "io_test"}
    r = agent.answer(conn, demo.case_a, user, f"Who does {S} call the most?", llm=client(mock))
    assert r["mode"] == "llm" and r["model"]["mode"] == "llm" and not r["model"]["fallback"]
    assert r["verification"]["failed"] == [] and "9444400001" in r["content"]
    assert r["tool_calls"] == [{"tool": "top_contacts", "params": {"number": S, "limit": 3}}]
    assert r["citations"] and "[1]" in r["content"]
    path, body = mock.requests[0]
    assert path.endswith("/api/chat" if mock.flavour == "ollama" else "/chat/completions")
    names = {t["function"]["name"] for t in body["tools"]}
    assert {"top_contacts", "money_trail", "call_forwarding", "cross_case_matches"} <= names
    assert body["messages"][0]["role"] == "system" and "ONLY from the results" in body["messages"][0]["content"]
    # second request carries the tool result (with cite markers, no raw _cite) in the provider's format
    _, body2 = mock.requests[1]
    tm = tool_msgs(body2)
    assert len(tm) == 1 and "9444400001" in tm[0]["content"] and '"cite"' in tm[0]["content"] and "_cite" not in tm[0]["content"]
    if mock.flavour == "ollama":
        assert tm[0]["tool_name"] == "top_contacts"
        asst = [x for x in body2["messages"] if x.get("tool_calls")][0]
        assert isinstance(asst["tool_calls"][0]["function"]["arguments"], dict)
    else:
        assert tm[0]["tool_call_id"] == "c1"
        asst = [x for x in body2["messages"] if x.get("tool_calls")][0]
        assert isinstance(asst["tool_calls"][0]["function"]["arguments"], str)
    # stored with model info
    row = conn.execute("SELECT model_name FROM chat_messages WHERE id=%s", (r["id"],)).fetchone()
    assert row["model_name"]


def test_fabricated_number_triggers_one_regeneration_then_ok(conn, demo, mock):
    calls = {"n": 0}

    def s1(b):
        return mock.tool_call("top_contacts", {"number": S})

    def s2(b):
        return mock.text("It called 9876543210 about 99 times [1].")  # fabricated

    def s3(b):
        calls["n"] += 1
        assert any("Verification failed" in str(m.get("content")) for m in b["messages"] if m["role"] == "user")
        return mock.text("The top contact is 9444400001 with 41 calls [1].")
    mock.script = [s1, s2, s3]
    r = agent.answer(conn, demo.case_a, None, f"top contacts of {S}", llm=client(mock))
    assert calls["n"] == 1 and r["mode"] == "llm" and r["verification"]["failed"] == []
    assert "9876543210" not in r["content"]


def test_persistent_fabrication_falls_back_to_template(conn, demo, mock):
    mock.script = [lambda b: mock.tool_call("top_contacts", {"number": S}),
                   lambda b: mock.text("It called 9876543210 about 99 times [1]."),
                   lambda b: mock.text("Still 9876543210 and ₹77,00,000 [1].")]
    r = agent.answer(conn, demo.case_a, None, f"top contacts of {S}", llm=client(mock))
    assert r["mode"] == "template" and r["model"]["fallback"] is True
    assert "9876543210" not in r["content"] and "9444400001" in r["content"] and r["verification"]["failed"] == []
    assert len(mock.requests) == 3  # one call + answer + exactly one regeneration


def test_no_tool_call_uses_template(conn, demo, mock):
    mock.script = [lambda b: mock.text("I think the suspect is guilty.")]
    r = agent.answer(conn, demo.case_a, None, f"top contacts of {S}", llm=client(mock))
    assert r["mode"] == "template" and "guilty" not in r["content"] and r["verification"]["failed"] == []


def test_sensitive_requests_never_reach_the_model(conn, demo, mock):
    mock.script = [lambda b: mock.text("Aadhaar is 123412341234")]
    r = agent.answer(conn, demo.case_a, None, "What is the Aadhaar number of the suspect?", llm=client(mock))
    assert r["refused"] and mock.requests == [] and "123412341234" not in r["content"]


def test_unknown_tool_and_bad_args_are_reported_back(conn, demo, mock):
    mock.script = [lambda b: mock.tool_call("drop_tables", {"x": 1}),
                   lambda b: mock.tool_call("top_contacts", {"number": S}),
                   lambda b: mock.text("Top contact 9444400001, 41 calls [1].")]
    r = agent.answer(conn, demo.case_a, None, f"top contacts of {S}", llm=client(mock))
    assert r["mode"] == "llm"
    assert "error" in tool_msgs(mock.requests[1][1])[0]["content"]


def test_unreachable_server_falls_back_to_template(conn, demo):
    c = LLMClient("ollama", base_url="http://127.0.0.1:9", timeout=1)
    r = agent.answer(conn, demo.case_a, None, f"top contacts of {S}", llm=c)
    assert r["mode"] == "template" and r["model"]["fallback"] and "9444400001" in r["content"]
    with pytest.raises(LLMUnavailable):
        c.chat([{"role": "user", "content": "x"}])
    c2 = LLMClient("llamacpp", base_url="http://127.0.0.1:9/v1", timeout=1)
    assert agent.answer(conn, demo.case_a, None, f"top contacts of {S}", llm=c2)["mode"] == "template"


def test_server_error_mid_conversation_falls_back(conn, demo):
    class Bad(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")
        def do_POST(self):
            self.send_response(500); self.send_header("Content-Length", "0"); self.end_headers()
    srv = HTTPServer(("127.0.0.1", 0), Bad)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = LLMClient("ollama", base_url=f"http://127.0.0.1:{srv.server_address[1]}")
        r = agent.answer(conn, demo.case_a, None, f"top contacts of {S}", llm=c)
        assert r["mode"] == "template" and r["model"]["fallback"]
    finally:
        srv.shutdown(); srv.server_close()


def test_tamil_answer_language_instruction(conn, demo, mock):
    good_script(mock, "9444400001 என்ற எண்ணுக்கு 41 அழைப்புகள் [1].")
    r = agent.answer(conn, demo.case_a, None, f"{S} எண்ணின் அதிகம் தொடர்பு கொண்ட எண்கள்", llm=client(mock))
    assert r["mode"] == "llm" and r["lang"] == "ta"
    assert "Tamil" in mock.requests[0][1]["messages"][0]["content"]


def test_loopback_only():
    with pytest.raises(ValueError):
        LLMClient("ollama", base_url="http://example.com:11434")


def test_env_configuration(monkeypatch):
    monkeypatch.delenv("THADAYAM_LLM", raising=False)
    assert LLMClient().backend == "none" and not LLMClient().active
    monkeypatch.setenv("THADAYAM_LLM", "ollama")
    monkeypatch.setenv("THADAYAM_MODEL", "llama3.1:8b")
    c = llm_mod.get_client()
    assert c.backend == "ollama" and c.model == "llama3.1:8b"
    monkeypatch.setenv("THADAYAM_LLM", "bogus")
    assert LLMClient().backend == "none"


def test_model_info_none_and_sha_cached(tmp_path, monkeypatch):
    info = LLMClient("none").model_info()
    assert info["backend"] == "none" and info["sha256"] and info["name"]
    f = tmp_path / "m.gguf"
    f.write_bytes(b"gguf-bytes" * 1000)
    want = hashlib.sha256(f.read_bytes()).hexdigest()
    c = LLMClient("llamacpp", model="m-q4", model_path=str(f), base_url="http://127.0.0.1:9/v1")
    assert c.model_info()["sha256"] == want
    n = {"calls": 0}
    real = llm_mod.hashlib.sha256

    def counting(*a, **k):
        n["calls"] += 1
        return real(*a, **k)
    monkeypatch.setattr(llm_mod.hashlib, "sha256", counting)
    c.model_info(); c.model_info()
    assert n["calls"] == 0  # cached, file not re-read


def test_ollama_model_info_uses_server_digest(mock):
    if mock.flavour != "ollama":
        pytest.skip("ollama only")
    info = client(mock).model_info()
    assert info["sha256"] == "sha256:abc" and info["name"] == "qwen2.5" and info["version"] == "7b-instruct"


def test_tool_schemas_valid():
    sch = analysis.tool_schemas()
    assert len(sch) >= 25
    for t in sch:
        assert t["type"] == "function" and t["function"]["name"] in analysis.TOOLS
        assert t["function"]["description"] and t["function"]["parameters"]["type"] == "object"
