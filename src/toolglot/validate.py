"""A small JSON Schema validator (draft 2020-12 subset) for checking tool arguments.

toolglot uses it to enforce, after the response, the rules it had to move out of a
provider-facing schema (for example ``minimum`` on Anthropic strict). It covers the
keywords tool schemas use in practice; unknown keywords are ignored.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, List, Optional

_FORMAT_RES = {
    "date-time": re.compile(r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:?\d{2})?$"),
    "date": re.compile(r"^\d{4}-\d{2}-\d{2}$"),
    "time": re.compile(r"^\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:?\d{2})?$"),
    "email": re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
    "uuid": re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"),
    "ipv4": re.compile(r"^((25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(25[0-5]|2[0-4]\d|1?\d?\d)$"),
    "uri": re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:\S+$"),
}


def _type_of(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "integer" if v.is_integer() else "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def _is_type(v: Any, t: str) -> bool:
    actual = _type_of(v)
    return actual == t or (t == "number" and actual == "integer")


def _eq(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    return a == b


class _Validator:
    def __init__(self, root: Dict[str, Any]):
        self.root = root

    def ref(self, ref: str) -> Any:
        if not ref.startswith("#"):
            return {}
        node: Any = self.root
        for part in ref[1:].lstrip("/").split("/"):
            if not part:
                continue
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                return {}
        return node

    def errors(self, v: Any, s: Any, path: str, depth: int = 0) -> List[str]:
        if s is True or s is None or depth > 64:
            return []
        if s is False:
            return [f"{path}: no value is allowed here"]
        if not isinstance(s, dict):
            return []
        out: List[str] = []
        if "$ref" in s:
            out += self.errors(v, self.ref(s["$ref"]), path, depth + 1)
        if v is None and s.get("nullable") is True:
            return out  # OpenAPI-style nullable (Gemini): null is allowed whatever else the node says
        t = s.get("type")
        if t is not None:
            types = t if isinstance(t, list) else [t]
            if s.get("nullable") is True:
                types = list(types) + ["null"]
            if not any(_is_type(v, x) for x in types):
                return out + [f"{path}: expected {' or '.join(types)}, got {_type_of(v)}"]
        elif s.get("nullable") is False and v is None:
            out.append(f"{path}: null is not allowed")
        if "enum" in s and not any(_eq(v, e) for e in s["enum"]):
            out.append(f"{path}: must be one of {json.dumps(s['enum'])}")
        if "const" in s and not _eq(v, s["const"]):
            out.append(f"{path}: must be {json.dumps(s['const'])}")
        if _type_of(v) in ("integer", "number"):
            out += self._number(v, s, path)
        elif isinstance(v, str):
            out += self._string(v, s, path)
        elif isinstance(v, list):
            out += self._array(v, s, path, depth)
        elif isinstance(v, dict):
            out += self._object(v, s, path, depth)
        for kw in ("allOf",):
            for sub in s.get(kw, []) or []:
                out += self.errors(v, sub, path, depth + 1)
        if "anyOf" in s and s["anyOf"]:
            branch_errs = [self.errors(v, sub, path, depth + 1) for sub in s["anyOf"]]
            if all(branch_errs):
                typed = [e for e in branch_errs if not any(": expected " in x for x in e)]
                if len(typed) == 1:
                    out += typed[0]
                else:
                    out.append(f"{path}: does not match any allowed shape")
        if "oneOf" in s and s["oneOf"]:
            n = sum(1 for sub in s["oneOf"] if not self.errors(v, sub, path, depth + 1))
            if n != 1:
                out.append(f"{path}: must match exactly one allowed shape (matched {n})")
        if "not" in s and not self.errors(v, s["not"], path, depth + 1):
            out.append(f"{path}: matches a shape that is not allowed")
        if "if" in s:
            if not self.errors(v, s["if"], path, depth + 1):
                if "then" in s:
                    out += self.errors(v, s["then"], path, depth + 1)
            elif "else" in s:
                out += self.errors(v, s["else"], path, depth + 1)
        return out

    def _number(self, v: Any, s: Dict[str, Any], path: str) -> List[str]:
        out = []
        if isinstance(s.get("minimum"), (int, float)) and v < s["minimum"]:
            out.append(f"{path}: must be >= {s['minimum']}")
        if isinstance(s.get("maximum"), (int, float)) and v > s["maximum"]:
            out.append(f"{path}: must be <= {s['maximum']}")
        em, eM = s.get("exclusiveMinimum"), s.get("exclusiveMaximum")
        if isinstance(em, (int, float)) and not isinstance(em, bool) and v <= em:
            out.append(f"{path}: must be > {em}")
        if isinstance(eM, (int, float)) and not isinstance(eM, bool) and v >= eM:
            out.append(f"{path}: must be < {eM}")
        mo = s.get("multipleOf")
        if isinstance(mo, (int, float)) and mo > 0:
            q = v / mo
            if not math.isclose(q, round(q), rel_tol=0, abs_tol=1e-9):
                out.append(f"{path}: must be a multiple of {mo}")
        return out

    def _string(self, v: str, s: Dict[str, Any], path: str) -> List[str]:
        out = []
        if isinstance(s.get("minLength"), int) and len(v) < s["minLength"]:
            out.append(f"{path}: must have at least {s['minLength']} characters")
        if isinstance(s.get("maxLength"), int) and len(v) > s["maxLength"]:
            out.append(f"{path}: must have at most {s['maxLength']} characters (got {len(v)})")
        if isinstance(s.get("pattern"), str):
            try:
                if not re.search(s["pattern"], v):
                    out.append(f"{path}: must match pattern {s['pattern']!r}")
            except re.error:
                pass
        fmt = s.get("format")
        if fmt in _FORMAT_RES and not _FORMAT_RES[fmt].match(v):
            out.append(f"{path}: must be a valid {fmt}")
        return out

    def _array(self, v: list, s: Dict[str, Any], path: str, depth: int) -> List[str]:
        out = []
        if isinstance(s.get("minItems"), int) and len(v) < s["minItems"]:
            out.append(f"{path}: must have at least {s['minItems']} items")
        if isinstance(s.get("maxItems"), int) and len(v) > s["maxItems"]:
            out.append(f"{path}: must have at most {s['maxItems']} items")
        if s.get("uniqueItems") is True:
            seen = [json.dumps(x, sort_keys=True) for x in v]
            if len(seen) != len(set(seen)):
                out.append(f"{path}: items must be unique")
        prefix = s.get("prefixItems")
        items = s.get("items")
        if isinstance(items, list):  # draft-07 tuple form
            prefix, items = items, s.get("additionalItems", True)
        n = 0
        if isinstance(prefix, list):
            for i, sub in enumerate(prefix):
                if i < len(v):
                    out += self.errors(v[i], sub, f"{path}[{i}]", depth + 1)
            n = len(prefix)
        if items is not None and items is not True:
            for i in range(n, len(v)):
                out += self.errors(v[i], items, f"{path}[{i}]", depth + 1)
        if "contains" in s:
            hits = sum(1 for x in v if not self.errors(x, s["contains"], path, depth + 1))
            lo = s.get("minContains", 1)
            hi = s.get("maxContains")
            if hits < lo or (isinstance(hi, int) and hits > hi):
                out.append(f"{path}: does not contain the required items")
        return out

    def _object(self, v: dict, s: Dict[str, Any], path: str, depth: int) -> List[str]:
        out = []
        props = s.get("properties") or {}
        for k in s.get("required") or []:
            if k not in v:
                out.append(f"{path}: missing required property {k!r}")
        if isinstance(s.get("minProperties"), int) and len(v) < s["minProperties"]:
            out.append(f"{path}: must have at least {s['minProperties']} properties")
        if isinstance(s.get("maxProperties"), int) and len(v) > s["maxProperties"]:
            out.append(f"{path}: must have at most {s['maxProperties']} properties")
        pats = s.get("patternProperties") or {}
        extra = s.get("additionalProperties", True)
        for k, val in v.items():
            sub = f"{path}.{k}" if path else k
            matched = False
            if k in props:
                out += self.errors(val, props[k], sub, depth + 1)
                matched = True
            for pat, ps in pats.items():
                try:
                    if re.search(pat, k):
                        out += self.errors(val, ps, sub, depth + 1)
                        matched = True
                except re.error:
                    pass
            if not matched:
                if extra is False:
                    out.append(f"{path}: unexpected property {k!r}")
                elif isinstance(extra, dict):
                    out += self.errors(val, extra, sub, depth + 1)
            if "propertyNames" in s:
                for e in self.errors(k, s["propertyNames"], sub, depth + 1):
                    out.append(f"{sub}: invalid property name ({e.split(': ', 1)[-1]})")
        for k, deps in (s.get("dependentRequired") or {}).items():
            if k in v:
                for d in deps:
                    if d not in v:
                        out.append(f"{path}: {k!r} requires {d!r}")
        for k, dep in (s.get("dependentSchemas") or {}).items():
            if k in v:
                out += self.errors(v, dep, path, depth + 1)
        return out


def validate(instance: Any, schema: Dict[str, Any]) -> List[str]:
    """Return a list of human-readable errors (empty if ``instance`` matches ``schema``)."""
    errs = _Validator(schema).errors(instance, schema, "")
    return ["<root>" + e if e.startswith(":") else e for e in errs]


def is_valid(instance: Any, schema: Optional[Dict[str, Any]]) -> bool:
    return not validate(instance, schema or {})
