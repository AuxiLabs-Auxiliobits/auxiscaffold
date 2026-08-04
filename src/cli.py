"""CLI entry point — Typer application.

Commands:
  auxiscaffold new             Generate a new MCP server project
  auxiscaffold add-tool        Add a tool to an existing project
  auxiscaffold rename-tool     Rename an existing tool
  auxiscaffold remove-tool     Remove a tool from an existing project
  auxiscaffold evolve          Evolve a project based on a new requirement
  auxiscaffold ask             Ask Auxi, the project-aware AI assistant
  auxiscaffold generate-readme Regenerate the README for a project
  auxiscaffold doctor          Check environment health
"""

from __future__ import annotations

import ast
import importlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Optional

import typer
from rich import box
from rich.console import Console
from rich.columns import Columns
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.tree import Tree

from src.analyzer import (
    analyze,
    analyze_tool,
    analyze_evolution,
    analyze_implementation,
    analyze_implementation_update,
    ask_question,
    assess_requirements,
    assess_evolution_requirement,
    EvolutionPlan,
    ImplementationResult,
)
from src.models import MCPServerSpec, MCPToolSpec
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

try:
    from importlib.metadata import version as _pkg_version
    _SCAFFOLD_VERSION: str = _pkg_version("auxiscaffold")
except Exception:
    _SCAFFOLD_VERSION = "dev"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"auxiscaffold {_SCAFFOLD_VERSION}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def _main(
    ctx: typer.Context,
    version: bool = typer.Option(
        False, "--version", "-v",
        callback=_version_callback,
        is_eager=True,
        help="Show version and exit.",
    ),
) -> None:
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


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

    # ── Step 0: Assess whether the description is detailed enough ────────────
    try:
        assessment = assess_requirements(description)
    except RuntimeError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(code=1)

    if not assessment.is_complete:
        console.print(Panel.fit(
            "[bold yellow]The description needs a bit more detail[/bold yellow]\n\n"
            "[dim]To generate a production-ready MCP server, please answer the "
            "following questions.[/dim]",
            border_style="yellow",
        ))
        console.print()

        answers: list[str] = []
        for i, question in enumerate(assessment.questions, 1):
            console.print(f"  [bold cyan]{i}.[/bold cyan] {question}")
            answer = typer.prompt("   Your answer", default="").strip()
            answers.append(answer)
            console.print()

        # Combine original description with Q&A for the full analysis
        qa_block = "\n".join(
            f"Q: {q}\nA: {a}"
            for q, a in zip(assessment.questions, answers)
            if a
        )
        description = f"{description}\n\n{qa_block}" if qa_block else description
        console.print()

    console.print(Panel.fit(
        f"[bold cyan]AuxiScaffold[/bold cyan] — analyzing your description…\n\n"
        f"[dim]{description[:200]}{'...' if len(description) > 200 else ''}[/dim]",
        border_style="cyan",
    ))
    console.print()

    # Step 1: AI analysis → MCPServerSpec
    try:
        spec = analyze(description)
    except RuntimeError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(code=1)

    spec.scaffold_version = _SCAFFOLD_VERSION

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


# ---------------------------------------------------------------------------
# add-tool helpers
# ---------------------------------------------------------------------------

def _to_snake_name(text: str) -> str:
    """Normalise arbitrary text to a snake_case Python identifier."""
    text = text.strip().lower()
    text = re.sub(r'[^a-z0-9]+', '_', text)
    text = re.sub(r'_+', '_', text).strip('_')
    return text or "unnamed"


def _detect_tool_state(
    snake: str,
    spec: MCPServerSpec,
    proj: Path,
) -> tuple[str, Path | None]:
    """Return ('missing'|'scaffold'|'implemented', tool_file_or_None)."""
    tool_file = proj / "src" / spec.package_name / "tools" / f"{snake}.py"
    in_spec = any(t.name == snake for t in spec.tools)

    if not in_spec and not tool_file.exists():
        return "missing", None

    if tool_file.exists():
        content = tool_file.read_text(encoding="utf-8")
        if "raise NotImplementedError" in content or "# TODO: Implement" in content:
            return "scaffold", tool_file
        return "implemented", tool_file

    # In spec but file missing on disk — treat as missing so user can re-scaffold
    return "missing", None


def _read_models_content(spec: MCPServerSpec, proj: Path) -> str:
    """Read requests.py + responses.py and return combined content for AI context."""
    parts: list[str] = []
    for fname in ("requests.py", "responses.py"):
        f = proj / "src" / spec.package_name / "models" / fname
        if f.exists():
            parts.append(f"# {fname}\n{f.read_text(encoding='utf-8')}")
    return "\n\n".join(parts)


def _inject_scaffold_impl(
    tool_file: Path,
    additional_imports: list[str],
    function_body: str,
) -> None:
    """Replace the NotImplementedError stub with AI-generated business logic."""
    content = tool_file.read_text(encoding="utf-8")

    # Find injection point (scaffold has a known marker line)
    idx = -1
    for marker in ("    # TODO: Implement", "    raise NotImplementedError"):
        idx = content.find(marker)
        if idx != -1:
            break

    if idx == -1:
        raise RuntimeError(f"Cannot find stub body in {tool_file.name}")

    prefix = content[:idx].rstrip() + "\n"

    # Insert additional imports before the function definition
    if additional_imports:
        import_str = "\n".join(additional_imports) + "\n"
        prefix = re.sub(
            r'(from \S+\.models\.\S+ import [^\n]+\n)(\n\ndef )',
            r'\1' + import_str + r'\2',
            prefix,
        )

    tool_file.write_text(prefix + function_body.rstrip("\n") + "\n", encoding="utf-8")


def _inject_updated_impl(
    tool_file: Path,
    additional_imports: list[str],
    function_body: str,
    tool_name: str,
) -> None:
    """Replace the body of an existing tool implementation using AST for precision."""
    content = tool_file.read_text(encoding="utf-8")
    lines = content.splitlines(keepends=True)

    body_start: int | None = None
    try:
        tree = ast.parse(content)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == tool_name:
                body = node.body
                if (
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                ):
                    # Has docstring — body starts on the line AFTER it (end_lineno is 1-based)
                    body_start = body[0].end_lineno  # use as 0-based start index
                else:
                    body_start = body[0].lineno - 1  # 0-based
                break
    except SyntaxError:
        pass

    if body_start is None:
        # Fallback: find the function def and locate the closing """ of its docstring
        def_idx = content.find(f"def {tool_name}(")
        if def_idx == -1:
            raise RuntimeError(f"Function {tool_name!r} not found in {tool_file.name}")
        after_def = content[def_idx:]
        first_dq = after_def.find('"""')
        if first_dq != -1:
            second_dq = after_def.find('"""', first_dq + 3)
            if second_dq != -1:
                body_char = def_idx + second_dq + 3
                prefix = content[:body_char] + "\n"
                tool_file.write_text(prefix + function_body.rstrip("\n") + "\n", encoding="utf-8")
                return
        raise RuntimeError(f"Cannot locate function body in {tool_file.name}")

    prefix = "".join(lines[:body_start])

    if additional_imports:
        import_str = "\n".join(additional_imports) + "\n"
        prefix = re.sub(
            r'(from \S+\.models\.\S+ import [^\n]+\n)(\n\ndef )',
            r'\1' + import_str + r'\2',
            prefix,
        )

    tool_file.write_text(prefix + function_body.rstrip("\n") + "\n", encoding="utf-8")


def _inject_test_impl(test_file: Path, test_methods: str, tool_name: str) -> None:
    """Replace the scaffold guard test with real test methods."""
    content = test_file.read_text(encoding="utf-8")
    marker = f"    def test_{tool_name}_raises_not_implemented"
    if marker in content:
        idx = content.index(marker)
        new_content = content[:idx] + test_methods.rstrip("\n") + "\n"
    else:
        # Append new methods to end of the test class
        new_content = content.rstrip("\n") + "\n\n" + test_methods.rstrip("\n") + "\n"
    test_file.write_text(new_content, encoding="utf-8")


def _scaffold_and_register(
    description: str,
    spec: MCPServerSpec,
    proj: Path,
) -> MCPToolSpec | None:
    """Analyze description → generate tool spec → render scaffold → update aggregators."""
    try:
        new_tool = analyze_tool(description, spec.server_name, spec.domain)
    except RuntimeError as e:
        console.print(f"[red]Error:[/red] {e}")
        return None

    if any(t.name == new_tool.name for t in spec.tools):
        console.print(
            f"[red]Error:[/red] Tool [bold]{new_tool.name!r}[/bold] already exists.\n"
            "  Use a different description or rename the existing tool."
        )
        return None

    spec.tools.append(new_tool)
    render_files(spec, proj, [
        "src/package/server.py.j2",
        "src/package/tools/__init__.py.j2",
        "src/package/models/requests.py.j2",
        "src/package/models/responses.py.j2",
    ])
    render_files(spec, proj, [
        "src/package/tools/tool.py.j2",
        "tests/test_tool.py.j2",
    ], tool=new_tool)
    _save_spec(spec, proj)
    return new_tool


@app.command("add-tool")
def add_tool(
    tool_name: str = typer.Argument(
        ...,
        help=(
            "Existing tool name (snake_case) to implement/update, "
            "e.g. 'calculate_invoice'. "
            "Or pass a plain-English description to create a brand-new tool, "
            "e.g. 'validate and submit purchase orders'."
        ),
    ),
    project_dir: str = typer.Option(".", "--dir", "-d", help="Path to the existing project"),
) -> None:
    """Add, implement, or update a tool — auto-detects the tool's current state.

    \b
    State detected automatically from the project:

      Missing      Tool does not exist yet.
                   Choose: scaffold only, or scaffold + AI implementation.

      Scaffold     Tool file exists but still has the NotImplementedError stub.
                   AI generates the business logic and injects it directly.

      Implemented  Tool already has real business logic.
                   AI updates it based on your change description.
    """

    proj = Path(project_dir).resolve()
    spec = _load_spec(proj)
    is_description = " " in tool_name or len(tool_name) > 30
    snake = _to_snake_name(tool_name)
    state, tool_file = _detect_tool_state(snake, spec, proj)

    console.print()

    # ─────────────────────────────────────────────────────────────────────
    # State 1 — Tool does not exist
    # ─────────────────────────────────────────────────────────────────────
    if state == "missing":
        if is_description:
            preview = tool_name if len(tool_name) <= 80 else tool_name[:77] + "..."
            panel_body = (
                f"[dim]Description:[/dim] [italic]{preview}[/italic]\n\n"
                "How would you like to create this tool?\n\n"
                "  [bold green]1.[/bold green] Scaffold only\n"
                "  [bold green]2.[/bold green] Scaffold + AI implementation"
            )
        else:
            panel_body = (
                f"Tool [bold cyan]{snake}[/bold cyan] does not exist.\n\n"
                "How would you like to create this tool?\n\n"
                "  [bold green]1.[/bold green] Scaffold only\n"
                "  [bold green]2.[/bold green] Scaffold + AI implementation"
            )
        console.print(Panel.fit(panel_body, border_style="cyan"))
        console.print()
        choice = typer.prompt("Select an option (1/2)", default="1").strip()
        if choice not in ("1", "2"):
            console.print("[yellow]Invalid choice. Cancelled.[/yellow]")
            raise typer.Exit(code=0)
        console.print()

        # Use the raw input as description if it looks like one; otherwise prompt
        if is_description:
            description = tool_name
        else:
            console.print("[bold]Describe what this tool should do[/bold]")
            console.print(
                '[dim]Example: "match bank transactions against internal GL entries with tolerance"[/dim]\n'
            )
            description = typer.prompt("Description").strip()
            if not description:
                console.print("[yellow]No description provided. Cancelled.[/yellow]")
                raise typer.Exit(code=0)
        console.print()

        new_tool = _scaffold_and_register(description, spec, proj)
        if new_tool is None:
            raise typer.Exit(code=1)

        if choice == "1":
            console.print(Panel.fit(
                f"[green]✓[/green] Tool [bold]{new_tool.name}[/bold] scaffolded\n\n"
                f"  [dim]src/{spec.package_name}/tools/{new_tool.name}.py[/dim]\n"
                f"  [dim]tests/test_{new_tool.name}.py[/dim]\n"
                "  [dim]server.py · tools/__init__.py · models/requests.py · models/responses.py"
                " (updated)[/dim]",
                border_style="green",
            ))
            console.print()
            return

        # Option 2: Scaffold + AI implementation
        # If the user already passed a sentence/description as the tool argument,
        # reuse it as the business requirement instead of asking again.
        if " " in tool_name or len(tool_name) > 30:
            console.print(f"[dim]Using your description as the business requirement:[/dim]")
            console.print(f"[italic]{description}[/italic]\n")
            change = typer.prompt(
                "Press Enter to continue, or type a different requirement to override",
                default="",
            ).strip()
            impl_desc = change if change else description
        else:
            console.print("[bold]Describe the business logic for this tool[/bold]")
            console.print(
                '[dim]Example: "validate invoice fields, apply VAT, detect duplicates,'
                ' return payable amount"[/dim]\n'
            )
            impl_desc = typer.prompt("Business requirement").strip()
        if not impl_desc:
            console.print(
                "[yellow]No requirement provided. Scaffold was created; skipping implementation.[/yellow]"
            )
            raise typer.Exit(code=0)
        console.print()

        tf = proj / "src" / spec.package_name / "tools" / f"{new_tool.name}.py"
        test_f = proj / "tests" / f"test_{new_tool.name}.py"
        try:
            result = analyze_implementation(
                new_tool,
                tf.read_text(encoding="utf-8"),
                _read_models_content(spec, proj),
                spec.server_name, spec.domain, impl_desc,
            )
        except RuntimeError as e:
            console.print(f"[red]Error:[/red] {e}")
            raise typer.Exit(code=1)

        _inject_scaffold_impl(tf, result.additional_imports, result.function_body)
        if test_f.exists() and result.test_methods.strip():
            _inject_test_impl(test_f, result.test_methods, new_tool.name)

        console.print(Panel.fit(
            f"[green]✓[/green] Tool [bold]{new_tool.name}[/bold] scaffolded and implemented\n\n"
            f"  [dim]src/{spec.package_name}/tools/{new_tool.name}.py (implementation injected)[/dim]\n"
            f"  [dim]tests/test_{new_tool.name}.py (tests injected)[/dim]\n"
            "  [dim]server.py · tools/__init__.py · models/requests.py · models/responses.py"
            " (updated)[/dim]",
            border_style="green",
        ))
        console.print()

    # ─────────────────────────────────────────────────────────────────────
    # State 2 — Tool exists but is scaffold only
    # ─────────────────────────────────────────────────────────────────────
    elif state == "scaffold":
        console.print(Panel.fit(
            f"Tool [bold cyan]{snake}[/bold cyan] already exists but has not been implemented yet.\n\n"
            "What would you like to do?\n\n"
            "  [bold green]1.[/bold green] Implement business logic\n"
            "  [bold yellow]2.[/bold yellow] Cancel",
            border_style="cyan",
        ))
        console.print()
        choice = typer.prompt("Select an option (1/2)", default="1").strip()
        if choice != "1":
            console.print("[yellow]Cancelled.[/yellow]")
            raise typer.Exit(code=0)
        console.print()

        console.print("[bold]Describe what this tool should do[/bold]")
        console.print(
            '[dim]Example: "Calculate invoice totals, validate mandatory fields, apply VAT,'
            ' detect duplicate invoices, and return the final payable amount."[/dim]\n'
        )
        description = typer.prompt("Description").strip()
        if not description:
            console.print("[yellow]No description provided. Cancelled.[/yellow]")
            raise typer.Exit(code=0)
        console.print()

        tool_spec = next((t for t in spec.tools if t.name == snake), None)
        if tool_spec is None:
            console.print(
                f"[red]Error:[/red] Tool [bold]{snake}[/bold] not found in spec "
                "— run [bold]auxiscaffold doctor[/bold]."
            )
            raise typer.Exit(code=1)

        test_f = proj / "tests" / f"test_{snake}.py"
        try:
            result = analyze_implementation(
                tool_spec,
                tool_file.read_text(encoding="utf-8"),  # type: ignore[union-attr]
                _read_models_content(spec, proj),
                spec.server_name, spec.domain, description,
            )
        except RuntimeError as e:
            console.print(f"[red]Error:[/red] {e}")
            raise typer.Exit(code=1)

        _inject_scaffold_impl(tool_file, result.additional_imports, result.function_body)  # type: ignore[arg-type]
        if test_f.exists() and result.test_methods.strip():
            _inject_test_impl(test_f, result.test_methods, snake)

        console.print(Panel.fit(
            f"[green]✓[/green] Tool [bold]{snake}[/bold] implemented\n\n"
            f"  [dim]src/{spec.package_name}/tools/{snake}.py (implementation injected)[/dim]\n"
            f"  [dim]tests/test_{snake}.py (tests injected)[/dim]",
            border_style="green",
        ))
        console.print()

    # ─────────────────────────────────────────────────────────────────────
    # State 3 — Tool exists with business logic
    # ─────────────────────────────────────────────────────────────────────
    else:
        console.print(Panel.fit(
            f"Tool [bold cyan]{snake}[/bold cyan] already contains business logic.\n\n"
            "What would you like to do?\n\n"
            "  [bold green]1.[/bold green] Update existing implementation\n"
            "  [bold yellow]2.[/bold yellow] Cancel",
            border_style="cyan",
        ))
        console.print()
        choice = typer.prompt("Select an option (1/2)", default="1").strip()
        if choice != "1":
            console.print("[yellow]Cancelled.[/yellow]")
            raise typer.Exit(code=0)
        console.print()

        console.print("[bold]Describe the changes you would like to make[/bold]")
        console.print(
            '[dim]Example: "Support multiple VAT rates, invoice rounding,'
            ' and improved duplicate detection."[/dim]\n'
        )
        description = typer.prompt("Description").strip()
        if not description:
            console.print("[yellow]No description provided. Cancelled.[/yellow]")
            raise typer.Exit(code=0)
        console.print()

        tool_spec = next((t for t in spec.tools if t.name == snake), None)
        if tool_spec is None:
            console.print(f"[red]Error:[/red] Tool [bold]{snake}[/bold] not found in spec.")
            raise typer.Exit(code=1)

        current_content = tool_file.read_text(encoding="utf-8")  # type: ignore[union-attr]
        try:
            ast.parse(current_content)
        except SyntaxError as e:
            console.print(
                f"[red]Error:[/red] {tool_file.name} has a syntax error: {e}\n"  # type: ignore[union-attr]
                "  Please fix the syntax error before updating."
            )
            raise typer.Exit(code=1)

        test_f = proj / "tests" / f"test_{snake}.py"
        try:
            result = analyze_implementation_update(
                tool_spec,
                current_content,
                _read_models_content(spec, proj),
                spec.server_name, spec.domain, description,
            )
        except RuntimeError as e:
            console.print(f"[red]Error:[/red] {e}")
            raise typer.Exit(code=1)

        _inject_updated_impl(tool_file, result.additional_imports, result.function_body, snake)  # type: ignore[arg-type]
        if test_f.exists() and result.test_methods.strip():
            _inject_test_impl(test_f, result.test_methods, snake)

        console.print(Panel.fit(
            f"[green]✓[/green] Tool [bold]{snake}[/bold] updated\n\n"
            f"  [dim]src/{spec.package_name}/tools/{snake}.py (implementation updated)[/dim]\n"
            f"  [dim]tests/test_{snake}.py (tests updated)[/dim]\n\n"
            "[dim]Unrelated functionality was preserved.[/dim]",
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


@app.command("remove-tool")
def remove_tool(
    tool_name: str = typer.Argument(..., help="Name of the tool to remove (snake_case)"),
    project_dir: str = typer.Option(".", "--dir", "-d", help="Path to the existing project"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation prompt"),
) -> None:
    """Remove a tool and all its related files from an existing MCP server project."""

    proj = Path(project_dir).resolve()
    spec = _load_spec(proj)

    # Normalise: lowercase, symbols → underscore
    def _sanitize(name: str) -> str:
        name = name.strip().lower()
        name = re.sub(r'[^a-z0-9]+', '_', name)
        name = re.sub(r'_+', '_', name).strip('_')
        return name

    snake = _sanitize(tool_name)

    if not snake:
        console.print("[red]Error:[/red] Tool name must contain at least one letter or digit.")
        raise typer.Exit(code=1)

    # Find the tool in the spec
    tool_index = next(
        (i for i, t in enumerate(spec.tools) if t.name == snake), None
    )

    if tool_index is None:
        console.print(f"[red]Error:[/red] No tool named [bold]{snake!r}[/bold] found.\n")
        console.print("[bold]Available tools:[/bold]")
        for i, t in enumerate(spec.tools, 1):
            console.print(f"  [green]{i}.[/green] {t.name}")
        console.print()
        raise typer.Exit(code=1)

    if len(spec.tools) == 1:
        console.print(
            "[red]Error:[/red] Cannot remove the only tool in the project.\n"
            "  Use [bold]auxiscaffold new[/bold] to start a fresh project instead."
        )
        raise typer.Exit(code=1)

    # ── Warn and confirm ──────────────────────────────────────────────────────
    tool = spec.tools[tool_index]
    console.print()
    console.print(Panel.fit(
        f"[bold red]Removing tool:[/bold red] [bold]{snake}[/bold]\n\n"
        f"  [dim]{tool.description}[/dim]\n\n"
        f"Files that will be deleted:\n"
        f"  [dim]src/{spec.package_name}/tools/{snake}.py[/dim]\n"
        f"  [dim]tests/test_{snake}.py[/dim]\n\n"
        f"Files that will be updated:\n"
        f"  [dim]src/{spec.package_name}/server.py[/dim]\n"
        f"  [dim]src/{spec.package_name}/tools/__init__.py[/dim]\n"
        f"  [dim]src/{spec.package_name}/models/requests.py[/dim]\n"
        f"  [dim]src/{spec.package_name}/models/responses.py[/dim]\n"
        f"  [dim].auxiscaffold.json[/dim]",
        border_style="red",
    ))
    console.print()

    if not yes:
        confirm = typer.prompt(
            "Are you sure you want to remove this tool? This cannot be undone. (y/N)",
            default="N",
        ).strip().lower()
        if confirm != "y":
            console.print()
            console.print("[yellow]Removal cancelled. No files were changed.[/yellow]")
            console.print()
            raise typer.Exit(code=0)

    console.print()

    # ── Delete per-tool files ─────────────────────────────────────────────────
    tool_file = proj / "src" / spec.package_name / "tools" / f"{snake}.py"
    if tool_file.exists():
        tool_file.unlink()

    test_file = proj / "tests" / f"test_{snake}.py"
    if test_file.exists():
        test_file.unlink()

    # ── Remove from spec ──────────────────────────────────────────────────────
    spec.tools.pop(tool_index)

    # ── Re-render aggregator files ────────────────────────────────────────────
    render_files(spec, proj, [
        "src/package/server.py.j2",
        "src/package/tools/__init__.py.j2",
        "src/package/models/requests.py.j2",
        "src/package/models/responses.py.j2",
    ])

    # ── Save updated spec ─────────────────────────────────────────────────────
    _save_spec(spec, proj)

    console.print(Panel.fit(
        f"[green]✓[/green] Tool [bold red]{snake}[/bold red] removed\n\n"
        f"  [dim]Deleted:[/dim] tools/{snake}.py · tests/test_{snake}.py\n"
        f"  [dim]Updated:[/dim] server.py · tools/__init__.py · models/requests.py · models/responses.py · .auxiscaffold.json\n\n"
        f"[dim]{len(spec.tools)} tool{'s' if len(spec.tools) != 1 else ''} remaining[/dim]",
        border_style="green",
    ))
    console.print()


# ---------------------------------------------------------------------------
# ask helpers
# ---------------------------------------------------------------------------

_FOLDER_SKIP = {
    "__pycache__", ".git", ".venv", "venv", "node_modules",
    ".mypy_cache", ".pytest_cache", ".ruff_cache",
}


def _build_folder_tree(proj: Path, max_depth: int = 4) -> str:
    """Return an ASCII folder tree rooted at proj (skipping noise dirs)."""
    lines: list[str] = [proj.name + "/"]

    def _walk(path: Path, prefix: str, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = sorted(
                [
                    e for e in path.iterdir()
                    if e.name not in _FOLDER_SKIP and not e.name.endswith(".egg-info")
                ],
                key=lambda e: (e.is_file(), e.name.lower()),
            )
        except PermissionError:
            return
        for i, entry in enumerate(entries):
            is_last = i == len(entries) - 1
            lines.append(prefix + ("└── " if is_last else "├── ") + entry.name + ("/" if entry.is_dir() else ""))
            if entry.is_dir():
                _walk(entry, prefix + ("    " if is_last else "│   "), depth + 1)

    _walk(proj, "", 1)
    return "\n".join(lines)


def _build_project_context(spec: MCPServerSpec, proj: Path) -> str:
    """Build a comprehensive context string for Auxi's Claude call."""
    parts: list[str] = []
    pkg = spec.package_name

    # 1. Spec
    parts.append("# PROJECT SPECIFICATION\n")
    parts.append(f"```json\n{spec.model_dump_json(indent=2)}\n```")

    # 2. Folder tree
    parts.append("\n# PROJECT STRUCTURE\n")
    parts.append(f"```\n{_build_folder_tree(proj)}\n```")

    # 3. Core source files
    parts.append("\n# SOURCE FILES")
    _core: list[tuple[Path, str]] = [
        (proj / "src" / pkg / "server.py",              f"src/{pkg}/server.py"),
        (proj / "src" / pkg / "config.py",              f"src/{pkg}/config.py"),
        (proj / "src" / pkg / "models" / "requests.py", f"src/{pkg}/models/requests.py"),
        (proj / "src" / pkg / "models" / "responses.py",f"src/{pkg}/models/responses.py"),
        (proj / "src" / pkg / "tools" / "__init__.py",  f"src/{pkg}/tools/__init__.py"),
    ]
    for fpath, label in _core:
        if fpath.exists():
            parts.append(f"\n## {label}\n```python\n{fpath.read_text(encoding='utf-8')}\n```")

    # 4. Per-tool files
    for tool in spec.tools:
        tf = proj / "src" / pkg / "tools" / f"{tool.name}.py"
        if tf.exists():
            parts.append(f"\n## src/{pkg}/tools/{tool.name}.py\n```python\n{tf.read_text(encoding='utf-8')}\n```")

    # 5. Services directory (if present)
    svc_dir = proj / "src" / pkg / "services"
    if svc_dir.is_dir():
        for sf in sorted(svc_dir.glob("*.py")):
            content = sf.read_text(encoding="utf-8")
            if sf.name != "__init__.py" or content.strip():
                parts.append(f"\n## src/{pkg}/services/{sf.name}\n```python\n{content}\n```")

    # 6. Test files
    parts.append("\n# TEST FILES")
    for tool in spec.tools:
        tf = proj / "tests" / f"test_{tool.name}.py"
        if tf.exists():
            parts.append(f"\n## tests/test_{tool.name}.py\n```python\n{tf.read_text(encoding='utf-8')}\n```")

    # 7. pyproject.toml
    pyproject = proj / "pyproject.toml"
    if pyproject.exists():
        parts.append(f"\n# CONFIGURATION (pyproject.toml)\n```toml\n{pyproject.read_text(encoding='utf-8')}\n```")

    # 8. README (capped at 8 KB to stay within context budget)
    readme = proj / "README.md"
    if readme.exists():
        content = readme.read_text(encoding="utf-8")
        if len(content) > 8000:
            content = content[:8000] + "\n\n...(truncated)"
        parts.append(f"\n# DOCUMENTATION (README.md)\n\n{content}")

    return "\n".join(parts)


@app.command("ask")
def ask(
    question: str = typer.Argument(..., help="Question about the current MCP server project"),
    project_dir: str = typer.Option(".", "--dir", "-d", help="Path to the project"),
) -> None:
    """Ask Auxi, the project-aware AI assistant, about this MCP server.

    \b
    Auxi can help with:
      Architecture    How is the server structured?
      Tools           How does calculate_invoice work?
      Models          What fields does InvoiceRequest have?
      Navigation      Which file should I modify?
      Evolution       How do I add a new feature?
    """
    _validate_description(question, "Question")

    proj = Path(project_dir).resolve()
    spec = _load_spec(proj)

    console.print()
    console.print(Panel.fit(
        f"[bold cyan]Auxi[/bold cyan] [dim]— project assistant for[/dim] [bold]{spec.server_name}[/bold]\n\n"
        f"[dim]{question}[/dim]",
        border_style="cyan",
    ))
    console.print()

    context = _build_project_context(spec, proj)

    try:
        answer = ask_question(question, context)
    except (RuntimeError, ValueError) as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(code=1)

    console.print(Panel(
        Markdown(answer),
        title="[bold cyan] Auxi [/bold cyan]",
        border_style="cyan",
        padding=(1, 2),
    ))
    console.print()


# ---------------------------------------------------------------------------
# evolve helpers
# ---------------------------------------------------------------------------

def _check_project_consistency(spec: MCPServerSpec, proj: Path) -> list[str]:
    """Return a list of inconsistency descriptions between the spec and files on disk."""
    issues: list[str] = []
    pkg = spec.package_name
    core_files = [
        proj / "src" / pkg / "server.py",
        proj / "src" / pkg / "config.py",
        proj / "src" / pkg / "models" / "requests.py",
        proj / "src" / pkg / "models" / "responses.py",
        proj / "src" / pkg / "tools" / "__init__.py",
    ]
    for f in core_files:
        if not f.exists():
            issues.append(f"Missing core file: {f.relative_to(proj)}")
    for tool in spec.tools:
        tf = proj / "src" / pkg / "tools" / f"{tool.name}.py"
        if not tf.exists():
            issues.append(f"Tool file missing (may have been deleted manually): src/{pkg}/tools/{tool.name}.py")
        testf = proj / "tests" / f"test_{tool.name}.py"
        if not testf.exists():
            issues.append(f"Test file missing: tests/test_{tool.name}.py")
    return issues


def _display_evolution_plan(plan: EvolutionPlan, spec: MCPServerSpec) -> None:
    """Render a Rich-formatted summary and table of the planned evolution."""
    console.print(Panel(
        f"[dim]{plan.summary}[/dim]",
        title="[bold bright_blue] Evolution Summary [/bold bright_blue]",
        border_style="bright_blue",
        padding=(1, 2),
    ))
    console.print()

    plan_table = Table(
        box=box.SIMPLE_HEAD,
        show_header=True,
        header_style="bold white",
        show_lines=True,
        padding=(0, 1),
        expand=True,
    )
    plan_table.add_column("Action",  style="bold",       width=10)
    plan_table.add_column("Item",    style="bold cyan",   min_width=30)
    plan_table.add_column("Detail",  style="dim")

    for tool in plan.tools_to_add:
        params = ", ".join(f"{p.name}: {p.type.value}" for p in tool.parameters) or "none"
        plan_table.add_row(
            "[green]ADD[/green]",
            f"tool: {tool.name}",
            f"{tool.description}\nparams: {params} → {tool.return_type}",
        )
    for name in plan.tools_to_remove:
        plan_table.add_row(
            "[red]REMOVE[/red]",
            f"tool: {name}",
            "tool file + test file deleted",
        )
    for tool in plan.tools_to_update:
        params = ", ".join(f"{p.name}: {p.type.value}" for p in tool.parameters) or "none"
        plan_table.add_row(
            "[yellow]UPDATE[/yellow]",
            f"tool: {tool.name}",
            f"spec + aggregators updated — impl file preserved\nparams: {params} → {tool.return_type}",
        )
    for dep in plan.dependencies_to_add:
        plan_table.add_row(
            "[green]ADD[/green]",
            f"dep: {dep}",
            "pyproject.toml + requirements.txt",
        )
    for dep in plan.dependencies_to_remove:
        plan_table.add_row(
            "[red]REMOVE[/red]",
            f"dep: {dep}",
            "pyproject.toml + requirements.txt",
        )

    console.print(Panel(
        plan_table,
        title="[bold bright_blue] Evolution Plan [/bold bright_blue]",
        border_style="bright_blue",
        padding=(0, 1),
    ))
    console.print()


# ---------------------------------------------------------------------------
# evolve command
# ---------------------------------------------------------------------------

@app.command("evolve")
def evolve(
    requirement: str = typer.Argument(..., help="Plain-English description of the change or new feature"),
    project_dir: str = typer.Option(".", "--dir", "-d", help="Path to the existing project"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation prompt"),
) -> None:
    """Evolve an existing MCP server project based on a new requirement."""

    _validate_description(requirement, "Requirement")

    proj = Path(project_dir).resolve()

    # ── Step 1: Load spec ─────────────────────────────────────────────────────
    spec = _load_spec(proj)

    # ── Step 0b: Assess whether the requirement is specific enough ────────────
    try:
        assessment = assess_evolution_requirement(requirement)
    except RuntimeError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(code=1)

    if not assessment.is_complete:
        console.print()
        console.print(Panel.fit(
            "[bold yellow]The requirement needs a bit more detail[/bold yellow]\n\n"
            f"[dim]To plan a precise evolution of [bold]{spec.server_name}[/bold], "
            "please answer the following questions.[/dim]",
            border_style="yellow",
        ))
        console.print()

        answers: list[str] = []
        for i, question in enumerate(assessment.questions, 1):
            console.print(f"  [bold cyan]{i}.[/bold cyan] {question}")
            answer = typer.prompt("   Your answer", default="").strip()
            answers.append(answer)
            console.print()

        qa_block = "\n".join(
            f"Q: {q}\nA: {a}"
            for q, a in zip(assessment.questions, answers)
            if a
        )
        requirement = f"{requirement}\n\n{qa_block}" if qa_block else requirement
        console.print()

    console.print()
    console.print(Panel.fit(
        f"[bold cyan]Evolving[/bold cyan] [bold]{spec.server_name}[/bold]\n\n"
        f"[dim]{requirement[:200]}{'...' if len(requirement) > 200 else ''}[/dim]",
        border_style="cyan",
    ))
    console.print()

    # ── Step 2: Validate project consistency ───────────────────────────────────
    issues = _check_project_consistency(spec, proj)
    if issues:
        console.print(Panel(
            "\n".join(f"[yellow]![/yellow] {issue}" for issue in issues),
            title="[bold yellow] Project Inconsistencies Detected [/bold yellow]",
            border_style="yellow",
            padding=(1, 2),
        ))
        console.print()
        if not yes:
            proceed = typer.prompt(
                "Inconsistencies found. Continue anyway? (y/N)",
                default="N",
            ).strip().lower()
            if proceed != "y":
                console.print("[yellow]Cancelled.[/yellow]")
                console.print()
                raise typer.Exit(code=0)
        console.print()

    # ── Step 3: Analyze new requirement with Claude ──────────────────────────
    try:
        plan = analyze_evolution(requirement, spec)
    except RuntimeError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(code=1)

    # Nothing to do?
    if not any([
        plan.tools_to_add, plan.tools_to_remove, plan.tools_to_update,
        plan.dependencies_to_add, plan.dependencies_to_remove,
    ]):
        console.print("[yellow]Claude identified no changes needed for this requirement.[/yellow]")
        console.print()
        raise typer.Exit(code=0)

    # Guard: evolution must not remove ALL tools
    tools_after = (
        len(spec.tools)
        - len(plan.tools_to_remove)
        + len(plan.tools_to_add)
    )
    if tools_after < 1:
        console.print(
            "[red]Error:[/red] Evolution plan would leave the project with no tools.\n"
            "  Refine your requirement and try again."
        )
        raise typer.Exit(code=1)

    # ── Step 4: Display plan and confirm ──────────────────────────────────────
    _display_evolution_plan(plan, spec)

    if not yes:
        confirm = typer.prompt(
            "Apply this evolution plan? (Y/n)",
            default="Y",
        ).strip().lower()
        if confirm not in ("y", ""):
            console.print()
            console.print("[yellow]Evolution cancelled. No files were changed.[/yellow]")
            console.print()
            raise typer.Exit(code=0)

    console.print()

    # ── Step 5: Apply changes ─────────────────────────────────────────────────

    # 5a — Remove tools
    for tool_name in plan.tools_to_remove:
        tool_file = proj / "src" / spec.package_name / "tools" / f"{tool_name}.py"
        if tool_file.exists():
            tool_file.unlink()
        test_file = proj / "tests" / f"test_{tool_name}.py"
        if test_file.exists():
            test_file.unlink()
        spec.tools = [t for t in spec.tools if t.name != tool_name]

    # 5b — Update existing tools (spec only; impl file preserved)
    updated_names: list[str] = []
    for updated_tool in plan.tools_to_update:
        idx = next((i for i, t in enumerate(spec.tools) if t.name == updated_tool.name), None)
        if idx is not None:
            spec.tools[idx] = updated_tool
            updated_names.append(updated_tool.name)

    # 5c — Add new tools
    for new_tool in plan.tools_to_add:
        if any(t.name == new_tool.name for t in spec.tools):
            console.print(f"[yellow]Skipping tool [bold]{new_tool.name}[/bold] — already exists.[/yellow]")
            continue
        spec.tools.append(new_tool)
        render_files(spec, proj, [
            "src/package/tools/tool.py.j2",
            "tests/test_tool.py.j2",
        ], tool=new_tool)

    # 5d — Update dependencies
    for dep in plan.dependencies_to_add:
        if dep not in spec.python_dependencies:
            spec.python_dependencies.append(dep)
    for dep in plan.dependencies_to_remove:
        if dep in spec.python_dependencies:
            spec.python_dependencies.remove(dep)

    # 5e — Re-render aggregator files (whenever any tool changed)
    if plan.tools_to_add or plan.tools_to_remove or plan.tools_to_update:
        render_files(spec, proj, [
            "src/package/server.py.j2",
            "src/package/tools/__init__.py.j2",
            "src/package/models/requests.py.j2",
            "src/package/models/responses.py.j2",
        ])

    # 5f — Re-render dependency files if deps changed
    if plan.dependencies_to_add or plan.dependencies_to_remove:
        render_files(spec, proj, [
            "pyproject.toml.j2",
            "requirements.txt.j2",
        ])

    # ── Step 6: Save updated spec ───────────────────────────────────────────────
    _save_spec(spec, proj)

    # ── Success summary ────────────────────────────────────────────────────────
    lines: list[str] = []
    if plan.tools_to_add:
        lines.append(f"[green]+[/green] Added tools:   {', '.join(t.name for t in plan.tools_to_add)}")
    if plan.tools_to_remove:
        lines.append(f"[red]-[/red] Removed tools: {', '.join(plan.tools_to_remove)}")
    if updated_names:
        lines.append(f"[yellow]~[/yellow] Updated tools: {', '.join(updated_names)}")
    if plan.dependencies_to_add:
        lines.append(f"[green]+[/green] Deps added:    {', '.join(plan.dependencies_to_add)}")
    if plan.dependencies_to_remove:
        lines.append(f"[red]-[/red] Deps removed:  {', '.join(plan.dependencies_to_remove)}")
    if updated_names:
        lines.append(
            f"\n[dim]Note: Implementation files for updated tools ({', '.join(updated_names)}) were "
            f"not re-rendered to preserve your business logic. Update them manually if needed.[/dim]"
        )
    lines.append(f"\n[dim]{len(spec.tools)} tool{'s' if len(spec.tools) != 1 else ''} in project · spec saved[/dim]")

    console.print(Panel(
        "\n".join(lines),
        title="[bold green] Evolution Complete [/bold green]",
        border_style="green",
        padding=(1, 2),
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
def doctor(
    project_dir: str = typer.Option(
        ".", "--dir", "-d",
        help="Path to the project to inspect (default: current directory)",
    ),
) -> None:
    """Check environment health and project integrity.

    \b
    Sections:
      Environment   Python, API key, packages, templates, Git
      Project       Spec validity, structure, core files
      Tool Health   Per-tool implementation and registration status
      Tests         Test file coverage per tool
      Documentation README and docs/ completeness
    """

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _score(rows: list[tuple[str, str, str]]) -> int:
        pts = {"pass": 1.0, "warn": 0.5, "fail": 0.0}
        counted = [pts[s] for _, s, _ in rows if s in pts]
        return round(sum(counted) / len(counted) * 100) if counted else 100

    def _score_color(s: int) -> str:
        return "green" if s >= 90 else ("yellow" if s >= 70 else "red")

    def _icon(status: str) -> str:
        return {
            "pass": "[bold green]  ✓ [/bold green]",
            "warn": "[bold yellow]  ⚠ [/bold yellow]",
            "fail": "[bold red]  ✗ [/bold red]",
        }.get(status, "[dim]  - [/dim]")

    def _render_section(title: str, rows: list[tuple[str, str, str]]) -> None:
        t = Table(box=box.SIMPLE_HEAD, show_header=False, padding=(0, 1), expand=True)
        t.add_column("icon",   width=4,      no_wrap=True)
        t.add_column("label",  style="bold", min_width=30)
        t.add_column("detail", style="dim")
        for label, status, detail in rows:
            t.add_row(_icon(status), label, detail)
        console.print(Panel(
            t,
            title=f"[bold bright_blue] {title} [/bold bright_blue]",
            border_style="bright_blue",
            padding=(0, 1),
        ))
        console.print()

    def _safe_read(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def _status_label(score: int) -> str:
        return "Healthy" if score >= 90 else ("Issues Found" if score >= 60 else "Needs Attention")

    def _bar(s: int, width: int = 24) -> str:
        c = _score_color(s)
        filled = round(s / 100 * width)
        return f"[{c}]{'█' * filled}{'░' * (width - filled)}[/{c}]"

    # ── Environment checks ────────────────────────────────────────────────────

    env_rows: list[tuple[str, str, str]] = []
    env_recs: list[tuple[str, str]] = []

    # Python version
    ver = sys.version_info
    ver_str = f"{ver.major}.{ver.minor}.{ver.micro}"
    if ver >= (3, 10):
        env_rows.append(("Python version", "pass", ver_str))
    else:
        env_rows.append(("Python version", "fail", f"{ver_str}  — requires ≥ 3.10"))
        env_recs.append(("Upgrade Python to 3.10 or newer", ""))

    # Virtual environment
    in_venv = bool(
        sys.prefix != sys.base_prefix
        or os.environ.get("VIRTUAL_ENV")
        or os.environ.get("CONDA_DEFAULT_ENV")
    )
    if in_venv:
        venv_name = Path(os.environ.get("VIRTUAL_ENV") or sys.prefix).name
        env_rows.append(("Virtual environment", "pass", venv_name))
    else:
        env_rows.append(("Virtual environment", "warn", "Not detected — consider activating one"))
        env_recs.append(("Activate a virtual environment", "python -m venv .venv"))

    # Anthropic API key
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if api_key and api_key.startswith("sk-ant-"):
        env_rows.append(("Anthropic API key", "pass", "Found (sk-ant-…)"))
    elif api_key:
        env_rows.append(("Anthropic API key", "warn", "Set but prefix looks unexpected"))
        env_recs.append(("Verify ANTHROPIC_API_KEY at console.anthropic.com", ""))
    else:
        env_rows.append(("Anthropic API key", "fail", "Not set — export ANTHROPIC_API_KEY=sk-ant-…"))
        env_recs.append(("Set your Anthropic API key", "export ANTHROPIC_API_KEY=sk-ant-api03-…"))

    # Required packages
    for module, label in _REQUIRED_PACKAGES:
        try:
            mod = importlib.import_module(module)
            version = getattr(mod, "__version__", None)
            if not version:
                try:
                    import importlib.metadata as _imeta
                    version = _imeta.version(module)
                except Exception:
                    version = "installed"
            env_rows.append((label, "pass", f"v{version}"))
        except ImportError:
            env_rows.append((label, "fail", f"Not installed — pip install {module}"))
            env_recs.append((f"Install {label}", f"pip install {module}"))

    # Templates
    templates_dir = Path(__file__).parent / "templates"
    missing_tpl = [t for t in _REQUIRED_TEMPLATES if not (templates_dir / t).exists()]
    if not missing_tpl:
        env_rows.append(("Templates", "pass", f"All {len(_REQUIRED_TEMPLATES)} present"))
    else:
        snippet = ", ".join(missing_tpl[:2]) + ("…" if len(missing_tpl) > 2 else "")
        env_rows.append(("Templates", "fail", f"{len(missing_tpl)} missing: {snippet}"))
        env_recs.append(("Reinstall auxiscaffold — template bundle is corrupted",
                          "pip install --force-reinstall auxiscaffold"))

    # Git
    if shutil.which("git"):
        env_rows.append(("Git", "pass", "Installed"))
    else:
        env_rows.append(("Git", "warn", "Not found on PATH — needed for generated projects"))
        env_recs.append(("Install Git", "https://git-scm.com/"))

    # ── Project checks ────────────────────────────────────────────────────────

    proj_rows: list[tuple[str, str, str]] = []
    tool_rows: list[tuple[str, str, str]] = []
    test_rows: list[tuple[str, str, str]] = []
    doc_rows:  list[tuple[str, str, str]] = []
    proj_recs: list[tuple[str, str]] = []

    proj = Path(project_dir).resolve()
    spec_file = proj / _SPEC_FILE
    spec: MCPServerSpec | None = None

    if spec_file.exists():
        try:
            spec = MCPServerSpec.model_validate_json(spec_file.read_text(encoding="utf-8"))
            n_tools = len(spec.tools)
            proj_rows.append((
                _SPEC_FILE, "pass",
                f"{spec.server_name}  —  {n_tools} tool{'s' if n_tools != 1 else ''}",
            ))
        except Exception as exc:
            proj_rows.append((_SPEC_FILE, "fail", f"Parse error: {exc}"))
            proj_recs.append((f"Fix or regenerate {_SPEC_FILE}", "auxiscaffold new \"…\""))

    if spec is not None:
        pkg = spec.package_name

        # Scaffold version
        if spec.scaffold_version:
            proj_rows.append(("Scaffold version", "pass", spec.scaffold_version))
        else:
            proj_rows.append(("Scaffold version", "warn", "Not recorded in spec"))

        # Required directories
        for rel, label, required in [
            (f"src/{pkg}", "Source package",        True),
            ("tests",      "Tests directory",        True),
            ("docs",       "Documentation (docs/)",  False),
        ]:
            d = proj / Path(rel)
            if d.is_dir():
                proj_rows.append((label, "pass", f"{rel}/"))
            else:
                proj_rows.append((label, "fail" if required else "warn", f"{rel}/ not found"))
                if not required:
                    proj_recs.append(("Regenerate documentation folder", "auxiscaffold generate-readme"))
                else:
                    proj_recs.append((f"Missing {rel}/ — project structure is broken", ""))

        # Core generated files
        for rel, label in [
            (f"src/{pkg}/server.py",                 "Server entry point"),
            (f"src/{pkg}/config.py",                 "Configuration"),
            (f"src/{pkg}/models/requests.py",         "Request models"),
            (f"src/{pkg}/models/responses.py",        "Response models"),
            (f"src/{pkg}/tools/__init__.py",           "Tool registry"),
        ]:
            if (proj / Path(rel)).exists():
                proj_rows.append((label, "pass", rel))
            else:
                proj_rows.append((label, "fail", f"{rel} missing"))
                proj_recs.append((f"Restore missing file: {rel}", ""))

        # ── Tool health ────────────────────────────────────────────────────────

        init_content      = _safe_read(proj / "src" / pkg / "tools" / "__init__.py")
        requests_content  = _safe_read(proj / "src" / pkg / "models" / "requests.py")
        responses_content = _safe_read(proj / "src" / pkg / "models" / "responses.py")

        # Duplicate names in spec
        seen_names: set[str] = set()
        for t in spec.tools:
            if t.name in seen_names:
                tool_rows.append(("Duplicate name", "fail",
                                   f"{t.name!r} appears more than once in spec"))
                proj_recs.append((f"Remove duplicate {t.name!r} from the spec", ""))
            seen_names.add(t.name)

        for tool in spec.tools:
            tf = proj / "src" / pkg / "tools" / f"{tool.name}.py"

            if not tf.exists():
                tool_rows.append((tool.name, "fail", "Tool file missing"))
                proj_recs.append((f"Re-create tool file for {tool.name}",
                                   f"auxiscaffold add-tool {tool.name}"))
                continue

            content    = _safe_read(tf)
            is_stub    = "raise NotImplementedError" in content or "# TODO: Implement" in content
            registered = tool.name in init_content
            tool_class = "".join(w.title() for w in tool.name.split("_"))
            has_req    = f"{tool_class}Request"  in requests_content
            has_resp   = f"{tool_class}Response" in responses_content

            sub_issues: list[str] = []
            if not registered:
                sub_issues.append("not in tool registry")
            if not has_req:
                sub_issues.append("request model missing")
            if not has_resp:
                sub_issues.append("response model missing")

            if sub_issues:
                detail = ("Scaffold + " if is_stub else "") + "; ".join(sub_issues)
                tool_rows.append((tool.name, "fail", detail))
                proj_recs.append((f"Regenerate aggregator files for {tool.name}", ""))
            elif is_stub:
                tool_rows.append((tool.name, "warn",
                                   "Scaffold only — business logic not yet written"))
                proj_recs.append((f"Implement {tool.name}",
                                   f"auxiscaffold add-tool {tool.name}"))
            else:
                tool_rows.append((tool.name, "pass", "Implemented"))

        # ── Tests ──────────────────────────────────────────────────────────────

        fixtures_dir = proj / "tests" / "fixtures"
        test_rows.append((
            "tests/fixtures/",
            "pass" if fixtures_dir.is_dir() else "warn",
            "Present" if fixtures_dir.is_dir() else "Directory not found",
        ))

        for tool in spec.tools:
            tf = proj / "tests" / f"test_{tool.name}.py"
            if not tf.exists():
                test_rows.append((f"test_{tool.name}.py", "fail", "Missing"))
                proj_recs.append((f"Add test file for {tool.name}",
                                   f"auxiscaffold add-tool {tool.name}"))
            else:
                content = _safe_read(tf)
                only_guard = (
                    content.count("def test_") == 1
                    and "raises_not_implemented" in content
                )
                if only_guard:
                    test_rows.append((f"test_{tool.name}.py", "warn",
                                       "Only scaffold guard — no real tests yet"))
                    proj_recs.append((f"Add real tests for {tool.name}", ""))
                else:
                    test_rows.append((f"test_{tool.name}.py", "pass", "Present"))

        # ── Documentation ──────────────────────────────────────────────────────

        readme = proj / "README.md"
        if readme.exists():
            readme_content = _safe_read(readme)
            unlisted = [t.name for t in spec.tools if t.name not in readme_content]
            if unlisted:
                doc_rows.append(("README.md", "warn",
                                   f"Does not mention: {', '.join(unlisted)}"))
                proj_recs.append(("Regenerate README to include all tools",
                                   "auxiscaffold generate-readme"))
            else:
                doc_rows.append(("README.md", "pass", "Present — all tools referenced"))
        else:
            doc_rows.append(("README.md", "fail", "Missing"))
            proj_recs.append(("Generate README", "auxiscaffold generate-readme"))

        docs_dir = proj / "docs"
        needs_doc_regen = False
        for doc_name, label in [
            ("api.md",          "docs/api.md"),
            ("architecture.md", "docs/architecture.md"),
            ("tools.md",        "docs/tools.md"),
        ]:
            exists = (docs_dir / doc_name).exists()
            doc_rows.append((label, "pass" if exists else "warn",
                              "Present" if exists else "Not found"))
            if not exists:
                needs_doc_regen = True
        if needs_doc_regen:
            proj_recs.append(("Regenerate docs folder", "auxiscaffold generate-readme"))

    # ── Render ────────────────────────────────────────────────────────────────

    console.print()
    console.print(Panel.fit(
        f"[bold bright_blue]AuxiScaffold Doctor[/bold bright_blue]  [dim]v{_SCAFFOLD_VERSION}[/dim]",
        border_style="bright_blue",
    ))
    console.print()

    _render_section("Environment", env_rows)

    if spec is not None:
        _render_section("Project", proj_rows)
        _render_section(
            f"Tool Health  ({len(spec.tools)} tool{'s' if len(spec.tools) != 1 else ''})",
            tool_rows,
        )
        _render_section("Tests", test_rows)
        _render_section("Documentation", doc_rows)
    elif spec_file.exists():
        _render_section("Project", proj_rows)   # show parse error
    else:
        console.print(Panel.fit(
            f"[dim]No [bold]{_SPEC_FILE}[/bold] found in [bold]{proj}[/bold]\n\n"
            "Project health checks skipped.\n"
            "Run from inside a generated project, or pass [bold]--dir <path>[/bold].[/dim]",
            title="[dim] Project [/dim]",
            border_style="dim",
        ))
        console.print()

    # ── Health Score ──────────────────────────────────────────────────────────

    env_score = _score(env_rows)
    proj_score: int | None = None
    if spec is not None:
        proj_score = _score(proj_rows + tool_rows + test_rows + doc_rows)
    overall = round((env_score + proj_score) / 2) if proj_score is not None else env_score

    score_table = Table(box=box.SIMPLE_HEAD, show_header=False, padding=(0, 2), expand=False)
    score_table.add_column("category", style="bold",                 min_width=16)
    score_table.add_column("bar",                                     min_width=26)
    score_table.add_column("score",    style="bold", justify="right", min_width=8)

    score_table.add_row(
        "Environment",
        _bar(env_score),
        f"[{_score_color(env_score)}]{env_score}/100[/{_score_color(env_score)}]",
    )
    if proj_score is not None:
        score_table.add_row(
            "Project",
            _bar(proj_score),
            f"[{_score_color(proj_score)}]{proj_score}/100[/{_score_color(proj_score)}]",
        )
        score_table.add_row("", "", "")
    score_table.add_row(
        "[bold]Overall Score[/bold]",
        _bar(overall),
        f"[bold {_score_color(overall)}]{overall}/100[/bold {_score_color(overall)}]",
    )

    console.print(Panel(
        score_table,
        title="[bold bright_blue] Health Score [/bold bright_blue]",
        border_style="bright_blue",
        padding=(0, 1),
    ))
    console.print()

    # ── Summary ───────────────────────────────────────────────────────────────

    all_rows = env_rows + (proj_rows + tool_rows + test_rows + doc_rows
                           if spec is not None else [])
    n_fail = sum(1 for _, s, _ in all_rows if s == "fail")
    n_warn = sum(1 for _, s, _ in all_rows if s == "warn")

    summary_lines = [
        f"  Environment:    [{_score_color(env_score)}]{_status_label(env_score)}[/{_score_color(env_score)}]",
    ]
    if proj_score is not None:
        summary_lines.append(
            f"  Project:        [{_score_color(proj_score)}]{_status_label(proj_score)}[/{_score_color(proj_score)}]"
        )
    summary_lines += [
        f"  Errors:         [{'red' if n_fail else 'green'}]{n_fail}[/{'red' if n_fail else 'green'}]",
        f"  Warnings:       [{'yellow' if n_warn else 'green'}]{n_warn}[/{'yellow' if n_warn else 'green'}]",
    ]

    console.print(Panel(
        "\n".join(summary_lines),
        title="[bold bright_blue] Summary [/bold bright_blue]",
        border_style="bright_blue",
        padding=(1, 2),
    ))
    console.print()

    # ── Recommendations ───────────────────────────────────────────────────────

    # Deduplicate by description text, preserving order
    all_recs: list[tuple[str, str]] = list({r[0]: r for r in (env_recs + proj_recs)}.values())
    if all_recs:
        rec_lines: list[str] = []
        for i, (text, cmd) in enumerate(all_recs[:8], 1):
            rec_lines.append(f"  [bold green]{i}.[/bold green] {text}")
            if cmd:
                rec_lines.append(f"     [dim]→[/dim] [bold cyan]{cmd}[/bold cyan]")
        console.print(Panel(
            "\n".join(rec_lines),
            title="[bold bright_blue] Recommendations [/bold bright_blue]",
            border_style="bright_blue",
            padding=(1, 1),
        ))
        console.print()

    # ── Final status line ─────────────────────────────────────────────────────

    if n_fail == 0 and n_warn == 0:
        console.print("[bold green]  ✓  All checks passed — everything looks great![/bold green]")
    elif n_fail == 0:
        console.print(
            f"[bold yellow]  ⚠  {n_warn} warning{'s' if n_warn != 1 else ''}"
            " — review the recommendations above.[/bold yellow]"
        )
    else:
        console.print(
            f"[bold red]  ✗  {n_fail} error{'s' if n_fail != 1 else ''},"
            f" {n_warn} warning{'s' if n_warn != 1 else ''}"
            " — fix the issues above before continuing.[/bold red]"
        )
    console.print()

