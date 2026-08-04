"""
AuxiScaffold — interactive demo script.

Demonstrates the core models and spec pipeline with synthetic data.
No API key required — runs entirely in-process.

Run with:
    python demo/demo.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

# Ensure the project root is on sys.path when the script is run directly
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.models.spec import (
    MCPParameterSpec,
    MCPServerSpec,
    MCPToolSpec,
    ParameterType,
)


# ── Helpers ──────────────────────────────────────────────────────────

def _header(title: str) -> None:
    print()
    print("=" * 60)
    print(f"  {title}")
    print("=" * 60)


def _section(title: str) -> None:
    print()
    print(f"── {title} " + "─" * max(0, 55 - len(title)))


# ── Demo steps ───────────────────────────────────────────────────────

def demo_version() -> None:
    _header("1. auxiscaffold --version")
    result = subprocess.run(
        [sys.executable, "-m", "src.cli", "--version"],
        capture_output=True, text=True,
    )
    output = result.stdout.strip() or result.stderr.strip()
    print(f"  $ auxiscaffold --version")
    print(f"  {output}")


def demo_spec_creation() -> None:
    _header("2. Create MCPServerSpec (synthetic data)")

    spec = MCPServerSpec(
        server_name="Finance Reconciliation Server",
        domain="finance reconciliation",
        description=(
            "Matches bank statement transactions with internal GL records, "
            "reconciles general ledger balances, and generates audit-ready reports."
        ),
        tools=[
            MCPToolSpec(
                name="match_bank_transactions",
                description="Match bank statement entries against GL records.",
                parameters=[
                    MCPParameterSpec(
                        name="statement_date",
                        type=ParameterType.STR,
                        description="Date of the bank statement (YYYY-MM-DD)",
                    ),
                    MCPParameterSpec(
                        name="transactions",
                        type=ParameterType.LIST,
                        description="List of bank transaction dicts",
                    ),
                    MCPParameterSpec(
                        name="tolerance",
                        type=ParameterType.FLOAT,
                        description="Variance tolerance for fuzzy matching",
                        required=False,
                        default=0.01,
                    ),
                ],
                return_type="dict",
                return_description="Matched and unmatched transaction entries",
            ),
            MCPToolSpec(
                name="reconcile_gl_to_subledger",
                description="Reconcile general ledger balances against subledger totals.",
                parameters=[
                    MCPParameterSpec(
                        name="gl_entries",
                        type=ParameterType.LIST,
                        description="List of GL entry dicts",
                    ),
                    MCPParameterSpec(
                        name="subledger_entries",
                        type=ParameterType.LIST,
                        description="List of subledger entry dicts",
                    ),
                    MCPParameterSpec(
                        name="period",
                        type=ParameterType.STR,
                        description="Accounting period (e.g. 2024-Q1)",
                    ),
                ],
                return_type="dict",
                return_description="Reconciliation summary with variances",
            ),
            MCPToolSpec(
                name="generate_reconciliation_report",
                description="Generate an audit-ready reconciliation report.",
                parameters=[
                    MCPParameterSpec(
                        name="reconciliation_id",
                        type=ParameterType.STR,
                        description="Unique reconciliation run identifier",
                    ),
                    MCPParameterSpec(
                        name="include_exceptions",
                        type=ParameterType.BOOL,
                        description="Include unmatched exception entries in output",
                        required=False,
                        default=True,
                    ),
                ],
                return_type="dict",
                return_description="Structured report with summary and exception list",
            ),
        ],
        author="AuxiLabs Demo",
        version="0.1.0",
    )

    _section("Server")
    print(f"  name    : {spec.server_name}")
    print(f"  package : {spec.package_name}")
    print(f"  domain  : {spec.domain}")
    print(f"  version : {spec.version}")
    print(f"  tools   : {len(spec.tools)}")

    _section("Tools & Parameters")
    for tool in spec.tools:
        req  = [p.name for p in tool.required_params]
        opt  = [p.name for p in tool.optional_params]
        print(f"\n  {tool.name}")
        print(f"    {tool.description}")
        if req:
            print(f"    required : {', '.join(req)}")
        if opt:
            print(f"    optional : {', '.join(opt)}")

    _section("Template context (truncated)")
    ctx = spec.to_template_context()
    preview = {k: v for k, v in ctx.items() if k != "tools"}
    print(json.dumps(preview, indent=4, default=str))

    return spec


def demo_json_round_trip(spec: MCPServerSpec) -> None:
    _header("3. JSON serialisation round-trip")
    raw = spec.model_dump_json(indent=2)
    restored = MCPServerSpec.model_validate_json(raw)
    assert restored.server_name == spec.server_name
    assert len(restored.tools) == len(spec.tools)
    print(f"  Serialised {len(raw):,} bytes  →  restored {len(spec.tools)} tools  ✓")


def demo_name_normalisation() -> None:
    _header("4. Name normalisation examples")
    from src.models.spec import _to_snake
    examples = [
        "Finance Reconciliation Server",
        "Match & Validate Bank Transactions",
        "generate-PDF-report",
        "  duplicate  invoice  detector  ",
    ]
    for raw in examples:
        print(f"  {raw!r:45s} →  {_to_snake(raw)!r}")


# ── Entry point ──────────────────────────────────────────────────────

def main() -> None:
    print()
    print("╔══════════════════════════════════════════════════════════╗")
    print("║           AuxiScaffold  —  Core Pipeline Demo            ║")
    print("║       No API key required · Runs entirely in-process     ║")
    print("╚══════════════════════════════════════════════════════════╝")

    demo_version()
    spec = demo_spec_creation()
    demo_json_round_trip(spec)
    demo_name_normalisation()

    print()
    print("=" * 60)
    print("  Demo complete — all steps passed.")
    print("=" * 60)
    print()
    print("  To scaffold a real project:")
    print('  $ auxiscaffold new "your server description"')
    print()


if __name__ == "__main__":
    main()

