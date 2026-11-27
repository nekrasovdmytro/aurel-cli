# Where this came from

Extracted on 2026-11-24 from the private monorepo `nekrasovdmytro/ai-agents-farm` (folder `bots_farm`, commit 4d91f2e).

| here | there | notes |
|---|---|---|
| `aurel/cli.py` | `setup_kit/aurel.py` | identical; the workspace serves it inside `/v1/setup/kit.zip` |
| `kit/CLAUDE.md`, `kit/setup.example.json` | `setup_kit/` | the workspace fills in its own address when serving `/v1/setup.md` |
| `aurel/farmlink.py` | `static/link/farmlink.py` | the workspace serves it at `/link/farmlink.py` with its SHA-256 |
| `agent_harness/` | `agent_harness/` | runs the REAL agent loop (`agent.py`, `connectors/`) with mocked AI + connectors — needs a bots_farm checkout |
| `legacy/farmctl.py` | `tools/farmctl.py` | superseded by `aurel`; kept for reference |

Left out on purpose (real data): fixtures captured from live workspaces (`run_*`, `live_*`, `regress_boss_*`,
`zernio_support_dm_by_username`, `zernio_post_social_crossplatform_happy`, `multi_connector_b2b_invoicing`) and
`static/deepseek_agent_report.html`. Demo names in the remaining fixtures were replaced with neutral ones.
Before the repository went public (2026-11-27, v0.2.0) the whole history was scanned (gitleaks + `scripts/secret-scan.sh` + a manual
review of `agent_harness/`) and the remaining doubtful demo data (personal names, a real handle, a street address, real domains)
was replaced in bots_farm too; the public repository starts from one fresh commit, the earlier history stays private.

Server side (stays in bots_farm): `setupkit.py` (`/v1/setup`, plan/apply/undo, MCP tools), `apikeys.py` (Workspace API v1),
`pclink.py` (FarmLink server). Keep both sides in step with `scripts/sync-from-farm.sh ../bots_farm`.
