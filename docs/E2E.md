# End-to-end tests

The unit tests (`python -m pytest -q tests`) run aurel against **fakes** of the workspace and of the model. The end-to-end tests
run the **real `aurel`** against a **real Aurel workspace** (bots_farm) — once on a throwaway copy where anything may happen, once
read-only against the live workspace.

| Script | Talks to | Calls tools? | Needs |
|---|---|---|---|
| `scripts/e2e/local.py` | a throwaway bots_farm workspace on 127.0.0.1 + a fake model | yes — a fake connection only | a bots_farm checkout + its Python |
| `scripts/e2e/live.py` | the live workspace (GET only) + a fake model on 127.0.0.1 | **never** | nothing (a 🧰 key for the full check) |

## Local: the whole path, draft → ✅ → sent

```bash
python3 scripts/e2e/local.py                              # bots_farm next to this repo (../bots_farm)
python3 scripts/e2e/local.py --farm ~/Projects/bots_farm --farm-python /path/to/farm/venv/bin/python3
python3 scripts/e2e/local.py --aurel aurel                # test the INSTALLED aurel (brew / pipx / curl) instead of the checkout
AUREL_E2E=1 python -m pytest -q tests/test_e2e.py         # the same, as a pytest test (skipped without AUREL_E2E=1)
```

About a minute. What happens:

1. **A throwaway workspace.** `scripts/e2e/farm_side.py` runs with the farm's Python: empty temp data folder, `BUILDER_TEST=1`
   (the farm's `.env` is not read — no real keys, no Telegram), a fake connection **🧪 e2eshop** with three tools —
   `e2e_orders` (read; the answer contains a card number), `e2e_message` (send) and `e2e_refund` (money). The fake shop writes
   what it really did to `sent.jsonl`. Two API keys with 🧰 tools are made: scope `tasks` and scope `read`.
2. **A fake model** (`tests/fakes/model_server.py`) plays a script of tool calls, so every run is the same and costs nothing.
3. **Scenario 1 — `aurel -p … --json`, key `tasks`.** The workspace has ~100 tools, so aurel shows the model the connection
   index and `ws_tools`; the model loads e2eshop, reads orders (✓ the card number reaches the model masked), sends a message and
   refunds an order (✓ both become ✅ drafts, ✓ the model is told nothing was sent, ✓ `sent.jsonl` stays empty).
4. **Scenario 2 — key `read`.** A tool called by name before loading is loaded on the fly; the read runs, the send is refused
   («read-only»), nothing is sent.
5. **Scenario 3 — the interactive `aurel` in a pseudo-terminal.** Banner shows the workspace; a request makes two ✅ drafts;
   `/tools` lists `ws.e2eshop.*`; `/approvals` shows both waiting. Then the **owner** signs in to the panel (local token) and,
   exactly like the panel's buttons, approves the message (`POST /api/actions/{id}/confirm`) and declines the refund →
   ✓ the shop got exactly that one message and no refund → `/approvals` says both are no longer waiting → Ctrl+D exits 0.

Every check prints ✓ or ✗; exit code 1 if any failed. On failure (or with `--keep`) the temp folder stays, with `farm/farm.log`.

## Live: read-only smoke

```bash
python3 scripts/e2e/live.py                               # https://dmytro.ai-agents-farm.de, or --url …
AUREL_URL=https://<you>.ai-agents-farm.de AUREL_KEY=… python3 scripts/e2e/live.py     # with a key (or after `aurel login`)
```

- Always: `/v1/openapi.json` documents `/v1/tools` + `/v1/tools/{name}`, and `GET /v1/tools` without a key is refused (401).
- With a key that has 🧰 tools (best: scope **read**, so even a mistake could not draft anything): `GET /v1` (capability),
  `GET /v1/tools` (every tool has a name, connection, params and draft flag; every risky tool is marked ✅ draft; the connections
  are printed), then the real `aurel -p --json` starts with that workspace and a model that only answers text — aurel loads the
  catalog, no tool is called.

The script only makes GET requests to the workspace; the key comes from the environment or `aurel login` and is never printed.

## When to run them

- `local.py` after changing `aurel/harness/tools/workspace.py`, the loop, the REPL, or the workspace API in bots_farm
  (`apitools.py`, `apikeys.py`, `actions.py`) — and in the regression loop.
- `live.py` after a farm deploy that touches the workspace API, and after a release (with `--aurel aurel` for the installed one).

They are not in CI: GitHub runners have no bots_farm checkout, and CI never talks to the live workspace.
