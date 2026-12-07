# Contributing

```bash
pip install -e ".[dev]"
pytest -q && ruff check src tests examples scripts
```

## Adding or changing a rule

Rules live in `src/toolglot/targets.py`. A rule change needs **evidence**:

1. The provider's error text, or a doc link, and the date you saw it.
2. A probe result where possible: add the shape to `CORPUS` in `src/toolglot/probe.py` and run
   `python -m toolglot.probe --provider <p> --model <m> --case <name>`. Paste the table in the PR.
3. A test in `tests/test_transform.py` showing the rewrite. Also check that
   `lint(fix(x)) == []` and that `report.validate()` still accepts every instance the original schema accepted.

Rules that are **too strict** matter as much as missing ones. Stripping a keyword the provider
accepts can silently break tools (for example, open-record arguments on native Gemini).

## Reporting a 400 that toolglot didn't prevent

Open an issue with the provider, model, endpoint or field (e.g. Gemini `parameters` vs
`parametersJsonSchema`), the exact error and the schema. Remove any secrets first.
