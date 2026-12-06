"""One Pydantic tool, four providers. Runs offline.

    python examples/01_quickstart.py
"""

import json
from typing import Literal, Optional

from pydantic import BaseModel, Field

import toolglot


class Calculate(BaseModel):
    """Do a math operation."""

    a: float
    b: float
    op: Literal["+", "-", "*", "/"]
    precision: Optional[int] = Field(None, ge=0, le=10, description="Decimal places")


for model in ["gpt-5", "claude-sonnet-5-5", "google/gemini-3-flash", "deepseek/deepseek-v4-flash"]:
    fixed, report = toolglot.fix(Calculate, model=model, strict=True if model == "claude-sonnet-5-5" else None)
    print(f"\n=== {model}")
    print("precision →", json.dumps(fixed["properties"]["precision"]))
    print(report)

# The model's answer is checked against the ORIGINAL schema (0 <= precision <= 10):
_, report = toolglot.fix(Calculate, model="claude-sonnet-5-5", strict=True)
try:
    report.validate("Calculate", {"a": 1, "b": 2, "op": "/", "precision": 15})
except toolglot.ArgumentsError as e:
    print("\nCaught:", e)
