"""Rewrite one JSON Schema so a target provider accepts it.

Order of work for each schema:

1. Inline ``$ref`` where the target can't follow references (refusing recursive ones).
2. Structural rewrites on the way down: catch-all ``patternProperties``, tuples,
   ``allOf`` flattening, ``oneOf`` and top-level combinators.
3. Recurse into child schemas.
4. Per-node rewrites on the way up: unions, missing types, enums, unsupported keywords,
   formats, patterns, strict-mode objects.

Every edit is recorded as a :class:`~toolglot.report.Change`. Anything that cannot be
expressed without changing the meaning is collected in ``unfixable`` instead of guessed.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .report import Change
from .targets import ANNOTATIONS, Target

DICT_KEYS = ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas")
ONE_KEYS = ("additionalProperties", "items", "not", "if", "then", "else", "contains", "propertyNames",
            "unevaluatedProperties", "unevaluatedItems", "additionalItems")
LIST_KEYS = ("anyOf", "oneOf", "allOf", "prefixItems")
STRUCTURAL = frozenset({"type", "properties", "required", "items", "prefixItems", "anyOf", "oneOf", "allOf",
                        "description", "enum", "$ref", "$defs", "definitions", "nullable", "additionalProperties"})

CATCH_ALL = {"^.*$", ".*", "^(.*)$", "", "^.+$", ".+", "^(.+)$"}
PRIMITIVES = ("string", "number", "integer", "boolean")

NUM_KW = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"}
STR_KW = {"minLength", "maxLength", "pattern", "format"}
ARR_KW = {"items", "prefixItems", "minItems", "maxItems", "uniqueItems", "contains", "minContains", "maxContains"}
OBJ_KW = {"properties", "required", "additionalProperties", "patternProperties", "minProperties", "maxProperties",
          "propertyNames", "dependentRequired", "dependentSchemas"}
GEMINI_OPENAPI_FORMATS = frozenset({"date-time", "enum", "float", "double", "int32", "int64"})

_LOOKAROUND = re.compile(r"\(\?[=!<]|\\[1-9]|\\k<")
_ALLOWED_ESCAPES = re.compile(r"\\[^\\.\-/nrt\[\]{}()*+?^$|]")


def _j(v: Any) -> str:
    s = json.dumps(v, ensure_ascii=False, sort_keys=True)
    return s if len(s) <= 120 else s[:117] + "..."


PHRASES = {
    "minimum": "Minimum: {v}.", "maximum": "Maximum: {v}.",
    "exclusiveMinimum": "Must be greater than {v}.", "exclusiveMaximum": "Must be less than {v}.",
    "multipleOf": "Must be a multiple of {v}.",
    "minLength": "At least {v} character(s).", "maxLength": "At most {v} character(s).",
    "pattern": "Must match the regular expression {v}.", "format": "Format: {v}.",
    "minItems": "At least {v} item(s).", "maxItems": "At most {v} item(s).",
    "uniqueItems": "Items must be unique.", "minProperties": "At least {v} properties.",
    "maxProperties": "At most {v} properties.", "default": "Default: {j}.", "const": "Must be {j}.",
    "enum": "One of: {list}.",
}


def describe(keyword: str, value: Any) -> str:
    if keyword == "uniqueItems" and value is not True:
        return ""
    tpl = PHRASES.get(keyword)
    if tpl:
        lst = ", ".join(_j(x) for x in value) if isinstance(value, list) else _j(value)
        return tpl.format(v=value if not isinstance(value, str) else value, j=_j(value), list=lst)
    if keyword == "patternProperties" and isinstance(value, dict):
        return " ".join(f"Extra keys matching {k!r} are allowed." for k in value)
    if keyword == "dependentRequired" and isinstance(value, dict):
        return " ".join(f"If {k!r} is given, also give {', '.join(map(repr, v))}." for k, v in value.items())
    return f"Also must satisfy {keyword}: {_j(value)}."


def note(node: Dict[str, Any], text: str) -> None:
    if not text:
        return
    d = node.get("description")
    node["description"] = f"{d.rstrip()} {text}" if isinstance(d, str) and d.strip() else text


def child(path: str, seg: str) -> str:
    if seg == "[]":
        return f"{path}[]" if path else "[]"
    return f"{path}.{seg}" if path else seg


def types_of(node: Any) -> List[str]:
    if not isinstance(node, dict):
        return []
    t = node.get("type")
    if isinstance(t, list):
        return [x for x in t if isinstance(x, str)]
    return [t] if isinstance(t, str) else []


def infer_value_type(v: Any) -> str:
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
    return "object"


def infer_type(node: Dict[str, Any]) -> Optional[str]:
    """Infer a single type from a node's keywords, or None."""
    if any(k in node for k in ("properties", "required", "additionalProperties", "patternProperties",
                               "minProperties", "maxProperties")):
        return "object"
    if any(k in node for k in ("items", "prefixItems", "minItems", "maxItems", "uniqueItems")):
        return "array"
    vals = node["enum"] if isinstance(node.get("enum"), list) else ([node["const"]] if "const" in node else None)
    if vals:
        ts = {infer_value_type(v) for v in vals} - {"null"}
        if ts == {"integer", "number"}:
            return "number"
        if len(ts) == 1:
            return ts.pop()
        return None
    if any(k in node for k in STR_KW):
        return "string"
    if any(k in node for k in NUM_KW):
        return "number"
    return None


class Conflict(Exception):
    pass


_LOWER = ("minimum", "exclusiveMinimum", "minLength", "minItems", "minProperties", "minContains")
_UPPER = ("maximum", "exclusiveMaximum", "maxLength", "maxItems", "maxProperties", "maxContains")


def _type_intersection(a: Any, b: Any) -> Any:
    sa = set(a if isinstance(a, list) else [a])
    sb = set(b if isinstance(b, list) else [b])
    out = sa & sb
    if "number" in sa and "integer" in sb:
        out.add("integer")
    if "number" in sb and "integer" in sa:
        out.add("integer")
    if not out:
        raise Conflict(f"type {a!r} vs {b!r}")
    order = [x for x in ["object", "array", "string", "number", "integer", "boolean", "null"] if x in out]
    return order[0] if len(order) == 1 else order


def merge(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """Merge two schemas that must BOTH hold (allOf). Raises Conflict when that is not exact."""
    out = copy.deepcopy(a)
    for k, bv in b.items():
        if k not in out:
            out[k] = copy.deepcopy(bv)
            continue
        av = out[k]
        if av == bv:
            continue
        if k == "type":
            out[k] = _type_intersection(av, bv)
        elif k == "properties":
            props = dict(av)
            for pk, ps in bv.items():
                props[pk] = merge(props[pk], ps) if pk in props and isinstance(props[pk], dict) and isinstance(
                    ps, dict) else copy.deepcopy(ps)
            out[k] = props
        elif k == "required":
            out[k] = list(dict.fromkeys(list(av) + list(bv)))
        elif k == "enum":
            inter = [x for x in av if any(x == y and type(x) is type(y) for y in bv)]
            if not inter:
                raise Conflict("enums have no common value")
            out[k] = inter
        elif k in _LOWER and isinstance(av, (int, float)) and isinstance(bv, (int, float)):
            out[k] = max(av, bv)
        elif k in _UPPER and isinstance(av, (int, float)) and isinstance(bv, (int, float)):
            out[k] = min(av, bv)
        elif k == "description":
            out[k] = f"{av} {bv}"
        elif k in ANNOTATIONS or k == "default":
            continue
        elif k in ("items", "not") and isinstance(av, dict) and isinstance(bv, dict):
            out[k] = merge(av, bv)
        elif k == "nullable":
            out[k] = bool(av) and bool(bv)
        else:
            raise Conflict(f"{k}: {_j(av)} vs {_j(bv)}")
    # additionalProperties:false in one part forbids properties declared only in another part.
    for part, other in ((a, b), (b, a)):
        if part.get("additionalProperties") is False:
            extra = set(other.get("properties") or {}) - set(part.get("properties") or {})
            if extra:
                raise Conflict(f"closed object would forbid {sorted(extra)}")
    if "const" in out and "enum" in out:
        if not any(out["const"] == e for e in out["enum"]):
            raise Conflict("const not in enum")
    return out


# --------------------------------------------------------------------------- refs


def _defs(schema: Dict[str, Any]) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for key in ("definitions", "$defs"):
        if isinstance(schema.get(key), dict):
            for name, s in schema[key].items():
                d[f"#/{key}/{name}"] = s
    return d


def _refs_in(node: Any, acc: set) -> set:
    if isinstance(node, dict):
        if isinstance(node.get("$ref"), str):
            acc.add(node["$ref"])
        for k, v in node.items():
            if k in ("enum", "const", "default", "examples", "example"):
                continue
            _refs_in(v, acc)
    elif isinstance(node, list):
        for x in node:
            _refs_in(x, acc)
    return acc


def find_cycles(schema: Dict[str, Any]) -> List[str]:
    defs = _defs(schema)
    graph = {k: _refs_in(v, set()) for k, v in defs.items()}
    cyclic = []
    for start in graph:
        stack, seen = list(graph[start]), set()
        while stack:
            r = stack.pop()
            if r == start:
                cyclic.append(start)
                break
            if r in seen:
                continue
            seen.add(r)
            stack.extend(graph.get(r, ()))
    if _refs_in({k: v for k, v in schema.items() if k not in ("$defs", "definitions")}, set()) & {"#", "#/"}:
        cyclic.append("#")
    return cyclic


def inline_refs(schema: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Return (schema without $ref/$defs, problems)."""
    defs = _defs(schema)
    problems: List[str] = []

    def resolve(node: Any, depth: int) -> Any:
        if depth > 50:
            problems.append("reference nesting too deep")
            return node
        if isinstance(node, list):
            return [resolve(x, depth) for x in node]
        if not isinstance(node, dict):
            return node
        out = {}
        for k, v in node.items():
            if k in ("enum", "const", "default", "examples", "example"):
                out[k] = copy.deepcopy(v)
            elif k in ("$defs", "definitions"):
                continue
            else:
                out[k] = resolve(v, depth)
        ref = out.pop("$ref", None)
        if isinstance(ref, str):
            if ref not in defs:
                problems.append(f"cannot resolve $ref {ref!r}")
                out["$ref"] = ref
                return out
            target = resolve(copy.deepcopy(defs[ref]), depth + 1)
            if not out:
                return target
            try:
                return merge(target, out)
            except Conflict:
                return {"allOf": [target, out]}
        return out

    return resolve(schema, 0), problems


# --------------------------------------------------------------------------- transformer


class _Ctx:
    def __init__(self, target: Target, tool: Optional[str]):
        self.t = target
        self.tool = tool
        self.changes: List[Change] = []
        self.unfixable: List[str] = []
        self.defs: Dict[str, Any] = {}

    def branch_types(self, b: Any, depth: int = 0) -> List[str]:
        """Types a branch can have, looking through $ref, nested unions and allOf."""
        if not isinstance(b, dict) or depth > 10:
            return []
        if types_of(b):
            return types_of(b)
        if isinstance(b.get("$ref"), str) and b["$ref"] in self.defs:
            return self.branch_types(self.defs[b["$ref"]], depth + 1)
        for kw in ("anyOf", "oneOf"):
            if isinstance(b.get(kw), list):
                out: List[str] = []
                for x in b[kw]:
                    ts = self.branch_types(x, depth + 1)
                    if not ts:
                        return []
                    out += [t for t in ts if t not in out]
                return out
        if isinstance(b.get("allOf"), list):
            for x in b["allOf"]:
                ts = self.branch_types(x, depth + 1)
                if ts:
                    return ts
        return []

    def log(self, path: str, keyword: str, action: str, detail: str) -> None:
        self.changes.append(Change(self.t.name, self.tool, path or "<root>", keyword, action, detail))

    def fail(self, path: str, why: str) -> None:
        self.unfixable.append(f"{path or '<root>'}: {why}")


def transform(schema: Any, target: Target, tool: Optional[str] = None
              ) -> Tuple[Dict[str, Any], List[Change], List[str], Dict[str, Any]]:
    """Return ``(fixed_schema, changes, unfixable_reasons, optional_tree)``."""
    ctx = _Ctx(target, tool)
    if schema is True or schema is None:
        schema = {}
    if not isinstance(schema, dict):
        ctx.fail("", f"tool schema must be an object, got {type(schema).__name__}")
        return {}, ctx.changes, ctx.unfixable, {}
    s = copy.deepcopy(schema)
    if target.name == "generic":
        return s, ctx.changes, ctx.unfixable, {}

    has_refs = bool(_refs_in({k: v for k, v in s.items() if k not in ("$defs", "definitions")}, set()))
    cycles = find_cycles(s) if has_refs else []
    if cycles and not target.recursion:
        ctx.fail("", f"recursive schema ({', '.join(sorted(set(cycles)))}) is not supported by {target.name}")
        return s, ctx.changes, ctx.unfixable, {}
    if has_refs and not target.refs:
        s, problems = inline_refs(s)
        for p in problems:
            ctx.fail("", p)
        ctx.log("", "$ref", "rewritten", "references inlined")
    elif not has_refs and not target.refs:
        for key in ("$defs", "definitions"):
            if key in s:
                del s[key]
                ctx.log("", key, "removed", "unused definitions")

    ctx.defs = _defs(s)
    opt: Dict[str, Any] = {}
    s = _node(s, "", True, ctx, opt)
    _prune(opt)
    return s, ctx.changes, ctx.unfixable, opt


def _prune(tree: Dict[str, Any]) -> bool:
    for k in list(tree):
        if k == "__optional__":
            continue
        if isinstance(tree[k], dict) and not _prune(tree[k]):
            del tree[k]
    return bool(tree)


def _node(node: Any, path: str, root: bool, ctx: _Ctx, opt: Dict[str, Any]) -> Any:
    if node is True:
        node = {}
    if not isinstance(node, dict):
        return node
    t = ctx.t
    node = _pre(node, path, root, ctx)

    for key in DICT_KEYS:
        if isinstance(node.get(key), dict):
            sub = {}
            for k, v in node[key].items():
                o = opt.setdefault(k, {}) if key == "properties" else {}
                sub[k] = _node(v, child(path, k) if key == "properties" else child(path, f"{key}.{k}"), False,
                               ctx, o)
            node[key] = sub
    for key in ONE_KEYS:
        if isinstance(node.get(key), dict) or node.get(key) is True and key == "items":
            o = opt.setdefault("[]", {}) if key == "items" else {}
            seg = "[]" if key == "items" else key
            node[key] = _node(node[key], child(path, seg), False, ctx, o)
    for key in LIST_KEYS:
        if isinstance(node.get(key), list):
            node[key] = [_node(v, child(path, f"{key}[{i}]"), False, ctx, {}) for i, v in enumerate(node[key])]

    node = _post(node, path, root, ctx, opt)
    if root and t.root_must_be_object:
        ty = types_of(node)
        if ty and ty != ["object"]:
            ctx.fail(path, f"tool input must be an object, not {'/'.join(ty)}")
    return node


# ---- on the way down


def _pre(node: Dict[str, Any], path: str, root: bool, ctx: _Ctx) -> Dict[str, Any]:
    t = ctx.t
    rounds = 0
    while "allOf" in node and (not t.supports("allOf") or (root and not t.root_combinators)) and rounds < 20:
        rounds += 1
        parts = node.pop("allOf")
        merged = {k: v for k, v in node.items()}
        try:
            for p in parts:
                merged = merge(merged, p if isinstance(p, dict) else {})
            node = merged
            ctx.log(path, "allOf", "rewritten", f"{len(parts)} part(s) merged into one schema")
        except Conflict as e:
            node["allOf"] = parts
            ctx.fail(path, f"allOf cannot be merged exactly ({e})")
            break

    pp = node.get("patternProperties")
    if isinstance(pp, dict) and len(pp) == 1 and next(iter(pp)) in CATCH_ALL and "additionalProperties" not in node:
        val = next(iter(pp.values()))
        node["additionalProperties"] = True if val in ({}, True) else val
        del node["patternProperties"]
        ctx.log(path, "patternProperties", "rewritten", "catch-all pattern → additionalProperties")

    items = node.get("items")
    if isinstance(items, list) and t.tuples != "keep":
        if t.tuples == "prefixItems":
            node["prefixItems"] = items
            extra = node.pop("additionalItems", None)
            if extra is None:
                del node["items"]
            else:
                node["items"] = extra
            ctx.log(path, "items", "rewritten", "tuple items[] → prefixItems (JSON Schema 2020-12)")
        else:
            _tuple_to_items(node, items, path, ctx)
    elif isinstance(node.get("prefixItems"), list) and t.tuples == "items_anyof":
        _tuple_to_items(node, node["prefixItems"], path, ctx)

    if "oneOf" in node and (not t.supports("oneOf") or (root and not t.root_combinators)) and not (
            root and not t.root_combinators):
        node["anyOf"] = node.pop("oneOf") + node.pop("anyOf", [])
        ctx.log(path, "oneOf", "relocated", "oneOf → anyOf (exactly-one is checked after the response)")

    if root and not t.root_combinators and ("anyOf" in node or "oneOf" in node):
        node = _flatten_root(node, path, ctx)
    return node


def _tuple_to_items(node: Dict[str, Any], tup: List[Any], path: str, ctx: _Ctx) -> None:
    uniq: List[Any] = []
    for x in tup:
        if x not in uniq:
            uniq.append(x)
    node["items"] = uniq[0] if len(uniq) == 1 else {"anyOf": uniq}
    node.pop("prefixItems", None)
    node.pop("additionalItems", None)
    order = ", ".join(types_of(x)[0] if types_of(x) else "value" for x in tup)
    note(node, f"Items in order: {order}.")
    if "minItems" not in node:
        node["minItems"] = len(tup)
    ctx.log(path, "prefixItems", "relocated", "tuple → items (item order is checked after the response)")


def _flatten_root(node: Dict[str, Any], path: str, ctx: _Ctx) -> Dict[str, Any]:
    kw = "oneOf" if "oneOf" in node else "anyOf"
    branches = node.pop(kw)
    if "anyOf" in node:
        branches = branches + node.pop("anyOf")
    props: Dict[str, Any] = dict(node.get("properties") or {})
    alts: List[List[str]] = []
    shapes: List[List[str]] = []
    req_sets: List[set] = []
    for b in branches:
        if not isinstance(b, dict):
            ctx.fail(path, f"top-level {kw} branch is not a schema")
            return node
        bt = types_of(b)
        if bt and bt != ["object"]:
            ctx.fail(path, f"top-level {kw} has a non-object branch ({'/'.join(bt)})")
            return node
        keys = set(b) - {"required", "type", "description", "title"}
        if not keys:
            alts.append(list(b.get("required") or []))
            continue
        for pk, ps in (b.get("properties") or {}).items():
            if pk not in props:
                props[pk] = ps
            elif props[pk] != ps:
                existing = props[pk].get("anyOf") if set(props[pk]) == {"anyOf"} else [props[pk]]
                if ps not in existing:
                    props[pk] = {"anyOf": existing + [ps]}
        req = list(b.get("required") or [])
        req_sets.append(set(req))
        shapes.append(req or sorted((b.get("properties") or {}).keys()))
        if b.get("additionalProperties") is False and "additionalProperties" not in node:
            node["additionalProperties"] = False
    if props:
        node["properties"] = props
    base_req = list(node.get("required") or [])
    if req_sets and not alts:
        common = set.intersection(*req_sets)
        base_req += [k for k in props if k in common and k not in base_req]
    if base_req:
        node["required"] = base_req
    word = "exactly one" if kw == "oneOf" else "at least one"
    if alts:
        flat = [", ".join(a) for a in alts]
        note(node, f"Provide {word} of: {'; '.join(flat)}.")
    if shapes:
        desc = "; ".join(f"({i + 1}) {', '.join(s) if s else 'no fields'}" for i, s in enumerate(shapes))
        note(node, f"Accepted shapes, use {word}: {desc}.")
    node.setdefault("type", "object")
    ctx.log(path, kw, "relocated", f"top-level {kw} with {len(branches)} branch(es) merged; "
                                   "the choice between them is checked after the response")
    return node


# ---- on the way up


def _post(node: Dict[str, Any], path: str, root: bool, ctx: _Ctx, opt: Dict[str, Any]) -> Dict[str, Any]:
    t = ctx.t
    if "nullable" in node and t.union_style != "nullable":
        nv = node.pop("nullable")
        if nv is True:
            _add_null(node)
        ctx.log(path, "nullable", "rewritten", "OpenAPI nullable → JSON Schema null type")

    if root and t.root_must_be_object and not types_of(node) and not any(
            k in node for k in ("anyOf", "oneOf", "allOf", "$ref")):
        node["type"] = "object"
        ctx.log(path, "type", "added", 'tool input must be type "object"')
    _typing(node, path, ctx)
    if t.union_style == "nullable":
        node = _unions_nullable(node, path, ctx)
    elif t.union_style == "type_array":
        node = _unions_type_array(node, path, ctx)
    if t.anyof_needs_sibling_type or t.anyof_branches_need_type:
        _any_branches(node, path, ctx)
    if t.anyof_needs_sibling_type and "anyOf" in node and "type" not in node:
        bt = [ctx.branch_types(b) for b in node["anyOf"]]
        if all(bt):
            node["type"] = sorted({x for ts in bt for x in ts}, key=_TYPE_ORDER.index)
            if len(node["type"]) == 1:
                node["type"] = node["type"][0]
            ctx.log(path, "anyOf", "added", "sibling type listing every branch type")
        else:
            br = node.pop("anyOf")
            note(node, f"Must match one of: {_j(br)}.")
            ctx.log(path, "anyOf", "relocated", "union with an untyped branch described in text "
                                                "(checked after the response)")
    if t.anyof_branches_need_type:
        _branch_types(node, path, ctx)

    if t.enum_strings_only and isinstance(node.get("enum"), list):
        node = _enum_strings(node, path, ctx)
    if t.primitive_enums_only and isinstance(node.get("enum"), list):
        if any(isinstance(v, (dict, list)) for v in node["enum"]):
            ctx.fail(path, "enum with object/array values is not supported")

    _keywords(node, path, ctx)
    _formats_patterns(node, path, ctx)
    _typing(node, path, ctx)  # relocating keywords such as `not` can leave a node without a type

    if t.strict_objects and ("object" in types_of(node) or "properties" in node):
        _strict_object(node, path, ctx, opt)
    elif t.object_needs_properties and "object" in types_of(node) and "properties" not in node:
        node["properties"] = {}
        ctx.log(path, "properties", "added", "object schema needs a properties field")
    if t.required_must_exist and isinstance(node.get("required"), list):
        props = node.get("properties") or {}
        missing = [r for r in node["required"] if r not in props]
        if missing:
            node["required"] = [r for r in node["required"] if r in props]
            if not node["required"]:
                del node["required"]
            note(node, f"Also required: {', '.join(missing)}.")
            ctx.log(path, "required", "relocated", f"required but undefined: {', '.join(missing)}")
    return node


_TYPE_ORDER = ["object", "array", "string", "number", "integer", "boolean", "null"]


def _add_null(node: Dict[str, Any]) -> None:
    if "const" in node:
        node["enum"] = [node.pop("const")]
    ty = node.get("type")
    if "anyOf" in node:
        if not any(types_of(b) == ["null"] for b in node["anyOf"]):
            node["anyOf"].append({"type": "null"})
    elif isinstance(ty, list):
        if "null" not in ty:
            node["type"] = ty + ["null"]
    elif isinstance(ty, str):
        if ty != "null":
            node["type"] = [ty, "null"]
    else:
        node["anyOf"] = [{k: node.pop(k) for k in list(node) if k not in ("description", "title", "default")},
                         {"type": "null"}]
    if isinstance(node.get("enum"), list) and None not in node["enum"]:
        node["enum"].append(None)


def _typing(node: Dict[str, Any], path: str, ctx: _Ctx) -> None:
    t = ctx.t
    if "type" in node or any(k in node for k in ("anyOf", "oneOf", "allOf", "$ref", "not")):
        return
    wants = t.needs_type or (t.enum_needs_type and ("enum" in node or "const" in node))
    if not wants:
        return
    vals = node["enum"] if isinstance(node.get("enum"), list) else ([node["const"]] if "const" in node else None)
    inferred = infer_type(node)
    if inferred:
        node["type"] = inferred
        if vals is not None and None in vals:
            node["type"] = [inferred, "null"]
        ctx.log(path, "type", "added", f'inferred "{inferred}"')
        return
    if vals:
        groups: Dict[str, list] = {}
        for v in vals:
            groups.setdefault(infer_value_type(v), []).append(v)
        branches = []
        for ty, vs in groups.items():
            branches.append({"type": ty} if ty == "null" else {"type": ty, "enum": vs})
        node.pop("enum", None)
        node.pop("const", None)
        node["anyOf"] = [_post(b, child(path, f"anyOf[{i}]"), False, ctx, {}) for i, b in enumerate(branches)]
        ctx.log(path, "enum", "rewritten", f"mixed-type enum split into {len(branches)} typed branches")
        return
    if t.needs_type:
        branches = [{"type": x} for x in PRIMITIVES]
        if t.union_style == "nullable":
            branches.append({"type": "object"})
            node["anyOf"] = branches
            node["nullable"] = True
        else:
            node["anyOf"] = branches + [{"type": "null"}]
        note(node, "Any JSON value.")
        ctx.log(path, "type", "added", "untyped value → union of basic types (arrays/objects may not be produced)")


def _split_by_type(node: Dict[str, Any], types: List[str]) -> List[Dict[str, Any]]:
    branches = []
    for ty in types:
        b: Dict[str, Any] = {"type": ty}
        kws = NUM_KW if ty in ("number", "integer") else STR_KW if ty == "string" else ARR_KW if ty == "array" \
            else OBJ_KW if ty == "object" else set()
        for k in list(node):
            if k in kws:
                b[k] = node[k]
        branches.append(b)
    for b in branches:
        for k in list(b):
            if k != "type":
                node.pop(k, None)
    return branches


def _unions_nullable(node: Dict[str, Any], path: str, ctx: _Ctx) -> Dict[str, Any]:
    ty = node.get("type")
    if isinstance(ty, list):
        nonnull = [x for x in ty if x != "null"]
        has_null = len(nonnull) != len(ty)
        if len(nonnull) == 1:
            node["type"] = nonnull[0]
        elif len(nonnull) > 1:
            del node["type"]
            node["anyOf"] = _split_by_type(node, nonnull)
        else:
            node["type"] = "string"
        if has_null:
            node["nullable"] = True
        ctx.log(path, "type", "rewritten", f"type {_j(ty)} → OpenAPI form (single type / anyOf + nullable)")
    for kw in ("anyOf", "oneOf"):
        br = node.get(kw)
        if not isinstance(br, list):
            continue
        nulls = [b for b in br if isinstance(b, dict) and types_of(b) == ["null"] and len(b) == 1]
        rest = [b for b in br if b not in nulls]
        changed = False
        if nulls:
            node["nullable"] = True
            changed = True
        for b in rest:
            if isinstance(b, dict) and b.get("nullable") is True and len(rest) > 1:
                node["nullable"] = True
        if len(rest) == 1 and isinstance(rest[0], dict):
            base = {k: v for k, v in node.items() if k != kw}
            try:
                node = merge(rest[0], base)
            except Conflict:
                node[kw] = rest
            else:
                changed = True
        elif changed:
            node[kw] = rest
        if changed:
            ctx.log(path, kw, "rewritten", "null branch → nullable: true")
    return node


def _simple_branch(b: Any) -> bool:
    if not isinstance(b, dict) or not types_of(b) or "anyOf" in b or "oneOf" in b or "allOf" in b:
        return False
    return True


def _unions_type_array(node: Dict[str, Any], path: str, ctx: _Ctx) -> Dict[str, Any]:
    for kw in ("anyOf",):
        br = node.get(kw)
        if not isinstance(br, list) or not br or not all(_simple_branch(b) for b in br):
            continue
        if "type" in node:
            continue
        merged: Dict[str, Any] = {}
        types: List[str] = []
        ok = True
        enum_branch = None
        for b in br:
            for x in types_of(b):
                if x in types:
                    ok = False
                types.append(x)
            bkws = set()
            for x in types_of(b):
                bkws |= NUM_KW if x in ("number", "integer") else STR_KW if x == "string" else ARR_KW if x == "array" \
                    else OBJ_KW if x == "object" else set()
            for k, v in b.items():
                if k == "type":
                    continue
                if k not in bkws and k not in ("description", "title", "enum", "nullable"):
                    ok = False  # a keyword that applies to every type cannot move to the parent
                if k == "enum":
                    if enum_branch is not None:
                        ok = False
                    enum_branch = b
                if k in ("description", "title"):
                    merged[k] = f"{merged[k]} {v}" if k in merged and merged[k] != v else v
                    continue
                if k in merged and merged[k] != v:
                    ok = False
                merged[k] = v
        if "enum" in merged:
            others = [b for b in br if b is not enum_branch]
            if all(types_of(b) == ["null"] for b in others):
                merged["enum"] = list(merged["enum"]) + ([None] if None not in merged["enum"] else [])
            else:
                ok = False
        if not ok:
            continue
        del node[kw]
        for k, v in merged.items():
            if k == "description" and "description" in node:
                continue
            if k in node and node[k] != v:
                ok = False
            node.setdefault(k, v)
        order = sorted(set(types), key=_TYPE_ORDER.index)
        node["type"] = order[0] if len(order) == 1 else order
        ctx.log(path, kw, "rewritten", f"anyOf of simple types → type {_j(node['type'])}")
    return node


def _any_branches(node: Dict[str, Any], path: str, ctx: _Ctx) -> None:
    """Give untyped anyOf branches a type, or drop a union that accepts any value anyway."""
    for kw in ("anyOf", "oneOf"):
        br = node.get(kw)
        if not isinstance(br, list):
            continue
        for b in br:
            if isinstance(b, dict) and "type" not in b and not any(k in b for k in ("anyOf", "oneOf", "allOf", "$ref")):
                ty = infer_type(b) if not isinstance(node.get("type"), str) else node["type"]
                if ty:
                    b["type"] = ty
                    ctx.log(path, kw, "added", f'inferred "{ty}" for an anyOf branch')
        loose = [b for b in br if isinstance(b, dict) and "type" not in b and not any(
            k in b for k in ("anyOf", "oneOf", "allOf", "$ref"))]
        if loose:
            del node[kw]
            exact = all(set(b) <= {"description", "title"} for b in loose)
            if not exact:
                note(node, f"Must match one of: {_j(br)}.")
            ctx.log(path, kw, "rewritten" if exact else "relocated",
                    "a branch accepts any value, so the union does too" if exact
                    else "untyped union described in text (checked after the response)")


def _branch_types(node: Dict[str, Any], path: str, ctx: _Ctx) -> None:
    for kw in ("anyOf", "oneOf"):
        br = node.get(kw)
        if not isinstance(br, list):
            continue
        parent = node.get("type")
        changed = False
        for i, b in enumerate(br):
            if not isinstance(b, dict) or "type" in b or "$ref" in b or any(k in b for k in ("anyOf", "oneOf",
                                                                                          "allOf")):
                continue
            bts = ctx.branch_types(b)
            ty = parent if isinstance(parent, str) else (infer_type(b) or (bts[0] if len(bts) == 1 else None))
            if ty is None and isinstance(parent, list) and len(parent) == 1:
                ty = parent[0]
            if ty is None:
                ctx.fail(child(path, f"{kw}[{i}]"), "anyOf branch has no type and none can be inferred")
                continue
            b["type"] = ty
            changed = True
        if parent is not None and all(isinstance(b, dict) and ("type" in b or "$ref" in b or "anyOf" in b
                                                              or "oneOf" in b or "allOf" in b) for b in br):
            del node["type"]
            changed = True
        if changed:
            ctx.log(path, kw, "rewritten", "type moved into every anyOf branch")


def _enum_strings(node: Dict[str, Any], path: str, ctx: _Ctx) -> Dict[str, Any]:
    vals = node["enum"]
    if all(isinstance(v, str) for v in vals if v is not None):
        if None in vals:
            node["enum"] = [v for v in vals if v is not None]
            node["nullable"] = True
            ctx.log(path, "enum", "rewritten", "null enum value → nullable: true")
        return node
    del node["enum"]
    shown = [v for v in vals if v is not None]
    if len(shown) == 1:
        note(node, f"Must be {_j(shown[0])}.")
    else:
        note(node, describe("enum", shown))
    if None in vals:
        node["nullable"] = True
    ctx.log(path, "enum", "relocated", "non-string enum moved to description (checked after the response)")
    return node


def _keywords(node: Dict[str, Any], path: str, ctx: _Ctx) -> None:
    t = ctx.t
    for k in list(node):
        if t.supports(k):
            continue
        v = node[k]
        if k in ("$defs", "definitions"):
            del node[k]
            ctx.log(path, k, "removed", "definitions not used after inlining")
        elif k in ANNOTATIONS or k.startswith("x-"):
            del node[k]
            ctx.log(path, k, "removed", "annotation only")
        elif k == "exclusiveMinimum" and "integer" in types_of(node) and t.supports("minimum") and isinstance(
                v, (int, float)) and not isinstance(v, bool) and float(v).is_integer():
            node["minimum"] = max(node.get("minimum", int(v) + 1), int(v) + 1)
            del node[k]
            ctx.log(path, k, "rewritten", f"integer > {v} → minimum {int(v) + 1}")
        elif k == "exclusiveMaximum" and "integer" in types_of(node) and t.supports("maximum") and isinstance(
                v, (int, float)) and not isinstance(v, bool) and float(v).is_integer():
            node["maximum"] = min(node.get("maximum", int(v) - 1), int(v) - 1)
            del node[k]
            ctx.log(path, k, "rewritten", f"integer < {v} → maximum {int(v) - 1}")
        elif k == "const" and t.supports("enum") and (isinstance(v, str) or not t.enum_strings_only):
            del node[k]
            node["enum"] = [v]
            ctx.log(path, k, "rewritten", "const → single-value enum")
        elif k == "additionalProperties":
            del node[k]
            if v is False:
                ctx.log(path, k, "relocated", "closed object: extra keys are rejected after the response")
            elif v is True or v == {}:
                note(node, "May include additional keys.")
                ctx.log(path, k, "relocated", "open object: this API may not let the model add extra keys")
            else:
                note(node, f"Extra keys allowed; their values: {_j(v)}.")
                ctx.log(path, k, "relocated", "typed extra keys described in text")
        elif k == "anyOf" and not t.supports("anyOf"):
            ctx.fail(path, "anyOf is not supported by this target")
        elif k in ("type", "properties", "items", "required", "description", "enum"):
            ctx.fail(path, f"{k} is not supported by this target")
        else:
            del node[k]
            if k == "items" or k == "prefixItems":
                ctx.fail(path, f"{k} cannot be expressed")
                continue
            note(node, describe(k, v))
            ctx.log(path, k, "relocated", "moved to description, checked after the response")


def _formats_patterns(node: Dict[str, Any], path: str, ctx: _Ctx) -> None:
    t = ctx.t
    fmts = t.formats if t.formats is not None else (GEMINI_OPENAPI_FORMATS if t.name == "gemini-openapi" else None)
    fmt = node.get("format")
    if fmts is not None and isinstance(fmt, str) and fmt not in fmts:
        del node["format"]
        note(node, describe("format", fmt))
        ctx.log(path, "format", "relocated", f"format {fmt!r} not supported, checked after the response")
    pat = node.get("pattern")
    if isinstance(pat, str):
        bad = None
        if t.patterns == "no_lookaround" and _LOOKAROUND.search(pat):
            bad = "lookaround/backreference not supported"
        elif t.patterns == "anchored_simple":
            if not (pat.startswith("^") and pat.endswith("$")):
                bad = "pattern must be anchored with ^ and $"
            elif _ALLOWED_ESCAPES.search(pat) or _LOOKAROUND.search(pat):
                bad = "escape classes like \\S or \\d are not supported"
        if bad:
            del node["pattern"]
            note(node, describe("pattern", pat))
            ctx.log(path, "pattern", "relocated", f"{bad}; checked after the response")
    ml = node.get("maxLength")
    if t.max_string_length and isinstance(ml, int) and ml > t.max_string_length:
        del node["maxLength"]
        note(node, describe("maxLength", ml))
        ctx.log(path, "maxLength", "relocated", f"maxLength over {t.max_string_length} breaks grammar compilation")
    mi = node.get("minItems")
    if t.max_min_items is not None and isinstance(mi, int) and mi > t.max_min_items:
        del node["minItems"]
        note(node, describe("minItems", mi))
        ctx.log(path, "minItems", "relocated", f"minItems above {t.max_min_items} not supported")


def _strict_object(node: Dict[str, Any], path: str, ctx: _Ctx, opt: Dict[str, Any]) -> None:
    ap = node.get("additionalProperties", None)
    if ap is True or isinstance(ap, dict):
        ctx.fail(path, "open-ended object (additionalProperties) is not allowed in strict mode; "
                       "send this tool without strict")
        return
    if ap is None:
        node["additionalProperties"] = False
        ctx.log(path, "additionalProperties", "added", "strict mode requires additionalProperties: false")
    props = node.get("properties")
    if props is None:
        node["properties"] = {}
        props = node["properties"]
        ctx.log(path, "properties", "added", "strict mode requires a properties field")
    if not ctx.t.all_required:
        return
    req = list(node.get("required") or [])
    missing = [k for k in props if k not in req]
    if not missing:
        return
    for k in missing:
        _add_null(props[k])
        opt.setdefault(k, {})["__optional__"] = True
    node["required"] = req + missing
    ctx.log(path, "required", "rewritten",
            f"optional {', '.join(missing)} → required + nullable (null = omitted; validate() drops it)")
