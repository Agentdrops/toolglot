import json
import warnings
from typing import Optional

import pytest

import toolglot
from toolglot.resolve import resolve

from . import fixtures as fx


@pytest.mark.parametrize("model,provider,expected", [
    ("claude-sonnet-5-5", None, "anthropic"),
    ("anthropic/claude-opus-5", None, "anthropic"),
    ("gpt-5", None, "openai"),
    ("o4-mini", None, "openai"),
    ("openai/gpt-5.5", None, "openai"),
    ("gemini-2.5-flash", None, "gemini"),
    ("google/gemini-3-flash", None, "gemini-openapi"),
    ("openrouter/google/gemini-3-flash", None, "gemini-openapi"),
    ("gemini-2.5-flash", "openrouter", "gemini-openapi"),
    ("gemini/gemini-2.5-flash", None, "gemini-openapi"),
    ("gemini-2.5-pro", "vertex", "gemini-openapi"),
    ("deepseek/deepseek-v4-flash", None, "deepseek"),
    ("deepseek-chat", None, "deepseek"),
    ("moonshotai/kimi-k2.6", None, "kimi"),
    ("qwen3:27b", "ollama", "llamacpp"),
    ("some-new-model", None, "generic"),
])
def test_resolve(model, provider, expected):
    assert resolve(model, provider=provider).name == expected


def test_resolve_strict_and_target():
    assert resolve("gpt-5", strict=True).name == "openai-strict"
    assert resolve("claude-haiku-4-5", strict=True).name == "anthropic-strict"
    assert resolve("gemini-2.5-flash", strict=True).name == "gemini"
    assert resolve(target="kimi").name == "kimi"
    with pytest.raises(ValueError):
        resolve(target="nope")


def test_openai_chat_tools_keep_shape_and_auto_strict():
    tools = [
        {"type": "function", "function": {"name": "calc", "parameters": fx.PYDANTIC_CALC, "strict": True}},
        {"type": "function", "function": {"name": "free", "parameters": fx.FLUX_NO_PARAMS}},
    ]
    fixed, rep = toolglot.fix(tools, model="gpt-5")
    assert [t["function"]["name"] for t in fixed] == ["calc", "free"]
    assert fixed[0]["function"]["strict"] is True
    assert fixed[0]["function"]["parameters"]["additionalProperties"] is False  # strict rules applied
    assert fixed[1]["function"]["parameters"] == {"type": "object", "properties": {}}
    assert {c.target for c in rep.changes} == {"openai-strict", "openai"}
    assert tools[0]["function"]["parameters"] == fx.PYDANTIC_CALC


def test_anthropic_tools_and_withholding():
    tools = [{"name": "tree", "description": "d", "input_schema": fx.RECURSIVE_TREE, "strict": True},
             {"name": "notion", "description": "d", "input_schema": fx.NOTION_TOP_ANYOF}]
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        fixed, rep = toolglot.fix(tools, model="claude-sonnet-5-5")
    assert [t["name"] for t in fixed] == ["notion"]
    assert "tree" in rep.withheld and not rep.ok
    assert any(issubclass(x.category, toolglot.ToolglotWarning) for x in w)
    with pytest.raises(toolglot.UnfixableSchema):
        toolglot.fix(tools, model="claude-sonnet-5-5", on_unfixable="raise")
    kept, rep2 = toolglot.fix(tools, model="claude-sonnet-5-5", on_unfixable="keep")
    assert len(kept) == 2 and "tree" in rep2.withheld


def test_gemini_declarations_pick_rules_by_field():
    group = {"functionDeclarations": [
        {"name": "a", "parameters": fx.MASTRA_AGENT},
        {"name": "b", "parametersJsonSchema": fx.DISPATCH},
    ]}
    fixed, rep = toolglot.fix([group], model="gemini-2.5-flash")
    decls = fixed[0]["functionDeclarations"]
    assert decls[0]["parameters"]["properties"]["threadId"] == {"type": "string", "nullable": True}
    assert decls[1]["parametersJsonSchema"]["properties"]["args"]["additionalProperties"] is True
    assert {c.target for c in rep.changes} == {"gemini-openapi", "gemini"}


def test_mcp_tools_list_result():
    result = {"tools": [{"name": "search", "description": "x", "inputSchema": fx.NOTION_TOP_ANYOF}],
              "nextCursor": None}
    fixed, rep = toolglot.fix(result, model="anthropic/claude-sonnet-5-5")
    assert fixed["nextCursor"] is None
    assert "anyOf" not in fixed["tools"][0]["inputSchema"]


def test_responses_api_tool():
    tool = {"type": "function", "name": "calc", "parameters": fx.PYDANTIC_CALC, "strict": True}
    fixed, rep = toolglot.fix(tool, model="gpt-5")
    assert fixed["name"] == "calc" and fixed["parameters"]["additionalProperties"] is False


def test_pydantic_model_class():
    pydantic = pytest.importorskip("pydantic")

    class Calculate(pydantic.BaseModel):
        a: float
        precision: Optional[int] = pydantic.Field(None, ge=0, le=10)

    fixed, rep = toolglot.fix(Calculate, model="google/gemini-3-flash")
    assert fixed["properties"]["precision"]["nullable"] is True
    assert rep.validate("Calculate", {"a": 1.0, "precision": 4}) == {"a": 1.0, "precision": 4}


def test_mcp_tool_object():
    class FakeTool:
        def __init__(self):
            self.name, self.inputSchema = "t", fx.CODEX_CONFIRM

        def model_dump(self, by_alias=True, exclude_none=True):
            return {"name": self.name, "inputSchema": self.inputSchema}

    fixed, _ = toolglot.fix([FakeTool()], model="google/gemini-3-flash")
    assert fixed[0]["inputSchema"]["properties"]["confirm"]["description"] == "Must be true."


def test_report_validate_json_and_errors():
    tools = [{"type": "function", "function": {"name": "calc", "parameters": fx.PYDANTIC_CALC, "strict": True}}]
    _, rep = toolglot.fix(tools, model="gpt-5")
    args = rep.validate("calc", '{"a": 1, "b": 2, "op": "+", "precision": null}')
    assert args == {"a": 1, "b": 2, "op": "+"}
    with pytest.raises(toolglot.ArgumentsError) as e:
        rep.validate("calc", '{"a": 1, "b": 2, "op": "^"}')
    assert "op" in str(e.value)
    with pytest.raises(toolglot.ArgumentsError, match="JSON"):
        rep.validate("calc", "{not json")
    with pytest.raises(KeyError):
        _, two = toolglot.fix(tools + [{"type": "function", "function": {"name": "x", "parameters": {}}}],
                              model="gpt-5")
        two.validate("missing", {})


def test_report_validate_unknown_tool_name_is_an_error():
    # a typo must not silently validate against the only recorded tool
    _, rep = toolglot.fix([{"name": "calc", "input_schema": fx.PYDANTIC_CALC}], model="claude-sonnet-5-5")
    with pytest.raises(KeyError, match="calc"):
        rep.validate("clac", {"a": 1, "b": 2, "op": "+"})
    assert rep.validate(None, {"a": 1, "b": 2, "op": "+"}) == {"a": 1, "b": 2, "op": "+"}


def test_anthropic_strict_request_budget():
    props = {f"p{i}": {"type": "string"} for i in range(13)}
    tools = [{"name": f"t{j}", "input_schema": {"type": "object", "properties": props}, "strict": True}
             for j in range(2)]
    _, rep = toolglot.fix(tools, model="claude-sonnet-5-5")
    errs = [p for p in rep.problems if p.level == "error"]
    assert errs and "26 optional parameters" in errs[0].message and not rep.ok
    _, small = toolglot.fix(tools[:1], model="claude-sonnet-5-5")
    assert small.ok


def test_openai_strict_limits():
    props = {f"p{i}": {"type": "string", "enum": [str(x) for x in range(300)]} for i in range(4)}
    _, rep = toolglot.fix({"type": "object", "properties": props}, target="openai-strict")
    assert any("enum values" in p.message for p in rep.problems)


def test_duplicate_names_warn():
    tools = [{"name": "a", "input_schema": {"type": "object"}}, {"name": "a", "input_schema": {"type": "object"}}]
    _, rep = toolglot.fix(tools, model="claude-sonnet-5-5")
    assert any("duplicate" in p.message for p in rep.problems)


def test_rules_patch_and_reset():
    s = {"type": "object", "properties": {"a": {"type": "array", "items": {"type": "string"}, "uniqueItems": True}}}
    fixed, rep = toolglot.fix(s, target="deepseek")
    assert fixed == s
    toolglot.rules.patch("deepseek", unsupported=["uniqueItems"])
    fixed, rep = toolglot.fix(s, target="deepseek")
    assert "uniqueItems" not in json.dumps(fixed) and rep.changes[0].keyword == "uniqueItems"
    toolglot.rules.patch("gemini-openapi", supported=["additionalProperties"])
    g, _ = toolglot.fix(fx.DISPATCH, target="gemini-openapi")
    assert g["properties"]["args"]["additionalProperties"] is True
    toolglot.rules.reset()
    fixed, _ = toolglot.fix(s, target="deepseek")
    assert fixed == s


def test_check_reports_without_changing():
    res = toolglot.check([{"name": "n", "input_schema": fx.NOTION_TOP_ANYOF}], model="claude-sonnet-5-5")
    assert not res.ok and res.fixable
    assert any(i.keyword == "anyOf" for i in res.issues["n"])
    assert "fixable" in str(res)
    ok = toolglot.check({"type": "object", "properties": {"q": {"type": "string"}}}, model="claude-sonnet-5-5")
    assert ok.ok
    bad = toolglot.check(fx.RECURSIVE_TREE, model="claude-sonnet-5-5", strict=True)
    assert not bad.ok and not bad.fixable


def test_report_str_and_dict():
    _, rep = toolglot.fix(fx.MASTRA_AGENT, target="gemini-openapi")
    text = str(rep)
    assert text.startswith("toolglot[gemini-openapi]") and "threadId" in text
    d = rep.to_dict()
    assert d["ok"] is True and d["changes"] and "lossless" in d["changes"][0]
    json.dumps(d)


def test_unknown_input_type():
    with pytest.raises(TypeError):
        toolglot.fix([object()], model="gpt-5")
