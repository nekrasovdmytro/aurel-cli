# aurel — plan

Goal: **simple and powerful.** One command that sets up and runs an AI-agent workspace, and a desktop agent harness that can
work with the workspace *and* on the person's computer — safely, in plain words.

## Now (0.1 — done)
- Single-file CLI, no dependencies: login (Keychain), status, agents, models, task, chat, approvals, workflows, run, api, mcp.
- Workspace setup as code: `GET /v1/setup` → edit → `plan` → `apply` (backup) → `undo`; same tools over MCP.
- Setup kit for Claude (`kit/CLAUDE.md`), served by every workspace at `/v1/setup/kit.zip` and on the website `/claude`.
- `aurel do`: a minimal tool-calling agent (OpenAI-compatible: OpenRouter, OpenAI, Ollama) with confirm-before-write/run.
- `aurel link` (FarmLink) and `aurel harness` brought into one repo.

## Next (0.2) — make it a real harness
Design: [docs/DESIGN-0.2.md](docs/DESIGN-0.2.md) (module layout, agent loop, tool registry, permissions, workspace tools, models,
sandbox, packaging — and the decisions already made). Order of work:
1. ✅ **Design** (2026-11-26).
2. ✅ **Workspace side** (bots_farm, 2026-11-27): `GET /v1/tools` + `POST /v1/tools/{name}` — every tool of every connected connection the key may use,
   same rules as the workspace's own agents; risky tools always become ✅ drafts. `/v1/llm/chat/completions` paid from the AI credit.
3. ✅ **Agent loop** (2026-11-27, `aurel/harness/`): `aurel` with no args = REPL (streaming, tool lines, token + cost meter, `/commands`), `aurel -p "…"`, sessions +
   resume, compaction, `AUREL.md` project memory.
4. ✅ **Tools** (2026-11-27): read/write/edit (diff preview), grep/glob/list, shell, fetch_url (SSRF guard), todo; permissions
   (`allow / ask / deny`, a project file can only tighten, `/permissions`); every workspace connection tool as `ws.<connection>.<tool>`
   (lazy for big catalogs), `/approvals`.
5. ✅ **Models** (2026-11-27): workspace credit (default when logged in), Anthropic (native), OpenRouter, OpenAI, Ollama / LM Studio;
   `aurel models`, `aurel keys`, `/model`, per-project default, retries + plain errors.
6. ✅ **Sandbox** (2026-11-27): macOS `sandbox-exec` / Linux bubblewrap for `shell` (writes only in the project + temp, key folders
   unreadable, network off · local · on), `--sandbox auto|strict|off`, `/sandbox`; `--yes` runs shell only inside it.
7. ✅ **Packaging** (2026-11-27): `pipx install aurel-cli`, curl installer with SHA-256 (`scripts/install.sh`), Homebrew formula
   (`scripts/brew-formula.sh`), `aurel doctor`, `aurel update`, CI on macOS + Linux × Python 3.9–3.13, release workflow, MIT licence,
   CONTRIBUTING / SECURITY / CHANGELOG, docs/INSTALL.md + docs/RELEASING.md.
8. **Public release**: history scan, public repo + tap, tag v0.2.0, PyPI.

## Later (0.3+)
- **Templates**: `aurel init bakery|salon|shop|practice|trades` → a ready setup.json per industry (same set as the website
  landing pages), with an interview that fills the business profile.
- **Doctor**: `aurel doctor` — health of the workspace (connections, failing routines, unanswered chats, credit left) with fixes.
- **Multi-workspace ops** for agencies: `aurel each "setup plan base.json"` across client workspaces, diff between workspaces.
- **Harness without bots_farm**: publish the agent loop as a package so `aurel harness` runs fixtures without the monorepo.
- **Desktop**: menu-bar companion (status, approvals, FarmLink on/off).
- **Signed releases** (same key scheme as self-host) and a docs site.

## Rules we keep
- No secrets in argv, logs or the repo (`scripts/secret-scan.sh` in CI).
- Plan before apply; backup before change; nothing deleted.
- Anything that sends, pays or deletes waits for a human — in the workspace and on the computer.
- One file stays runnable on its own (`python3 aurel/cli.py`).
