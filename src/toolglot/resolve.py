"""Turn a model name (and optional provider hint) into a :class:`~toolglot.targets.Target`."""

from __future__ import annotations

from typing import Optional

from . import targets as _t

_PROVIDER_ALIASES = {
    "openai": "openai", "azure": "openai", "azure_openai": "openai",
    "anthropic": "anthropic", "claude": "anthropic", "bedrock": "anthropic",
    "gemini": "gemini", "google": "gemini", "google-genai": "gemini", "ai-studio": "gemini",
    "gemini-openapi": "gemini-openapi", "vertex": "gemini-openapi", "vertex_ai": "gemini-openapi",
    "deepseek": "deepseek", "moonshot": "kimi", "moonshotai": "kimi", "kimi": "kimi",
    "llamacpp": "llamacpp", "llama.cpp": "llamacpp", "lmstudio": "llamacpp", "ollama": "llamacpp",
}

# Prefixes that mean "this request goes through an OpenAI-compatible proxy" (OpenRouter, LiteLLM, ...).
# Gemini behind such a proxy receives the legacy OpenAPI-style `parameters` schema.
_PROXY_PREFIXES = ("openrouter/", "litellm/")


def _family_from_name(name: str, proxied: bool) -> str:
    n = name.lower()
    if n.startswith(("google/", "gemini/", "vertex_ai/", "vertex/")):
        return "gemini-openapi"
    if "gemini" in n or "gemma" in n:
        return "gemini-openapi" if proxied else "gemini"
    if "claude" in n or n.startswith("anthropic/"):
        return "anthropic"
    if "deepseek" in n:
        return "deepseek"
    if "kimi" in n or "moonshot" in n:
        return "kimi"
    base = n.split("/", 1)[1] if n.startswith("openai/") else n
    if base.startswith(("gpt", "o1", "o3", "o4", "chatgpt", "codex", "text-davinci", "openai")) or n.startswith(
            "openai/"):
        return "openai"
    return "generic"


def resolve(model: Optional[str] = None, *, target: Optional[str] = None, provider: Optional[str] = None,
            strict: Optional[bool] = None) -> _t.Target:
    """Pick the rules for a request.

    ``target`` names a rule set directly. Otherwise ``provider`` and ``model`` are used:
    ``"claude-sonnet-5-5"`` → anthropic, ``"google/gemini-3-flash"`` (OpenRouter) → gemini-openapi,
    ``"gemini-2.5-flash"`` (Google SDK, ``parametersJsonSchema``) → gemini, ``"deepseek/..."`` → deepseek.
    ``strict=True`` selects the strict variant where one exists (OpenAI, Anthropic).
    """
    if target:
        t = _t.get(target)
    else:
        name = None
        prov = (provider or "").strip().lower()
        proxied = prov in ("openrouter", "litellm")
        m = (model or "").strip()
        ml = m.lower()
        for p in _PROXY_PREFIXES:
            if ml.startswith(p):
                ml, proxied = ml[len(p):], True
        if prov and prov not in ("openrouter", "litellm"):
            name = _PROVIDER_ALIASES.get(prov)
            if name is None:
                raise ValueError(f"Unknown provider {provider!r}")
            if name == "gemini" and proxied:
                name = "gemini-openapi"
        if name is None:
            name = _family_from_name(ml, proxied) if ml else "generic"
        t = _t.get(name)
    if strict is True:
        t = _t.strict_variant(t)
    elif strict is False:
        t = _t.non_strict_variant(t)
    return t
