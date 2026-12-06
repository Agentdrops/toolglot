"""Public entry points: :func:`fix` and :func:`check`."""

from __future__ import annotations

import copy
import logging
import warnings
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import targets as _targets
from .lint import Issue, count_params, lint, measure
from .report import Problem, Report, UnfixableSchema
from .resolve import resolve
from .transform import transform

log = logging.getLogger("toolglot")


class ToolglotWarning(UserWarning):
    """Emitted when a tool is withheld or a request limit is exceeded."""


@dataclass
class _Ref:
    name: Optional[str]
    schema: Any
    strict: Optional[bool]
    gemini_field: Optional[str]
    rebuild: Callable[[Optional[Dict[str, Any]]], Any]


def _as_dict(obj: Any) -> Any:
    for meth in ("model_dump", "dict"):
        f = getattr(obj, meth, None)
        if callable(f):
            try:
                return f(by_alias=True, exclude_none=True)
            except TypeError:
                return f()
    return obj


def _parse_one(t: Any) -> List[_Ref]:
    # Pydantic model class → plain schema
    if isinstance(t, type) and hasattr(t, "model_json_schema"):
        sch = t.model_json_schema()
        return [_Ref(t.__name__, sch, None, None, lambda s: s)]
    # LangChain tool → OpenAI tool dict
    if not isinstance(t, dict) and hasattr(t, "name") and (hasattr(t, "args_schema") or hasattr(
            t, "tool_call_schema")) and not hasattr(t, "inputSchema"):
        try:
            from langchain_core.utils.function_calling import convert_to_openai_tool  # type: ignore
        except ImportError as e:  # pragma: no cover
            raise TypeError("LangChain tools need langchain-core installed") from e
        return _parse_one(convert_to_openai_tool(t))
    # MCP Tool object (mcp.types.Tool)
    if not isinstance(t, dict) and hasattr(t, "inputSchema"):
        t = _as_dict(t)
    if not isinstance(t, dict):
        raise TypeError(f"Unsupported tool type: {type(t).__name__}")

    if isinstance(t.get("function"), dict):  # OpenAI chat completions
        fn = t["function"]

        def rb(s, t=t, fn=fn):
            if s is None:
                return None
            return {**t, "function": {**fn, "parameters": s}}
        return [_Ref(fn.get("name"), fn.get("parameters", {}), fn.get("strict"), None, rb)]
    if t.get("type") == "function" and "name" in t:  # OpenAI responses
        return [_Ref(t.get("name"), t.get("parameters", {}), t.get("strict"), None,
                     lambda s, t=t: None if s is None else {**t, "parameters": s})]
    if "input_schema" in t:  # Anthropic
        return [_Ref(t.get("name"), t["input_schema"], t.get("strict"), None,
                     lambda s, t=t: None if s is None else {**t, "input_schema": s})]
    if "inputSchema" in t:  # MCP
        return [_Ref(t.get("name"), t["inputSchema"], None, None,
                     lambda s, t=t: None if s is None else {**t, "inputSchema": s})]
    if "name" in t and ("parameters" in t or "parametersJsonSchema" in t or "parameters_json_schema" in t):
        key = next(k for k in ("parametersJsonSchema", "parameters_json_schema", "parameters") if k in t)
        gf = "parameters" if key == "parameters" else "parametersJsonSchema"
        return [_Ref(t.get("name"), t[key], None, gf,
                     lambda s, t=t, key=key: None if s is None else {**t, key: s})]
    return [_Ref(None, t, None, None, lambda s: s)]


def _parse(obj: Any) -> Tuple[List[_Ref], Callable[[List[Any]], Any], bool]:
    """Return (refs, rebuild(list_of_rebuilt_or_None), is_collection)."""
    if isinstance(obj, dict) and isinstance(obj.get("tools"), list) and not ("type" in obj or "properties" in obj):
        refs, rb, _ = _parse(obj["tools"])
        return refs, (lambda out, obj=obj: {**obj, "tools": rb(out)}), True
    if isinstance(obj, dict):
        for key in ("function_declarations", "functionDeclarations"):
            if isinstance(obj.get(key), list):
                refs = [r for d in obj[key] for r in _parse_one(d)]
                return refs, (lambda out, obj=obj, key=key: {**obj, key: [x for x in out if x is not None]}), True
    if isinstance(obj, (list, tuple)):
        groups: List[Tuple[int, Callable]] = []
        refs: List[_Ref] = []
        for item in obj:
            sub, rb, coll = _parse(item) if (isinstance(item, dict) and any(
                k in item for k in ("function_declarations", "functionDeclarations"))) else (
                _parse_one(item), None, False)
            groups.append((len(sub), rb))
            refs.extend(sub)

        def rebuild(out: List[Any]) -> List[Any]:
            res, i = [], 0
            for n, rb in groups:
                chunk = out[i:i + n]
                i += n
                if rb is None:
                    res.extend(x for x in chunk if x is not None)
                else:
                    res.append(rb(chunk))
            return res
        return refs, rebuild, True
    refs = _parse_one(obj)
    return refs, (lambda out: out[0]), False


def fix(tools: Any, model: Optional[str] = None, *, target: Optional[str] = None, provider: Optional[str] = None,
        strict: Optional[bool] = None, on_unfixable: Optional[str] = None) -> Tuple[Any, Report]:
    """Make tool schemas acceptable to a provider. Returns ``(fixed, report)``.

    ``tools`` can be a JSON Schema, one tool, or a list of tools in OpenAI, Anthropic, Gemini
    or MCP format (also Pydantic model classes, MCP ``Tool`` objects and LangChain tools).
    The result keeps the same shape.

    ``on_unfixable`` decides what happens to a tool that cannot be expressed safely:
    ``"drop"`` (default for lists: remove it, warn, list it in ``report.withheld``),
    ``"raise"`` (default for a single schema/tool) or ``"keep"`` (send it anyway).
    """
    base = resolve(model, target=target, provider=provider, strict=strict)
    refs, rebuild, collection = _parse(tools)
    mode = on_unfixable or ("drop" if collection else "raise")
    if mode not in ("drop", "raise", "keep"):
        raise ValueError("on_unfixable must be 'drop', 'raise' or 'keep'")
    report = Report(target=base.name)
    out: List[Any] = []
    per_target: Dict[str, List[Tuple[Optional[str], Dict[str, Any]]]] = {}
    seen: Dict[Optional[str], int] = {}
    for ref in refs:
        tgt = base
        if target is None:
            if strict is None and ref.strict is True:
                tgt = _targets.strict_variant(base)
            if base.family == "gemini" and ref.gemini_field:
                tgt = _targets.get("gemini-openapi" if ref.gemini_field == "parameters" else "gemini")
        if isinstance(ref.schema, type) and hasattr(ref.schema, "model_json_schema"):
            ref.schema = ref.schema.model_json_schema()
        original = copy.deepcopy(ref.schema) if isinstance(ref.schema, dict) else ref.schema
        fixed, changes, unfixable, optional = transform(ref.schema, tgt, ref.name)
        leftovers = [str(i) for i in lint(fixed, tgt)] if not unfixable else []
        unfixable = unfixable + [f"still not accepted: {x}" for x in leftovers]
        for c in changes:
            log.debug("%s", c)
        report.changes.extend(changes)
        key = ref.name
        if key in seen:
            report.problems.append(Problem(tgt.name, "warning", key, "duplicate tool name"))
        seen[key] = 1
        report.originals[key] = original if isinstance(original, dict) else {}
        if optional:
            report.optional_props[key] = optional
        if unfixable:
            if mode == "raise":
                raise UnfixableSchema(unfixable, ref.name)
            report.withheld[ref.name or "<schema>"] = unfixable
            if mode == "drop":
                warnings.warn(f"toolglot withheld tool {ref.name!r} for {tgt.name}: {unfixable[0]}",
                              ToolglotWarning, stacklevel=2)
                out.append(None)
                continue
        out.append(ref.rebuild(fixed))
        per_target.setdefault(tgt.name, []).append((ref.name, fixed))
    _budgets(per_target, report)
    for p in report.problems:
        if p.level == "error":
            warnings.warn(f"toolglot: {p}", ToolglotWarning, stacklevel=2)
    return rebuild(out), report


def _budgets(per_target: Dict[str, List[Tuple[Optional[str], Dict[str, Any]]]], report: Report) -> None:
    for name, items in per_target.items():
        t = _targets.get(name)
        if t.limit("optional_params") or t.limit("union_params"):
            tot = {"optional_params": 0, "union_params": 0}
            for _, s in items:
                for k, v in count_params(s).items():
                    tot[k] += v
            for k, label in (("optional_params", "optional parameters"), ("union_params", "union-typed parameters")):
                lim = t.limit(k)
                if lim is not None and tot[k] > lim:
                    report.problems.append(Problem(
                        name, "error", None,
                        f"{tot[k]} {label} across all {name} tools; the limit is {lim} per request"))
        if t.limit("properties"):
            for tool, s in items:
                m = measure(s)
                for k, label in (("properties", "properties"), ("depth", "nesting levels"),
                                 ("enum_values", "enum values"), ("schema_chars", "characters")):
                    lim = t.limit(k)
                    if lim is not None and m[k] > lim:
                        report.problems.append(Problem(name, "error", tool, f"{m[k]} {label}; the limit is {lim}"))


@dataclass
class Check:
    """Result of :func:`check`: what the provider would reject as-is, and whether toolglot can fix it."""

    target: str
    issues: Dict[Optional[str], List[Issue]] = field(default_factory=dict)
    report: Optional[Report] = None

    @property
    def ok(self) -> bool:
        """True when the tools work unchanged."""
        return not any(self.issues.values()) and (self.report is None or not self.report.problems)

    @property
    def fixable(self) -> bool:
        return self.report is not None and self.report.ok

    def __str__(self) -> str:
        lines = []
        for tool, iss in self.issues.items():
            for i in iss:
                lines.append(f"  {tool or '<schema>'}: {i}")
        head = f"toolglot check [{self.target}]: " + (
            "OK" if self.ok else f"{sum(len(v) for v in self.issues.values())} problem(s)"
            + ("; all fixable with toolglot.fix()" if self.fixable else "; NOT all fixable"))
        out = [head] + lines
        if self.report and (self.report.withheld or self.report.problems):
            out.append(str(self.report))
        return "\n".join(out)


def check(tools: Any, model: Optional[str] = None, *, target: Optional[str] = None, provider: Optional[str] = None,
          strict: Optional[bool] = None) -> Check:
    """Report what the provider would reject, without changing anything."""
    base = resolve(model, target=target, provider=provider, strict=strict)
    refs, _, _ = _parse(tools)
    res = Check(target=base.name)
    for ref in refs:
        tgt = base
        if target is None:
            if strict is None and ref.strict is True:
                tgt = _targets.strict_variant(base)
            if base.family == "gemini" and ref.gemini_field:
                tgt = _targets.get("gemini-openapi" if ref.gemini_field == "parameters" else "gemini")
        schema = ref.schema.model_json_schema() if isinstance(ref.schema, type) else ref.schema
        res.issues[ref.name] = lint(schema, tgt)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ToolglotWarning)
        _, res.report = fix(copy.deepcopy(tools) if not isinstance(tools, type) else tools, model, target=target,
                            provider=provider, strict=strict, on_unfixable="keep")
    return res
