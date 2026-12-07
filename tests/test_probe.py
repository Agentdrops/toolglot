"""Offline tests for the live probe: the HTTP layer is replaced by a fake provider."""

import json

import pytest

from toolglot import probe
from toolglot.lint import lint


def _fake_provider(tgt_name, monkeypatch, *, reject_fixed=False, status=None):
    tgt = probe._t.get(tgt_name)
    calls = []

    def send(provider, model, schema, strict, field):
        calls.append(schema)
        if status is not None:
            return status, "nope"
        fixed_call = len(calls) % 2 == 0
        if fixed_call and reject_fixed:
            return 400, "fixed schema rejected"
        return (400, "bad schema") if lint(schema, tgt) else (200, "{}")

    monkeypatch.setattr(probe, "_send", send)
    monkeypatch.setattr(probe.time, "sleep", lambda s: None)
    return calls


@pytest.mark.parametrize("status,verdict", [
    (200, "accepted"), (400, "rejected"), (422, "rejected"), (401, "auth"), (403, "auth"),
    (404, "no-model"), (429, "rate-limited"), (500, "error-500"), (0, "error-0"),
])
def test_verdict(status, verdict):
    assert probe._verdict(status, "") == verdict


@pytest.mark.parametrize("provider,strict,field,expected", [
    ("gemini", False, "parametersJsonSchema", "gemini"),
    ("gemini", False, "parameters", "gemini-openapi"),
    ("openrouter", False, "parametersJsonSchema", "gemini-openapi"),
    ("anthropic", True, "parametersJsonSchema", "anthropic-strict"),
    ("openai", True, "parametersJsonSchema", "openai-strict"),
    ("moonshot", False, "parametersJsonSchema", "kimi"),
])
def test_target_for(provider, strict, field, expected):
    assert probe.target_for(provider, strict, field).name == expected


def test_matching_rules_exit_zero(monkeypatch, tmp_path, capsys):
    _fake_provider("gemini-openapi", monkeypatch)
    out = tmp_path / "probe.json"
    code = probe.main(["--provider", "gemini", "--model", "m", "--field", "parameters", "--json", str(out)])
    assert code == 0
    data = json.loads(out.read_text())
    assert data["field"] == "parameters" and len(data["rows"]) == len(probe.CORPUS)
    assert all(r["fixed"] in ("accepted", "withheld") for r in data["rows"])
    assert "case" in capsys.readouterr().out


def test_rule_drift_exit_one(monkeypatch):
    # the "provider" accepts everything, so toolglot's anthropic rules are too strict somewhere
    _fake_provider("generic", monkeypatch)
    rows = probe.run("anthropic", "m")
    assert any(r["note"] == "rule-too-strict" for r in rows)
    assert probe.main(["--provider", "anthropic", "--model", "m"]) == 1


def test_fix_rejected_exit_two(monkeypatch):
    _fake_provider("deepseek", monkeypatch, reject_fixed=True)
    rows = probe.run("deepseek", "m", cases=["no_params"])
    assert rows[0]["note"] == "FIX-REJECTED" and rows[0]["fixed_error"]
    assert probe.main(["--provider", "deepseek", "--model", "m", "--case", "no_params"]) == 2


def test_unreachable_api_exit_three(monkeypatch, capsys):
    _fake_provider("openai", monkeypatch, status=401)
    assert probe.main(["--provider", "openai", "--model", "m", "--case", "refs"]) == 3
    assert "key" in capsys.readouterr().err
