# Changelog

All notable changes. Versions follow [semantic versioning](https://semver.org); dates are UTC.

## Unreleased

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
