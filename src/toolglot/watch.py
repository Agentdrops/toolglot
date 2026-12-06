"""Notice when an MCP server (or any tool source you don't control) changes its schemas."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .core import _parse


def fingerprint(schema: Any) -> str:
    return hashlib.sha256(json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def _paths(node: Any, path: str = "") -> Dict[str, str]:
    """Flatten a schema into {path: fingerprint-of-leaf-keywords} for a readable diff."""
    out: Dict[str, str] = {}
    if not isinstance(node, dict):
        return {path or "<root>": fingerprint(node)}
    leaf = {k: v for k, v in node.items() if k not in ("properties", "items", "anyOf", "oneOf", "allOf",
                                                       "$defs", "definitions", "additionalProperties")}
    out[path or "<root>"] = fingerprint(leaf)
    for k, v in (node.get("properties") or {}).items():
        out.update(_paths(v, f"{path}.{k}" if path else k))
    if isinstance(node.get("items"), dict):
        out.update(_paths(node["items"], f"{path}[]"))
    if isinstance(node.get("additionalProperties"), dict):
        out.update(_paths(node["additionalProperties"], f"{path}.*"))
    for kw in ("anyOf", "oneOf", "allOf"):
        for i, b in enumerate(node.get(kw) or []):
            out.update(_paths(b, f"{path}.{kw}[{i}]" if path else f"{kw}[{i}]"))
    for kw in ("$defs", "definitions"):
        for k, v in (node.get(kw) or {}).items():
            out.update(_paths(v, f"{kw}.{k}"))
    return out


@dataclass
class SchemaChange:
    server: str
    tool: str
    kind: str  # "added" | "removed" | "changed"
    details: List[str] = field(default_factory=list)

    def __str__(self) -> str:
        extra = f" ({'; '.join(self.details)})" if self.details else ""
        return f"{self.server}/{self.tool}: {self.kind}{extra}"


class SchemaWatch:
    """Remember tool schemas between runs and report what changed.

    >>> watch = SchemaWatch(".toolglot/schemas.json")
    >>> for change in watch.check("notion", tools):
    ...     print(change)   # notion/search: changed (added: <root>.anyOf[0]; ...)
    """

    def __init__(self, path: str = ".toolglot/schemas.json"):
        self.path = path
        self._state: Dict[str, Dict[str, Any]] = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self._state = json.load(fh)

    def check(self, server: str, tools: Any, *, save: bool = True) -> List[SchemaChange]:
        refs, _, _ = _parse(tools)
        current = {(r.name or "<schema>"): r.schema for r in refs}
        before: Dict[str, Any] = self._state.get(server, {})
        changes: List[SchemaChange] = []
        for name, sch in current.items():
            if name not in before:
                if before:
                    changes.append(SchemaChange(server, name, "added"))
                continue
            old = before[name]["schema"]
            if fingerprint(old) != fingerprint(sch):
                a, b = _paths(old), _paths(sch)
                det = [f"added: {p}" for p in b if p not in a] + [f"removed: {p}" for p in a if p not in b] + [
                    f"changed: {p}" for p in b if p in a and a[p] != b[p]]
                changes.append(SchemaChange(server, name, "changed", det[:10]))
        for name in before:
            if name not in current:
                changes.append(SchemaChange(server, name, "removed"))
        self._state[server] = {n: {"fingerprint": fingerprint(s), "schema": s} for n, s in current.items()}
        if save:
            self.save()
        return changes

    def save(self) -> None:
        d = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".toolglot-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self._state, fh, indent=2, sort_keys=True)
        os.replace(tmp, self.path)

    def known(self, server: Optional[str] = None) -> Dict[str, Any]:
        return dict(self._state.get(server, {})) if server else dict(self._state)
