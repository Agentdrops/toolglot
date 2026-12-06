"""toolglot: one tool schema, every model.

Rewrites LLM tool (function-calling) JSON Schemas so each provider accepts them, reports
every change, and checks the model's arguments against your original schema.

    >>> import toolglot
    >>> tools, report = toolglot.fix(tools, model="google/gemini-3-flash")
    >>> print(report)
    >>> args = report.validate("search", tool_call_arguments)
"""

__version__ = "0.1.0"

from . import targets as rules  # noqa: E402  (toolglot.rules.patch / reset / get)
from .core import Check, ToolglotWarning, check, fix  # noqa: E402
from .explain import Explanation, explain  # noqa: E402
from .lint import Issue, lint  # noqa: E402
from .report import ArgumentsError, Change, Problem, Report, ToolglotError, UnfixableSchema  # noqa: E402
from .resolve import resolve  # noqa: E402
from .validate import is_valid, validate  # noqa: E402
from .watch import SchemaChange, SchemaWatch  # noqa: E402

__all__ = [
    "__version__", "fix", "check", "Check", "explain", "Explanation", "validate", "is_valid", "lint", "Issue",
    "resolve", "rules", "Report", "Change", "Problem", "ToolglotError", "UnfixableSchema", "ArgumentsError",
    "ToolglotWarning", "SchemaWatch", "SchemaChange",
]
