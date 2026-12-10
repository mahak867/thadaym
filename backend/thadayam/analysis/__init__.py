"""Deterministic analysis tools (no LLM). Every figure an answer states comes from here.

``TOOLS[name] = (fn, json_schema, description_en)`` and ``fn(conn, case_id, **params) -> ToolResult`` where
``ToolResult = {"tool","params","summary","rows":[{..., "_cite": Citation}],"facts":[str]}``.
"""
from __future__ import annotations


from .common import (INDICATOR_NOTE_EN, INDICATOR_NOTE_TA, TOOLS, ToolResult, collect_cites, collect_facts, district_of,
                     inr, make_result, norm_phone)
from . import telecom, money as _money, network  # noqa: F401  (registers tools)
from .money import money_trail
from .network import links
from .telecom import tower_path

__all__ = ["TOOLS", "ToolResult", "ToolError", "call_tool", "links", "money_trail", "tower_path", "collect_cites",
           "INDICATOR_NOTE_EN", "INDICATOR_NOTE_TA", "inr", "district_of", "tool_schemas"]

# tool-name aliases used by the wrapper; `analysis.money_trail` / `analysis.tower_path` keep the contract signatures
_PHONE_KEYS = {"number", "contact"}


class ToolError(ValueError):
    """Raised for unknown tools or unusable parameters."""


def call_tool(conn, case_id: int, name: str, params: dict | None = None) -> ToolResult:
    """Validate parameters against the tool signature and run it. Unknown keys are dropped; phones are normalised."""
    if name not in TOOLS:
        raise ToolError(f"unknown tool {name!r}")
    fn, schema, _ = TOOLS[name]
    allowed = set(schema["properties"])
    clean = {}
    for k, v in (params or {}).items():
        if k not in allowed or v in (None, ""):
            continue
        if k in _PHONE_KEYS:
            v = norm_phone(v)
        clean[k] = v
    missing = [r for r in schema["required"] if r not in clean]
    if missing:
        raise ToolError(f"{name}: missing {missing}")
    return fn(conn, case_id, **clean)


def tool_schemas() -> list[dict]:
    """OpenAI/Ollama style function specs for every registered tool."""
    return [{"type": "function", "function": {"name": n, "description": d, "parameters": s}} for n, (_, s, d) in TOOLS.items()]
