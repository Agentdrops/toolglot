"""One tool list, many models behind OpenRouter. Runs offline (no request is sent).

    python examples/03_openrouter_mixed_models.py

With the OpenAI SDK pointed at OpenRouter you would pass ``tools=fixed`` for each model.
"""

import toolglot

tools = [{"type": "function", "function": {
    "name": "spawn_agent",
    "description": "Delegate to a sub-agent",
    "parameters": {
        "type": "object",
        "properties": {
            "prompt": {"type": "string"},
            "threadId": {"type": ["string", "null"]},
            "maxSteps": {"type": ["number", "null"], "minimum": 3},
            "resumeData": {},
            "mode": {"enum": ["fast", "deep"]},
        },
        "required": ["prompt"],
    },
}}]

for model in ["anthropic/claude-sonnet-5-5", "google/gemini-3-flash", "deepseek/deepseek-v4-flash",
              "moonshotai/kimi-k2.6", "openai/gpt-5.5"]:
    fixed, report = toolglot.fix(tools, model=model)
    print(report.summary())
    for c in report.changes:
        print("   ", c)
