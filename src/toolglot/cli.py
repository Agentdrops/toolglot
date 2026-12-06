"""Command line: ``toolglot check | fix | explain | targets``."""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from typing import List, Optional

from . import __version__
from .core import ToolglotWarning, check, fix
from .explain import explain
from .targets import all_targets


def _load(path: str):
    if path == "-":
        return json.load(sys.stdin)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _cmd_check(a: argparse.Namespace) -> int:
    tools = _load(a.file)
    worst = 0
    results = []
    for m in a.model or [None]:
        res = check(tools, m, target=a.target, provider=a.provider, strict=a.strict)
        results.append(res)
        if not res.ok:
            worst = max(worst, 1 if res.fixable else 2)
    if a.json:
        print(json.dumps([{
            "target": r.target, "ok": r.ok, "fixable": r.fixable,
            "issues": {str(k): [str(i) for i in v] for k, v in r.issues.items() if v},
            "report": r.report.to_dict() if r.report else None} for r in results], indent=2))
    else:
        for r in results:
            print(r)
    if worst == 1 and a.allow_fixable:
        return 0
    return worst


def _cmd_fix(a: argparse.Namespace) -> int:
    tools = _load(a.file)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ToolglotWarning)
        fixed, report = fix(tools, a.model, target=a.target, provider=a.provider, strict=a.strict,
                            on_unfixable="drop")
    text = json.dumps(fixed, indent=2, ensure_ascii=False)
    if a.output:
        with open(a.output, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        print(text)
    print(report, file=sys.stderr)
    return 0 if report.ok else 2


def _cmd_explain(a: argparse.Namespace) -> int:
    text = " ".join(a.error) if a.error else sys.stdin.read()
    e = explain(text)
    if e is None:
        print("toolglot does not recognise this error. If it is a schema rejection, please open an issue.")
        return 1
    print(e)
    return 0


def _cmd_targets(a: argparse.Namespace) -> int:
    for name, t in all_targets().items():
        print(f"{name:<18} {t.summary}")
        if a.verbose:
            for s in t.sources:
                print(f"{'':<18}   source: {s}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="toolglot", description="One tool schema, every model.")
    p.add_argument("--version", action="version", version=f"toolglot {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser, many: bool) -> None:
        sp.add_argument("file", help="JSON file with a schema, a tool, a list of tools or an MCP tools/list result "
                                     "('-' for stdin)")
        if many:
            sp.add_argument("--model", "-m", action="append", help="model name (repeat to check several)")
        else:
            sp.add_argument("--model", "-m", help="model name, e.g. claude-sonnet-5-5 or google/gemini-3-flash")
        sp.add_argument("--target", "-t", help="rule set name (see `toolglot targets`)")
        sp.add_argument("--provider", help="provider hint, e.g. openrouter, vertex, ollama")
        sp.add_argument("--strict", action="store_true", default=None, help="use strict mode rules")

    c = sub.add_parser("check", help="show what a provider would reject (exit 1: fixable, 2: not fixable)")
    common(c, True)
    c.add_argument("--json", action="store_true")
    c.add_argument("--allow-fixable", action="store_true", help="exit 0 when every problem is fixable")
    c.set_defaults(func=_cmd_check)

    f = sub.add_parser("fix", help="print fixed tools (report on stderr)")
    common(f, False)
    f.add_argument("--output", "-o")
    f.set_defaults(func=_cmd_fix)

    e = sub.add_parser("explain", help="explain a provider's schema error")
    e.add_argument("error", nargs="*")
    e.set_defaults(func=_cmd_explain)

    t = sub.add_parser("targets", help="list rule sets")
    t.add_argument("--verbose", "-v", action="store_true")
    t.set_defaults(func=_cmd_targets)

    a = p.parse_args(argv)
    if getattr(a, "model", None) is None and getattr(a, "target", None) is None and a.cmd in ("check", "fix"):
        p.error("give --model or --target")
    return a.func(a)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
