# Changelog

All notable changes. Versions follow [semantic versioning](https://semver.org); dates are UTC.

## Unreleased

### Added
- **Workspace RAG CLI, stdio MCP bridge & harness RAG tools (`aurel/harness/wscmds.py`, `aurel/harness/tools/rag.py`)**:
  `aurel rag [bases|search|ask|add|doc|use|guide|mcp]` for querying, answering from, indexing into, and bridging workspace RAG
  knowledge bases over stdio MCP, plus `/rag [status]` REPL integration and `tests/test_rag_cli.py`.
- **Central theme module (`aurel/harness/theme.py`)**: semantic color roles (`user`, `assistant`, `tool_call`, `tool_ok`,
  `tool_error`, `warning`, `dim`/`meta`, `heading`/`h1`/`h2`/`h3`, `code`, `link`, `success`/`fail` badges, syntax, diff and
  JSON roles) with 256-color default, 16-color fallback, and truecolor strictly when `COLORTERM=truecolor`.
- **Stdlib syntax highlighting (`aurel/harness/highlight.py`)**: zero-dependency highlighting for `python`, `js`, `ts`, `json`,
  `bash`, `sql`, `yaml`, and `diff` fenced code blocks (keywords, strings, numbers, comments, keys, diff hunks), plus
  pretty-printed colorized JSON tool results and unified diffs.
- **OSC-8 hyperlinks & color controls**: clickable OSC-8 hyperlinks (plus dim URL) on supporting terminals, `--no-color` CLI flag,
  `/color on|off` REPL command (with tab completion), and full respect for `NO_COLOR`, `FORCE_COLOR`, `TERM=dumb`, and non-TTY
  stdout.
- **Flicker-free streaming code restyle**: `markdown.Stream(restyle=True)` streams code block lines raw on live terminals and
  redraws them syntax-highlighted on closing fence when the block fits in the viewport.
- **Expanded test suite & verified Test Matrix**: `tests/test_renderer.py` (21 cases) and `tests/test_coverage_matrix.py`
  (12 cases) covering renderer/theme/streaming edge cases and all CLI commands, slash commands, flags, modes, permission paths,
  tools, error paths, and model providers; `docs/TEST-MATRIX.md` updated to 16 rows with 93 verified `file::test` references.

### Fixed
- `workspace_change` preview callback (`aurel/harness/tools/wsadmin.py`) now accepts `(args, ctx=None)` so the ask dialog
  actually renders the method, path and JSON body instead of silently swallowing `TypeError`.
- ANSI-safe and wide-character-safe wrapping (`aurel/harness/markdown.py`): long CJK runs wrap by display width rather than
  character count, active SGR styles and OSC-8 hyperlinks close and reopen across wrapped lines, and block quotes retain quote
  styling after inner inline resets.
- `oneshot.py`, `markdown.for_terminal`, and `repl.py` now honor `TERM=dumb`, `FORCE_COLOR`, `--no-color`, and `/color on|off`
  consistently.
- `/config set` now rejects `max_steps < 1` and negative `context` values; `/focus`, `/color`, and `/rag` now offer tab
  completions in `complete.py`.
- Single-file `aurel/cli.py`: `task` no longer drops prompt words matching `--agent`/`--wait` values and validates empty text
  or non-numeric `--wait`; `run`, `api`, and `setup plan|apply` report clean errors on missing arguments, missing files, or
  invalid JSON instead of tracebacks.

## 0.5.0 — 2026-12-03

Two modes, and answers that read like a page instead of raw Markdown.

### Added
- **Workspace mode** (`aurel --workspace`, `/focus workspace`, `/wsmode`): the agent sees and sets up your Aurel workspaces —
  `workspace_overview` (key, agents, workflows, routines, drafts, last tasks), `workspace_get` (any `/v1/…` read: agents, tasks,
  workflow runs, governance, setup …), `workspace_change` (POST/PUT/PATCH/DELETE `/v1/…`, asked every time; setup goes plan → apply),
  `workspaces` and `workspace_use` (switch the current workspace; its tools reload at once). Look-ups also work in plan mode.
- **General mode** (`aurel --general`, `/focus general`, the default): the coding / terminal harness as before. Files can be read
  and written, and shell commands run, in both modes. `/config set focus workspace` makes workspace mode the default.
- **Markdown in the terminal**: headings, **bold**, *italic*, `code`, links, bullet / numbered / task lists, quotes, rules, fenced
  code blocks and tables (box lines, right-aligned number columns, cells wrapped to the window, wide characters measured right).
  Streaming-safe (whole lines only; a table waits for its last row). Used for the agent's answers in the REPL and `aurel -p`, and
  for `/ask`, `aurel task` and `aurel chat` replies. Piped output stays the raw Markdown; `AUREL_MARKDOWN=0` turns it off.
- The status line says «workspace mode» when it is on.

## 0.4.0 — 2026-12-02

The REPL feels like Claude Code: menus, completion, modes — and every harness feature is a slash command away.

### Added
- Its own line editor on a real terminal (standard library only, `harness/lineedit.py`): a `/` menu of every command with what it
  does and its arguments, filtered as you type (prefix, then fuzzy), Tab completes, Enter runs; argument completion for `/model`
  (models are loaded in the background, never blocking a key), `/resume`, `/sandbox`, `/mode`, `/config set`, `/permissions`,
  `/keys`, `/workflows`, and the workspace's agents for `/ask` and `/governance`. History (↑↓, Ctrl+R search), multi-line input
  (Alt+Enter, Ctrl+J, a trailing `\`), bracketed paste (a pasted block stays one message), word moves and cuts, Ctrl+L, Esc / Esc Esc,
  wide characters and window resizes drawn correctly. The terminal is always restored (Ctrl+C, errors, signals). Pipes,
  `TERM=dumb` and `AUREL_PLAIN=1` keep the plain prompt.
- `@path` attaches a project file to the message (completion while typing; the read rules apply; also in `aurel -p`).
- Modes: Shift+Tab or `/mode` (`/plan`) — ask before edits · accept edits (file edits inside the project run, shell still asks) ·
  plan mode (read-only tools; the agent proposes a plan and asks before acting).
- `!command` runs a shell command yourself (deny rules and the sandbox apply; the output goes along with the next message);
  `# note` saves a note to the project's or your `AUREL.md`; `?` shows the keys.
- A status line under the input: model · workspace · mode · context % · cost.
- Arrow-key menus (one `menu.select` helper): the permission question (1-4 and y/a/n/e still work), `/model` (type to filter),
  `/resume`.
- New commands: `/export [FILE.md|.json]`, `/memory [add TEXT]`, `/keys [set|rm PROVIDER]`, `/update`, `/shortcuts`, `/mode`.
- Workspace governance: `/governance connections [AGENT]` (an agent's policy per connection, grouped by category),
  `/governance set AGENT CONNECTOR level=… max_day=… hours=… checks=… allow_to=…`, `/iam` (agent identities: mode, issuer, roles,
  drift) — and `aurel governance connections --agent A`, `aurel governance set …`, `aurel iam`. Older workspaces say plainly
  that they are too old for it.

### Fixed
- A slash command with a line break in it no longer folds the line break into the command name.

## 0.3.2 — 2026-12-02

Personal-data shield and workspace governance inspection from the terminal.

### Added
- Personal-data shield (`harness/shield.py`): emails, phone numbers, cards, IBANs, login codes and password-reset / token links in
  your messages and in tool results (e.g. a workspace CRM look-up) reach the model as `{email1}`, `{phone1}`, … — tool calls and your
  screen get the real values back, saved sessions keep the placeholders. `AUREL_SHIELD=0` switches it off.
- `aurel governance [--agent A] [--all]` and `/governance` (`/gov`): the workspace's controls (mapped to EU AI Act, NIST AI RMF,
  ISO/IEC 42001, OWASP LLM Top 10) and what every tool does for an agent — runs · runs by itself · waits for approval · blocked, with the reason;
  tools whose verdict comes from that agent's own rule are marked ◆.
- `aurel do` now asks confirmation before mutating workspace endpoints beyond tool calls and setup plans.

## 0.3.1 — 2026-12-01

First-class RAG search, private VPN/VPS custom CA support, one-command upgrades, and a full automated test matrix.

### Added
- `aurel rag "QUERY" [--collection C] [--source S] [-k N] [--json]` and `aurel rag status` (plus REPL `/rag` and `/kb`) to query
  the connected workspace's private RAG knowledge base directly from the shell.
- `aurel update --apply [--yes]` and `aurel upgrade [--yes]` to run the detected upgrade command for your installation method
  (`brew`, `curl`, `pipx`, `uv`, `source`, `pip`) after confirmation.
- `uv` tool install detection (`uv tool upgrade aurel-cli`).
- `AUREL_CA_BUNDLE` (and `SSL_CERT_FILE`) TLS support across workspace API and model HTTP clients for private WireGuard/Tailscale
  VPN and corporate PKI deployments, plus `TLS CA bundle` verification in `aurel doctor`.
- Automated functional test matrix in `tests/test_matrix.py` and documentation in `docs/TEST-MATRIX.md`.

### Fixed
- `aurel agents` now queries `GET /v1/agents` first (working with `tasks` and `read` keys, showing live busy state and daily runs)
  and falls back to `/v1/setup` only on older workspaces.

## 0.3.0 — 2026-11-28

aurel works the same with or without a workspace: the harness has the slash commands people know from Claude Code and Codex,
and the workspace can be run from the terminal.

### Added
- Slash commands: `/model` shows a numbered list of every model you can use now and `/model N` picks one; `/config`
  (`/config set max_steps|context|effort|sandbox|sandbox_net VALUE`); `/status`; `/context` (what fills the context window);
  `/init` (the agent reads the project and writes or improves `AUREL.md`; you approve the write); `/doctor`;
  `/login URL`, `/logout [NAME]`, `/workspace [NAME]` (the workspace's tools are reloaded at once). Aliases `/new`, `/reset`,
  `/continue`, `/settings`, `/usage`, `/wf`, `/switch`. `/help` is grouped: this session · your workspace · sign-in.
- Workspace commands, in the REPL and on the command line: `ws` (at a glance), `agents`, `ask AGENT text` (the REPL keeps the
  chat going per agent), `workflows` (list, `show`, `run ID name=value … [--test] [--mock]`, `runs`, `watch RUN` with live
  steps), `approvals`, `routines`, `connections`, `db [TABLE [WORDS]]`, `logs [--all]`, `credit`, `setup export|plan|apply`.
  Without a workspace they say how to connect one, and that aurel keeps working with your own model key.
- `aurel logout [NAME]` forgets a workspace and its key on this computer.
- `scripts/e2e/local.py` scenario 4: every workspace command against a real throwaway workspace, with a `tasks` and a `read` key.

### Changed
- `/approvals approve|reject` explains that a person approves drafts in Telegram or the panel and links there (by design,
  aurel can't approve). `aurel approvals` and `aurel workflows` print readable lines instead of JSON.

## 0.2.1 — 2026-11-27

### Added
- `aurel login` signs in like `gh auth login`: it prints a short code and opens the workspace panel; you check the code, pick
  one plain access («Use agents and tools», «Also change setup» or «Read only») and approve. The key comes straight back to the
  terminal (never through the browser) and each computer gets its own key you can switch off in the panel. Needs a workspace
  with pairing; older workspaces fall back to a pasted key.
- `aurel login --key` pastes a key instead (servers without a browser) and says exactly where in the panel to make it;
  `--device NAME`, `--no-browser` (also off over SSH or with `AUREL_NO_BROWSER=1`).

### Changed
- Messages about a key without connection tools / workspace AI now say: run `aurel login` again and pick «Use agents and tools».

- End-to-end tests against a real Aurel workspace: `scripts/e2e/local.py` (throwaway workspace, fake connection, draft →
  owner's ✅ → sent) and `scripts/e2e/live.py` (read-only smoke, lists tools only) — [docs/E2E.md](docs/E2E.md).
- A daily `published` workflow installs the released aurel via curl, pipx and the Homebrew tap and checks `aurel --version`.

## 0.2.0 — 2026-11-27

The interactive agent harness.

### Added
- `aurel` — an interactive agent in the terminal (Claude Code / Codex style): streaming answers with thinking, tool lines, a
  token + cost meter and slash commands (`/help /model /tools /approvals /permissions /sandbox /clear /compact /resume /cost /exit`).
- `aurel -p "…" [--json]` for one task; conversations saved in `~/.aurel/sessions` and resumable (`-c`, `--resume`); automatic
  compaction; `AUREL.md` project memory.
- Tools: `read_file`, `write_file`, `edit_file` (diff preview), `list_dir`, `glob`, `grep`, `shell`, `fetch_url` (public web only),
  `todo` — and every tool of the workspace's connections as `ws.<connection>.<tool>`, risky ones as ✅ drafts (`/approvals`).
- Permissions: allow / ask / deny rules in `~/.aurel/permissions.json` and the project's `.aurel/permissions.json` (which can only
  tighten until trusted).
- Models: the workspace's AI credit, Anthropic (native), OpenRouter, OpenAI, Ollama, LM Studio, any OpenAI-compatible server;
  `aurel models`, `aurel keys`, `/model`, per-project defaults, retries with backoff and plain errors.
- Shell sandbox: `sandbox-exec` (macOS) / bubblewrap (Linux), `--sandbox auto|strict|off`, `/sandbox` with network off · local · on.
- `aurel doctor` (checks the install, workspace, model, sandbox and settings files) and `aurel update` (is there a newer release;
  prints the upgrade command, never changes itself).
- Installs: Homebrew tap, pipx / pip (`aurel-cli`), the curl installer `scripts/install.sh` (checks SHA-256, no sudo).
- CI on macOS + Linux × Python 3.9–3.13 with a secret scan; a release workflow; MIT licence, CONTRIBUTING, SECURITY.

### Changed
- Python 3.9 or newer for the package (the single file `aurel/cli.py` still runs on 3.8).
- `aurel do "goal"` in the installed package is now `aurel -p "goal"`; the single file keeps its own small `do`.

## 0.1.0 — 2026-11-24

- The single-file CLI for Aurel workspaces: `login` (Keychain), `status`, `agents`, `models`, `task`, `chat`, `approvals`,
  `workflows`, `run`, `api`, `mcp`; workspace setup as code (`setup export | plan | apply | undo`); a small local agent `aurel do`;
  `aurel link` (FarmLink) and `aurel harness`.
