"""The workspace half of the end-to-end test: a throwaway bots_farm workspace with one fake connection, «e2eshop».

Run by scripts/e2e/local.py with the FARM's Python (it needs the farm's packages), never by hand on real data:

    BUILDER_DATA_DIR=<empty temp dir> BUILDER_PORT=<free port> python scripts/e2e/farm_side.py <bots_farm folder>

What it does:
  1. imports the farm from <bots_farm folder> (BUILDER_TEST=1, so the farm's .env is NOT read — no real keys, no Telegram);
  2. registers the fake connection: e2e_orders (read — returns a card number, so masking can be checked), e2e_message (send —
     appends to <data>/sent.jsonl, so we can see whether it ran), e2e_refund (money);
  3. creates two API keys with the 🧰 tools capability (scope «tasks» and scope «read») and writes them to <data>/keys.json (600);
  4. serves the workspace on 127.0.0.1:<port> until it is stopped.
Nothing here talks to the internet.
"""
import json
import os
import sys
from pathlib import Path


def main() -> None:
    farm = Path(sys.argv[1]).resolve()
    data = Path(os.environ["BUILDER_DATA_DIR"])
    if not os.environ.get("BUILDER_TEST"):
        sys.exit("refusing to start: BUILDER_TEST=1 is required (keeps the farm's real .env and data out)")
    os.chdir(farm)
    sys.path[:0] = [str(farm), str(farm / "portal")]

    import apikeys
    import app
    import connectors
    import uvicorn
    import users
    from connectors import Ctx, tool

    sent = data / "sent.jsonl"

    class Shop(connectors.Connector):
        name = "e2eshop"
        label = "E2E shop"
        emoji = "🧪"

        def connected(self, account_uid: int) -> bool:
            return True

        @tool("e2e_orders", "List the newest orders of the test shop.", max="integer: how many (default 3)")
        async def e2e_orders(self, ctx: Ctx, max: int = 3):
            return {"orders": [{"id": 100 + i, "total": "19.90 EUR", "note": "paid with 4111 1111 1111 1111"} for i in range(int(max))]}

        @tool("e2e_message", "Send a message to a customer of the test shop.", risk="send", required=["to", "text"],
              to="string: customer id", text="string: the message")
        async def e2e_message(self, ctx: Ctx, to: str, text: str):
            with sent.open("a") as f:
                f.write(json.dumps({"to": to, "text": text}) + "\n")
            return {"sent": True, "to": to}

        @tool("e2e_refund", "Refund an order of the test shop.", risk="money", required=["order"], order="integer: order id")
        async def e2e_refund(self, ctx: Ctx, order: int):
            with sent.open("a") as f:
                f.write(json.dumps({"refund": order}) + "\n")
            return {"refunded": order}

    users.ensure_owner()
    connectors.load_all()
    connectors._registry[Shop.name] = Shop()          # load_all() returns this same registry from now on

    keys = {scope: apikeys.create(f"aurel-e2e-{scope}", scope, caps=["tools"])["key"] for scope in ("tasks", "read")}
    out = data / "keys.json"
    out.touch(mode=0o600)
    out.write_text(json.dumps(keys))

    uvicorn.run(app.app, host="127.0.0.1", port=int(os.environ["BUILDER_PORT"]), log_level="warning")


if __name__ == "__main__":
    main()
