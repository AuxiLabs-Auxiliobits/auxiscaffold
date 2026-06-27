"""Jinja2-powered project renderer.

Takes a validated MCPServerSpec and writes a complete MCP server
project to disk by rendering all Jinja2 templates.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn

from src.models import MCPServerSpec, MCPToolSpec

# ---------------------------------------------------------------------------
# Templates directory (bundled with the package)
# ---------------------------------------------------------------------------

_TEMPLATES_DIR = Path(__file__).parent.parent / "templates"

# ---------------------------------------------------------------------------
# Template → output file mapping (static: render once per project)
# Output paths may use {package_name} as a placeholder.
# ---------------------------------------------------------------------------

_TEMPLATE_MAP: list[tuple[str, str]] = [
    # src package
    ("src/package/__init__.py.j2",             "src/{package_name}/__init__.py"),
    ("src/package/server.py.j2",               "src/{package_name}/server.py"),
    ("src/package/config.py.j2",               "src/{package_name}/config.py"),
    ("src/package/tools/__init__.py.j2",       "src/{package_name}/tools/__init__.py"),
    ("src/package/models/__init__.py.j2",      "src/{package_name}/models/__init__.py"),
    ("src/package/models/requests.py.j2",      "src/{package_name}/models/requests.py"),
    ("src/package/models/responses.py.j2",     "src/{package_name}/models/responses.py"),
    ("src/package/services/__init__.py.j2",    "src/{package_name}/services/__init__.py"),
    ("src/package/utils/__init__.py.j2",       "src/{package_name}/utils/__init__.py"),
    # tests (static)
    ("tests/__init__.py.j2",                   "tests/__init__.py"),
    ("tests/fixtures/sample_requests.json.j2", "tests/fixtures/sample_requests.json"),
    ("tests/fixtures/sample_responses.json.j2","tests/fixtures/sample_responses.json"),
    # examples
    ("examples/sample_requests.json.j2",       "examples/sample_requests.json"),
    ("examples/sample_outputs.json.j2",        "examples/sample_outputs.json"),
    # docs
    ("docs/architecture.md.j2",                "docs/architecture.md"),
    ("docs/tools.md.j2",                       "docs/tools.md"),
    ("docs/api.md.j2",                         "docs/api.md"),
    # CI
    (".github/workflows/ci.yml.j2",            ".github/workflows/ci.yml"),
    # root files
    ("README.md.j2",                           "README.md"),
    ("LICENSE.j2",                             "LICENSE"),
    ("CHANGELOG.md.j2",                        "CHANGELOG.md"),
    (".gitignore.j2",                          ".gitignore"),
    (".env.example.j2",                        ".env.example"),
    ("pyproject.toml.j2",                      "pyproject.toml"),
    ("requirements.txt.j2",                    "requirements.txt"),
    ("docker-compose.yml.j2",                  "docker-compose.yml"),
    ("Dockerfile.j2",                          "Dockerfile"),
    ("Makefile.j2",                            "Makefile"),
    ("tasks.ps1.j2",                           "tasks.ps1"),
]

# Per-tool templates: rendered once per tool.
# {package_name} and {tool_name} are substituted at render time.
_TOOL_TEMPLATE_MAP: list[tuple[str, str]] = [
    ("src/package/tools/tool.py.j2", "src/{package_name}/tools/{tool_name}.py"),
    ("tests/test_tool.py.j2",        "tests/test_{tool_name}.py"),
]

# ---------------------------------------------------------------------------
# Custom Jinja2 filters
# ---------------------------------------------------------------------------

def _python_literal(value: Any) -> str:
    """Render a Python value as its source-code literal."""
    if value is None:
        return "None"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, str):
        return repr(value)
    return str(value)


def _pascal_case(value: str) -> str:
    """Convert snake_case to PascalCase."""
    return "".join(word.capitalize() for word in value.split("_"))


def _stub_value(param: dict) -> str:
    """Return a realistic, validation-safe test stub for a parameter dict.

    Uses the parameter name to pick domain-appropriate sample data so that
    generated scaffold tests pass common input-validation guards (non-empty
    list, non-zero number, non-blank string) without any manual editing.
    """
    name = (param.get("name") or "").lower()
    ptype = param.get("type", "str")

    if ptype == "str":
        if any(k in name for k in ("date", "period", "start", "end", "as_of", "from", "to")):
            return '"2024-01-01"'
        if any(k in name for k in ("currency", "code")):
            return '"USD"'
        if any(k in name for k in ("type", "category", "kind", "status", "mode")):
            return '"standard"'
        if any(k in name for k in ("id", "identifier", "key", "ref", "number")):
            return '"TEST-001"'
        if any(k in name for k in ("url", "uri", "path", "file")):
            return '"https://example.com"'
        return '"test_value"'

    if ptype == "list":
        if any(k in name for k in ("amount", "balance", "value", "price", "total", "cost", "fee")):
            return "[100.0, 250.0, 50.0]"
        if any(k in name for k in ("record", "transaction", "entry", "item", "row", "data", "statement")):
            return '[{"id": "TX-001", "amount": 100.0, "date": "2024-01-01"}]'
        if any(k in name for k in ("categorize", "category", "group", "by", "field", "dimension")):
            return '["type", "amount"]'
        if any(k in name for k in ("date", "period")):
            return '["2024-01-01", "2024-01-02"]'
        if any(k in name for k in ("id", "key", "code", "name")):
            return '["ITEM-001", "ITEM-002"]'
        return "[1.0, 2.0, 3.0]"

    if ptype == "float":
        if any(k in name for k in ("pct", "percent", "ratio", "rate", "threshold", "tolerance", "variance", "margin")):
            return "5.0"
        if any(k in name for k in ("amount", "balance", "value", "price", "cost", "total")):
            return "100.0"
        return "1.0"

    if ptype == "int":
        if any(k in name for k in ("day", "hour", "minute", "second", "timeout", "retry")):
            return "3"
        if any(k in name for k in ("limit", "max", "count", "size", "num")):
            return "10"
        return "1"

    if ptype == "bool":
        return "False"

    if ptype == "dict":
        if any(k in name for k in ("rule", "criteria", "filter", "condition")):
            return '{"field": "amount", "operator": "eq"}'
        return '{"key": "value"}'

    return "None"


# ---------------------------------------------------------------------------
# Jinja2 environment factory
# ---------------------------------------------------------------------------

def _build_env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
    )
    env.filters["python_literal"] = _python_literal
    env.filters["pascal_case"] = _pascal_case
    env.filters["stub_value"] = _stub_value
    return env


def _tool_ctx(tool: MCPToolSpec | dict) -> dict:
    """Build per-tool template context dict."""
    if isinstance(tool, MCPToolSpec):
        d = tool.model_dump(mode="json")
    else:
        d = dict(tool)
    d["required_params"] = [p for p in d["parameters"] if p["required"]]
    d["optional_params"] = [p for p in d["parameters"] if not p["required"]]
    return d


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

console = Console()


def render(
    spec: MCPServerSpec,
    output_dir: Path,
    *,
    overwrite: bool = False,
) -> Path:
    """Render all templates into output_dir using the given spec."""
    output_dir = output_dir.resolve()

    if output_dir.exists() and not overwrite:
        raise FileExistsError(
            f"Output directory already exists: {output_dir}\n"
            "Pass --overwrite on the CLI to replace it."
        )

    env = _build_env()
    ctx = spec.to_template_context()
    # Enrich tools with required_params/optional_params for all static templates
    ctx["tools"] = [_tool_ctx(t) for t in spec.tools]
    pkg = spec.package_name

    # Total files = static + (per-tool × tools)
    total = len(_TEMPLATE_MAP) + len(_TOOL_TEMPLATE_MAP) * len(spec.tools)

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold cyan]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=console,
        transient=True,
    ) as progress:
        task = progress.add_task("Generating project files…", total=total)

        # Static templates
        for tpl_name, out_rel in _TEMPLATE_MAP:
            out_path = output_dir / out_rel.format(package_name=pkg)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            tpl = env.get_template(tpl_name)
            out_path.write_text(tpl.render(**ctx), encoding="utf-8")
            progress.advance(task)

        # Per-tool templates
        for tool in spec.tools:
            tc = _tool_ctx(tool)
            for tpl_name, out_rel in _TOOL_TEMPLATE_MAP:
                out_path = output_dir / out_rel.format(
                    package_name=pkg, tool_name=tool.name
                )
                out_path.parent.mkdir(parents=True, exist_ok=True)
                tpl = env.get_template(tpl_name)
                out_path.write_text(tpl.render(**ctx, tool=tc), encoding="utf-8")
                progress.advance(task)

    return output_dir


def render_files(
    spec: MCPServerSpec,
    output_dir: Path,
    template_names: list[str],
    tool: MCPToolSpec | None = None,
) -> list[Path]:
    """Render specific templates into an existing output_dir.

    Pass tool= to render a per-tool template for a single tool.
    """
    env = _build_env()
    ctx = spec.to_template_context()
    # Enrich tools with required_params/optional_params for all static templates
    ctx["tools"] = [_tool_ctx(t) for t in spec.tools]
    pkg = spec.package_name
    written: list[Path] = []

    # Build combined lookup: static + per-tool maps
    static_map = {t: o for t, o in _TEMPLATE_MAP}
    tool_map   = {t: o for t, o in _TOOL_TEMPLATE_MAP}

    for tpl_name in template_names:
        if tpl_name in static_map:
            out_rel = static_map[tpl_name].format(package_name=pkg)
            out_path = output_dir / out_rel
            out_path.parent.mkdir(parents=True, exist_ok=True)
            tpl = env.get_template(tpl_name)
            out_path.write_text(tpl.render(**ctx), encoding="utf-8")
            written.append(out_path)
        elif tpl_name in tool_map and tool is not None:
            tc = _tool_ctx(tool)
            out_rel = tool_map[tpl_name].format(
                package_name=pkg, tool_name=tool.name
            )
            out_path = output_dir / out_rel
            out_path.parent.mkdir(parents=True, exist_ok=True)
            tpl = env.get_template(tpl_name)
            out_path.write_text(tpl.render(**ctx, tool=tc), encoding="utf-8")
            written.append(out_path)

    return written

