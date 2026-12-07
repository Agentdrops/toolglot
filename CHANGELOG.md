# Changelog

## 0.1.0 (2026-12-07)

First release.

- `toolglot.fix()` rewrites tool schemas for `openai`, `openai-strict`, `anthropic`, `anthropic-strict`,
  `gemini`, `gemini-openapi`, `deepseek`, `kimi`, `llamacpp`. It keeps the input shape (OpenAI, Anthropic,
  Gemini, MCP, Pydantic, LangChain, plain JSON Schema).
- Every change is reported (`rewritten`, `relocated`, `added`, `removed`). Unfixable tools are withheld
  with a warning, so the remaining tools still work.
- An independent linter checks toolglot's own output before anything is sent.
- `Report.validate()` checks model arguments against the original schema and drops strict-mode nulls.
- Request-wide limits: Anthropic strict (optional and union parameter counts), OpenAI strict (size limits).
- `toolglot.check()`, `toolglot.explain()`, `toolglot.SchemaWatch`, `toolglot.rules.patch()`.
- CLI: `toolglot check | fix | explain | targets`.
- `python -m toolglot.probe` compares the rules against the live APIs, plus a daily GitHub workflow.
  Exit code 3 means no request reached schema validation (bad key or model).
- `Report.validate()` raises `KeyError` for an unknown tool name instead of guessing.
