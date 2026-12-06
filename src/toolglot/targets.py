"""Provider targets: which parts of JSON Schema each tool-calling API accepts.

Every rule here comes from a provider's documentation or a reported, reproducible
HTTP 400 (see ``sources``). Rules drift: run ``python -m toolglot.probe`` with your
own keys to check them against the live APIs, and use :func:`toolglot.rules.patch`
to adjust a target without waiting for a release.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace
from typing import Dict, FrozenSet, Optional, Tuple

# Keywords that only annotate a schema. Removing them never changes what is valid.
ANNOTATIONS = frozenset({"$schema", "$id", "$comment", "title", "examples", "example", "deprecated", "readOnly",
                         "writeOnly", "$anchor", "$dynamicAnchor", "contentMediaType", "contentEncoding"})

# Constraint keywords that toolglot can move into the description and enforce afterwards.
CONSTRAINTS = frozenset({
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "minLength", "maxLength", "pattern", "format",
    "minItems", "maxItems", "uniqueItems", "contains", "minContains", "maxContains",
    "minProperties", "maxProperties", "propertyNames", "patternProperties",
    "dependentRequired", "dependentSchemas", "dependencies",
    "not", "if", "then", "else", "unevaluatedProperties", "unevaluatedItems",
    "default", "const",
})

OPENAI_STRICT_FORMATS = frozenset({"date-time", "time", "date", "duration", "email", "hostname", "ipv4", "ipv6",
                                   "uuid"})
ANTHROPIC_STRICT_FORMATS = frozenset({"date-time", "time", "date", "duration", "email", "hostname", "uri", "ipv4",
                                      "ipv6", "uuid"})

# Fields of the OpenAPI 3.0 Schema object that Gemini's legacy ``parameters`` field accepts.
GEMINI_OPENAPI_FIELDS = frozenset({
    "type", "format", "title", "description", "nullable", "enum", "maxItems", "minItems", "properties",
    "required", "minProperties", "maxProperties", "minLength", "maxLength", "pattern", "example", "anyOf",
    "propertyOrdering", "default", "items", "minimum", "maximum",
})


@dataclass(frozen=True)
class Target:
    """The rules for one tool-calling API."""

    name: str
    family: str
    summary: str
    # Keywords the API rejects. Constraints are moved into the description, annotations removed.
    unsupported: FrozenSet[str] = frozenset()
    # If set, only these keywords are allowed (everything else is handled like ``unsupported``).
    allowed: Optional[FrozenSet[str]] = None
    # How unions such as "integer or null" must be written: "any" | "type_array" | "nullable".
    union_style: str = "any"
    root_must_be_object: bool = True
    root_combinators: bool = False
    refs: bool = True
    recursion: bool = True
    strict_objects: bool = False  # every object needs additionalProperties: false
    all_required: bool = False  # every property must be listed in required (optional → nullable)
    open_objects: bool = True
    tuples: str = "prefixItems"  # "prefixItems" | "items_anyof" | "keep"
    anyof_needs_sibling_type: bool = False
    anyof_branches_need_type: bool = False
    needs_type: bool = False
    enum_needs_type: bool = False
    enum_strings_only: bool = False
    primitive_enums_only: bool = False
    max_min_items: Optional[int] = None
    object_needs_properties: bool = False
    required_must_exist: bool = False
    formats: Optional[FrozenSet[str]] = None
    patterns: str = "any"  # "any" | "no_lookaround" | "anchored_simple"
    max_string_length: Optional[int] = None
    limits: Tuple[Tuple[str, int], ...] = ()
    sources: Tuple[str, ...] = ()

    def supports(self, keyword: str) -> bool:
        if keyword in self.unsupported:
            return False
        if self.allowed is not None and keyword not in self.allowed:
            return False
        return True

    def limit(self, key: str) -> Optional[int]:
        return dict(self.limits).get(key)


_OPENAI_SRC = ("https://platform.openai.com/docs/guides/structured-outputs#supported-schemas",
               "https://github.com/openclaw/openclaw/issues/60821",
               "https://github.com/openclaw/openclaw/issues/60158")
_ANTHROPIC_SRC = ("https://docs.claude.com/en/docs/build-with-claude/structured-outputs",
                  "https://github.com/langchain-ai/langchain/issues/39271",
                  "https://github.com/NousResearch/hermes-agent/pull/146695")
_GEMINI_SRC = ("https://ai.google.dev/api/caching#Schema",
               "https://github.com/openclaw/openclaw/issues/36672",
               "https://github.com/mastra-ai/mastra/issues/13988",
               "https://github.com/mastra-ai/mastra/pull/17386",
               "https://github.com/anomalyco/opencode/issues/63762",
               "https://github.com/BerriAI/litellm/pull/53037")

_BUILTIN: Dict[str, Target] = {}


def _add(t: Target) -> None:
    _BUILTIN[t.name] = t


_add(Target(
    name="generic", family="generic",
    summary="Unknown provider: no rewrites, only checks that apply everywhere.",
    root_must_be_object=False, root_combinators=True,
))
_add(Target(
    name="openai", family="openai",
    summary="OpenAI function calling, non-strict. Accepts most JSON Schema.",
    root_combinators=False, object_needs_properties=True, sources=_OPENAI_SRC,
))
_add(Target(
    name="openai-strict", family="openai",
    summary="OpenAI strict function calling / structured outputs.",
    unsupported=frozenset({"allOf", "not", "if", "then", "else", "dependentRequired", "dependentSchemas",
                           "dependencies", "patternProperties", "unevaluatedProperties", "propertyNames",
                           "minProperties", "maxProperties", "unevaluatedItems", "contains", "minContains",
                           "maxContains", "uniqueItems", "minLength", "maxLength", "default", "oneOf"}),
    root_combinators=False, strict_objects=True, all_required=True, open_objects=False, needs_type=True,
    object_needs_properties=True, formats=OPENAI_STRICT_FORMATS,
    limits=(("properties", 5000), ("depth", 10), ("enum_values", 1000), ("schema_chars", 120000)),
    sources=_OPENAI_SRC,
))
_add(Target(
    name="anthropic", family="anthropic",
    summary="Anthropic tool use (non-strict). Valid JSON Schema 2020-12, no top-level combinators.",
    root_combinators=False, tuples="prefixItems", sources=_ANTHROPIC_SRC,
))
_add(Target(
    name="anthropic-strict", family="anthropic",
    summary="Anthropic strict tool use / structured outputs.",
    unsupported=frozenset({"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
                           "minLength", "maxLength", "maxItems", "uniqueItems", "patternProperties",
                           "propertyNames", "minProperties", "maxProperties", "not", "if", "then", "else",
                           "dependentRequired", "dependentSchemas", "dependencies", "contains", "minContains",
                           "maxContains", "unevaluatedProperties", "unevaluatedItems"}),
    root_combinators=False, recursion=False, strict_objects=True, open_objects=False,
    primitive_enums_only=True, max_min_items=1, formats=ANTHROPIC_STRICT_FORMATS, patterns="no_lookaround",
    limits=(("optional_params", 24), ("union_params", 16)),
    sources=_ANTHROPIC_SRC,
))
_add(Target(
    name="gemini", family="gemini",
    summary="Gemini API, native `parametersJsonSchema` (accepts most JSON Schema).",
    root_combinators=True, tuples="prefixItems", sources=_GEMINI_SRC,
))
_add(Target(
    name="gemini-openapi", family="gemini",
    summary="Gemini legacy `parameters` (OpenAPI 3.0 subset): OpenRouter, OpenAI-compatible endpoints, Vertex.",
    allowed=GEMINI_OPENAPI_FIELDS, union_style="nullable", root_combinators=False, refs=False, recursion=False,
    tuples="items_anyof", needs_type=True, enum_needs_type=True, enum_strings_only=True,
    required_must_exist=True, sources=_GEMINI_SRC,
))
_add(Target(
    name="deepseek", family="deepseek",
    summary="DeepSeek: `anyOf` must have a sibling `type`; enums need a type.",
    union_style="type_array", root_combinators=False, anyof_needs_sibling_type=True, enum_needs_type=True,
    sources=("https://github.com/can1357/oh-my-pi/issues/1712", "https://github.com/openclaw/openclaw/issues/83361"),
))
_add(Target(
    name="kimi", family="kimi",
    summary="Moonshot / Kimi: every anyOf branch needs its own type; tuples must use prefixItems.",
    root_combinators=False, anyof_branches_need_type=True, enum_needs_type=True, tuples="prefixItems",
    sources=("https://github.com/openclaw/openclaw/issues/113130",
             "https://github.com/NousResearch/hermes-agent/pull/146695"),
))
_add(Target(
    name="llamacpp", family="llamacpp",
    summary="llama.cpp / LM Studio / Ollama grammar-constrained tool calling.",
    unsupported=frozenset({"$schema"}), root_combinators=True, patterns="anchored_simple",
    max_string_length=1000,
    sources=("https://github.com/openclaw/openclaw/issues/108580", "https://github.com/openclaw/openclaw/issues/107449"),
))

_targets: Dict[str, Target] = dict(_BUILTIN)


def get(name: str) -> Target:
    try:
        return _targets[name]
    except KeyError:
        raise ValueError(f"Unknown target {name!r}. Known: {', '.join(sorted(_targets))}") from None


def all_targets() -> Dict[str, Target]:
    return dict(_targets)


def strict_variant(t: Target) -> Target:
    return _targets.get(f"{t.family}-strict", t) if not t.name.endswith("-strict") else t


def non_strict_variant(t: Target) -> Target:
    return _targets.get(t.family, t) if t.name.endswith("-strict") else t


@dataclass
class _Patch:
    unsupported: set = field(default_factory=set)
    supported: set = field(default_factory=set)


def patch(target: str, *, unsupported=(), supported=()) -> Target:
    """Adjust a target at runtime, e.g. when a provider starts rejecting a keyword.

    >>> toolglot.rules.patch("gemini-openapi", unsupported=["uniqueItems"])
    """
    t = get(target)
    uns = (set(t.unsupported) | set(unsupported)) - set(supported)
    allowed = t.allowed
    if allowed is not None:
        allowed = (set(allowed) | set(supported)) - set(unsupported)
        allowed = frozenset(allowed)
    new = replace(t, unsupported=frozenset(uns), allowed=allowed)
    _targets[target] = new
    return new


def reset() -> None:
    """Undo every :func:`patch`."""
    _targets.clear()
    _targets.update(copy.copy(_BUILTIN))
