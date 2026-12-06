import json

import pytest

import toolglot
from toolglot.cli import main

from . import fixtures as fx

# ---------------------------------------------------------------- explain (real error texts)

ERRORS = [
    ('HTTP 400: error: Invalid JSON payload received. Unknown name "patternProperties" at '
     "'tools[0].function_declarations[3].parameters.properties[4].value': Cannot find field.",
     "Gemini", "patternProperties"),
    ("Unable to submit request because `browse_settings` functionDeclaration `parameters.set.humanInput` schema "
     "didn't specify the schema type field.", "Gemini", "type"),
    ("GenerateContentRequest.tools[0].function_declarations[4].parameters.required[0]: property is not defined",
     "Gemini", "required"),
    ("tools.30.custom.input_schema: JSON schema is invalid. It must match JSON Schema draft 2020-12",
     "Anthropic", None),
    ("tools.3.custom.input_schema: input_schema does not support oneOf, allOf, or anyOf at the top level",
     "Anthropic", "anyOf"),
    ("HTTP 400: Invalid schema for function 'read': In context=(), 'additionalProperties' is required to be "
     "supplied and to be false.", "OpenAI", "additionalProperties"),
    ("HTTP 400: Invalid schema for function 'flux-mcp__get_flux_instance': In context=(), object schema missing "
     "properties.", "OpenAI", None),
    ('{"error":{"message":"Invalid tool parameters schema : field `anyOf`: missing field `type`"}}',
     "DeepSeek", "anyOf"),
    ("400 Invalid request: tools.function.parameters is not a valid moonshot flavored json schema, details: <At path "
     "'properties.tasks_attributes.items': when using anyOf, type should be defined in anyOf items instead of the "
     "parent schema>", "Moonshot/Kimi", "anyOf"),
    ("JSON schema conversion failed:\nPattern must start with '^' and end with '$'", "llama.cpp", "pattern"),
]


@pytest.mark.parametrize("text,provider,kw", ERRORS)
def test_explain(text, provider, kw):
    e = toolglot.explain(text)
    assert e is not None and e.provider == provider and e.keyword == kw
    assert "toolglot" in str(e)


def test_explain_unknown():
    assert toolglot.explain("rate limit exceeded") is None


def test_explain_openai_details():
    e = toolglot.explain("Invalid schema for function 'read': In context=(), 'additionalProperties' is required to "
                         "be supplied and to be false.")
    assert e.tool == "read" and e.target == "openai-strict"


# ---------------------------------------------------------------- watch


def test_schema_watch(tmp_path):
    path = tmp_path / "state" / "schemas.json"
    w = toolglot.SchemaWatch(str(path))
    v1 = [{"name": "search", "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}}},
          {"name": "old", "inputSchema": {"type": "object"}}]
    assert w.check("notion", v1) == []
    v2 = [{"name": "search", "inputSchema": fx.NOTION_TOP_ANYOF}, {"name": "new", "inputSchema": {}}]
    w2 = toolglot.SchemaWatch(str(path))  # reloads from disk
    changes = {c.tool: c for c in w2.check("notion", v2)}
    assert changes["search"].kind == "changed" and any("anyOf" in d for d in changes["search"].details)
    assert changes["old"].kind == "removed" and changes["new"].kind == "added"
    assert "notion/search: changed" in str(changes["search"])
    assert w2.check("notion", v2) == []


# ---------------------------------------------------------------- validator


@pytest.mark.parametrize("schema,good,bad", [
    ({"type": "integer", "minimum": 1}, 1, 0),
    ({"type": "integer"}, 2.0, True),
    ({"type": "number", "exclusiveMaximum": 1}, 0.5, 1),
    ({"type": "number", "multipleOf": 0.1}, 0.3, 0.35),
    ({"type": "string", "pattern": "^a"}, "abc", "cab"),
    ({"type": "string", "format": "date"}, "2026-12-06", "06/12/2026"),
    ({"type": "array", "uniqueItems": True}, [1, 2], [1, 1]),
    ({"type": "array", "prefixItems": [{"type": "string"}], "items": False}, ["a"], ["a", "b"]),
    ({"type": "array", "items": [{"type": "string"}]}, ["a", 1], [1]),
    ({"type": "object", "additionalProperties": False, "properties": {"a": {}}}, {"a": 1}, {"b": 1}),
    ({"type": "object", "patternProperties": {"^x": {"type": "integer"}}}, {"x1": 1}, {"x1": "s"}),
    ({"oneOf": [{"type": "integer"}, {"type": "number"}]}, 1.5, 1),
    ({"not": {"type": "string"}}, 1, "s"),
    ({"if": {"type": "string"}, "then": {"minLength": 2}}, "ab", "a"),
    ({"type": "string", "nullable": True}, None, 1),
    ({"enum": [1, True]}, True, 2),
    ({"type": "object", "dependentRequired": {"a": ["b"]}}, {"a": 1, "b": 2}, {"a": 1}),
    ({"$ref": "#/$defs/x", "$defs": {"x": {"type": "string"}}}, "s", 1),
])
def test_validator(schema, good, bad):
    assert toolglot.validate(good, schema) == []
    assert toolglot.validate(bad, schema) != []


def test_validator_root_path_message():
    errs = toolglot.validate({}, {"type": "object", "required": ["q"]})
    assert errs == ["<root>: missing required property 'q'"]


# ---------------------------------------------------------------- CLI


def _write(tmp_path, obj):
    p = tmp_path / "tools.json"
    p.write_text(json.dumps(obj))
    return str(p)


def test_cli_check_exit_codes(tmp_path, capsys):
    ok = _write(tmp_path, {"type": "object", "properties": {"q": {"type": "string"}}})
    assert main(["check", ok, "-m", "claude-sonnet-5-5"]) == 0
    f = _write(tmp_path, [{"name": "n", "input_schema": fx.NOTION_TOP_ANYOF}])
    assert main(["check", f, "-m", "claude-sonnet-5-5"]) == 1
    assert main(["check", f, "-m", "claude-sonnet-5-5", "--allow-fixable"]) == 0
    assert main(["check", f, "-m", "claude-sonnet-5-5", "-m", "gemini-2.5-flash", "--json"]) == 1
    out = capsys.readouterr().out
    assert '"target": "gemini"' in out
    t = _write(tmp_path, fx.RECURSIVE_TREE)
    assert main(["check", t, "-m", "claude-sonnet-5-5", "--strict"]) == 2


def test_cli_fix(tmp_path, capsys):
    f = _write(tmp_path, fx.MASTRA_AGENT)
    out = tmp_path / "out.json"
    assert main(["fix", f, "-m", "google/gemini-3-flash", "-o", str(out)]) == 0
    fixed = json.loads(out.read_text())
    assert fixed["properties"]["threadId"]["nullable"] is True
    assert "toolglot[gemini-openapi]" in capsys.readouterr().err


def test_cli_explain_and_targets(capsys):
    assert main(["explain", "Invalid tool parameters schema : field `anyOf`: missing field `type`"]) == 0
    assert "DeepSeek" in capsys.readouterr().out
    assert main(["explain", "something else"]) == 1
    assert main(["targets", "-v"]) == 0
    assert "gemini-openapi" in capsys.readouterr().out


def test_cli_requires_model(tmp_path):
    with pytest.raises(SystemExit):
        main(["check", _write(tmp_path, {})])


def test_probe_offline_pieces():
    from toolglot import probe
    assert probe.target_for("gemini", False, "parameters").name == "gemini-openapi"
    assert probe.target_for("anthropic", True, "x").name == "anthropic-strict"
    assert probe._verdict(400, "") == "rejected" and probe._verdict(200, "") == "accepted"
    for schema in probe.CORPUS.values():
        json.dumps(schema)
