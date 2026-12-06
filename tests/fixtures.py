"""Tool schemas taken from (or shaped exactly like) real provider rejections reported in 2025-2026."""

# Pydantic: Optional[int] = Field(None, ge=0, le=10)
PYDANTIC_CALC = {
    "description": "Do a math operation.",
    "properties": {
        "a": {"title": "A", "type": "number"},
        "b": {"title": "B", "type": "number"},
        "op": {"enum": ["+", "-", "*", "/"], "title": "Op", "type": "string"},
        "precision": {"anyOf": [{"maximum": 10, "minimum": 0, "type": "integer"}, {"type": "null"}],
                      "default": None, "description": "Decimal places", "title": "Precision"},
    },
    "required": ["a", "b", "op"],
    "title": "Calculate",
    "type": "object",
}

# Notion MCP server, Aug 2026: top-level anyOf broke every Claude tool call (langchain#39271)
NOTION_TOP_ANYOF = {
    "type": "object",
    "properties": {
        "page_id": {"type": "string"},
        "database_id": {"type": "string"},
        "query": {"type": "string"},
    },
    "anyOf": [{"required": ["page_id"]}, {"required": ["database_id"]}],
}

# Apollo MCP (openclaw#113130): nested anyOf whose branches only constrain `required`
APOLLO_TASKS = {
    "type": "object",
    "properties": {
        "tasks_attributes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["user_id", "type"],
                "anyOf": [{"required": ["contact_id"]}, {"required": ["account_id"]},
                          {"required": ["opportunity_id"]}],
                "properties": {
                    "user_id": {"type": "string"}, "type": {"type": "string"},
                    "contact_id": {"type": "string"}, "account_id": {"type": "string"},
                    "opportunity_id": {"type": "string"},
                },
            },
        }
    },
    "required": ["tasks_attributes"],
}

# Mastra supervisor tools (mastra#13988 / #17386): type arrays and z.any() → {}
MASTRA_AGENT = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string"},
        "threadId": {"type": ["string", "null"]},
        "maxSteps": {"type": ["number", "null"], "minimum": 3},
        "suspendedToolRunId": {"default": "", "type": ["string", "null"]},
        "resumeData": {},
    },
    "required": ["prompt", "suspendedToolRunId"],
    "additionalProperties": False,
}

# browse MCP `settings` (opencode#63762): enum-only properties, one mixed-type enum
BROWSE_SETTINGS = {
    "type": "object",
    "properties": {
        "set": {
            "type": "object",
            "properties": {
                "window": {"enum": ["current", "separate"], "description": "Where agents open their tabs"},
                "idleMinutes": {"enum": [10, 30, 60, "never"], "description": "Close idle tabs"},
                "humanInput": {"enum": ["on", "off"]},
            },
            "additionalProperties": False,
        }
    },
    "required": [],
}

# Codex plugin codex_threads (openclaw#113130 comment): Type.Literal(true)
CODEX_CONFIRM = {"type": "object", "properties": {"confirm": {"type": "boolean", "enum": [True]}},
                 "required": ["confirm"]}

# hermes-agent#146695: draft-07 tuple from an MCP server
SET_SIZE = {"type": "object", "properties": {"size": {"type": "array", "items": [{"type": "integer"},
                                                                                 {"type": "integer"}]}},
            "required": ["size"]}

# OpenClaw dispatch_action (openclaw#212313): Type.Record → catch-all patternProperties
DISPATCH = {"type": "object", "properties": {"id": {"type": "string"},
                                             "args": {"type": "object", "patternProperties": {"^.*$": {}},
                                                      "description": "Tool input."}},
            "required": ["id"]}

# OpenClaw cron tool (openclaw#107449 / #108580): unanchored \S pattern, huge maxLength
CRON = {"type": "object", "properties": {
    "declarationKey": {"type": "string", "minLength": 1, "maxLength": 200, "pattern": "\\S"},
    "script": {"type": "string", "maxLength": 65536},
}}

# Unusual Whales MCP (openclaw#83361): string|integer anyOf rejected by DeepSeek
UW_SCREENER = {"type": "object", "properties": {"date": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
                                                "limit": {"anyOf": [{"type": "integer"}, {"type": "null"}]}}}

# flux-operator MCP (openclaw#60158): parameter-free tool rejected by OpenAI
FLUX_NO_PARAMS = {"type": "object"}

RECURSIVE_TREE = {
    "type": "object",
    "properties": {"root": {"$ref": "#/$defs/Node"}},
    "$defs": {"Node": {"type": "object", "properties": {
        "name": {"type": "string"}, "children": {"type": "array", "items": {"$ref": "#/$defs/Node"}}}}},
}

ALL = {
    "pydantic_calc": PYDANTIC_CALC, "notion": NOTION_TOP_ANYOF, "apollo": APOLLO_TASKS, "mastra": MASTRA_AGENT,
    "browse": BROWSE_SETTINGS, "codex": CODEX_CONFIRM, "set_size": SET_SIZE, "dispatch": DISPATCH, "cron": CRON,
    "uw": UW_SCREENER, "flux": FLUX_NO_PARAMS, "tree": RECURSIVE_TREE,
}
