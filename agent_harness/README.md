# 🧪 AI Agents Farm — Agent Test Harness & Mock Simulator

An isolated, 0-cost, deterministic testing architecture designed specifically for AI Agents Farm.
Allows engineers and AI coding assistants (Antigravity, Claude Code, Cursor) to run complex agent usecases offline, verify tool contracts, simulate failures (429, 503, timeouts), and import real production runs without touching live databases or external APIs.

---

## ⚡ Quick Start

### 1. Run all usecases (CLI)
```bash
./farm harness run
```
Runs all fixtures in `agent_harness/fixtures/` in completely ephemeral sandboxes (~100ms total).

### 2. Run with error simulation (simulate 503 / network downtime)
```bash
./farm harness run --conn error
```

### 3. Run with Live DeepSeek AI (connectors remain 100% mocked)
```bash
./farm harness run --ai deepseek --deepseek-key "sk-..."
```
*(Or set `export DEEPSEEK_API_KEY="sk-..."`)*

### 4. Open Interactive Web Dashboard
```bash
./farm harness ui
# Or specify custom port
./farm harness ui --port 8008
```
Open **http://127.0.0.1:8008** in your browser.

---

## 📥 Downloading Real UseCases from Production DB

Extract any historical or failed run from your local read-only snapshot or VPS:
```bash
# Capture run #323 and automatically generate a fixture with assertions
./farm harness capture 323
```
This writes `agent_harness/fixtures/run_323_<agent>.json` containing the exact task, model tool calls, and verified contracts.

You can also import runs directly from the web UI by clicking **📥 Import from DB**.

---

## 🏗️ Architecture & Isolation Guarantees

```
┌────────────────────────────────────────────────────────────────────────┐
│                        Ephemeral Test Sandbox                          │
│                                                                        │
│   ┌──────────────┐          ┌────────────────┐         ┌───────────┐   │
│   │   Mock AI    │ ───────> │  agent.run()   │ ──────> │   Mock    │   │
│   │ 0-Cost / LLM │          │  (Real Logic)  │         │Connectors │   │
│   └──────────────┘          └────────────────┘         └───────────┘   │
│                                     │                                  │
│                                     ▼                                  │
│                          ┌──────────────────────┐                      │
│                          │ actions / pre-valid  │                      │
│                          │     Auto-Split       │                      │
│                          │   task_memory.db     │                      │
│                          └──────────────────────┘                      │
└────────────────────────────────────────────────────────────────────────┘
```

1. **Zero Database Pollution**:
   - Every run creates a temporary `BUILDER_DATA_DIR` in a fresh RAM/temp directory.
   - Core modules reset `_conn` and `_ready` flags so DDL executes in isolation.
   - Live `builder.db` and production databases are NEVER written to or locked.
2. **Always-Mocked Connectors**:
   - `MockConnectorHarness` intercepts outward calls (`th_publish`, `ig_post`, `tg_post`, `email_send`, `fb_post`).
   - Outward tools return realistic fixture IDs and verify schemas.
   - Configurable modes: `HAPPY` (success), `ERROR` (simulated failure), or custom responses.
3. **Dual AI Execution Modes**:
   - **Mode A (Mocked AI)**: 0 tokens, deterministic, replays recorded model decisions.
   - **Mode B (DeepSeek Live AI)**: Sends live prompt to DeepSeek API to test real prompt-to-tool behavior while connectors remain mocked.
4. **Automated Assertion Verification**:
   - `no_crash`: Runtime executed without unhandled exceptions.
   - `tool_called` / `tool_not_called` / `tool_call_count`: Verifies tool dispatch.
   - `arg_max_length`: Enforces character limits (e.g. Threads <= 500 chars).
   - `action_created` & `action_status`: Tests draft creation and ✅ confirm lifecycle.
   - `task_memory_exists`: Verifies shared long-term task persistence.
   - 🧠 team brain (`brain_setup.py`): `board_item` (notes, memos, tickets, plans on the board), `prompt_contains` / `prompt_not_contains`
     (what one agent saw in its prompt), `rag_hit` (what an agent finds — private knowledge stays private), `plan_status`.
     Fixtures can seed `setup` (agents, groups, knows, board, knowledge, memory, plans) and run a `sequence` of several agents
     or `{"plan_round": "<title>"}`. Run: `./farm harness run --category brain`.

---

## 📂 Project Structure

- `agent_harness/models.py`: Pydantic models for Usecases, Steps, Assertions, and RunReports.
- `agent_harness/categories.py`: Smart classification engine, categories catalog, and label manager.
- `agent_harness/mock_connectors.py`: Universal Spy & Mock interceptor for all connectors.
- `agent_harness/mock_ai.py`: Dual-mode AI provider (Mocked Replay + Live DeepSeek).
- `agent_harness/capture.py`: Read-only extractor for local and VPS database runs.
- `agent_harness/runner.py`: Ephemeral sandbox runner.
- `agent_harness/cli.py`: Unified CLI for AI coding agents and humans.
- `agent_harness/app.py`: FastAPI server for the interactive dashboard (:8008).
- `agent_harness/static/`: Sleek Vercel/Geist dark theme dashboard (HTML/CSS/JS).
- `agent_harness/fixtures/`: Library of test usecase scenarios in portable JSON format.

---

## 🏷️ Categories & Labels Management

Every usecase fixture has a first-class `category` and `labels` (tags) for easy organization, discovery, and targeted execution.

### 1. View Categories & Labels
```bash
# List all categories and test counts
./farm harness categories

# List all labels
./farm harness labels
```

### 2. Run by Category or Label
```bash
# Run only Threads tests
./farm harness run --category threads

# Run only multi-agent collaboration tests
./farm harness run --category multi_agent

# Run only tests matching a specific label
./farm harness run --label error-handling
./farm harness run --label auto-split
```

### 3. Smart AI Auto-Tagging & Label Management
```bash
# Smart auto-tag all usecases using AI heuristic rules
./farm harness tag --all --auto

# Smart auto-tag a single usecase
./farm harness tag threads_network_error --auto

# Manually add or remove labels
./farm harness tag threads_network_error --add regression-guard p0 --category threads
./farm harness tag threads_network_error --remove p0
```
