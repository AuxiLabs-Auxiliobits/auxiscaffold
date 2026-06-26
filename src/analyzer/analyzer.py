"""AI-powered domain analyzer.

Uses the Claude API (tool use / structured output) to parse a plain-English
domain description into a validated MCPServerSpec.

Flow:
  plain-English description
    → Claude (tool_use with JSON schema)
    → raw dict
    → MCPServerSpec (Pydantic validation)
"""

from __future__ import annotations

import os

import anthropic
from anthropic import Anthropic
from rich.console import Console

from src.models import MCPServerSpec

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_MODEL = "claude-opus-4-5"

SYSTEM_PROMPT = """\
You are an expert MCP (Model Context Protocol) server architect.

Your job is to analyze a plain-English domain description and extract a
structured MCP server specification — nothing more.

Rules:
- Extract between 2 and 6 meaningful MCP tools representing distinct operations
- Tool names must be action-oriented verb phrases (e.g. match_bank_statement)
- Parameter names must be snake_case
- Choose Python types: str, int, float, bool, list, dict, or Any
- Mark parameters optional (required=false) only when a sensible default exists
- server_name must end with _server and be snake_case
- python_dependencies must be real pip package names (no version pins)
- description must be one clear paragraph explaining what the server does
"""

# ---------------------------------------------------------------------------
# Tool schema — Claude fills this in as structured output
# ---------------------------------------------------------------------------

_TOOL_SCHEMA: dict = {
    "name": "create_mcp_server_spec",
    "description": "Create a structured MCP server specification from a domain description.",
    "input_schema": {
        "type": "object",
        "properties": {
            "server_name": {
                "type": "string",
                "description": "Snake-case server identifier ending with _server",
            },
            "domain": {
                "type": "string",
                "description": "Short high-level domain label, e.g. 'finance reconciliation'",
            },
            "description": {
                "type": "string",
                "description": "One-paragraph description of what the server does",
            },
            "tools": {
                "type": "array",
                "description": "List of MCP tool definitions",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "Snake-case tool function name",
                        },
                        "description": {
                            "type": "string",
                            "description": "What this tool does",
                        },
                        "parameters": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string"},
                                    "type": {
                                        "type": "string",
                                        "enum": ["str", "int", "float", "bool", "list", "dict", "Any"],
                                    },
                                    "description": {"type": "string"},
                                    "required": {"type": "boolean"},
                                    "default": {
                                        "description": "Default value when required=false"
                                    },
                                },
                                "required": ["name", "type", "description", "required"],
                            },
                        },
                        "return_type": {
                            "type": "string",
                            "description": "Python return type annotation, e.g. dict, list, str",
                        },
                        "return_description": {
                            "type": "string",
                            "description": "What the tool returns",
                        },
                    },
                    "required": ["name", "description", "parameters", "return_type", "return_description"],
                },
            },
            "python_dependencies": {
                "type": "array",
                "description": "Extra pip package names needed at runtime",
                "items": {"type": "string"},
            },
        },
        "required": ["server_name", "domain", "description", "tools", "python_dependencies"],
    },
}

# Single-tool schema (used by analyze_tool)
_TOOL_SCHEMA_SINGLE: dict = {
    "name": "create_mcp_tool",
    "description": "Define a single MCP tool for an existing server.",
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Snake-case tool name"},
            "description": {"type": "string"},
            "parameters": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "type": {"type": "string", "enum": ["str", "int", "float", "bool", "list", "dict", "Any"]},
                        "description": {"type": "string"},
                        "required": {"type": "boolean"},
                        "default": {},
                    },
                    "required": ["name", "type", "description", "required"],
                },
            },
            "return_type": {"type": "string"},
            "return_description": {"type": "string"},
        },
        "required": ["name", "description", "parameters", "return_type", "return_description"],
    },
}

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

console = Console()


def analyze(description: str, model: str = DEFAULT_MODEL) -> MCPServerSpec:
    """Analyze a plain-English description and return a validated MCPServerSpec.

    Args:
        description: Plain-English description of the MCP server to scaffold.
        model:       Anthropic model name to use.

    Returns:
        A fully validated MCPServerSpec instance.

    Raises:
        RuntimeError: If ANTHROPIC_API_KEY is not set.
        ValueError:   If Claude returns an unexpected response structure.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY environment variable is not set. "
            "Export it before running auxiscaffold."
        )

    client = Anthropic(api_key=api_key)

    try:
        with console.status("[bold cyan]Analyzing domain with Claude…[/bold cyan]", spinner="dots"):
            response = client.messages.create(
                model=model,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=[_TOOL_SCHEMA],
                tool_choice={"type": "tool", "name": "create_mcp_server_spec"},
                messages=[
                    {
                        "role": "user",
                        "content": (
                            "Analyze this MCP server description and extract the specification:\n\n"
                            f"{description}"
                        ),
                    }
                ],
            )
    except anthropic.AuthenticationError:
        raise RuntimeError(
            "Anthropic API key is invalid or has been revoked. "
            "Check your ANTHROPIC_API_KEY and try again."
        )
    except anthropic.PermissionDeniedError:
        raise RuntimeError(
            "Anthropic API key does not have permission to use this model. "
            "Check your plan at https://console.anthropic.com/"
        )

    # Extract the tool_use block from Claude's response
    tool_use_block = next(
        (b for b in response.content if b.type == "tool_use"),
        None,
    )
    if tool_use_block is None:
        raise ValueError(
            f"Claude did not return a tool_use block. "
            f"Stop reason: {response.stop_reason}. "
            f"Content: {response.content}"
        )

    raw: dict = tool_use_block.input

    # Validate through Pydantic — raises ValidationError on bad data
    return MCPServerSpec(**raw)


def analyze_tool(
    description: str,
    server_name: str,
    domain: str,
    model: str = DEFAULT_MODEL,
) -> "MCPToolSpec":
    """Analyze a plain-English tool description and return a validated MCPToolSpec.

    Args:
        description: Plain-English description of the new tool.
        server_name: Name of the existing server (for context).
        domain:      Domain of the existing server (for context).
        model:       Anthropic model name.

    Returns:
        A validated MCPToolSpec instance.
    """
    from src.models import MCPToolSpec  # avoid circular at module level

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY environment variable is not set.")

    client = Anthropic(api_key=api_key)

    with console.status("[bold cyan]Analyzing tool with Claude…[/bold cyan]", spinner="dots"):
        response = client.messages.create(
            model=model,
            max_tokens=2048,
            system=SYSTEM_PROMPT,
            tools=[_TOOL_SCHEMA_SINGLE],
            tool_choice={"type": "tool", "name": "create_mcp_tool"},
            messages=[{
                "role": "user",
                "content": (
                    f"Server: {server_name} (domain: {domain})\n\n"
                    f"Define a new MCP tool for this server based on:\n\n{description}"
                ),
            }],
        )

    tool_use_block = next(
        (b for b in response.content if b.type == "tool_use"), None
    )
    if tool_use_block is None:
        raise ValueError(
            f"Claude did not return a tool_use block. "
            f"Stop reason: {response.stop_reason}"
        )

    return MCPToolSpec(**tool_use_block.input)

