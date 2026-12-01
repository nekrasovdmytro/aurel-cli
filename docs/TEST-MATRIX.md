# Aurel CLI Test Matrix

Every release of `aurel-cli` is verified across runtime environments, installation channels, private-network TLS configs, workspace commands, RAG queries, connector approvals, and OS sandboxes.

## 1. Automated CI Matrix (`.github/workflows/ci.yml` & `published.yml`)

| Layer | OS / Platform | Python Versions | What is Verified |
|---|---|---|---|
| **Core & Matrix Unit Tests** | `ubuntu-24.04`, `macos-latest` | 3.9, 3.10, 3.11, 3.12, 3.13 | Full `pytest` suite (`tests/` + `tests/test_matrix.py`), single-file `aurel/cli.py`, `python -m aurel` |
| **Install & Tamper Checks** | `ubuntu-latest`, `macos-latest` | 3.12 | Wheel + sdist build, no dev folders leaked into wheel, `SHA256SUMS` verification, bad-hash rejection + rollback, `curl` installer, `pipx`, Homebrew formula (`--brew` on macOS) |
| **Daily Published Smoke** | `ubuntu-latest`, `macos-latest` | System + Homebrew Python | Installs latest published tag via `brew install nekrasovdmytro/aurel/aurel`, `curl \| sh`, and `pipx`, checks `aurel --version` and `aurel doctor --offline` |
| **Secret & Hygiene Scan** | `ubuntu-latest` | — | `./scripts/secret-scan.sh` + `gitleaks` across full commit history |

## 2. Functional Test Matrix (`tests/test_matrix.py` + `tests/test_*.py`)

| Capability | Scenarios Covered | Test Files |
|---|---|---|
| **Install & Upgrade Detection** | `brew`, `curl`, `pipx`, `uv`, `source`, `pip` path detection; `aurel update` (check-only, `--cached`, up-to-date, error fallback); `aurel update --apply --yes` and `aurel upgrade --yes`; declined prompt safety | `test_matrix.py`, `test_doctor_update.py`, `test_install_sh.py` |
| **Auth & Private VPN / VPS** | Device pairing (`aurel login`), `--key`, `--no-browser`, `AUREL_URL`/`AUREL_KEY` env override, custom corporate CA (`AUREL_CA_BUNDLE`), `aurel doctor` TLS checks, Keychain & mode-600 storage, zero key leakage | `test_matrix.py`, `test_login.py`, `test_cli.py` |
| **Workspace RAG Search** | `aurel rag status` (human + `--json`), `aurel rag "query"` (`--collection`, `--source`, `-k`, `--json`), empty hits, REPL `/rag` and `/kb` alias, missing workspace, 403 scope refusal, 423 paused workspace | `test_matrix.py` |
| **100+ Connectors & Draft Guardrails** | `/v1/tools` eager + lazy loading (`ws_tools`), read execution vs outbound draft (`✅ draft #N`), `aurel approvals approve` hard refusal (CLI can never approve, even with `--yes`) | `test_tools_workspace.py`, `test_wscmds.py`, `test_matrix.py` |
| **Workflows, DB, Logs, Setup IaC** | `ws`, `agents`, `ask`, `workflows` (`list`, `show`, `run --test`, `watch`), `routines`, `connections`, `db`, `logs`, `credit`, `setup` (`export`, `plan`, `apply`, `backups`, `undo`) | `test_wscmds.py`, `test_matrix.py`, `test_cli.py` |
| **Coding Harness, Sandbox & Permissions** | OS sandbox (`sandbox-exec` / `bwrap`, no network, `~/.ssh`/`~/.aws`/Keychain blocked), `allow`/`ask`/`deny` rules, untrusted project rules, non-TTY CI refusal, compaction, session resume, Anthropic/OpenAI/Ollama providers | `test_sandbox.py`, `test_permissions.py`, `test_loop.py`, `test_repl.py`, `test_models_*.py`, `test_session_compact.py` |

## 3. Running the Matrix Locally

```bash
# 1. Full unit + matrix suite
PYTHONPATH=. python3 -m pytest -q tests

# 2. Targeted functional matrix only
PYTHONPATH=. python3 -m pytest -v tests/test_matrix.py

# 3. Secret scan
./scripts/secret-scan.sh

# 4. Build wheel/sdist + test curl installer + SHA-256 tamper rollback + pipx
scripts/test-install.sh
```
