"""Investigation agent: router + templates + verifier (+ optional local LLM). Public API: answer, suggestions, legal."""
from __future__ import annotations

from .core import answer, template_answer
from .lang import answer_lang, detect_lang
from .legal_advice import legal
from .llm import LLMClient, LLMUnavailable, get_client
from .router import Plan, route
from .suggest import suggestions
from .verifier import verify

__all__ = ["answer", "template_answer", "suggestions", "legal", "route", "Plan", "verify", "detect_lang", "answer_lang",
           "LLMClient", "LLMUnavailable", "get_client"]
