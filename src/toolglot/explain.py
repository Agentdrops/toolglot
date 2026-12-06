"""Turn a provider's schema-rejection error into a clear message and a one-line fix."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, List, Optional

ISSUES_URL = "https://github.com/Agentdrops/toolglot/issues"


@dataclass(frozen=True)
class Explanation:
    provider: str
    target: Optional[str]
    tool: Optional[str]
    location: Optional[str]
    keyword: Optional[str]
    message: str
    fix: Optional[str]

    def __str__(self) -> str:
        where = " ".join(x for x in (f"tool {self.tool!r}" if self.tool else None,
                                      f"at {self.location}" if self.location else None) if x)
        lines = [f"{self.provider} rejected the tool schema{(' (' + where + ')') if where else ''}: {self.message}"]
        if self.fix:
            lines.append(f"Fix: {self.fix}")
        lines.append(f"If toolglot.fix() was already used, please report it: {ISSUES_URL}")
        return "\n".join(lines)


def _patch(target: Optional[str], kw: Optional[str]) -> Optional[str]:
    if target and kw:
        return (f'run tools through toolglot.fix(..., target="{target}"); if it still fails: '
                f'toolglot.rules.patch("{target}", unsupported=["{kw}"])')
    if target:
        return f'run tools through toolglot.fix(..., target="{target}")'
    return None


Rule = Callable[[str], Optional[Explanation]]
_RULES: List[Rule] = []


def _rule(f: Rule) -> Rule:
    _RULES.append(f)
    return f


@_rule
def _gemini_unknown(e: str) -> Optional[Explanation]:
    m = re.search(r"Unknown name \\?\"([\w$]+)\\?\" at '([^']*function_declarations\[(\d+)\][^']*)'", e)
    if m:
        return Explanation("Gemini", "gemini-openapi", None, m.group(2), m.group(1),
                           f'keyword "{m.group(1)}" is not supported (function #{m.group(3)})',
                           _patch("gemini-openapi", m.group(1)))
    return None


@_rule
def _gemini_no_type(e: str) -> Optional[Explanation]:
    m = re.search(r"`([^`]+)` functionDeclaration `([^`]+)` schema didn't specify the schema type field", e) or \
        re.search(r"functionDeclaration `([^`]+)` schema didn't specify the schema type field", e)
    if m:
        tool, loc = (m.group(1), m.group(2)) if m.lastindex == 2 else (None, m.group(1))
        return Explanation("Gemini", "gemini-openapi", tool, loc, "type",
                           "a property has no type (often enum-only, anyOf-only or {} schemas)",
                           _patch("gemini-openapi", None))
    return None


@_rule
def _gemini_required(e: str) -> Optional[Explanation]:
    m = re.search(r"function_declarations\[(\d+)\]\.parameters(\.[\w.\[\]]*)?\.required\[(\d+)\]: property is not "
                  r"defined", e)
    if m:
        return Explanation("Gemini", "gemini-openapi", None, f"function #{m.group(1)}", "required",
                           "a required property is 'not defined'. Usually a sibling property uses something "
                           "Gemini can't read (type arrays, {} / z.any(), enum: [true]), so the whole "
                           "declaration is misread", _patch("gemini-openapi", None))
    return None


@_rule
def _anthropic_top(e: str) -> Optional[Explanation]:
    m = re.search(r"tools\.(\d+)\.(?:custom\.)?input_schema(?:\.type)?: .*?(oneOf, allOf, or anyOf at the top level|"
                  r"Input should be 'object')", e)
    if m:
        return Explanation("Anthropic", "anthropic", None, f"tools[{m.group(1)}]", "anyOf",
                           "top-level oneOf/anyOf/allOf (or non-object input) is not allowed",
                           _patch("anthropic", None))
    if "input_schema does not support oneOf, allOf, or anyOf at the top level" in e:
        return Explanation("Anthropic", "anthropic", None, None, "anyOf",
                           "top-level oneOf/anyOf/allOf is not allowed", _patch("anthropic", None))
    return None


@_rule
def _anthropic_invalid(e: str) -> Optional[Explanation]:
    m = re.search(r"tools\.(\d+)\.(?:custom\.)?input_schema: JSON schema is invalid", e)
    if m:
        return Explanation("Anthropic", "anthropic", None, f"tools[{m.group(1)}]", None,
                           "not valid JSON Schema 2020-12 (common causes: draft-07 tuple items: [..], "
                           "odd patternProperties)", _patch("anthropic", None))
    return None


@_rule
def _openai(e: str) -> Optional[Explanation]:
    m = re.search(r"Invalid schema for function '([^']+)': (.+?)(?:\"|$|\n)", e)
    if not m:
        return None
    tool, msg = m.group(1), m.group(2)
    kw = None
    k = re.search(r"'(\w+)' is (?:not permitted|required to be supplied)", msg)
    if k:
        kw = k.group(1)
    target = "openai-strict" if ("required" in msg or "additionalProperties" in msg or "not permitted" in msg) \
        else "openai"
    loc = re.search(r"In context=\(([^)]*)\)", msg)
    return Explanation("OpenAI", target, tool, loc.group(1) if loc else None, kw, msg.strip(), _patch(target, kw))


@_rule
def _deepseek(e: str) -> Optional[Explanation]:
    m = re.search(r"Invalid tool parameters schema ?: field `(\w+)`: missing field `(\w+)`", e)
    if m:
        return Explanation("DeepSeek", "deepseek", None, None, m.group(1),
                           f"`{m.group(1)}` needs a sibling `{m.group(2)}`", _patch("deepseek", None))
    if "deepseek" in e.lower() and "Invalid schema" in e:
        return Explanation("DeepSeek", "deepseek", None, None, None, "schema rejected", _patch("deepseek", None))
    return None


@_rule
def _moonshot(e: str) -> Optional[Explanation]:
    m = re.search(r"not a valid moonshot flavored json schema, details: <At path '([^']*)': ([^>]*)>", e)
    if m:
        return Explanation("Moonshot/Kimi", "kimi", None, m.group(1), "anyOf", m.group(2), _patch("kimi", None))
    return None


@_rule
def _llamacpp(e: str) -> Optional[Explanation]:
    if "Pattern must start with '^' and end with '$'" in e or "unknown escape" in e:
        return Explanation("llama.cpp", "llamacpp", None, None, "pattern",
                           "regex patterns must be anchored and use simple escapes", _patch("llamacpp", None))
    if "number of repetitions exceeds" in e:
        return Explanation("llama.cpp", "llamacpp", None, None, "maxLength",
                           "a length limit is too large for grammar compilation", _patch("llamacpp", None))
    return None


def explain(error: object) -> Optional[Explanation]:
    """Explain a provider error (exception, response text or string). Returns None if unrecognised."""
    text = str(error)
    body = getattr(error, "body", None) or getattr(error, "response", None)
    if body is not None:
        text = f"{text} {getattr(body, 'text', body)}"
    for r in _RULES:
        out = r(text)
        if out:
            return out
    return None
