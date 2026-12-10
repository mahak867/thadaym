"""LLM client: backends `none` (rule router + templates), `ollama` and `llamacpp`, with native tool calling.

Environment
-----------
THADAYAM_LLM          none | ollama | llamacpp   (default none)
THADAYAM_MODEL        model name (ollama tag, or label for llama.cpp)
THADAYAM_MODEL_PATH   GGUF file; its SHA-256 is computed once and cached (release identification, FR-15)
THADAYAM_OLLAMA_URL   default http://127.0.0.1:11434
THADAYAM_LLAMACPP_URL default http://127.0.0.1:8080/v1
THADAYAM_LLM_TIMEOUT  read timeout in seconds (default 90)

Only loopback URLs are accepted. Any transport problem raises ``LLMUnavailable`` and the agent falls back to the
deterministic template answer, so the app always works with the backend `none`.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

NONE_NAME, NONE_VERSION = "thadayam-rules", "1.0.0"
DEFAULT_MODEL = "qwen2.5:7b-instruct"

SYSTEM_PROMPT = """You are Thadayam, an offline investigation assistant for Tamil Nadu Police officers.
RULES (strict):
1. Answer ONLY from the results returned by the tools. Never use outside knowledge about people, numbers or events.
2. NEVER compute, estimate, sum, count or round anything yourself. Counts, totals, rankings, dates and amounts must be
   copied exactly from tool results. If a figure is not in a tool result, do not state it.
3. Cite every fact with the citation marker given in the tool result, for example [3]. Put the marker right after the fact.
4. If the tools return no data, or the question cannot be answered from the case records, reply exactly that the information
   is not in the case records (Tamil: "இந்த வழக்கின் பதிவுகளில் இந்த தகவல் இல்லை", English: "This is not in the case records")
   and say what data is available. Never guess. Refuse requests for Aadhaar/ID numbers, addresses or details of people that
   are not in a CAF or statement of this case.
5. Reply in the language of the user's question (Tamil, English, or the dominant language if mixed). Keep phone numbers,
   account numbers and IMEIs as digits.
6. Findings such as night activity, rapid pass-through, round amounts, SIM-box, forwarding and cross-case matches are
   indicators for the Investigating Officer to verify, not conclusions of guilt. Say so.
7. Be concise and use a formal police-report register."""


class LLMUnavailable(RuntimeError):
    """The model server could not be reached, timed out, or answered with something unusable."""


_SHA_CACHE: dict[tuple, str] = {}


def file_sha256(path: str) -> str:
    """SHA-256 of a (large) model file; computed once per (path, size, mtime) and cached."""
    p = Path(path)
    st = p.stat()
    key = (str(p.resolve()), st.st_size, st.st_mtime_ns)
    if key not in _SHA_CACHE:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _SHA_CACHE[key] = h.hexdigest()
    return _SHA_CACHE[key]


_RULES_SHA: str | None = None


def rules_sha256() -> str:
    """Hash of the code that makes up the `none` backend (router, templates, verifier, analysis tools)."""
    global _RULES_SHA
    if _RULES_SHA is None:
        root = Path(__file__).resolve().parent.parent
        h = hashlib.sha256()
        for sub in ("agent", "analysis"):
            for f in sorted((root / sub).glob("*.py")):
                h.update(f.name.encode())
                h.update(f.read_bytes())
        _RULES_SHA = h.hexdigest()
    return _RULES_SHA


def _loopback(url: str) -> str:
    host = urlparse(url).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError(f"LLM URL must be loopback (offline operation): {url}")
    return url.rstrip("/")


class LLMClient:
    """Chat + tool-calling client. ``backend`` is one of none | ollama | llamacpp."""

    def __init__(self, backend: str | None = None, model: str | None = None, model_path: str | None = None,
                 base_url: str | None = None, timeout: float | None = None):
        self.backend = (backend or os.environ.get("THADAYAM_LLM", "none")).strip().lower()
        if self.backend not in ("none", "ollama", "llamacpp"):
            self.backend = "none"
        self.model = model or os.environ.get("THADAYAM_MODEL") or (DEFAULT_MODEL if self.backend == "ollama" else "local-model")
        self.model_path = model_path or os.environ.get("THADAYAM_MODEL_PATH") or None
        default_url = {"ollama": "http://127.0.0.1:11434", "llamacpp": "http://127.0.0.1:8080/v1"}.get(self.backend, "")
        env_url = os.environ.get("THADAYAM_OLLAMA_URL" if self.backend == "ollama" else "THADAYAM_LLAMACPP_URL")
        self.base_url = _loopback(base_url or env_url or default_url) if self.backend != "none" else ""
        self.timeout = float(timeout or os.environ.get("THADAYAM_LLM_TIMEOUT", 90))
        self._avail: tuple[float, bool] | None = None

    # ------------------------------------------------------------------ info
    @property
    def active(self) -> bool:
        return self.backend != "none"

    def available(self, max_age: float = 15.0) -> bool:
        """Is the model server answering? (`none` is always available.) Result cached for `max_age` seconds."""
        if self.backend == "none":
            return True
        now = time.monotonic()
        if self._avail and now - self._avail[0] < max_age:
            return self._avail[1]
        url = f"{self.base_url}/api/tags" if self.backend == "ollama" else f"{self.base_url}/models"
        try:
            ok = httpx.get(url, timeout=httpx.Timeout(2.0)).status_code == 200
        except httpx.HTTPError:
            ok = False
        self._avail = (now, ok)
        return ok

    def model_info(self) -> dict:
        """{"name","version","sha256","backend","available"} logged with every chat message and document."""
        if self.backend == "none":
            return {"name": NONE_NAME, "version": NONE_VERSION, "sha256": rules_sha256(), "backend": "none", "available": True}
        sha = None
        if self.model_path and Path(self.model_path).is_file():
            sha = file_sha256(self.model_path)
        name, _, tag = self.model.partition(":")
        version = tag or "unknown"
        if sha is None and self.backend == "ollama" and self.available():
            try:
                for m in httpx.get(f"{self.base_url}/api/tags", timeout=2.0).json().get("models", []):
                    if m.get("name") == self.model or m.get("model") == self.model:
                        sha = m.get("digest")
            except (httpx.HTTPError, ValueError):
                pass
        return {"name": name if self.backend == "ollama" else self.model, "version": version, "sha256": sha,
                "backend": self.backend, "available": self.available()}

    # ------------------------------------------------------------------ wire formats
    def _wire(self, messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            if m["role"] == "assistant" and m.get("tool_calls"):
                if self.backend == "ollama":
                    out.append({"role": "assistant", "content": m.get("content") or "",
                                "tool_calls": [{"function": {"name": c["name"], "arguments": c["arguments"]}} for c in m["tool_calls"]]})
                else:
                    out.append({"role": "assistant", "content": m.get("content") or None,
                                "tool_calls": [{"id": c["id"], "type": "function",
                                                "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)}}
                                               for c in m["tool_calls"]]})
            elif m["role"] == "tool":
                if self.backend == "ollama":
                    out.append({"role": "tool", "content": m["content"], "tool_name": m.get("name", "")})
                else:
                    out.append({"role": "tool", "tool_call_id": m.get("tool_call_id", ""), "content": m["content"]})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        """One model call. Returns {"content": str, "tool_calls": [{"id","name","arguments":dict}]}."""
        if self.backend == "none":
            raise LLMUnavailable("backend none has no model")
        try:
            if self.backend == "ollama":
                body = {"model": self.model, "messages": self._wire(messages), "stream": False, "options": {"temperature": 0}}
                if tools:
                    body["tools"] = tools
                r = httpx.post(f"{self.base_url}/api/chat", json=body, timeout=httpx.Timeout(self.timeout, connect=3.0))
                r.raise_for_status()
                msg = r.json().get("message") or {}
                calls = [{"id": f"call_{i}", "name": c["function"]["name"], "arguments": _args(c["function"].get("arguments"))}
                         for i, c in enumerate(msg.get("tool_calls") or [])]
            else:
                body = {"model": self.model, "messages": self._wire(messages), "temperature": 0}
                if tools:
                    body["tools"] = tools
                    body["tool_choice"] = "auto"
                r = httpx.post(f"{self.base_url}/chat/completions", json=body, timeout=httpx.Timeout(self.timeout, connect=3.0))
                r.raise_for_status()
                msg = (r.json().get("choices") or [{}])[0].get("message") or {}
                calls = [{"id": c.get("id") or f"call_{i}", "name": c["function"]["name"], "arguments": _args(c["function"].get("arguments"))}
                         for i, c in enumerate(msg.get("tool_calls") or [])]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            self._avail = (time.monotonic(), False)
            raise LLMUnavailable(f"{self.backend}: {e}") from e
        return {"content": (msg.get("content") or "").strip(), "tool_calls": calls}

    def converse(self, messages: list[dict], tools: list[dict], run_tool: Callable[[str, dict], str],
                 max_rounds: int = 4) -> dict:
        """Tool-calling loop. `run_tool(name, args)` returns the JSON string fed back to the model.

        Returns {"content", "calls": [{"tool","params"}], "messages"}; raises LLMUnavailable on transport failure.
        """
        msgs = list(messages)
        calls_done: list[dict] = []
        for _ in range(max_rounds):
            out = self.chat(msgs, tools)
            if not out["tool_calls"]:
                return {"content": out["content"], "calls": calls_done, "messages": msgs}
            msgs.append({"role": "assistant", "content": out["content"], "tool_calls": out["tool_calls"]})
            for c in out["tool_calls"]:
                calls_done.append({"tool": c["name"], "params": c["arguments"]})
                msgs.append({"role": "tool", "name": c["name"], "tool_call_id": c["id"], "content": run_tool(c["name"], c["arguments"])})
        out = self.chat(msgs, None)  # out of rounds: force a final answer without tools
        return {"content": out["content"], "calls": calls_done, "messages": msgs}


def _args(a: Any) -> dict:
    if isinstance(a, str):
        a = json.loads(a or "{}")
    return a if isinstance(a, dict) else {}


def get_client() -> LLMClient:
    """Client configured from the environment (fresh each call so env changes take effect)."""
    return LLMClient()
