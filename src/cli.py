"""CLI entry point — Typer application.

Commands:
  auxiscaffold new             Generate a new MCP server project
  auxiscaffold add-tool        Add a tool to an existing project
  auxiscaffold rename-tool     Rename an existing tool
  auxiscaffold generate-readme Regenerate the README for a project
  auxiscaffold doctor          Check environment health
"""

from __future__ import annotations

import importlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Optional

import typer
from rich import box
from rich.console import Console
from rich.columns import Columns
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.tree import Tree

from src.analyzer import analyze, analyze_tool
from src.models import MCPServerSpec
from src.renderer import render, render_files

app = typer.Typer(
    name="auxiscaffold",
    help="Generate production-ready MCP server scaffolds from plain-English descriptions.",
    add_completion=False,
)

console = Console()

# Filename used to persist the spec inside generated projects
_SPEC_FILE = ".auxiscaffold.json"

_MIN_ALPHA_CHARS = 5  # description must contain at least this many letters


def _validate_description(text: str, label: str = "Description") -> None:
    """Reject empty or symbol-only descriptions before hitting the API."""
    stripped = text.strip()
    if not stripped:
        console.print(f"[red]Error:[/red] {label} cannot be empty.")
        raise typer.Exit(code=1)
    alpha_count = sum(c.isalpha() for c in stripped)
    if alpha_count < _MIN_ALPHA_CHARS:
        console.print(
            f"[red]Error:[/red] {label} must contain real words, not just symbols.\n"
            f"  Got: [bold]{stripped!r}[/bold]\n"
            f"  Example: [dim]invoice processing server with pdf extractor[/dim]"
        )
        raise typer.Exit(code=1)


# ---------------------------------------------------------------------------
# Spec persistence helpers
# ---------------------------------------------------------------------------

def _save_spec(spec: MCPServerSpec, project_dir: Path) -> None:
    (project_dir / _SPEC_FILE).write_text(
        spec.model_dump_json(indent=2), encoding="utf-8"
    )


def _load_spec(project_dir: Path) -> MCPServerSpec:
    spec_file = project_dir / _SPEC_FILE
    if not spec_file.exists():
        console.print(
            f"[red]No {_SPEC_FILE} found in {project_dir}.[/red]\n"
            "Run [bold]auxiscaffold new[/bold] first."
        )
        raise typer.Exit(code=1)
    return MCPServerSpec.model_validate_json(spec_file.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

@app.command("new")
def new(
    description: str = typer.Argument(..., help="Plain-English description of the MCP server"),
    output_dir: Optional[str] = typer.Option(None, "--output-dir", "-o", help="Output directory (defaults to server name)"),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite if output directory already exists"),
) -> None:
    """Generate a new MCP server project from a domain description."""

    _validate_description(description, "Description")

    console.print()
    console.print(Panel.fit(
        f"[bold cyan]AuxiScaffold[/bold cyan] — analyzing your description…\n\n"
        f"[dim]{description}[/dim]",
        border_style="cyan",
    ))
    console.print()

    # Step 1: AI analysis → MCPServerSpec
    try:
        spec = analyze(description)
    except RuntimeError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(code=1)

    # Step 2: Resolve output directory
    out_path = Path(output_dir) if output_dir else Path.cwd() / spec.server_name

    # Step 3: Display spec summary for user review
    console.print()

    # ── Server info table ────────────────────────────────────────────────────
    info_table = Table(
        box=box.ROUNDED,
        border_style="bright_blue",
        show_header=False,
        padding=(0, 1),
        expand=False,
    )
    info_table.add_column("Field", style="cyan bold", min_width=20)
    info_table.add_column("Value", style="white")
    info_table.add_row("Server Name", f"[bold]{spec.server_name}[/bold]")
    info_table.add_row("Domain", spec.domain)
    info_table.add_row("Version", spec.version)
    info_table.add_row("Tool Count", f"[bold green]{len(spec.tools)}[/bold green] tool{'s' if len(spec.tools) != 1 else ''}")
    if spec.python_dependencies:
        info_table.add_row("Extra Dependencies", ", ".join(spec.python_dependencies))
    info_table.add_row("Output Directory", f"[dim]{out_path}[/dim]")

    console.print(Panel(
        info_table,
        title="[bold bright_blue] Generated Specification [/bold bright_blue]",
        border_style="bright_blue",
        padding=(1, 2),
    ))

    # ── Tools table ───────────────────────────────────────────────────────────
    tools_table = Table(
        box=box.SIMPLE_HEAD,
        show_header=True,
        header_style="bold white",
        show_lines=True,
        padding=(0, 1),
        expand=True,
    )
    tools_table.add_column("#",       style="bold green",   width=3,  justify="right")
    tools_table.add_column("Tool",    style="bold cyan",    min_width=28)
    tools_table.add_column("Parameters",                   min_width=32)
    tools_table.add_column("Returns", style="magenta",      width=14)

    for i, tool in enumerate(spec.tools, 1):
        param_lines = []
        for p in tool.parameters:
            tag = "[green]+[/green]" if p.required else "[dim yellow]~[/dim yellow]"
            default = f" [dim]= {p.default}[/dim]" if not p.required else ""
            param_lines.append(f"{tag} {p.name}: [italic]{p.type.value}[/italic]{default}")
        params_text = "\n".join(param_lines) if param_lines else "[dim]none[/dim]"
        tool_cell = f"[bold]{tool.name}[/bold]\n[dim]{tool.description}[/dim]"
        tools_table.add_row(str(i), tool_cell, params_text, f"[italic]{tool.return_type}[/italic]")

    console.print(Panel(
        tools_table,
        title="[bold] Tools [/bold]",
        border_style="bright_blue",
        padding=(0, 1),
    ))
    console.print()

    # Step 4: Ask for confirmation before writing any files
    confirm = typer.prompt(
        "Proceed with project generation? (Y/n)",
        default="Y",
    ).strip().lower()

    if confirm not in ("y", ""):
        console.print()
        console.print("[yellow]Project generation cancelled.[/yellow]")
        console.print("No files were created.")
        console.print()
        raise typer.Exit(code=0)

    console.print()

    # Step 5: Render all templates
    try:
        render(spec, out_path, overwrite=overwrite)
    except FileExistsError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(code=1)

    # Step 6: Save spec for future add-tool / generate-readme calls
    _save_spec(spec, out_path)

    # Step 7: Success summary
    tree = Tree(f"[bold green]{spec.server_name}/[/bold green]")
    src_node = tree.add("src/")
    pkg_node = src_node.add(f"{spec.package_name}/")
    pkg_node.add("server.py")
    pkg_node.add("config.py")
    tools_node = pkg_node.add("tools/")
    for t in spec.tools:
        tools_node.add(f"{t.name}.py")
    models_node = pkg_node.add("models/")
    models_node.add("requests.py")
    models_node.add("responses.py")
    tests_node = tree.add("tests/")
    for t in spec.tools:
        tests_node.add(f"test_{t.name}.py")
    tree.add("docs/")
    tree.add("pyproject.toml")
    tree.add("Dockerfile")
    tree.add("README.md")

    console.print()
    console.print(Panel(
        tree,
        title="[bold green]Project generated![/bold green]",
        subtitle=f"cd {out_path.name} && pip install -e .",
        border_style="green",
    ))
    console.print()


@app.command("add-tool")
def add_tool(
    tool_description: str = typer.Argument(..., help="Plain-English description of the tool to add"),
    project_dir: str = typer.Option(".", "--dir", "-d", help="Path to the existing project"),
) -> None:
    """Add a new tool stub to an existing MCP server project."""

    _validate_description(tool_description, "Tool description")

    proj = Path(project_dir).resolve()

    # Load existing spec
    spec = _load_spec(proj)

    console.print()
    console.print(Panel.fit(
        f"[bold cyan]Adding tool to[/bold cyan] [bold]{spec.server_name}[/bold]\n\n"
        f"[dim]{tool_description}[/dim]",
        border_style="cyan",
    ))
    console.print()

    # Analyze the new tool
    try:
        new_tool = analyze_tool(tool_description, spec.server_name, spec.domain)
    except RuntimeError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(code=1)

    # Check for duplicate tool name
    existing_names = [t.name for t in spec.tools]
    if new_tool.name in existing_names:
        console.print(
            f"[red]Error:[/red] A tool named [bold]{new_tool.name!r}[/bold] already exists.\n"
            f"  Rename it first with [bold]auxiscaffold rename-tool[/bold], "
            f"or choose a different description."
        )
        raise typer.Exit(code=1)

    # Append tool to spec and re-render affected files
    spec.tools.append(new_tool)
    # Re-render aggregator files that list all tools
    render_files(spec, proj, [
        "src/package/server.py.j2",
        "src/package/tools/__init__.py.j2",
        "src/package/models/requests.py.j2",
        "src/package/models/responses.py.j2",
    ])
    # Render per-tool files for the new tool only
    render_files(spec, proj, [
        "src/package/tools/tool.py.j2",
        "tests/test_tool.py.j2",
    ], tool=new_tool)
    _save_spec(spec, proj)

    console.print()
    console.print(Panel.fit(
        f"[green]✓[/green] Tool [bold]{new_tool.name}[/bold] added\n\n"
        f"  [dim]src/{spec.package_name}/tools/{new_tool.name}.py[/dim]\n"
        f"  [dim]tests/test_{new_tool.name}.py[/dim]\n"
        f"  [dim]src/{spec.package_name}/tools/__init__.py (updated)[/dim]\n"
        f"  [dim]src/{spec.package_name}/server.py (updated)[/dim]\n"
        f"  [dim]src/{spec.package_name}/models/requests.py (updated)[/dim]\n"
        f"  [dim]src/{spec.package_name}/models/responses.py (updated)[/dim]",
        border_style="green",
    ))
    console.print()


@app.command("generate-readme")
def generate_readme(
    project_dir: str = typer.Option(".", "--dir", "-d", help="Path to the existing project"),
) -> None:
    """Regenerate the README.md for an existing MCP server project."""

    proj = Path(project_dir).resolve()
    spec = _load_spec(proj)

    render_files(spec, proj, ["README.md.j2"])

    console.print(
        f"[green]✓[/green] README.md regenerated for [bold]{spec.server_name}[/bold]."
    )


@app.command("rename-tool")
def rename_tool(
    old_name: str = typer.Argument(..., help="Current tool name (snake_case)"),
    new_name: str = typer.Argument(..., help="New tool name (snake_case)"),
    project_dir: str = typer.Option(".", "--dir", "-d", help="Path to the existing project"),
) -> None:
    """Rename an existing tool in the MCP server project."""

    proj = Path(project_dir).resolve()
    spec = _load_spec(proj)

    # Normalise both names: lowercase, symbols → underscore, strip non-word chars
    def _sanitize(name: str) -> str:
        name = name.strip().lower()
        name = re.sub(r'[^a-z0-9]+', '_', name)   # replace symbols/spaces with _
        name = re.sub(r'_+', '_', name).strip('_') # collapse and trim underscores
        return name

    old_snake = _sanitize(old_name)
    new_snake = _sanitize(new_name)

    if not old_snake or not new_snake:
        console.print("[red]Error:[/red] Both old and new names must contain at least one letter or digit.")
        raise typer.Exit(code=1)

    if old_snake == new_snake:
        console.print("[yellow]Nothing to do — old and new names are identical.[/yellow]")
        raise typer.Exit(code=0)

    # Find the tool in the spec
    tool_index = next(
        (i for i, t in enumerate(spec.tools) if t.name == old_snake), None
    )

    if tool_index is None:
        console.print(f"[red]Error:[/red] No tool named [bold]{old_snake!r}[/bold] found.\n")
        console.print("[bold]Available tools:[/bold]")
        for i, t in enumerate(spec.tools, 1):
            console.print(f"  [green]{i}.[/green] {t.name}")
        console.print()
        raise typer.Exit(code=1)

    # Check the new name isn't already taken by a different tool
    if any(t.name == new_snake for i, t in enumerate(spec.tools) if i != tool_index):
        console.print(
            f"[red]Error:[/red] A tool named [bold]{new_snake!r}[/bold] already exists.\n"
            f"  Choose a different name."
        )
        raise typer.Exit(code=1)

    # Update spec
    spec.tools[tool_index].name = new_snake  # type: ignore[assignment]

    # ── Delete old tool file, re-render new one from template ─────────────────
    old_tool_file = proj / "src" / spec.package_name / "tools" / f"{old_snake}.py"
    if old_tool_file.exists():
        old_tool_file.unlink()
    render_files(spec, proj, ["src/package/tools/tool.py.j2"], tool=spec.tools[tool_index])

    # ── Re-render aggregator files ─────────────────────────────────────────────
    render_files(spec, proj, [
        "src/package/tools/__init__.py.j2",
        "src/package/server.py.j2",
        "src/package/models/requests.py.j2",
        "src/package/models/responses.py.j2",
    ])

    # ── Delete old test file, re-render new one from template ─────────────────
    old_test_file = proj / "tests" / f"test_{old_snake}.py"
    if old_test_file.exists():
        old_test_file.unlink()
    render_files(spec, proj, ["tests/test_tool.py.j2"], tool=spec.tools[tool_index])

    # ── Save updated spec ─────────────────────────────────────────────────────
    _save_spec(spec, proj)

    console.print()
    console.print(Panel.fit(
        f"[green]✓[/green] Tool renamed successfully\n\n"
        f"  [dim]old:[/dim] [bold red]{old_snake}[/bold red]\n"
        f"  [dim]new:[/dim] [bold green]{new_snake}[/bold green]\n\n"
        f"[dim]Updated: tools/{new_snake}.py · tests/test_{new_snake}.py · models/requests.py · models/responses.py · tools/__init__.py · .auxiscaffold.json[/dim]",
        border_style="green",
    ))
    console.print()


# ---------------------------------------------------------------------------
# doctor command
# ---------------------------------------------------------------------------

_REQUIRED_TEMPLATES = [
    "src/package/__init__.py.j2",
    "src/package/server.py.j2",
    "src/package/config.py.j2",
    "src/package/tools/__init__.py.j2",
    "src/package/tools/tool.py.j2",
    "src/package/models/requests.py.j2",
    "src/package/models/responses.py.j2",
    "tests/test_tool.py.j2",
    "pyproject.toml.j2",
    "Dockerfile.j2",
    "Makefile.j2",
    "README.md.j2",
    ".env.example.j2",
    ".github/workflows/ci.yml.j2",
]

_REQUIRED_PACKAGES = [
    ("anthropic",  "Anthropic SDK"),
    ("mcp",        "MCP SDK"),
    ("pydantic",   "Pydantic"),
    ("jinja2",     "Jinja2"),
    ("rich",       "Rich"),
    ("typer",      "Typer"),
    ("structlog",  "Structlog"),
]


@app.command("doctor")
def doctor() -> None:
    """Check that the auxiscaffold environment is healthy."""

    ok  = "[bold green]  ✓ [/bold green]"
    err = "[bold red]  ✗ [/bold red]"
    warn = "[bold yellow]  ! [/bold yellow]"

    rows: list[tuple[str, str, str]] = []   # (icon, label, detail)
    all_passed = True

    # ── 1. Python version ─────────────────────────────────────────────────────
    ver = sys.version_info
    ver_str = f"{ver.major}.{ver.minor}.{ver.micro}"
    if ver >= (3, 10):
        rows.append((ok, "Python version", f"{ver_str}"))
    else:
        rows.append((err, "Python version", f"{ver_str}  [dim](requires ≥ 3.10)[/dim]"))
        all_passed = False

    # ── 2. ANTHROPIC_API_KEY ──────────────────────────────────────────────────
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if api_key and api_key.startswith("sk-ant-"):
        rows.append((ok, "Anthropic API key", "Found and looks valid"))
    elif api_key:
        rows.append((warn, "Anthropic API key", "Set but prefix is unexpected — double-check"))
        all_passed = False
    else:
        rows.append((err, "Anthropic API key", "Not set  [dim](export ANTHROPIC_API_KEY=sk-ant-...)[/dim]"))
        all_passed = False

    # ── 3. Required packages ──────────────────────────────────────────────────
    for module, label in _REQUIRED_PACKAGES:
        try:
            mod = importlib.import_module(module)
            # Try __version__ first, then importlib.metadata as fallback
            version = getattr(mod, "__version__", None)
            if not version:
                try:
                    import importlib.metadata as meta
                    version = meta.version(module)
                except Exception:
                    version = "installed"
            rows.append((ok, f"{label}", f"v{version}"))
        except ImportError:
            rows.append((err, f"{label}", f"Not installed  [dim](pip install {module})[/dim]"))
            all_passed = False

    # ── 4. Templates ──────────────────────────────────────────────────────────
    templates_dir = Path(__file__).parent / "templates"
    missing = [t for t in _REQUIRED_TEMPLATES if not (templates_dir / t).exists()]
    if not missing:
        rows.append((ok, "Templates", f"All {len(_REQUIRED_TEMPLATES)} templates present"))
    else:
        rows.append((err, "Templates", f"Missing: {', '.join(missing)}"))
        all_passed = False

    # ── Render table ──────────────────────────────────────────────────────────
    table = Table(
        box=box.ROUNDED,
        border_style="bright_blue",
        show_header=True,
        header_style="bold white",
        padding=(0, 1),
        expand=False,
    )
    table.add_column("",       width=4,  no_wrap=True)
    table.add_column("Check",  style="bold", min_width=24)
    table.add_column("Detail", style="dim")

    for icon, label, detail in rows:
        table.add_row(icon, label, detail)

    console.print()
    console.print(Panel(
        table,
        title="[bold bright_blue] AuxiScaffold Doctor [/bold bright_blue]",
        border_style="bright_blue",
        padding=(1, 2),
    ))

    if all_passed:
        console.print("[bold green]  All checks passed — ready to scaffold![/bold green]")
    else:
        console.print("[bold red]  Some checks failed. Fix the issues above before running auxiscaffold.[/bold red]")
    console.print()

