#!/usr/bin/env bash
# Pull the pieces that still live in bots_farm into this repo (run from the repo root). Real-data fixtures stay out.
set -euo pipefail
F="${1:-../bots_farm}"
cp "$F/setup_kit/aurel.py" aurel/cli.py
cp "$F/setup_kit/CLAUDE.md" "$F/setup_kit/setup.example.json" kit/
cp "$F/static/link/farmlink.py" aurel/farmlink.py
rsync -a --delete --exclude __pycache__ --exclude 'fixtures/run_*' --exclude 'fixtures/live_*' --exclude 'fixtures/regress_boss_*' \
  --exclude 'fixtures/zernio_support_dm_by_username.json' --exclude 'fixtures/zernio_post_social_crossplatform_happy.json' \
  --exclude 'fixtures/multi_connector_b2b_invoicing.json' --exclude 'static/deepseek_agent_report.html' "$F/agent_harness/" agent_harness/
echo "synced from $F — now run: python3 -m pytest -q tests && scripts/secret-scan.sh"
