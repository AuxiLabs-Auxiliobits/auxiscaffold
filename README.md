# AuxiScaffold

> Generate production-ready [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server scaffolds from a plain-English description — in under 90 seconds.

```bash
pip install auxiscaffold
auxiscaffold new "finance reconciliation server with bank statement matcher and GL reconciler"
```

---

## Executive Summary

**AuxiScaffold** is a developer CLI tool — think `create-react-app`, but for MCP servers.

You describe what your server should do in plain English. AuxiScaffold analyses the description with Claude AI, extracts a structured set of tools, and renders a fully working, production-ready Python project from versioned Jinja2 templates — deterministic, consistent, and ready to run.

It eliminates all the repetitive boilerplate that every MCP server project starts with: server setup, tool registration, Pydantic models, tests, documentation, CI pipelines, and configuration. Developers skip straight to writing business logic.

---

## Problem Statement

Building an MCP server from scratch today means writing the same boilerplate every single time:

| What needs to exist | Who currently writes it |
|---|---|
| Server entry point + FastMCP wiring | You |
| Tool registration + parameter schemas | You |
| Pydantic request / response models | You |
| Per-tool test stubs | You |
| Dockerfile + docker-compose | You |
| GitHub Actions CI pipeline | You |
| Architecture & API docs | You |
| `.env` config, `.gitignore` | You |

Every new MCP project starts with hours of this scaffolding before a single line of domain logic is written. There is no standard layout, no consistency between projects, and no tooling to evolve the project after initial creation (add a tool, rename a tool, regenerate docs).

---

## Solution

AuxiScaffold solves this with a pipeline that keeps the LLM away from code generation:

```
Plain-English description
         │
         ▼
  Domain Analyzer (Claude)        ← Structured extraction via tool_use, never free-form code
         │
         ▼
  MCPServerSpec (Pydantic)         ← Validates tool names, parameter types, return types
         │
         ▼
  Template Engine (Jinja2)         ← Deterministic rendering with StrictUndefined
         │
         ▼
  Generated project on disk        ← src-layout, per-tool files, CI, docs, tests
```

The LLM **never writes code**. It only fills in a structured JSON schema. All source files come from versioned Jinja2 templates bundled with the package — predictable, reviewable, and upgradeable.

---

## Features

| Feature | Description |
|---|---|
| **Domain Analyzer** | Extracts tools, parameters, and return types from plain English using Claude `tool_use` |
| **Scaffold Generator** | Renders a complete `src/`-layout MCP server project — 29 files — from a single command |
| **Tool Stub Generator** | Adds a new tool to an existing project (`add-tool`), updating all aggregator files |
| **Rename Tool** | Renames a tool across all files — source, tests, models, imports — with `rename-tool` |
| **README Generator** | Regenerates the project README from the saved spec after any change |
| **Input Validation** | Rejects empty or symbol-only descriptions before calling the API |
| **Duplicate Prevention** | Prevents duplicate tool names in `add-tool` and `rename-tool` |
| **Doctor** | Health check — Python version, API key, packages, bundled templates |
| **Run Shortcuts** | `task dev`, `task run`, `task test` — like `npm run dev` — in every generated project |

---

## Requirements

- **Python 3.10+** — check with `python --version`
- **An [Anthropic API key](https://console.anthropic.com/)** — Claude powers the domain analysis

---

## Complete Setup Guide (Step by Step)

Follow every step in order. By the end you will have a running MCP server visible in the MCP Inspector.

---

### Step 1 — Open a terminal and navigate to your working folder

```cmd
# Windows — open Command Prompt (cmd) or PowerShell
cd C:\Users\YourName\Projects
```

Pick any folder where you want the generated project to be created.

---

### Step 2 — Install AuxiScaffold

```bash
# Latest preview (Test PyPI)
pip install -i https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ auxiscaffold
```

> **If `auxiscaffold` is not recognised after install**, Python's user scripts folder is not on your PATH.
> Run the following to find the correct path, then add it to your system environment variables:
>
> ```cmd
> python -c "import sysconfig; print(sysconfig.get_path('scripts'))"
> ```
>
> Take the output (e.g. `C:\Users\YourName\AppData\Roaming\Python\Python312\Scripts`),
> and add that full path to your `PATH` environment variable. Then reopen the terminal.

---

### Step 3 — Set your Anthropic API key

```cmd
# Windows (Command Prompt)
set ANTHROPIC_API_KEY=sk-ant-api03-your-key-here

# Windows (PowerShell)
$env:ANTHROPIC_API_KEY="sk-ant-api03-your-key-here"

# macOS / Linux
export ANTHROPIC_API_KEY=sk-ant-api03-your-key-here
```

Get a key at [console.anthropic.com](https://console.anthropic.com/).

---

### Step 4 — Run the health check

```bash
auxiscaffold doctor
```

This verifies:
- Python version ≥ 3.10
- `ANTHROPIC_API_KEY` is set
- All required packages are installed
- All bundled templates are present

**If doctor passes → move to Step 5.**
If it reports a missing PATH issue, see the note in Step 2.

---

### Step 5 — Create your MCP server project

```bash
auxiscaffold new "A finance reconciliation MCP server that matches bank statement transactions with internal records, reconciles general ledger balances against subledgers, validates intercompany transactions between entities, identifies discrepancies and unmatched entries, calculates variances, and generates audit-ready reconciliation reports with detailed exception summaries."
```

AuxiScaffold will:
1. Send your description to Claude to extract tool names, parameters, and return types
2. Validate the spec with Pydantic
3. Render all project files to disk

The generated folder structure looks like this:

```
finance_reconciliation_server/
├── src/
│   └── finance_reconciliation_server/
│       ├── __init__.py
│       ├── server.py              # FastMCP entry point
│       ├── config.py              # Env-based config (reads .env)
│       ├── tools/
│       │   ├── __init__.py
│       │   ├── match_bank_transactions.py
│       │   ├── reconcile_gl_to_subledger.py
│       │   ├── validate_intercompany_transactions.py
│       │   └── generate_reconciliation_report.py
│       ├── models/
│       │   ├── requests.py        # Pydantic input models per tool
│       │   └── responses.py       # Pydantic output models per tool
│       ├── services/              # Business logic layer
│       └── utils/                 # Shared helpers
├── tests/
│   ├── test_match_bank_transactions.py
│   ├── test_reconcile_gl_to_subledger.py
│   └── fixtures/
├── docs/
│   ├── architecture.md
│   ├── tools.md
│   └── api.md
├── examples/
├── .github/workflows/ci.yml
├── pyproject.toml
├── Makefile
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── CHANGELOG.md
└── .env.example
```

You can open this folder in **Visual Studio Code** (`code finance_reconciliation_server`) to browse and edit the structure.

---

### Step 6 — Add more tools (optional)

Add a new tool to the existing project at any time:

```bash
auxiscaffold add-tool "validate duplicate invoices" --dir finance_reconciliation_server
```

This creates the per-tool file, test file, and updates `server.py`, `tools/__init__.py`, `models/requests.py`, and `models/responses.py` automatically.

---

### Step 7 — Rename a tool (optional)

```bash
auxiscaffold rename-tool validate_duplicate_invoice validate_payments --dir finance_reconciliation_server
```

Renames the tool file, test file, and all imports across the project. Special characters are auto-sanitised to `snake_case`.

---

### Step 8 — Regenerate the README (optional)

After adding or renaming tools, regenerate the project's own README:

```bash
auxiscaffold generate-readme --dir finance_reconciliation_server
```

---

### Step 9 — Explore all commands

```bash
auxiscaffold --help
auxiscaffold new --help
auxiscaffold add-tool --help
```

---

### Step 10 — Set up the generated project

Navigate into the generated project folder and create a virtual environment:

```bash
cd finance_reconciliation_server

# Windows
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"

# macOS / Linux
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

> `.[dev]` installs the project itself plus pytest and taskipy (for the run shortcuts).

---

### Step 11 — Run the MCP server and open the Inspector

The MCP Inspector is a browser UI where you can visualise all your tools, call them with test inputs, and see the responses — without needing Claude Desktop.

**Option A — task shortcuts (recommended, like `npm run dev`)**

```bash
task dev     # starts server + opens MCP Inspector in browser
task run     # starts server only (no browser, for Claude Desktop)
task test    # runs all pytest tests
```

**Option B — Makefile (macOS / Linux)**

```bash
make dev
make run
make test
```

**Option C — full command (Windows/Mac/Linux)**

```bash
# Replace the path with your actual package name
.venv\Scripts\mcp dev "src/finance_reconciliation_server/server.py"   # Windows
.venv/bin/mcp dev "src/finance_reconciliation_server/server.py"        # macOS/Linux
```

> **Important on Windows:** use forward slashes (`/`) in the path, not backslashes.

The MCP Inspector opens at `http://localhost:5173`. You will see every tool listed with its input schema. Click a tool, fill in test values, and call it — live.

---

### Step 12 — Connect to Claude Desktop (optional)

To use your MCP server tools directly inside Claude Desktop, add it to the config file.

**Config file location:**
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`

```json
{
  "mcpServers": {
    "finance_reconciliation_server": {
      "command": "C:\\path\\to\\finance_reconciliation_server\\.venv\\Scripts\\python.exe",
      "args": ["-m", "finance_reconciliation_server.server"],
      "cwd": "C:\\path\\to\\finance_reconciliation_server"
    }
  }
}
```

Restart Claude Desktop — your tools will appear in the tool list automatically.

---

## Commands Reference

| Command | Description |
|---|---|
| `auxiscaffold new DESCRIPTION` | Create a new MCP server project from a description |
| `auxiscaffold add-tool DESCRIPTION` | Add a tool to an existing project |
| `auxiscaffold rename-tool OLD NEW` | Rename a tool across all project files |
| `auxiscaffold generate-readme` | Regenerate the project README from saved spec |
| `auxiscaffold doctor` | Check environment health |

### `new`

```bash
auxiscaffold new "invoice processing server with pdf extractor and line item parser"
auxiscaffold new "my server" --output-dir ./my_project
auxiscaffold new "my server" --overwrite        # replace existing directory
```

| Option | Default | Description |
|---|---|---|
| `--output-dir / -o` | server name | Output directory |
| `--overwrite` | `false` | Replace existing directory |

### `add-tool`

```bash
auxiscaffold add-tool "validate duplicate invoices" --dir finance_reconciliation_server
```

| Option | Default | Description |
|---|---|---|
| `--dir / -d` | `.` | Path to existing project |

### `rename-tool`

```bash
auxiscaffold rename-tool old_name new_name --dir finance_reconciliation_server
```

| Option | Default | Description |
|---|---|---|
| `--dir / -d` | `.` | Path to existing project |

### `generate-readme`

```bash
auxiscaffold generate-readme --dir finance_reconciliation_server
```

### `doctor`

```bash
auxiscaffold doctor
```

Checks Python ≥ 3.10, `ANTHROPIC_API_KEY`, all required packages, and all bundled templates.

---

## Run Shortcuts (in generated projects)

Every project generated by AuxiScaffold includes `taskipy` and a `Makefile` so you can run common actions with short commands — just like `npm run dev`.

| Command | What it does |
|---|---|
| `task dev` | Start server + open MCP Inspector in browser |
| `task run` | Start server only (no Inspector, for production / Claude Desktop) |
| `task test` | Run pytest |
| `task lint` | Quick syntax check |
| `make dev` | Same as `task dev` (Linux/macOS) |
| `make run` | Same as `task run` (Linux/macOS) |

> **`mcp dev` vs `mcp run`**
> - `mcp dev` — server + MCP Inspector browser UI. Use this during development to test tools.
> - `mcp run` — server only, no browser. Use this when Claude Desktop connects to it.

---

## Development (contributing to AuxiScaffold itself)

```bash
git clone https://github.com/auxiliobits/auxiscaffold
cd auxiscaffold

python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"     # Windows
# source .venv/bin/activate && pip install -e ".[dev]"   # macOS/Linux

auxiscaffold doctor    # verify everything is set up
```

---

## License

MIT — © Auxiliobits

