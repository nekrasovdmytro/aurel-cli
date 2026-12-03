# aurel — Terminal AI Agent CLI for Local Dev, Private VPS/VPN Agents, RAG & 100+ Connectors

[![CI](https://github.com/nekrasovdmytro/aurel-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/nekrasovdmytro/aurel-cli/actions/workflows/ci.yml)
[![Published Installs](https://github.com/nekrasovdmytro/aurel-cli/actions/workflows/published.yml/badge.svg)](https://github.com/nekrasovdmytro/aurel-cli/actions/workflows/published.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](pyproject.toml)

**An open-source, zero-dependency terminal agent harness — like Claude Code or Codex — built for local sandboxed coding and secure connections to hosted or private-VPN/VPS [Aurel](https://ai-agents-farm.de/cli) workspaces.**

Start `aurel` in any repository to read, search and edit code inside an OS sandbox (`sandbox-exec` / `bwrap`) with any model (Anthropic, OpenRouter, OpenAI, Ollama, LM Studio, or workspace credit). Pair it with your Aurel workspace to query private **RAG knowledge bases** (`aurel rag`), call **100+ connectors** (`ws.<connection>.<tool>`), run **multi-trigger workflows**, and manage workspace **setup as code** — while every outbound send, post, payment or delete becomes a `✅` draft that only a human can approve.

Python standard library only (3.9+, 0 third-party packages), MIT licensed · Dev console & docs: **[ai-agents-farm.de/cli](https://ai-agents-farm.de/cli)** · Test Matrix: **[docs/TEST-MATRIX.md](docs/TEST-MATRIX.md)**.

## 30-second quick start

```bash
brew install nekrasovdmytro/aurel/aurel        # or: pipx install git+https://github.com/nekrasovdmytro/aurel-cli  ·  or: curl -fsSL https://raw.githubusercontent.com/nekrasovdmytro/aurel-cli/main/scripts/install.sh | sh
cd your-project
aurel                                          # the agent; it tells you if it still needs a model
```

It needs one AI model, any of:

```bash
aurel login https://<your-workspace>.ai-agents-farm.de   # the workspace's AI credit (no own key) + its connection tools
aurel keys set anthropic                                 # or your own key: anthropic · openrouter · openai (typed hidden)
ollama pull qwen3:8b                                     # or a local model (Ollama / LM Studio), nothing leaves the computer
```

`aurel login` works like `gh auth login`: it prints a short code and opens your workspace panel; you check the code, pick
what this computer may do («Use agents and tools» is the usual choice) and approve. The key comes straight back to the terminal,
never through the browser, and each computer gets its own key you can switch off in the panel. On a server without a browser:
`aurel login <URL> --key` and paste a key from the panel (API → Connect the aurel CLI → «Make a key to paste»).

`aurel doctor` checks the whole setup and says what to do about anything missing.

## Why use only the CLI

If you'd rather never open a web panel: your code and your workspace answer in the same prompt (`/agents`, `/workflows run 12`
and `/logs` next to "fix the failing test"), every command is scriptable (`aurel -p`, `--json`), the whole workspace setup is
one JSON file you can diff and undo, and there is nothing to run besides one Python package. The panel stays for the one thing
that needs a person: approving what agents want to send.

## Two modes

| | general (default) | workspace |
|---|---|---|
| start | `aurel` · `aurel --general` · `/focus general` | `aurel --workspace` · `/focus workspace` (`/wsmode`) |
| for | code, files and shell in this folder — a harness like Claude Code | seeing and setting up your Aurel workspaces |
| extra tools | the workspace's connection tools when one is connected | `workspace_overview`, `workspace_get`, `workspace_change` (asks every time), `workspaces`, `workspace_use` |
| files | read, write, edit | read, write, edit (export a setup, read a plan, write a report) |

`/config set focus workspace` makes workspace mode the default. Answers are drawn as formatted text — headings, lists and real
tables — on a terminal; piped output stays Markdown (`AUREL_MARKDOWN=0` turns the drawing off).

## With a workspace or on its own

| | on its own | with an Aurel workspace |
|---|---|---|
| model | your key or a local model | also the workspace's AI credit, no key needed |
| work in your project | read, search, edit, shell in a sandbox | the same |
| tools | files, shell, public web pages | plus every connected service as `ws.<connection>.<tool>` (Gmail, CRM, calendar, shop …) |
| slash commands | `/model` `/config` `/status` `/context` `/cost` `/compact` `/resume` `/init` `/doctor` | plus `/ws` `/agents` `/ask` `/workflows` `/approvals` `/routines` `/connections` `/db` `/logs` `/credit` `/setup` |
| sends, posts, payments | not available | become drafts a person approves |

Workspace commands without a workspace print one line on how to connect one; everything else keeps working.

## What it can do

- **Work in your project:** read, search (`grep`, `glob`), write and edit files (a coloured diff before you say yes), run shell
  commands, read public web pages, keep a todo list — streaming answers with the model's thinking, tool lines and a cost meter.
- **Use your workspace:** every tool of every connection you connected in the workspace appears as `ws.<connection>.<tool>`
  (sign in with «Use agents and tools»). Reads run; sends / posts / payments / deletes become drafts — `/approvals` lists them,
  you approve in Telegram or the panel.
- **Any model:** the workspace's AI credit, Anthropic (native API, thinking shown), OpenRouter, OpenAI, Ollama, LM Studio, or any
  OpenAI-compatible server. `/model` switches mid-conversation.
- **Remember:** conversations are saved and resumable (`aurel -c`), long ones are compacted automatically, `AUREL.md` holds
  project notes the agent always reads.
- **Script it:** `aurel -p "…"` runs one task and prints the answer; `--json` gives JSON lines for other programs.
- **Set up a workspace with Claude:** export the whole workspace setup as one JSON file, let Claude edit it, plan, apply, undo.

## Safety

- **You decide.** Reads inside the project run; file writes, shell commands and web pages ask first
  (`[y]es · [a]lways · [n]o · [e] no + why`). Your rules live in `~/.aurel/permissions.json`; a project's own
  `.aurel/permissions.json` can only make things stricter until you `/permissions trust` it. No terminal (CI) = every «ask» is a no.
- **Sandbox.** Shell commands run inside the OS sandbox (`sandbox-exec` on macOS, `bwrap` on Linux): writes only in the project and
  temp folders, no network, `~/.ssh`, `~/.aws`, the Keychain, `~/.aurel` and other key files unreadable, `.git/hooks` read-only.
  Without a sandbox every shell command asks.
- **Sends become approvals.** Whatever an agent wants to send, post, pay or delete in the workspace becomes a draft that a person
  approves in Telegram or the panel. The CLI can't approve drafts, not even with `--yes`.
- **Who decides what.** `aurel governance` (`/governance`) shows the workspace's controls (mapped to EU AI Act, NIST AI RMF,
  ISO/IEC 42001, OWASP LLM Top 10) and every tool's verdict: runs · runs by itself · waits for ✅ · blocked. The owner sets the rules
  in the panel → Governance; the CLI only reads them.
- **Personal data stays out of the model.** Emails, phone numbers, cards, IBANs, login codes and reset links in your messages and in
  tool results reach the model as `{email1}`, `{phone1}` …; tools and your screen get the real values back. Saved conversations keep
  the placeholders. `AUREL_SHIELD=0` switches it off (e.g. for a local model).
- **Keys stay secret.** In the macOS Keychain (elsewhere `~/.aurel/*.json`, mode 600) or the environment; never on a command line,
  masked in every printed line, saved conversation and model message.
- **Nothing is deleted.** Conversations, rules and drafts are kept; workspace setup changes keep a backup and can be undone.
- **The web is public only.** `fetch_url` blocks private, local and cloud-metadata addresses — re-checked on every redirect.

More: [SECURITY.md](SECURITY.md) (also how to report a problem).

## Every command

**The agent**

| command | what |
|---|---|
| `aurel` | the interactive agent in this folder |
| `aurel -p "TASK"` · `--json` | one task, the answer on stdout (tool lines + cost on stderr) · JSON lines of events |
| `aurel -c` · `aurel --resume [ID]` | continue the latest conversation of this folder · any saved one |
| `--model provider:model` | this run's model: `workspace:auto` · `anthropic:claude-opus-5-5` · `openrouter:…` · `openai:…` · `ollama:qwen3:8b` · `lmstudio:…` · `custom:…` |
| `--yes` | file writes inside the project without asking; shell too, but only inside the sandbox with the network off |
| `--sandbox auto\|strict\|off` | auto = use the sandbox when there is one (else ask) · strict = no shell without it · off = rules only |
| `aurel do "GOAL" [--yes]` | the same as `aurel -p "GOAL"` |

**Inside the agent** (`/help` lists them; they work with or without a workspace — the workspace ones say how to connect one)

| slash command | what |
|---|---|
| `/model` · `/model N` · `/model NAME [--save\|--project]` · `/model list` | numbered list of every model you can use now → pick one; save it as yours or this project's |
| `/config` · `/config set KEY VALUE` | your settings (`max_steps`, `context`, `effort`, `sandbox`, `sandbox_net`) |
| `/status` · `/context` · `/cost` | model, project, memory, sandbox, workspace · how full the context window is · tokens and cost |
| `/tools` · `/permissions [trust\|untrust]` · `/sandbox …` | the tools · the allow / ask / deny rules · how shell commands run |
| `/mode [normal\|accept-edits\|plan]` · `/plan` | ask before edits · file edits inside the project run without asking · read-only, the AI proposes a plan (Shift+Tab cycles) |
| `/clear` · `/compact [focus]` · `/resume [N\|ID]` · `/export [FILE.md\|.json]` | new conversation · summarise to free space · continue a saved one (a picker on a terminal) · save the conversation, secrets masked |
| `/memory [add TEXT]` · `/init` | the `AUREL.md` notes the agent reads · write or improve the project's `AUREL.md` (the agent reads the project, you approve the write) |
| `/keys [set\|rm PROVIDER]` · `/doctor` · `/update` · `/shortcuts` · `/exit` | your own AI keys (never shown) · checks · is there a newer aurel · the keys · quit |
| `/login URL` · `/logout [NAME]` · `/workspace [NAME]` | connect a workspace (code → approve in the panel) · forget one · list / switch |
| `/ws` · `/agents` · `/ask AGENT text` | the workspace at a glance · the team · talk to one agent (the chat goes on) |
| `/workflows` · `show ID` · `run ID [name=value …] [--test]` · `runs ID` · `watch RUN` | list, run with inputs, follow a run step by step |
| `/governance` | who decides what: controls + tool verdicts (`--agent A` · `--all`) |
| `/governance connections [AGENT]` · `/governance set AGENT CONNECTOR level=read max_day=20 hours=08:00-20:00 checks=no_dm` | an agent's policy per connection, grouped by category · change one (a key that may «Also change setup») |
| `/iam` | agent identities: IAM mode (off · shadow · enforce), issuer, each agent's roles and drift |
| `/approvals` · `/routines` · `/connections` · `/db [TABLE]` · `/logs` · `/credit` | drafts waiting for a person · automations · connections · the database · problems · today's AI budget |
| `/setup export\|plan\|apply FILE` | change agents, models, access and routines from a JSON file (plan first, a backup is kept) |

Ctrl+C stops an answer; twice at the prompt quits. Drafts are approved by a person in Telegram or the panel — never by aurel.

**Keys and menus** (on a real terminal; pipes, `TERM=dumb` and `AUREL_PLAIN=1` keep the plain prompt)

| key | what |
|---|---|
| `/` | a menu of the commands under the input, with what each does — type to filter (prefix first, then fuzzy), ↑↓ move, Tab completes, Enter runs. Arguments complete too: `/model ` → models, `/resume ` → conversations, `/sandbox ` `/mode ` `/config set ` `/permissions ` → their values, `/ask ` `/governance connections ` → the workspace's agents |
| `@` | complete a path of the project (`.git`, `node_modules`, caches skipped); the file goes along with the message (cut at 40 KB, the read rules apply — a denied or `.env` file is not attached). Works with `aurel -p` too |
| `!command` | run a shell command yourself — deny rules and the sandbox apply; the output is shown and goes along with your next message |
| `# note` | save a note to `AUREL.md` — a small menu asks: the project's or yours (`~/.aurel/AUREL.md`) |
| `?` | the shortcuts (on an empty line) |
| Shift+Tab | the mode: ask before edits → accept edits (file edits inside the project run; shell still asks) → plan mode (read-only; the AI proposes a plan) |
| ↑ ↓ · Ctrl+R | history · search it |
| Alt+Enter · Ctrl+J · `\` at the end | a new line (pasted text stays one message) |
| Ctrl+A/E · Alt+B/F · Ctrl+K/U/W/Y · Ctrl+L | start/end · word left/right · cut to end/start/word, paste it · clear the screen |
| Esc · Esc Esc | close the menu · clear the input |

Under the input a dim line shows the model · workspace · mode · how full the context is · the conversation's cost. Questions are
arrow-key menus: a permission question (Yes · Yes, always for «rule» · No · No, and tell the AI why — or 1-4, y/a/n/e),
`/model` (type to filter) and `/resume`.

**Models and keys**

| command | what |
|---|---|
| `aurel models` | every provider: usable now or what is missing, its models, the default and why |
| `aurel models PROVIDER [WORD]` | all models of one provider |
| `aurel models default NAME [--project]` | save your default model (or this project's) · `-` forgets it |
| `aurel keys` · `aurel keys set\|rm anthropic\|openrouter\|openai` | which own keys are set (never shown) · save / forget one |

When you didn't pick a model: this project's default → yours → the workspace's AI credit → your own key (Anthropic, OpenRouter,
OpenAI) → Ollama / LM Studio on this computer.

**This installation**

| command | what |
|---|---|
| `aurel doctor [--offline]` | install, Python, PATH, TLS/CA (`AUREL_CA_BUNDLE`), updates, workspace + key, model, sandbox, settings |
| `aurel update [--cached\|--apply [--yes]]` · `aurel upgrade` | check GitHub for a newer release, or run the detected upgrade command (`brew`/`curl`/`pipx`/`uv`/`git`) |
| `aurel --version` · `aurel --help` | |

**The workspace**

| command | what |
|---|---|
| `aurel login [URL] [--name N]` · `aurel use N` · `aurel workspaces` · `aurel logout [N]` | connect cloud or private VPS/VPN workspaces (device code or `--key`), switch, forget |
| `aurel ws` · `aurel status` · `aurel agents` · `aurel models --workspace` | what is in the workspace |
| `aurel rag "QUERY" [--collection C] [-k N] [--json]` · `aurel rag status` | search the workspace's private RAG knowledge base & inspect indexed collections |
| `aurel ask AGENT "…"` | one message to an agent, its answer |
| `aurel task "…" [--agent A] [--wait 60]` · `aurel chat [AGENT]` | give an agent a job, talk to one |
| `aurel approvals` | drafts waiting for a person (approve them in Telegram or the panel) |
| `aurel governance [--agent A] [--all]` | the workspace's controls + what every tool does for an agent (runs · alone · ✅ · blocked) |
| `aurel governance connections [--agent A]` · `aurel governance set AGENT CONNECTOR k=v …` · `aurel iam` | per-connection policies of an agent · change one · agent identities (IAM) |
| `aurel workflows [--all]` · `show ID` · `run ID [name=value …\|JSON] [--test] [--mock]` · `runs ID` · `watch RUN` | list, run with inputs and follow workflows (`aurel run ID '{…}'` still works) |
| `aurel routines` · `aurel connections` · `aurel db [TABLE [WORDS]]` · `aurel logs [--all]` · `aurel credit` | automations, connections, the workspace database, problems + recent tasks, today's AI budget |
| `aurel setup export [FILE]` · `plan FILE` · `apply FILE [--yes]` · `backups` · `undo ID` | the workspace setup as one JSON file |
| `aurel api GET\|POST\|PUT /v1/… ['JSON']` | any Workspace API call |
| `aurel mcp` | the line that adds the workspace to Claude Code / Claude Desktop / Cursor as an MCP server |
| `aurel link …` | connect THIS computer to the workspace (FarmLink): your local AI tools become chats and agent tools |

`AUREL_URL` + `AUREL_KEY` override the saved workspace (CI, containers). `AUREL_HOME` moves `~/.aurel`.

### Permission rules

```json
{"allow": ["shell(git status*)", "shell(pytest*)", "edit_file(src/*)", "fetch_url(domain:docs.python.org)"],
 "ask":   ["shell(git push*)"],
 "deny":  ["shell(rm -rf*)", "read_file(secrets/*)"]}
```

A shell line is allowed only when every part of it (`a && b | c`) is; `$(…)`, backticks and redirects out of the project always
ask. Never allowed: writes into `.git/` or `~/.aurel`, reading `~/.ssh`, `~/.aws`, `~/.aurel/config.json`; `.env` files always ask.

### Set up a workspace with Claude

```bash
aurel setup export setup.json           # the whole setup + options (models, connections, system agents)
claude "Read kit/CLAUDE.md and set up my workspace for my bakery"
aurel setup plan setup.json             # every change + every problem — nothing is written
aurel setup apply setup.json            # asks, keeps a backup, applies
aurel setup undo <backup-id>            # put it back
```

## Install, in detail

[docs/INSTALL.md](docs/INSTALL.md): Homebrew, pipx, the curl installer (what it checks), from source, upgrading, uninstalling.

## What is in this repo

| folder | what |
|---|---|
| `aurel/cli.py` | the 0.1 commands in one file — runs on its own (`python3 aurel/cli.py …`) and ships in every workspace's setup kit |
| `aurel/harness/` | the agent: loop, REPL (its line editor, menus, completion), `-p`, sessions, compaction, models, tools, permissions, sandbox, doctor, update |
| `aurel/farmlink.py` | connects a computer to a workspace (signed, local-only tools) |
| `kit/` | the guide Claude reads to set up a workspace + an example setup |
| `agent_harness/` | a deterministic, zero-cost test harness for the workspace's agents (developer tool, not installed) |
| `scripts/` | `install.sh`, `test-install.sh`, `brew-formula.sh`, `secret-scan.sh`, `sync-from-farm.sh`, `e2e/` (end-to-end against a real workspace) |
| `docs/` | [DESIGN-0.2](docs/DESIGN-0.2.md) (how it is built and why), [INSTALL](docs/INSTALL.md), [RELEASING](docs/RELEASING.md), [E2E](docs/E2E.md), [ORIGIN](docs/ORIGIN.md) |

Contributing: [CONTRIBUTING.md](CONTRIBUTING.md) · changes: [CHANGELOG.md](CHANGELOG.md) · roadmap: [PLAN.md](PLAN.md) ·
licence: [MIT](LICENSE).
