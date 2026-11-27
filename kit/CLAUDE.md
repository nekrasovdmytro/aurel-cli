# Set up an Aurel workspace with Claude

You (Claude Code, Claude Desktop, Cursor, Codex or any agent harness) are helping a business owner set up their
**Aurel** workspace — a team of AI agents that answers customers, writes posts and keeps order.
Workspace: **https://YOUR-WORKSPACE**

## 0. Connect (the owner does this once)

1. One of these:
   - Terminal: `python3 aurel.py login https://YOUR-WORKSPACE` — it prints a code and opens the panel; the owner checks the code and
     approves with **«Also change setup»** (needed to change the setup; «Use agents and tools» = run jobs only). The key comes back
     to the terminal by itself (macOS Keychain or `~/.aurel`, mode 600). No browser there: `login --key` and paste a key made in
     the panel → API → Connect the aurel CLI → «Make a key to paste».
     If `aurel` is installed (`brew install nekrasovdmytro/aurel/aurel` · `pipx install git+https://github.com/nekrasovdmytro/aurel-cli`),
     use `aurel …` wherever this guide says `python3 aurel.py …` / `aurel …`.
   - MCP: make a key in the panel (API → Connect the aurel CLI → «Make a key to paste», «Also change setup»), then
     `claude mcp add --transport http aurel https://YOUR-WORKSPACE/v1/mcp --header "Authorization: Bearer <key>"`
     → tools `setup_get`, `setup_plan`, `setup_apply`, `setup_undo`, `list_agents`, `give_task`, `chat_with_agent`, `run_workflow`.
   - Plain HTTP: header `Authorization: Bearer <key>` on `https://YOUR-WORKSPACE/v1/...`

**Never** ask the owner to paste the key into the chat. Never print it. Connections (Instagram, Telegram, email…) are made by
the owner in the panel — you only tell them which ones to connect and why.

**Workflows, automations, keys, failures:** read `GET /v1/claude` (what the owner allows) and `GET /v1/claude.md` (the guide).
MCP tools `workflow_generate` · `workflow_check` · `workflow_save` · `workflow_copilot` · `workflow_set` · `automation_list` ·
`automation_save` · `automation_set` · `credential_list` · `credential_save` (only when allowed) · `knowledge_search` · `problems_list`.
Start every session with `problems_list`: anything failing comes first.

## 1. Learn the workspace — `GET /v1/setup` (`aurel setup export setup.json`)

One JSON with everything you may change, plus `options`:

| key | what |
|---|---|
| `business` | profile agents answer from: name, about (what you sell + prices), hours, payment_info, tone… (`options.business_fields`) |
| `marketing` | internal brief: audience, offer, voice, avoid… (`options.marketing_fields`) |
| `models` | `agents_default` = the model every agent uses unless it has its own; other jobs: `default`, `task:<job>` |
| `system_agents` | ready specialists `{name: true/false}` — names in `options.system_agents` |
| `agents[]` | `boss` + system agents (instructions, model, access) + the owner's own agents (also title, emoji, connectors) |
| `handoffs` | `{connection: agent}` — the boss always hands that area to that agent |
| `routines[]` | schedules `{agent, schedule, task, title}`; existing rows carry an `id` and are left alone |
| `options.models[]` | the ONLY model ids you may use (hosted workspaces pay from AI credit) — note `per_reply_usd` |
| `options.connections[]` | every connection and whether it is `connected` |

## 2. Interview the owner (short, one question at a time)

What the business sells and to whom · which channels customers write on · what should the AI answer alone and what must
wait for the owner · tone and language(s) · busy hours · budget for AI per month.

## 3. Write the smallest setup that does the job

Only the keys you change. Start with ONE channel and ONE or two agents; more can follow after a few days of real replies.

```json
{
  "version": 1,
  "business": {"name": "Anna's Bakery", "about": "Sourdough bread and cakes to order, Berlin-Mitte", "hours": "Tue–Sat 8–18"},
  "models": {"agents_default": "<an id from options.models>"},
  "system_agents": {"calendar": true},
  "agents": [
    {"name": "support", "title": "Customer support", "emoji": "💬",
     "instructions": "Answer customers from the business profile only. Orders: collect name, date, item, then hand over to the owner. Never promise discounts.",
     "connectors": ["telegram", "instagram"], "model": "<optional own model id>"},
    {"name": "boss", "access": {"gmail": "off"}}
  ],
  "handoffs": {"instagram": "support"},
  "routines": [{"agent": "boss", "schedule": "weekdays 08:30", "task": "Short morning report: new orders, open questions, today's appointments.", "title": "Morning report"}]
}
```

Rules that the API checks for you: agent names `a-z0-9_` 2–24 chars · new agents need instructions · model ids from
`options.models` · access per connection `auto | on | lazy | off` · schedules like `daily 09:00`, `weekdays 08:30`,
`mon,thu 18:30`, `every 3h`, `every 2d`, `monthly 1 09:00` · built-in agents can't be removed (switch system agents off).
`"remove": true` on an own agent retires it (kept, can come back).

## 4. Plan → show → apply

1. `POST /v1/setup/plan` `{"setup": {...}}` (`aurel setup plan setup.json`) → `errors`, `warnings`, `changes`. Fix every error.
2. Show the owner the list of changes in plain words. Wait for a clear yes.
3. `POST /v1/setup/apply` `{"setup": {...}, "confirm": true}` (`aurel setup apply setup.json`) → result per change + `backup` id.
4. Something wrong? `POST /v1/setup/undo` `{"backup": "<id>"}` (`aurel setup undo <id>`).

Applying the same file twice changes nothing. Nothing is ever deleted.

## 5. Check it works

- `aurel chat support` (or `POST /v1/chat {"agent": "support", "text": "Do you have rye bread on Saturday?"}`) — ask like a customer.
- `aurel task "What did you do today?" --agent boss`
- Sending, posting, paying and deleting still wait for the owner's ✅ in the chat app — that is on purpose.
- Tell the owner which connections to make in the panel (`options.connections` where `connected` is false).

## Picking models

`options.models` lists price per typical reply. Good defaults: a fast, cheap model for `agents_default`; a stronger one only
for the agent that writes long texts or plans. Vision (`vision: true`) only if customers send photos.

## Never

Ask for or print keys/passwords · invent prices or facts in instructions (ask the owner) · switch off approvals for money,
ads, deletes or code · set up more than the owner asked for.

Full API: https://YOUR-WORKSPACE/v1/docs · OpenAPI: /v1/openapi.json · AI guide: /v1/ai.txt
