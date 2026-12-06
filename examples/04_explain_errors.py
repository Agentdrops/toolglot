"""Turn raw provider 400s into a clear message and a fix. Runs offline.

    python examples/04_explain_errors.py
"""

import toolglot

errors = [
    'Invalid JSON payload received. Unknown name "patternProperties" at '
    "'tools[0].function_declarations[3].parameters.properties[4].value': Cannot find field.",
    "tools.3.custom.input_schema: input_schema does not support oneOf, allOf, or anyOf at the top level",
    "Invalid tool parameters schema : field `anyOf`: missing field `type`",
]
for err in errors:
    print(toolglot.explain(err), end="\n\n")

# In real code:
#
# try:
#     client.messages.create(..., tools=tools)
# except anthropic.BadRequestError as e:
#     if (hint := toolglot.explain(e)):
#         print(hint)
#     raise
