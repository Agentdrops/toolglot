"""MCP tools you don't control: fix them as they load, and notice when they change. Runs offline.

    python examples/02_mcp_tools.py
"""

import tempfile

import toolglot

# What an MCP server's tools/list returned (shape of the Notion schema that broke Claude in Aug 2026)
tools_list = {"tools": [
    {"name": "notion_search", "description": "Search pages or databases", "inputSchema": {
        "type": "object",
        "properties": {"page_id": {"type": "string"}, "database_id": {"type": "string"}, "query": {"type": "string"}},
        "anyOf": [{"required": ["page_id"]}, {"required": ["database_id"]}],
    }},
    {"name": "notion_tree", "description": "Recursive outline", "inputSchema": {
        "type": "object", "properties": {"root": {"$ref": "#/$defs/N"}},
        "$defs": {"N": {"type": "object", "properties": {"kids": {"type": "array", "items": {"$ref": "#/$defs/N"}}}}},
    }},
]}

# 1. What would break?
print(toolglot.check(tools_list, model="claude-sonnet-5-5", strict=True))

# 2. Fix for Claude strict mode: the bad tool is withheld, the rest keep working.
fixed, report = toolglot.fix(tools_list, model="claude-sonnet-5-5", strict=True)
print("\n" + str(report))
print("tools sent:", [t["name"] for t in fixed["tools"]])

# 3. Remember schemas between runs and alert on changes.
state = tempfile.mkdtemp() + "/schemas.json"
watch = toolglot.SchemaWatch(state)
watch.check("notion", tools_list)
tools_list["tools"][0]["inputSchema"]["properties"]["filter"] = {"type": "object"}
for change in watch.check("notion", tools_list):
    print("\nschema changed:", change)
