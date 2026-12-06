# toolglot

**One tool schema, every model.**

When you give an LLM a tool, you describe its inputs with JSON Schema. Every provider
accepts a *different part* of JSON Schema, and if your schema uses something a provider
doesn't accept, the API rejects the **whole request** with a 400 before the model runs.

toolglot rewrites your tool schemas so each provider accepts them, **tells you exactly
what it changed**, and checks the model's arguments against your **original** schema.
It has zero dependencies and makes no network calls.

```bash
pip install toolglot
```

## The problem in one example

```python
class Calculate(BaseModel):
    a: float
    b: float
    op: Literal["+", "-", "*", "/"]
    precision: Optional[int] = Field(None, ge=0, le=10)   # optional, 0..10
```

Pydantic turns `precision` into `{"anyOf": [{"type": "integer", "minimum": 0, "maximum": 10}, {"type": "null"}]}`.

| Where it's sent | What happens |
|---|---|
| OpenAI (normal) | ✅ works |
| Claude, `strict: true` | ❌ 400: `minimum`/`maximum` not supported in strict mode |
| DeepSeek | ❌ 400: `field anyOf: missing field type` |
| Gemini via OpenRouter / OpenAI-compatible endpoint | ❌ 400: `schema didn't specify the schema type field` |

It hurts most when you **switch models**, use **MCP servers you don't control** (Notion's
MCP server added one top-level `anyOf` in August 2026 and every LangChain agent on Claude
failed overnight), or route through **OpenRouter**, which passes schemas through unchanged.
One bad tool blocks **all** your tools.

## Quick start

```python
import toolglot

tools, report = toolglot.fix(tools, model="google/gemini-3-flash")
print(report)
```

```text
toolglot[gemini-openapi]: 4 change(s)
  spawn_agent.threadId     type        rewritten  type ["string", "null"] → OpenAPI form (single type / anyOf + nullable)
  spawn_agent.maxSteps     type        rewritten  type ["number", "null"] → OpenAPI form (single type / anyOf + nullable)
  spawn_agent.resumeData   type        added      untyped value → union of basic types (arrays/objects may not be produced)
  spawn_agent.mode         type        added      inferred "string"
```

`tools` can be OpenAI tools (Chat Completions or Responses), Anthropic tools, Gemini
`functionDeclarations`, an MCP `tools/list` result, MCP `Tool` objects, Pydantic model
classes, LangChain tools, or a bare JSON Schema. You get back the **same shape**.

Then check what the model sends back:

```python
args = report.validate("calc", tool_call.arguments)   # dict or JSON string
# raises toolglot.ArgumentsError("precision: must be <= 10") if a moved rule is broken
```

## Nothing changes silently

Every change is one of:

| Action | Meaning |
|---|---|
| `rewritten` | Same meaning, different spelling (`anyOf[int, null]` → `type: ["integer","null"]` → `nullable: true`, `exclusiveMinimum: 0` on an integer → `minimum: 1`, tuples → `prefixItems`, `$ref` inlined). |
| `relocated` | The provider rejects the rule, so it's moved into the description **and enforced by `report.validate()`** on the response. |
| `added` | Something the provider requires (`additionalProperties: false` in strict mode, `properties: {}`, an inferred `type`). |
| `removed` | Annotations only (`$schema`, `title`, `examples`...) where the provider rejects them. |
| `withheld` | The schema **can't** be expressed without changing its meaning (recursion on Anthropic strict, open-ended objects in strict mode, conflicting `allOf`). The tool is dropped with a warning so **the rest of your tools keep working**. |

After rewriting, toolglot runs an independent linter on its own output. If anything is
still not accepted, the tool is withheld instead of sent. The test suite includes the
real schemas behind the public 400 reports (Notion, Apollo, Mastra, browse, Codex, OpenClaw
cron, Unusual Whales ...). It also has a property test: random schemas run on every target
must either pass the linter or be refused, and must keep accepting every value the
original accepted.

## Targets

`model=` picks the rules automatically (`claude-*` → anthropic, `google/gemini-*` →
gemini-openapi, `deepseek/*` → deepseek, `moonshotai/kimi-*` → kimi ...). Pass `strict=True`
for strict mode, or `target=` to choose a rule set directly. Run `toolglot targets -v` to
see each rule set and its sources.

| Target | For |
|---|---|
| `openai`, `openai-strict` | OpenAI function calling; strict mode needs every property required and `additionalProperties: false` (optional fields become nullable; `validate()` drops the nulls) |
| `anthropic`, `anthropic-strict` | Claude tool use; no top-level combinators, JSON Schema 2020-12; strict: no numeric/length limits, no recursion, request-wide limits of 24 optional and 16 union parameters |
| `gemini` | Gemini API native `parametersJsonSchema` (accepts most JSON Schema) |
| `gemini-openapi` | Gemini legacy `parameters`: OpenRouter, OpenAI-compatible endpoints, LiteLLM, Vertex |
| `deepseek` | `anyOf` needs a sibling `type`; enums need a type |
| `kimi` | Moonshot/Kimi: every `anyOf` branch needs its own type |
| `llamacpp` | llama.cpp / LM Studio / Ollama grammars: anchored simple regexes, no huge `maxLength` |
| `generic` | Unknown model: no rewrites |

With Gemini tools, toolglot looks at the declaration field: `parameters` gets the
`gemini-openapi` rules and `parametersJsonSchema` gets the `gemini` rules.

## Request-wide limits

Some limits apply across **all tools in one request** (Anthropic strict: 24 optional and
16 union-typed parameters; OpenAI strict: properties, nesting, enum size). toolglot
counts them before you send and reports `report.problems`.

## CLI (for CI)

```bash
toolglot check tools.json -m claude-sonnet-5-5 -m google/gemini-3-flash   # exit 1 = fixable, 2 = not fixable
toolglot check tools.json -m gpt-5 --strict --allow-fixable
toolglot fix tools.json -m deepseek/deepseek-v4-flash -o fixed.json
toolglot explain "Invalid tool parameters schema : field \`anyOf\`: missing field \`type\`"
toolglot targets -v
```

`check` and `fix` run offline. They need no API keys.

## MCP servers you don't control

```python
fixed, report = toolglot.fix(session.list_tools(), model="claude-sonnet-5-5")

watch = toolglot.SchemaWatch(".toolglot/schemas.json")
for change in watch.check("notion", tools):
    alert(change)   # notion/search: changed (added: <root>.anyOf[0]; ...)
```

## Clear errors

```python
except anthropic.BadRequestError as e:
    print(toolglot.explain(e))
```

```text
Gemini rejected the tool schema (at tools[0].function_declarations[3]...): keyword "patternProperties" is not supported
Fix: run tools through toolglot.fix(..., target="gemini-openapi"); if it still fails:
     toolglot.rules.patch("gemini-openapi", unsupported=["patternProperties"])
```

## When a provider changes its rules

Rules drift. Providers both tighten (a new keyword starts failing) and loosen (Gemini's
native API now accepts `allOf` and `additionalProperties`, which older cleaners still strip).

* **Patch today, without waiting for a release:**
  `toolglot.rules.patch("gemini-openapi", unsupported=["uniqueItems"])` or
  `supported=["additionalProperties"]`.
* **Live probe:** `python -m toolglot.probe --provider gemini --model gemini-2.5-flash`
  sends every feature schema in the corpus, raw and fixed, to the real API. It reports
  `rule-missing`, `rule-too-strict` and `FIX-REJECTED`. The repo runs it daily
  (`.github/workflows/probe.yml`) and opens an issue on drift. Gemini validates schemas
  before checking the key, so it works even with a dummy key.

> **Status (v0.1):** the rules come from provider docs and reproducible 400s reported in
> public issues (sources in `toolglot targets -v`). The live probe ships with this release.
> Its results will be published in this README once it has run against each provider.

## How it compares

| | Anthropic SDK | Pydantic AI | LiteLLM | LangChain | toolglot |
|---|---|---|---|---|---|
| Rewrites schemas per provider | Claude only | inside its agents | inside its proxy | no (forwards as-is) | any client, any provider |
| Reports what changed | – | – | – | – | ✅ |
| Enforces removed rules on the response | ✅ (Claude) | partly | partly | – | ✅ all targets |
| Withholds unfixable tools, keeps the rest | – | – | – | planned "drop + warn" | ✅ |
| Request-wide limits | – | – | – | – | ✅ |
| MCP schema-change alerts | – | – | – | – | ✅ |

## Limitations

* toolglot can't make a model *produce* something its provider can't express. For example,
  extra keys on Gemini `parameters` are described in text and checked afterwards, and an
  untyped "any value" field becomes a union of basic types (no arrays) on `gemini-openapi`
  and `openai-strict`.
* The validator covers the JSON Schema keywords used in tool schemas, not the whole spec.
* toolglot doesn't retry for you. If `validate()` raises, send the error back to the model
  yourself.

## License

Apache-2.0. Part of [Agentdrops](https://github.com/Agentdrops), with
[endofmodel](https://github.com/Agentdrops/endofmodel) and redactllm.
