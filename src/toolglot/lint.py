"""Check a schema against a target's rules without changing it.

The linter is written separately from the transformer on purpose: ``fix()`` runs it on
its own output, so a rule the transformer forgot shows up as an unfixable problem
instead of a 400 from the provider.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .targets import ANNOTATIONS, Target
from .transform import (
    _ALLOWED_ESCAPES,
    _LOOKAROUND,
    DICT_KEYS,
    GEMINI_OPENAPI_FORMATS,
    LIST_KEYS,
    ONE_KEYS,
    child,
    find_cycles,
    types_of,
)


@dataclass(frozen=True)
class Issue:
    path: str
    keyword: str
    message: str

    def __str__(self) -> str:
        return f"{self.path or '<root>'}: {self.keyword}: {self.message}"


def lint(schema: Any, target: Target) -> List[Issue]:
    issues: List[Issue] = []
    if target.name == "generic":
        return issues
    if not isinstance(schema, dict):
        return [Issue("", "type", "tool schema must be a JSON object")]
    t = target

    def add(path: str, kw: str, msg: str) -> None:
        issues.append(Issue(path, kw, msg))

    if t.root_must_be_object and types_of(schema) != ["object"]:
        add("", "type", 'tool input schema must have type "object"')
    if not t.root_combinators:
        for kw in ("anyOf", "oneOf", "allOf"):
            if kw in schema:
                add("", kw, f"{kw} is not allowed at the top level")
    has_ref = '"$ref"' in json.dumps(schema)
    if has_ref and not t.refs:
        add("", "$ref", "references must be inlined")
    if has_ref and not t.recursion and find_cycles(schema):
        add("", "$ref", "recursive references are not supported")

    def walk(n: Any, path: str) -> None:
        if not isinstance(n, dict):
            return
        for k in n:
            if not t.supports(k):
                add(path, k, "keyword not supported")
        ty = types_of(n)
        if t.union_style == "nullable" and isinstance(n.get("type"), list):
            add(path, "type", "type arrays are not supported; use a single type with nullable")
        if t.union_style == "nullable":
            for kw in ("anyOf", "oneOf"):
                if any(isinstance(b, dict) and types_of(b) == ["null"] for b in n.get(kw) or []):
                    add(path, kw, "null branch must be written as nullable: true")
        if t.needs_type and not ty and not any(k in n for k in ("anyOf", "oneOf", "allOf", "$ref")):
            add(path, "type", "schema must specify a type")
        if t.enum_needs_type and ("enum" in n or "const" in n) and not ty:
            add(path, "type", "enum needs a type")
        if t.enum_strings_only and isinstance(n.get("enum"), list) and any(
                not isinstance(v, str) for v in n["enum"]):
            add(path, "enum", "enum values must be strings")
        if t.primitive_enums_only and isinstance(n.get("enum"), list) and any(
                isinstance(v, (dict, list)) for v in n["enum"]):
            add(path, "enum", "enum values must be primitives")
        if t.anyof_needs_sibling_type and "anyOf" in n and "type" not in n:
            add(path, "anyOf", "anyOf needs a sibling type")
        if t.anyof_branches_need_type:
            for kw in ("anyOf", "oneOf"):
                br = n.get(kw)
                if isinstance(br, list):
                    if "type" in n:
                        add(path, kw, "type must be defined in the branches, not the parent")
                    for i, b in enumerate(br):
                        if isinstance(b, dict) and "type" not in b and "$ref" not in b and not any(
                                k in b for k in ("anyOf", "oneOf", "allOf")):
                            add(child(path, f"{kw}[{i}]"), "type", "anyOf branch needs a type")
        if isinstance(n.get("items"), list) and t.tuples != "keep":
            add(path, "items", "tuple form items[] is not valid here")
        if t.tuples == "items_anyof" and "prefixItems" in n:
            add(path, "prefixItems", "prefixItems is not supported")
        if t.strict_objects and ("object" in ty or "properties" in n):
            if n.get("additionalProperties") is not False:
                add(path, "additionalProperties", "strict mode requires additionalProperties: false")
            props = n.get("properties")
            if props is None:
                add(path, "properties", "strict mode requires properties")
            elif t.all_required:
                req = set(n.get("required") or [])
                miss = [k for k in props if k not in req]
                if miss:
                    add(path, "required", f"strict mode requires every property: missing {miss}")
        if t.object_needs_properties and "object" in ty and "properties" not in n:
            add(path, "properties", "object schema missing properties")
        if t.required_must_exist and isinstance(n.get("required"), list):
            props = n.get("properties") or {}
            for r in n["required"]:
                if r not in props:
                    add(path, "required", f"required property {r!r} is not defined")
        fmts = t.formats if t.formats is not None else (GEMINI_OPENAPI_FORMATS if t.name == "gemini-openapi"
                                                         else None)
        if fmts is not None and isinstance(n.get("format"), str) and n["format"] not in fmts:
            add(path, "format", f"format {n['format']!r} not supported")
        pat = n.get("pattern")
        if isinstance(pat, str):
            if t.patterns == "no_lookaround" and _LOOKAROUND.search(pat):
                add(path, "pattern", "lookaround/backreferences not supported")
            if t.patterns == "anchored_simple" and (not (pat.startswith("^") and pat.endswith("$"))
                                                    or _ALLOWED_ESCAPES.search(pat) or _LOOKAROUND.search(pat)):
                add(path, "pattern", "pattern must be anchored and use only simple escapes")
        if t.max_string_length and isinstance(n.get("maxLength"), int) and n["maxLength"] > t.max_string_length:
            add(path, "maxLength", f"maxLength above {t.max_string_length}")
        if t.max_min_items is not None and isinstance(n.get("minItems"), int) and n["minItems"] > t.max_min_items:
            add(path, "minItems", f"minItems above {t.max_min_items}")
        for kw in DICT_KEYS:
            if isinstance(n.get(kw), dict):
                for k, v in n[kw].items():
                    walk(v, child(path, k) if kw == "properties" else child(path, f"{kw}.{k}"))
        for kw in ONE_KEYS:
            if isinstance(n.get(kw), dict):
                walk(n[kw], child(path, "[]" if kw == "items" else kw))
        for kw in LIST_KEYS + ("items",):
            if isinstance(n.get(kw), list):
                for i, v in enumerate(n[kw]):
                    walk(v, child(path, f"{kw}[{i}]"))

    walk(schema, "")
    # annotations inside data-only positions are fine; drop issues for annotation keywords that a target
    # tolerates implicitly (only reported when the target forbids them via an allowlist).
    return [i for i in issues if not (i.keyword in ANNOTATIONS and t.allowed is None and i.keyword not in
                                      t.unsupported)]


def count_params(schema: Dict[str, Any]) -> Dict[str, int]:
    """Count optional and union-typed parameters (Anthropic strict-mode limits)."""
    optional = unions = 0

    def walk(n: Any) -> None:
        nonlocal optional, unions
        if not isinstance(n, dict):
            return
        props = n.get("properties")
        if isinstance(props, dict):
            req = set(n.get("required") or [])
            for k, v in props.items():
                if k not in req:
                    optional += 1
                if isinstance(v, dict) and (isinstance(v.get("type"), list) and len(v["type"]) > 1
                                            or "anyOf" in v or "oneOf" in v):
                    unions += 1
                walk(v)
        for kw in ("items", "additionalProperties"):
            walk(n.get(kw))
        for kw in ("anyOf", "oneOf", "allOf", "prefixItems"):
            for b in n.get(kw) or []:
                walk(b)
        for d in ("$defs", "definitions"):
            for v in (n.get(d) or {}).values():
                walk(v)

    walk(schema)
    return {"optional_params": optional, "union_params": unions}


def measure(schema: Dict[str, Any]) -> Dict[str, int]:
    """Sizes relevant to OpenAI strict-mode limits."""
    props = enum_vals = 0
    max_depth = 0

    def walk(n: Any, depth: int) -> None:
        nonlocal props, enum_vals, max_depth
        if not isinstance(n, dict):
            return
        max_depth = max(max_depth, depth)
        if isinstance(n.get("properties"), dict):
            props += len(n["properties"])
            for v in n["properties"].values():
                walk(v, depth + 1)
        if isinstance(n.get("enum"), list):
            enum_vals += len(n["enum"])
        for kw in ("items", "additionalProperties"):
            walk(n.get(kw), depth + 1)
        for kw in ("anyOf", "oneOf", "allOf", "prefixItems"):
            for b in n.get(kw) or []:
                walk(b, depth)
        for d in ("$defs", "definitions"):
            for v in (n.get(d) or {}).values():
                walk(v, depth)

    walk(schema, 0)
    return {"properties": props, "depth": max_depth, "enum_values": enum_vals,
            "schema_chars": len(json.dumps(schema))}


def first_issue(schema: Any, target: Target) -> Optional[Issue]:
    found = lint(schema, target)
    return found[0] if found else None
