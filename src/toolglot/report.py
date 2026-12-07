"""What toolglot changed, what it could not fix, and response checking."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from .validate import validate as _validate


class ToolglotError(Exception):
    """Base class for toolglot errors."""


class UnfixableSchema(ToolglotError):
    """A schema cannot be expressed for the target without changing what it means."""

    def __init__(self, reasons: List[str], tool: Optional[str] = None):
        self.reasons = list(reasons)
        self.tool = tool
        where = f"tool {tool!r}" if tool else "schema"
        super().__init__(f"{where} cannot be sent safely: " + "; ".join(self.reasons))


class ArgumentsError(ToolglotError):
    """The model's tool arguments break the tool's original schema."""

    def __init__(self, tool: Optional[str], errors: List[str], arguments: Any = None):
        self.tool = tool
        self.errors = list(errors)
        self.arguments = arguments
        where = f"tool {tool!r}" if tool else "arguments"
        super().__init__(f"{where}: " + "; ".join(self.errors))


@dataclass(frozen=True)
class Change:
    """One edit toolglot made.

    ``action`` is one of:

    * ``rewritten``: same meaning, different spelling (lossless).
    * ``relocated``: a rule the provider rejects was moved into the description and is
      enforced afterwards by :meth:`Report.validate`.
    * ``added``: something the provider requires was added (e.g. ``additionalProperties: false``).
    * ``removed``: an annotation with no effect on validity was removed.
    """

    target: str
    tool: Optional[str]
    path: str
    keyword: str
    action: str
    detail: str

    @property
    def lossless(self) -> bool:
        return self.action in ("rewritten", "removed", "added")

    def __str__(self) -> str:
        if self.path in ("", "<root>"):
            loc = self.tool or "<root>"
        else:
            loc = f"{self.tool}.{self.path}" if self.tool else self.path
        return f"{loc:<32} {self.keyword:<22} {self.action:<10} {self.detail}"


@dataclass(frozen=True)
class Problem:
    """Something toolglot cannot fix by rewriting (e.g. a request-wide limit)."""

    target: str
    level: str  # "error" (the provider will reject it) or "warning"
    tool: Optional[str]
    message: str

    def __str__(self) -> str:
        who = f"{self.tool}: " if self.tool else ""
        return f"[{self.level}] {who}{self.message}"


@dataclass
class Report:
    target: str
    changes: List[Change] = field(default_factory=list)
    withheld: Dict[str, List[str]] = field(default_factory=dict)
    problems: List[Problem] = field(default_factory=list)
    originals: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    optional_props: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """True when every tool can be sent and no limit is exceeded."""
        return not self.withheld and not any(p.level == "error" for p in self.problems)

    @property
    def changed(self) -> bool:
        return bool(self.changes)

    @property
    def lossy(self) -> List[Change]:
        """Changes that rely on :meth:`validate` to keep the original meaning."""
        return [c for c in self.changes if not c.lossless]

    def merge(self, other: Report) -> None:
        self.changes.extend(other.changes)
        self.withheld.update(other.withheld)
        self.problems.extend(other.problems)
        self.originals.update(other.originals)
        self.optional_props.update(other.optional_props)

    def validate(self, tool: Optional[str], arguments: Any, *, drop_nulls: bool = True) -> Any:
        """Check a model's tool arguments against the tool's **original** schema.

        ``arguments`` may be a dict or a JSON string. With ``drop_nulls`` (default), ``null``
        values that toolglot introduced for strict mode (optional field made required +
        nullable) are removed first. Returns the cleaned arguments or raises
        :class:`ArgumentsError`.
        """
        if isinstance(arguments, (str, bytes)):
            try:
                arguments = json.loads(arguments)
            except ValueError as e:
                raise ArgumentsError(tool, [f"arguments are not valid JSON: {e}"], arguments) from None
        if tool in self.originals:
            key = tool
        elif None in self.originals:  # a bare schema (no tool name) was fixed
            key = None
        elif tool is None and len(self.originals) == 1:
            key = next(iter(self.originals))
        else:
            known = ", ".join(repr(k) for k in self.originals) or "none"
            raise KeyError(f"No original schema recorded for tool {tool!r} (known: {known})")
        schema = self.originals[key]
        if drop_nulls:
            arguments = _drop_nulls(arguments, self.optional_props.get(key) or {})
        errors = _validate(arguments, schema)
        if errors:
            raise ArgumentsError(tool, errors, arguments)
        return arguments

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target": self.target,
            "ok": self.ok,
            "changes": [asdict(c) | {"lossless": c.lossless} for c in self.changes],
            "withheld": self.withheld,
            "problems": [asdict(p) for p in self.problems],
        }

    def summary(self) -> str:
        n_loss = len(self.lossy)
        parts = [f"{len(self.changes)} change(s)"]
        if n_loss:
            parts.append(f"{n_loss} enforced after the response")
        if self.withheld:
            parts.append(f"{len(self.withheld)} tool(s) withheld: {', '.join(self.withheld)}")
        errs = [p for p in self.problems if p.level == "error"]
        if errs:
            parts.append(f"{len(errs)} limit error(s)")
        return f"toolglot[{self.target}]: " + ", ".join(parts)

    def __str__(self) -> str:
        lines = [self.summary()]
        lines += ["  " + str(c) for c in self.changes]
        for tool, reasons in self.withheld.items():
            for r in reasons:
                lines.append(f"  {tool:<32} {'(tool)':<22} withheld   {r}")
        lines += ["  " + str(p) for p in self.problems]
        return "\n".join(lines)


def _drop_nulls(value: Any, optional: Dict[str, Any]) -> Any:
    """Remove nulls at positions that were optional in the original schema."""
    if not isinstance(value, dict) or not optional:
        return value
    out = {}
    for k, v in value.items():
        if k in optional:
            if v is None and optional[k].get("__optional__"):
                continue
            sub = {kk: vv for kk, vv in optional[k].items() if kk != "__optional__"}
            if isinstance(v, dict):
                v = _drop_nulls(v, sub)
            elif isinstance(v, list) and "[]" in sub:
                v = [_drop_nulls(x, sub["[]"]) for x in v]
        out[k] = v
    return out
