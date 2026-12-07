"""Check toolglot's rules against the live provider APIs.

For each feature schema in :data:`CORPUS` this sends one tiny request with the raw schema
and one with ``toolglot.fix()``'s output, then compares what the API did with what the
rules predict:

* ``rule-missing``: the rules say "accepted" but the API rejected the raw schema.
* ``rule-too-strict``: the rules say "rejected" but the API accepted it (toolglot is
  rewriting something that works; consider relaxing the rule).
* ``FIX-REJECTED``: the API rejected toolglot's output. This is a bug.

Usage (keys from the environment; nothing is printed or saved)::

    GEMINI_API_KEY=... python -m toolglot.probe --provider gemini --model gemini-2.5-flash
    python -m toolglot.probe --provider anthropic --model claude-haiku-4-5 --strict --json out.json

Exit codes: 0 = rules match, 1 = rule drift, 2 = toolglot's output was rejected,
3 = no request reached schema validation (bad key, unknown model, network error).

Costs: requests use 1–16 output tokens; rejected requests are normally not billed.
Gemini validates the schema before the key, so a dummy key often gives a real verdict.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from . import targets as _t
from .core import fix
from .lint import lint
from .report import UnfixableSchema

CORPUS: Dict[str, Dict[str, Any]] = {
    "plain": {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
    "nullable_anyof": {"type": "object", "properties": {"n": {"anyOf": [{"type": "integer"}, {"type": "null"}]}}},
    "type_array": {"type": "object", "properties": {"n": {"type": ["integer", "null"]}}},
    "min_max": {"type": "object", "properties": {"n": {"type": "integer", "minimum": 0, "maximum": 10}}},
    "min_max_length": {"type": "object", "properties": {"s": {"type": "string", "minLength": 1, "maxLength": 50}}},
    "exclusive_min": {"type": "object", "properties": {"n": {"type": "number", "exclusiveMinimum": 0}}},
    "unique_items": {"type": "object", "properties": {"a": {"type": "array", "items": {"type": "string"},
                                                            "uniqueItems": True}}},
    "enum_no_type": {"type": "object", "properties": {"e": {"enum": ["a", "b"]}}},
    "enum_mixed": {"type": "object", "properties": {"e": {"enum": [10, 30, "never"]}}},
    "enum_bool_true": {"type": "object", "properties": {"ok": {"type": "boolean", "enum": [True]}}},
    "const": {"type": "object", "properties": {"k": {"const": "fixed"}}},
    "empty_any": {"type": "object", "properties": {"v": {}}},
    "pattern_props_catchall": {"type": "object", "properties": {"args": {"type": "object",
                                                                         "patternProperties": {"^.*$": {}}}}},
    "additional_props_true": {"type": "object", "properties": {"m": {"type": "object",
                                                                     "additionalProperties": True}}},
    "tuple_draft07": {"type": "object", "properties": {"size": {"type": "array", "items": [{"type": "integer"},
                                                                                           {"type": "integer"}]}}},
    "allof": {"type": "object", "properties": {"x": {"allOf": [{"type": "string"}, {"minLength": 1}]}}},
    "root_anyof": {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
                   "anyOf": [{"required": ["a"]}, {"required": ["b"]}]},
    "anyof_untyped_branches": {"type": "object", "properties": {"t": {"type": "object", "properties": {
        "a": {"type": "string"}, "b": {"type": "string"}}, "anyOf": [{"required": ["a"]}, {"required": ["b"]}]}}},
    "refs": {"type": "object", "properties": {"p": {"$ref": "#/$defs/P"}}, "$defs": {"P": {
        "type": "object", "properties": {"x": {"type": "string"}}}}},
    "recursive": {"type": "object", "properties": {"node": {"$ref": "#/$defs/N"}}, "$defs": {"N": {
        "type": "object", "properties": {"kids": {"type": "array", "items": {"$ref": "#/$defs/N"}}}}}},
    "format_uuid": {"type": "object", "properties": {"id": {"type": "string", "format": "uuid"}}},
    "unanchored_pattern": {"type": "object", "properties": {"k": {"type": "string", "pattern": "\\S"}}},
    "no_params": {"type": "object"},
    "default_value": {"type": "object", "properties": {"n": {"type": "integer", "default": 3}}},
}


def _post(url: str, body: Dict[str, Any], headers: Dict[str, str], timeout: float = 60) -> Tuple[int, str]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode(errors="replace")[:2000]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:2000]
    except Exception as e:  # network errors
        return 0, str(e)


def _send(provider: str, model: str, schema: Dict[str, Any], strict: bool, field: str) -> Tuple[int, str]:
    prompt = "Reply with the single word ok."
    if provider == "gemini":
        key = os.environ.get("GEMINI_API_KEY", "dummy-key")
        decl = {"name": "probe", "description": "probe tool", field: schema}
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "tools": [{"functionDeclarations": [decl]}], "generationConfig": {"maxOutputTokens": 1}}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        return _post(url, body, {"x-goog-api-key": key})
    if provider == "anthropic":
        tool: Dict[str, Any] = {"name": "probe", "description": "probe tool", "input_schema": schema}
        if strict:
            tool["strict"] = True
        headers = {"x-api-key": os.environ.get("ANTHROPIC_API_KEY", ""), "anthropic-version": "2023-06-01"}
        if os.environ.get("ANTHROPIC_BETA"):
            headers["anthropic-beta"] = os.environ["ANTHROPIC_BETA"]
        body = {"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": prompt}], "tools": [tool]}
        return _post("https://api.anthropic.com/v1/messages", body, headers)
    bases = {"openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
             "deepseek": ("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY"),
             "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
             "moonshot": ("https://api.moonshot.ai/v1", "MOONSHOT_API_KEY")}
    base, env = bases[provider]
    fn: Dict[str, Any] = {"name": "probe", "description": "probe tool", "parameters": schema}
    if strict:
        fn["strict"] = True
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "tools": [{"type": "function", "function": fn}]}
    body["max_completion_tokens" if provider == "openai" else "max_tokens"] = 16
    return _post(f"{base}/chat/completions", body, {"authorization": f"Bearer {os.environ.get(env, '')}"})


def _verdict(status: int, text: str) -> str:
    if status == 200:
        return "accepted"
    if status == 400 or status == 422:
        return "rejected"
    if status in (401, 403):
        return "auth"
    if status == 404:
        return "no-model"
    if status == 429:
        return "rate-limited"
    return f"error-{status}"


def target_for(provider: str, strict: bool, field: str) -> _t.Target:
    name = {"gemini": "gemini" if field == "parametersJsonSchema" else "gemini-openapi",
            "openrouter": "gemini-openapi", "anthropic": "anthropic", "openai": "openai",
            "deepseek": "deepseek", "moonshot": "kimi"}[provider]
    t = _t.get(name)
    return _t.strict_variant(t) if strict else t


def run(provider: str, model: str, *, strict: bool = False, field: str = "parametersJsonSchema",
        cases: Optional[List[str]] = None, pause: float = 0.5) -> List[Dict[str, Any]]:
    tgt = target_for(provider, strict, field)
    rows = []
    for name, schema in CORPUS.items():
        if cases and name not in cases:
            continue
        predicted = "accepted" if not lint(schema, tgt) else "rejected"
        st, body = _send(provider, model, schema, strict, field)
        raw = _verdict(st, body)
        time.sleep(pause)
        try:
            fixed, _ = fix(schema, target=tgt.name)
            st2, body2 = _send(provider, model, fixed, strict, field)
            fixed_v = _verdict(st2, body2)
            time.sleep(pause)
        except UnfixableSchema as e:
            fixed_v, body2 = "withheld", str(e)
        note = ""
        if raw in ("accepted", "rejected") and raw != predicted:
            note = "rule-missing" if raw == "rejected" else "rule-too-strict"
        if fixed_v == "rejected":
            note = (note + " FIX-REJECTED").strip()
        rows.append({"case": name, "target": tgt.name, "predicted": predicted, "raw": raw, "fixed": fixed_v,
                     "note": note, "raw_error": body[:300] if raw == "rejected" else "",
                     "fixed_error": body2[:300] if fixed_v == "rejected" else ""})
    return rows


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m toolglot.probe", description=__doc__.split("\n\n")[0])
    p.add_argument("--provider", required=True, choices=["gemini", "anthropic", "openai", "deepseek", "openrouter",
                                                         "moonshot"])
    p.add_argument("--model", required=True)
    p.add_argument("--strict", action="store_true")
    p.add_argument("--field", default="parametersJsonSchema", choices=["parametersJsonSchema", "parameters"],
                   help="Gemini only: which declaration field to use")
    p.add_argument("--case", action="append", help="only run these corpus cases")
    p.add_argument("--json", help="write results to this file")
    a = p.parse_args(argv)
    rows = run(a.provider, a.model, strict=a.strict, field=a.field, cases=a.case)
    print(f"{'case':<26} {'predicted':<10} {'raw':<12} {'fixed':<12} note")
    for r in rows:
        print(f"{r['case']:<26} {r['predicted']:<10} {r['raw']:<12} {r['fixed']:<12} {r['note']}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"provider": a.provider, "model": a.model, "strict": a.strict, "field": a.field,
                       "date": time.strftime("%Y-%m-%d"), "rows": rows}, fh, indent=2)
    bad = [r for r in rows if "FIX-REJECTED" in r["note"]]
    drift = [r for r in rows if r["note"].startswith("rule-")]
    if bad:
        return 2
    if drift:
        return 1
    if rows and not any(r["raw"] in ("accepted", "rejected") for r in rows):
        print(f"no case reached schema validation (first result: {rows[0]['raw']}); check the key and model",
              file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
