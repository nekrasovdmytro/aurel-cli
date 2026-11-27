#!/usr/bin/env bash
# Refuse to publish keys, tokens or personal data. Exit 1 on a hit.
set -uo pipefail
hits=$(grep -rnIE "[0-9]{8,10}:AA[A-Za-z0-9_-]{30,}|sk-(ant-|or-)?[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|bf_[A-Za-z0-9]{30,}|bfh\.[A-Za-z0-9]{20,}" \
       --exclude-dir=.git --exclude=secret-scan.sh . || true)
if [ -n "$hits" ]; then echo "✗ possible secrets:"; echo "$hits"; exit 1; fi
echo "✓ no secrets found"
