"""
Core unit tests for AuxiScaffold.

No API key required — all tests use synthetic in-process data.
"""
import pytest
from src.models.spec import (
    MCPServerSpec,
    MCPToolSpec,
    MCPParameterSpec,
    ParameterType,
    _to_snake,
)


# ---------------------------------------------------------------------------
# 1. _to_snake — name normalisation helper
# ---------------------------------------------------------------------------

class TestToSnake:
    def test_plain_words(self):
        assert _to_snake("match bank transactions") == "match_bank_transactions"

    def test_already_snake(self):
        assert _to_snake("reconcile_gl") == "reconcile_gl"

    def test_mixed_case(self):
        assert _to_snake("GeneratePDF") == "generatepdf"

    def test_special_characters(self):
        assert _to_snake("validate & submit!") == "validate_submit"

    def test_extra_spaces_and_dashes(self):
        assert _to_snake("  match--transactions  ") == "match_transactions"

    def test_empty_string_returns_unnamed(self):
        assert _to_snake("") == "unnamed"


# ---------------------------------------------------------------------------
# 2. MCPParameterSpec — parameter model
# ---------------------------------------------------------------------------

class TestMCPParameterSpec:
    def test_happy_path(self):
        p = MCPParameterSpec(
            name="transaction_id",
            type=ParameterType.STR,
            description="Unique transaction identifier",
        )
        assert p.name == "transaction_id"
        assert p.required is True

    def test_name_is_normalised(self):
        p = MCPParameterSpec(
            name="Transaction ID",
            type=ParameterType.STR,
            description="ID field",
        )
        assert p.name == "transaction_id"

    def test_optional_parameter(self):
        p = MCPParameterSpec(
            name="tolerance",
            type=ParameterType.FLOAT,
            description="Variance tolerance",
            required=False,
            default=0.01,
        )
        assert p.required is False
        assert p.default == 0.01

    def test_all_types_accepted(self):
        for pt in ParameterType:
            p = MCPParameterSpec(name="field", type=pt, description="test")
            assert p.type == pt


# ---------------------------------------------------------------------------
# 3. MCPToolSpec — tool model
# ---------------------------------------------------------------------------

class TestMCPToolSpec:
    def _make_tool(self):
        return MCPToolSpec(
            name="match_bank_transactions",
            description="Match bank statement entries against GL records.",
            parameters=[
                MCPParameterSpec(name="statement_date", type=ParameterType.STR,
                                 description="Date of the bank statement"),
                MCPParameterSpec(name="tolerance", type=ParameterType.FLOAT,
                                 description="Variance tolerance",
                                 required=False, default=0.01),
            ],
            return_type="dict",
            return_description="Matched and unmatched transaction entries",
        )

    def test_tool_creation(self):
        t = self._make_tool()
        assert t.name == "match_bank_transactions"
        assert len(t.parameters) == 2

    def test_name_normalised_from_spaces(self):
        t = MCPToolSpec(
            name="Match Bank Transactions",
            description="Match transactions.",
        )
        assert t.name == "match_bank_transactions"

    def test_required_params(self):
        t = self._make_tool()
        assert len(t.required_params) == 1
        assert t.required_params[0].name == "statement_date"

    def test_optional_params(self):
        t = self._make_tool()
        assert len(t.optional_params) == 1
        assert t.optional_params[0].name == "tolerance"


# ---------------------------------------------------------------------------
# 4. MCPServerSpec — top-level spec model
# ---------------------------------------------------------------------------

class TestMCPServerSpec:
    def _make_spec(self):
        return MCPServerSpec(
            server_name="finance_reconciliation_server",
            domain="finance reconciliation",
            description="Reconciles bank statements against general ledger records.",
            tools=[
                MCPToolSpec(
                    name="match_bank_transactions",
                    description="Match bank entries against GL.",
                    parameters=[
                        MCPParameterSpec(name="date", type=ParameterType.STR,
                                         description="Statement date"),
                    ],
                ),
                MCPToolSpec(
                    name="generate_reconciliation_report",
                    description="Generate an audit-ready report.",
                ),
            ],
        )

    def test_spec_creation(self):
        spec = self._make_spec()
        assert spec.server_name == "finance_reconciliation_server"
        assert len(spec.tools) == 2

    def test_package_name_derived_from_server_name(self):
        spec = self._make_spec()
        assert spec.package_name == "finance_reconciliation_server"

    def test_package_name_explicit_override(self):
        spec = MCPServerSpec(
            server_name="finance_reconciliation_server",
            package_name="fin_recon",
            domain="finance",
            description="Finance server.",
        )
        assert spec.package_name == "fin_recon"

    def test_server_name_normalised(self):
        spec = MCPServerSpec(
            server_name="Finance Reconciliation Server",
            domain="finance",
            description="Test.",
        )
        assert spec.server_name == "finance_reconciliation_server"

    def test_template_context_keys(self):
        spec = self._make_spec()
        ctx = spec.to_template_context()
        for key in ("server_name", "package_name", "domain",
                    "description", "tools", "author", "version", "year"):
            assert key in ctx, f"Missing key: {key}"

    def test_template_context_tools_serialised(self):
        spec = self._make_spec()
        ctx = spec.to_template_context()
        assert isinstance(ctx["tools"], list)
        assert ctx["tools"][0]["name"] == "match_bank_transactions"

    def test_empty_tools_allowed(self):
        spec = MCPServerSpec(
            server_name="empty_server",
            domain="test",
            description="Server with no tools yet.",
        )
        assert spec.tools == []

    def test_python_dependencies_default_empty(self):
        spec = self._make_spec()
        assert spec.python_dependencies == []
