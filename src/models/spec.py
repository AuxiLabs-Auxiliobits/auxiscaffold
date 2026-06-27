"""MCP server specification models.

Hierarchy:
  MCPServerSpec
    └── MCPToolSpec (list)
          └── MCPParameterSpec (list)
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ParameterType(str, Enum):
    STR = "str"
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    LIST = "list"
    DICT = "dict"
    ANY = "Any"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _to_snake(value: str) -> str:
    """Normalize an arbitrary string to a valid Python snake_case identifier."""
    normalized = re.sub(r"[^a-z0-9_]", "_", value.lower().strip())
    normalized = re.sub(r"_+", "_", normalized).strip("_")
    return normalized or "unnamed"


# ---------------------------------------------------------------------------
# MCPParameterSpec
# ---------------------------------------------------------------------------

class MCPParameterSpec(BaseModel):
    """A single input parameter for an MCP tool."""

    name: str = Field(..., description="Snake-case parameter name")
    type: ParameterType = Field(ParameterType.STR, description="Python type annotation")
    description: str = Field(..., description="What this parameter represents")
    required: bool = Field(True, description="Whether the parameter is required")
    default: Any = Field(None, description="Default value when not required")

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        return _to_snake(str(v))


# ---------------------------------------------------------------------------
# MCPToolSpec
# ---------------------------------------------------------------------------

class MCPToolSpec(BaseModel):
    """A single MCP tool exposed by the server."""

    name: str = Field(..., description="Snake-case tool function name")
    description: str = Field(..., description="What this tool does")
    parameters: list[MCPParameterSpec] = Field(
        default_factory=list, description="Ordered list of input parameters"
    )
    return_type: str = Field("dict", description="Python return type annotation")
    return_description: str = Field("", description="Description of the return value")

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        return _to_snake(str(v))

    @property
    def required_params(self) -> list[MCPParameterSpec]:
        return [p for p in self.parameters if p.required]

    @property
    def optional_params(self) -> list[MCPParameterSpec]:
        return [p for p in self.parameters if not p.required]


# ---------------------------------------------------------------------------
# MCPServerSpec  — top-level project specification
# ---------------------------------------------------------------------------

class MCPServerSpec(BaseModel):
    """Complete specification for a generated MCP server project."""

    server_name: str = Field(..., description="Snake-case server identifier")
    package_name: str = Field("", description="Python package name (auto-derived if empty)")
    domain: str = Field(..., description="High-level business domain, e.g. 'finance reconciliation'")
    description: str = Field(..., description="One-paragraph description of the server")
    tools: list[MCPToolSpec] = Field(default_factory=list, description="MCP tools to scaffold")
    python_dependencies: list[str] = Field(
        default_factory=list, description="Extra pip package names required at runtime"
    )
    author: str = Field("Developer", description="Author name for generated files")
    version: str = Field("0.1.0", description="Initial semantic version")
    scaffold_version: str = Field("", description="AuxiScaffold version that generated this project")

    @field_validator("server_name", mode="before")
    @classmethod
    def normalize_server_name(cls, v: str) -> str:
        return _to_snake(str(v))

    @model_validator(mode="after")
    def derive_package_name(self) -> MCPServerSpec:
        if not self.package_name:
            self.package_name = self.server_name
        return self

    # ------------------------------------------------------------------
    # Helpers for downstream rendering
    # ------------------------------------------------------------------

    def to_template_context(self) -> dict[str, Any]:
        """Return a flat dict suitable for Jinja2 template rendering."""
        return {
            "server_name": self.server_name,
            "package_name": self.package_name,
            "domain": self.domain,
            "description": self.description,
            "tools": [t.model_dump(mode="json") for t in self.tools],
            "python_dependencies": self.python_dependencies,
            "author": self.author,
            "version": self.version,
            "year": datetime.now().year,
        }

# ---------------------------------------------------------------------------
# Example usage
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    spec = MCPServerSpec(
        server_name='Finance Reconciliation Server',
        domain='finance reconciliation',
        description='Matches bank statements against GL entries.',
        tools=[
            MCPToolSpec(
                name='Match Bank Statement',
                description='Match a bank statement against GL entries.',
                parameters=[
                    MCPParameterSpec(name='transaction_id', type=ParameterType.STR, description='Bank transaction ID'),
                    MCPParameterSpec(name='amount', type=ParameterType.FLOAT, description='Amount'),
                    MCPParameterSpec(name='tolerance', type=ParameterType.FLOAT, description='Tolerance', required=False, default=0.01),
                ],
                return_type='dict',
                return_description='Match result',
            ),
        ],
        python_dependencies=['pandas'],
    )
    print('server_name :', spec.server_name)
    print('package_name:', spec.package_name)
    print('tool name   :', spec.tools[0].name)
    print('required    :', [p.name for p in spec.tools[0].required_params])
    print('optional    :', [p.name for p in spec.tools[0].optional_params])

