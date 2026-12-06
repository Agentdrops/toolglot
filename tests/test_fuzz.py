"""Property test: random schemas built from real-world shapes, on every target.

For every generated schema and target, fix() must either produce output that passes the
target's linter or refuse (UnfixableSchema). It must never crash, and an instance valid
under the original schema must pass report.validate().
"""

import json
import random

import pytest

import toolglot
from toolglot.targets import all_targets

LEAF = [
    {"type": "string"}, {"type": "integer", "minimum": 0}, {"type": "number", "exclusiveMaximum": 5},
    {"enum": ["a", "b"]}, {"enum": [1, "x", None]}, {"type": ["string", "null"]}, {}, {"const": True},
    {"type": "string", "format": "uuid", "pattern": "^a\\d+$"}, {"type": "boolean", "default": False},
    {"type": "array", "items": [{"type": "integer"}, {"type": "string"}]},
    {"type": "object", "additionalProperties": True},
    {"type": "object", "patternProperties": {"^x": {"type": "integer"}}},
    {"type": "string", "maxLength": 5000, "minLength": 2}, {"$ref": "#/$defs/D"},
    {"oneOf": [{"type": "string"}, {"type": "integer"}]}, {"not": {"type": "null"}},
    {"type": "integer", "nullable": True}, {"description": "anything"},
    {"type": ["string", "integer", "null"], "minLength": 1, "minimum": 2},
]


def gen(d=0):
    r = random.random()
    if d > 2 or r < 0.5:
        return json.loads(json.dumps(random.choice(LEAF)))
    if r < 0.7:
        props = {f"p{i}": gen(d + 1) for i in range(random.randint(0, 3))}
        s = {"type": "object", "properties": props}
        if props and random.random() < 0.5:
            s["required"] = random.sample(list(props), 1)
        return s
    if r < 0.8:
        return {"type": "array", "items": gen(d + 1), "minItems": random.randint(0, 3)}
    if r < 0.9:
        return {"anyOf": [gen(d + 1), gen(d + 1), {"type": "null"}]}
    return {"allOf": [gen(d + 1), {"description": "x"}]}


def sample(s, d=0):
    """A best-effort instance of ``s`` (discarded later if it is not actually valid)."""
    if not isinstance(s, dict) or d > 6:
        return None
    if "$ref" in s:
        return {"z": "q"}
    if "const" in s:
        return s["const"]
    if "enum" in s:
        return random.choice(s["enum"])
    for kw in ("anyOf", "oneOf"):
        if kw in s:
            return sample(random.choice([b for b in s[kw] if b != {"type": "null"}] or s[kw]), d + 1)
    if "allOf" in s:
        return sample(s["allOf"][0], d + 1)
    if "not" in s:
        return 1
    t = s.get("type")
    if isinstance(t, list):
        t = random.choice([x for x in t if x != "null"] or ["null"])
    if t == "string":
        return "a12" if "pattern" in s else "ab"
    if t == "integer":
        return 2 if "exclusiveMaximum" in s else 3
    if t == "number":
        return 2.5
    if t == "boolean":
        return False
    if t == "array":
        it = s.get("items")
        if isinstance(it, list):
            return [sample(x, d + 1) for x in it]
        n = max(1, s.get("minItems", 1))
        return [sample(it, d + 1) for _ in range(n)] if it is not None else [1] * n
    if t == "object" or "properties" in s:
        return {k: sample(v, d + 1) for k, v in (s.get("properties") or {}).items()}
    return "free"


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_random_schemas(seed):
    random.seed(seed)
    for _ in range(150):
        props = {f"f{i}": gen() for i in range(random.randint(1, 4))}
        s = {"type": "object", "properties": props,
             "$defs": {"D": {"type": "object", "properties": {"z": {"type": "string"}}}}}
        inst = sample(s)
        if toolglot.validate(inst, s):
            inst = None
        for t in all_targets():
            try:
                fixed, report = toolglot.fix(s, target=t)
            except toolglot.UnfixableSchema as e:
                assert "open-ended object" in e.reasons[0], (t, e.reasons, json.dumps(s))
                continue
            assert toolglot.lint(fixed, toolglot.rules.get(t)) == [], (t, json.dumps(s))
            if inst is not None:
                report.validate(None, inst)
