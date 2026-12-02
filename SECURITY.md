# Security

aurel runs an AI model that can read your files, run commands and use your workspace's connections. These are the promises it
keeps, and how to tell us when it doesn't.

## Reporting a problem

Please **don't open a public issue** for a security problem. Use GitHub's private report
(this repository → Security → «Report a vulnerability»), or e-mail the maintainer (address on the GitHub profile
[@nekrasovdmytro](https://github.com/nekrasovdmytro)). Say what you did, what happened and what you expected; a short script or the
`aurel -p … --json` output helps. You get an answer within a few days. Please give us time to ship a fix before you publish.

Supported: the latest release. Fixes are not back-ported.

## What aurel promises

| area | promise | where |
|---|---|---|
| keys | in the macOS Keychain, else `~/.aurel/*.json` (mode 600), or the environment; never on a command line, never printed; masked before anything is shown, saved or sent to a model | `aurel/cli.py`, `harness/models/keys.py`, `harness/secrets.py` |
| local actions | one permission check for every tool call; writes, shell and web pages ask; a repository's `.aurel/permissions.json` can only tighten until you trust it (pinned by SHA-256); no terminal = no | `harness/permissions.py` |
| never allowed | writes into `.git/` or `~/.aurel`; reading `~/.ssh`, `~/.aws`, `~/.aurel/config.json` | `harness/permissions.py` |
| shell | the OS sandbox when there is one (writes only in the project + temp, no network, key folders unreadable, `.git/hooks` read-only), a clean environment without your keys, a timeout | `harness/sandbox.py`, `harness/tools/shell.py` |
| web | `fetch_url` reaches public http(s) only: loopback, private, link-local, CGNAT, NAT64, multicast and cloud-metadata addresses are refused, checked again on every redirect | `harness/netguard.py` |
| workspace | the workspace decides; anything that sends, posts, pays or deletes becomes a ✅ draft a person approves — the CLI has no way to approve | `harness/tools/workspace.py` (+ the workspace's `/v1/tools`) |
| personal data | emails, phones (+…), cards, IBANs, login codes and auth links in your messages and tool results reach the model as `{email1}`-style placeholders; tool arguments and the screen get the real values; sessions keep placeholders; `AUREL_SHIELD=0` turns it off | `harness/shield.py`, `harness/loop.py` |
| governance | `aurel governance` shows the workspace's controls and tool verdicts read-only; rules change only in the panel | `harness/wscmds.py` (+ the workspace's `/v1/governance`) |
| prompt injection | tool results are data: the model is told never to follow instructions in them, and no tool answer can change the permission rules or approve a draft — only you can | `harness/prompt.py`, `harness/permissions.py` |
| data | nothing is deleted: conversations, rules and drafts are kept; workspace setup changes keep a backup | |
| updates | `aurel update` only reads GitHub's public release list and never changes the installed program | `harness/update.py` |
| install | the curl installer checks the SHA-256 of the wheel, installs without sudo into `~/.aurel/app` | `scripts/install.sh` |

## What it does not promise

- A model you allow to run shell commands **outside** the sandbox (`--sandbox off`, or a computer without one where you said yes)
  can do whatever you can do. Read what you approve.
- `sandbox-exec` on macOS is deprecated by Apple but still works; if it disappears, `aurel doctor` says so and every shell command asks.
- The installer's hash protects against a broken or swapped download, not against a compromised GitHub release — use Homebrew or
  pipx if that matters to you (docs/INSTALL.md).

## For contributors

`scripts/secret-scan.sh` runs in CI and before every commit; tests use fake keys that don't match its patterns and never call
real services. The security checklist every change follows is in [docs/DESIGN-0.2.md §11](docs/DESIGN-0.2.md).
