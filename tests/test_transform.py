import json

import pytest

import toolglot
from toolglot.targets import all_targets

from . import fixtures as fx

TARGETS = [t for t in all_targets() if t != "generic"]

# (fixture, target) pairs that cannot be expressed and must be refused, never guessed.
WITHHELD = {
    ("tree", "anthropic-strict"), ("tree", "gemini-openapi"),
    ("dispatch", "openai-strict"), ("dispatch", "anthropic-strict"),
}

# Instances valid / invalid under the ORIGINAL schema.
SAMPLES = {
    "pydantic_calc": ([{"a": 1, "b": 2, "op": "+"}, {"a": 1, "b": 2, "op": "/", "precision": 3}],
                      [{"a": 1, "b": 2, "op": "%"}, {"a": 1, "b": 2, "op": "+", "precision": 11}]),
    "notion": ([{"page_id": "p"}, {"database_id": "d", "query": "q"}], [{"query": "only"}]),
    "apollo": ([{"tasks_attributes": [{"user_id": "u", "type": "call", "contact_id": "c"}]}],
               [{"tasks_attributes": [{"user_id": "u", "type": "call"}]}]),
    "mastra": ([{"prompt": "hi", "suspendedToolRunId": None, "maxSteps": 5, "resumeData": "x"}],
               [{"prompt": "hi", "suspendedToolRunId": "", "maxSteps": 1}]),
    "browse": ([{"set": {"window": "current", "idleMinutes": 30}}, {"set": {"idleMinutes": "never"}}],
               [{"set": {"idleMinutes": 45}}, {"set": {"window": "other"}}]),
    "codex": ([{"confirm": True}], [{"confirm": False}]),
    "set_size": ([{"size": [800, 600]}], [{"size": [800, "600"]}]),
    "dispatch": ([{"id": "progress_card", "args": {"markdown": "hello"}}], [{"args": {}}]),
    "cron": ([{"declarationKey": "a b", "script": "echo"}], [{"declarationKey": "   "}, {"declarationKey": ""}]),
    "uw": ([{"date": "2026-01-01", "limit": 5}, {"date": 20260101, "limit": None}], [{"date": 1.5}]),
    "flux": ([{}], []),
    "tree": ([{"root": {"name": "a", "children": [{"name": "b", "children": []}]}}],
             [{"root": {"name": 1}}]),
}


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("name", list(fx.ALL))
def test_fixed_output_passes_target_rules(name, target):
    schema = fx.ALL[name]
    if (name, target) in WITHHELD:
        with pytest.raises(toolglot.UnfixableSchema):
            toolglot.fix(schema, target=target)
        return
    fixed, report = toolglot.fix(schema, target=target)
    assert toolglot.lint(fixed, toolglot.rules.get(target)) == []
    json.dumps(fixed)  # still plain JSON
    assert schema == fx.ALL[name], "input must not be mutated"


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("name", list(fx.ALL))
def test_meaning_is_preserved(name, target):
    if (name, target) in WITHHELD:
        return
    fixed, report = toolglot.fix(fx.ALL[name], target=target)
    valid, invalid = SAMPLES[name]
    for inst in valid:
        assert report.validate(None, inst) is not None
        if not toolglot.rules.get(target).strict_objects:
            # non-strict rewrites must never narrow what the provider-facing schema accepts
            assert toolglot.validate(inst, fixed) == [], (inst, json.dumps(fixed))
    for inst in invalid:
        with pytest.raises(toolglot.ArgumentsError):
            report.validate(None, inst)


def test_pydantic_optional_per_provider():
    s = fx.PYDANTIC_CALC
    g, _ = toolglot.fix(s, target="gemini-openapi")
    assert g["properties"]["precision"] == {"type": "integer", "minimum": 0, "maximum": 10, "nullable": True,
                                            "default": None, "description": "Decimal places", "title": "Precision"}
    d, _ = toolglot.fix(s, target="deepseek")
    assert d["properties"]["precision"]["type"] == ["integer", "null"]
    assert d["properties"]["precision"]["minimum"] == 0
    a, rep = toolglot.fix(s, target="anthropic-strict")
    p = a["properties"]["precision"]
    assert p["anyOf"][1] == {"type": "null"}
    assert "minimum" not in json.dumps(p) and "Minimum: 0." in json.dumps(p)
    assert a["additionalProperties"] is False and a["required"] == ["a", "b", "op"]  # optional stays optional
    assert any(c.keyword == "minimum" and c.action == "relocated" for c in rep.changes)
    o, orep = toolglot.fix(s, target="openai-strict")
    assert set(o["required"]) == {"a", "b", "op", "precision"}
    # OpenAI strict: the model sends null for an omitted optional field; validate() drops it
    assert orep.validate(None, {"a": 1, "b": 2, "op": "+", "precision": None}) == {"a": 1, "b": 2, "op": "+"}
    with pytest.raises(toolglot.ArgumentsError, match="<= 10"):
        rep.validate(None, {"a": 1, "b": 2, "op": "+", "precision": 15})


def test_openai_strict_keeps_supported_numeric_bounds():
    o, _ = toolglot.fix(fx.PYDANTIC_CALC, target="openai-strict")
    p = o["properties"]["precision"]
    assert p["anyOf"][0]["minimum"] == 0 and {"type": "null"} in p["anyOf"]
    assert "default" not in p


def test_notion_top_level_anyof_for_claude():
    fixed, rep = toolglot.fix(fx.NOTION_TOP_ANYOF, target="anthropic")
    assert "anyOf" not in fixed and fixed["type"] == "object"
    assert "page_id; database_id" in fixed["description"]
    assert rep.lossy and rep.lossy[0].keyword == "anyOf"


def test_apollo_branches_get_types_for_kimi():
    fixed, _ = toolglot.fix(fx.APOLLO_TASKS, target="kimi")
    item = fixed["properties"]["tasks_attributes"]["items"]
    assert "type" not in item
    assert all(b["type"] == "object" for b in item["anyOf"])


def test_codex_literal_true_on_gemini_openapi():
    fixed, rep = toolglot.fix(fx.CODEX_CONFIRM, target="gemini-openapi")
    assert fixed["properties"]["confirm"] == {"type": "boolean", "description": "Must be true."}


def test_mastra_type_arrays_and_any_on_gemini_openapi():
    fixed, _ = toolglot.fix(fx.MASTRA_AGENT, target="gemini-openapi")
    props = fixed["properties"]
    assert props["threadId"] == {"type": "string", "nullable": True}
    assert props["maxSteps"] == {"type": "number", "minimum": 3, "nullable": True}
    assert props["resumeData"]["nullable"] is True and len(props["resumeData"]["anyOf"]) == 5
    assert "additionalProperties" not in fixed


def test_tuple_for_claude_and_gemini_openapi():
    a, _ = toolglot.fix(fx.SET_SIZE, target="anthropic")
    assert a["properties"]["size"] == {"type": "array", "prefixItems": [{"type": "integer"}, {"type": "integer"}]}
    g, _ = toolglot.fix(fx.SET_SIZE, target="gemini-openapi")
    assert g["properties"]["size"]["items"] == {"type": "integer"} and g["properties"]["size"]["minItems"] == 2


def test_dispatch_open_record_kept_on_native_gemini():
    fixed, rep = toolglot.fix(fx.DISPATCH, target="gemini")
    assert fixed["properties"]["args"]["additionalProperties"] is True
    assert "patternProperties" not in fixed["properties"]["args"]
    g, rep2 = toolglot.fix(fx.DISPATCH, target="gemini-openapi")
    assert "May include additional keys." in g["properties"]["args"]["description"]
    assert any("open object" in c.detail for c in rep2.changes)


def test_cron_for_llamacpp():
    fixed, _ = toolglot.fix(fx.CRON, target="llamacpp")
    dk = fixed["properties"]["declarationKey"]
    assert "pattern" not in dk and dk["maxLength"] == 200
    assert "maxLength" not in fixed["properties"]["script"]


def test_deepseek_union_collapse():
    fixed, _ = toolglot.fix(fx.UW_SCREENER, target="deepseek")
    assert fixed["properties"]["date"] == {"type": ["string", "integer"]}
    assert fixed["properties"]["limit"] == {"type": ["integer", "null"]}


def test_deepseek_complex_union_gets_sibling_type():
    s = {"type": "object", "properties": {"x": {"anyOf": [
        {"type": "object", "properties": {"a": {"type": "string"}}}, {"type": "string", "minLength": 2},
        {"type": "string", "maxLength": 1}]}}}
    fixed, _ = toolglot.fix(s, target="deepseek")
    assert fixed["properties"]["x"]["type"] == ["object", "string"]
    assert len(fixed["properties"]["x"]["anyOf"]) == 3


def test_parameter_free_tool_for_openai():
    fixed, _ = toolglot.fix(fx.FLUX_NO_PARAMS, target="openai")
    assert fixed == {"type": "object", "properties": {}}


def test_recursion_kept_where_supported_and_refused_elsewhere():
    fixed, _ = toolglot.fix(fx.RECURSIVE_TREE, target="openai-strict")
    assert "$defs" in fixed and fixed["$defs"]["Node"]["additionalProperties"] is False
    with pytest.raises(toolglot.UnfixableSchema, match="recursive"):
        toolglot.fix(fx.RECURSIVE_TREE, target="anthropic-strict")


def test_allof_flatten_and_conflict():
    s = {"type": "object", "properties": {"x": {"allOf": [{"type": "string"}, {"minLength": 2}]}}}
    fixed, _ = toolglot.fix(s, target="openai-strict")
    assert fixed["properties"]["x"]["type"] == ["string", "null"]
    bad = {"type": "object", "properties": {"x": {"allOf": [{"type": "string"}, {"type": "integer"}]}}}
    with pytest.raises(toolglot.UnfixableSchema, match="allOf"):
        toolglot.fix(bad, target="openai-strict")
    # targets that accept allOf keep it untouched
    kept, rep = toolglot.fix(s, target="gemini")
    assert kept == s and not rep.changes


def test_allof_closed_object_conflict_is_not_widened():
    s = {"type": "object", "properties": {"x": {"allOf": [
        {"type": "object", "properties": {"a": {"type": "string"}}, "additionalProperties": False},
        {"type": "object", "properties": {"b": {"type": "string"}}, "required": ["b"]}]}}}
    with pytest.raises(toolglot.UnfixableSchema, match="closed object"):
        toolglot.fix(s, target="openai-strict")


def test_integer_exclusive_bounds_become_exact_minimum():
    s = {"type": "object", "properties": {"n": {"type": "integer", "exclusiveMinimum": 0}}}
    fixed, rep = toolglot.fix(s, target="gemini-openapi")
    assert fixed["properties"]["n"]["minimum"] == 1
    assert rep.changes[0].action == "rewritten"


def test_unsupported_format():
    s = {"type": "object", "properties": {"id": {"type": "string", "format": "uuid"}}}
    fixed, rep = toolglot.fix(s, target="gemini-openapi")
    assert "format" not in fixed["properties"]["id"]
    with pytest.raises(toolglot.ArgumentsError, match="uuid"):
        rep.validate(None, {"id": "nope"})
    kept, _ = toolglot.fix(s, target="openai-strict")
    assert kept["properties"]["id"]["format"] == "uuid"


def test_generic_changes_nothing():
    for s in fx.ALL.values():
        fixed, rep = toolglot.fix(s, target="generic")
        assert fixed == s and not rep.changes


def test_refs_inlined_with_siblings():
    s = {"type": "object", "properties": {"p": {"$ref": "#/$defs/P", "description": "the p"}},
         "$defs": {"P": {"type": "object", "properties": {"x": {"type": "string"}}}}}
    fixed, _ = toolglot.fix(s, target="gemini-openapi")
    assert fixed["properties"]["p"] == {"type": "object", "properties": {"x": {"type": "string"}},
                                        "description": "the p"}
    assert "$defs" not in fixed


def test_oneof_becomes_anyof_where_unsupported():
    s = {"type": "object", "properties": {"v": {"oneOf": [{"type": "string"}, {"type": "integer"}]}},
         "required": ["v"]}
    fixed, rep = toolglot.fix(s, target="openai-strict")
    assert "oneOf" not in json.dumps(fixed) and "anyOf" in fixed["properties"]["v"]
    assert any(c.keyword == "oneOf" and c.action == "relocated" for c in rep.changes)
