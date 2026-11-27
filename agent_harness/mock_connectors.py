"""Mock connectors framework: intercepts all outward connector tool executions.
Never calls real external APIs. Records call parameters (Spy) and returns configurable responses (Happy / Error).
"""
import asyncio
import functools
import logging
import time
from typing import Any, Callable, Dict, List, Optional

import connectors
from connectors import Ctx, Tool, ToolError
from agent_harness.models import ConnectorMockMode, ToolCallRecord

log = logging.getLogger("agent_harness.mock_connectors")

# Realistic default mock returns for common farm tools
DEFAULT_MOCK_RETURNS: Dict[str, Any] = {
    "th_publish": lambda args, count: {
        "post_id": f"mock_th_post_{count}",
        "link": f"https://threads.net/@user/post/mock_{count}",
        "thread_replies": len(args.get("_chunks", [])) - 1 if len(args.get("_chunks", [])) > 1 else 0,
        "chunks_posted": len(args.get("_chunks", [])) or 1
    },
    "th_profile": lambda args, count: {
        "username": "testuser",
        "name": "Test User",
        "threads_biography": "AI Agents Farm testing account",
        "threads_profile_picture_url": "https://example.com/pic.jpg",
        "id": "12345"
    },
    "th_posts": lambda args, count: [
        {"id": f"mock_th_post_{i}", "text": f"Recent Threads post #{i} about innovation", "timestamp": "2026-11-02T10:00:00Z"}
        for i in range(1, 4)
    ],
    "ig_post": lambda args, count: {
        "post_id": f"mock_ig_{count}",
        "link": f"https://instagram.com/p/mock_{count}"
    },
    "fb_post": lambda args, count: {
        "post_id": f"mock_fb_{count}",
        "link": f"https://facebook.com/permalink/mock_{count}"
    },
    "tg_post": lambda args, count: {
        "message_id": 1000 + count,
        "channel": args.get("channel", "@test_channel"),
        "ok": True
    },
    "email_send": lambda args, count: {
        "sent": True,
        "id": f"mock_msg_{count}",
        "to": args.get("to")
    },
    "studio_render": lambda args, count: {
        "set_id": f"mock_set_{count}",
        "images": [f"mock_set_{count}/01.jpg", f"mock_set_{count}/02.jpg"],
        "count": 2
    },
    "google_calendar_create": lambda args, count: {
        "event_id": f"mock_evt_{count}",
        "link": "https://calendar.google.com/event?id=mock"
    },
    "web_search": lambda args, count: [
        {"title": f"Result for {args.get('query')}", "snippet": "Detailed snippet about AI agents...", "link": "https://example.com/ai"}
    ],
    "public_search": lambda args, count: [
        {
            "title": "Графік роботи та вартість",
            "snippet": "Графік роботи: Пн-Пт 09:00 - 18:00 (Берлін). Базова консультація (60 хв) — €80. Пакет з 3 консультацій — €210. Оплата онлайн через Stripe або банківським переказом.",
            "score": 0.95
        }
    ],
    "handover": lambda args, count: {
        "ok": True,
        "ticket_id": f"ticket_{1000 + count}",
        "status": "escalated_to_owner",
        "message": "Handover notification delivered to business owner"
    },
    "save_contact": lambda args, count: {
        "ok": True,
        "contact_id": 500 + count,
        "saved": True
    },
    "knowledge_search": lambda args, count: [
        {
            "title": "Графік роботи та вартість",
            "snippet": "Графік роботи: Пн-Пт 09:00 - 18:00 (Берлін). Базова консультація (60 хв) — €80. Пакет з 3 консультацій — €210. Оплата онлайн через Stripe або банківським переказом.",
            "source": "business"
        }
    ],
    "crm_update": lambda args, count: {
        "ok": True,
        "contact_id": args.get("contact_id") or 1,
        "stage": args.get("stage") or "lead",
        "note": args.get("note") or "escalated"
    },
    "shop_products": lambda args, count: [
        {
            "id": f"gid://shopify/Product/{count}",
            "title": "Зволожуючий крем для обличчя Hydrate Pro 50ml",
            "status": "ACTIVE",
            "total_inventory": 14,
            "variants": [{"id": f"gid://shopify/ProductVariant/{count}", "price": "38.50 EUR", "inventory_quantity": 14}]
        }
    ],
    "shop_orders": lambda args, count: [
        {"id": f"gid://shopify/Order/{count}", "order_number": 1000 + count, "total_price": "38.50 EUR", "status": "paid"}
    ],
    "wp_create": lambda args, count: {
        "id": 1400 + count,
        "title": args.get("title", "Draft post"),
        "status": args.get("status", "draft"),
        "link": f"https://example.com/?p={1400 + count}"
    },
    "wp_posts": lambda args, count: [
        {"id": 1400 + count, "title": "5 способів оптимізувати підтримку", "status": "publish"}
    ],
    "calendar_create": lambda args, count: {
        "id": f"gcal_evt_{count}",
        "summary": args.get("summary", "Консультація"),
        "start": args.get("start", "2026-11-04T15:00:00+01:00"),
        "end": args.get("end", "2026-11-04T15:45:00+01:00"),
        "htmlLink": f"https://calendar.google.com/calendar/event?eid=mock_gcal_{count}"
    },
    "calendar_list": lambda args, count: [
        {"id": f"gcal_evt_{count}", "summary": "Поточна подія", "start": "2026-11-04T10:00:00Z"}
    ],
    "meta_campaigns": lambda args, count: [
        {"id": f"cmp_{count}", "name": "Retargeting Website Visitors Q4", "status": "ACTIVE", "spend": 142.50, "clicks": 620, "ctr": 3.36}
    ],
    "meta_account": lambda args, count: {
        "id": "act_8899120",
        "name": "BotsFarm Meta Ads",
        "currency": "EUR",
        "account_status": 1
    },
    "web_read": lambda args, count: {
        "url": args.get("url"),
        "text": "Detailed public content from the requested webpage."
    },
    # Google Tools
    "gmail_search": lambda args, count: [
        {"id": f"msg_{count}", "from": "client@example.com", "subject": "Запит на консультацію", "snippet": "Доброго дня, цікавить впровадження AI-агентів...", "date": "2026-11-03"}
    ],
    "gmail_read": lambda args, count: {
        "id": args.get("id", f"msg_{count}"),
        "from": "client@example.com",
        "to": "business@botsfarm.de",
        "subject": "Запит на консультацію",
        "text": "Доброго дня! Хочемо автоматизувати підтримку клієнтів у Telegram та Instagram. Скільки часу це займає?"
    },
    "gmail_send": lambda args, count: {
        "ok": True,
        "id": f"msg_sent_{count}",
        "to": args.get("to", "client@example.com"),
        "subject": args.get("subject", "")
    },
    "gmail_draft": lambda args, count: {
        "ok": True,
        "id": f"draft_{count}",
        "subject": args.get("subject", "Чернетка")
    },
    "sheets_create": lambda args, count: {
        "id": f"sheet_{count}",
        "title": args.get("title", "Звіт"),
        "url": f"https://docs.google.com/spreadsheets/d/mock_sheet_{count}"
    },
    "sheets_read": lambda args, count: [
        ["Послуга", "Ціна (EUR)", "Термін (дні)"],
        ["Базовий AI бот", "500", "3"],
        ["CRM + Instagram", "850", "5"],
        ["Enterprise Farm", "1500", "10"]
    ],
    "sheets_append": lambda args, count: {
        "ok": True,
        "sheet_id": args.get("sheet_id", f"sheet_{count}"),
        "rows_appended": len(args.get("rows", [])) or 1
    },
    "docs_create": lambda args, count: {
        "id": f"doc_{count}",
        "title": args.get("title", "Документ"),
        "url": f"https://docs.google.com/document/d/mock_doc_{count}"
    },
    "docs_append": lambda args, count: {
        "ok": True,
        "doc_id": args.get("doc_id", f"doc_{count}"),
        "updated": True
    },
    "tasks_list": lambda args, count: [
        {"id": f"task_{count}", "title": "Підготувати звіт для клієнта", "status": "needsAction"}
    ],
    "tasks_add": lambda args, count: {
        "id": f"task_{count}",
        "title": args.get("title", "Нове завдання"),
        "status": "needsAction"
    },
    # Meta Ads & Ads Studio
    "meta_adsets": lambda args, count: [
        {"id": f"adset_{count}", "name": "Lookalike 1% Buyers", "status": "ACTIVE", "budget": 25.00}
    ],
    "meta_insights": lambda args, count: {
        "spend": 350.40,
        "impressions": 12400,
        "clicks": 580,
        "ctr": 4.68,
        "cpc": 0.60,
        "roas": 3.8
    },
    "meta_pause_ad": lambda args, count: {
        "ok": True,
        "ad_id": args.get("ad_id"),
        "status": "PAUSED"
    },
    "meta_campaign_create": lambda args, count: {
        "id": f"cmp_{count}",
        "name": args.get("name", "New Promo Campaign"),
        "status": "PAUSED"
    },
    "ad_copy": lambda args, count: [
        {
            "platform": "instagram",
            "headline": "Автоматизуйте рутину за 24 години",
            "body": "Штучний інтелект бере на себе відповіді клієнтам, бронювання та звіти.",
            "cta": "Спробувати безкоштовно"
        },
        {
            "platform": "threads",
            "headline": "Чому бізнес втрачає 30% лідів уночі?",
            "body": "Клієнти пишуть, коли ви спите. AI Agents Farm відповідає за 3 секунди.",
            "cta": "Дізнатися більше"
        }
    ],
    "ad_drafts": lambda args, count: [
        {"id": count, "platform": "meta", "text": "Текст оголошення #1", "status": "draft"}
    ],
    # Sales CRM & Products
    "crm_contacts": lambda args, count: [
        {"id": 1, "name": "Олена Мельник", "stage": "lead", "phone": "+380501234567", "channel": "telegram"},
        {"id": 2, "name": "Сергій Бондар", "stage": "customer", "phone": "+380671234567", "channel": "instagram"}
    ],
    "crm_contact": lambda args, count: {
        "id": args.get("contact_id", 1),
        "name": "Олена Мельник",
        "stage": "lead",
        "email": "olena.melnyk@example.com",
        "phone": "+380501234567",
        "channel": "telegram",
        "notes": "Цікавиться пакетом 'Бізнес Старт'",
        "orders_count": 0
    },
    "crm_add_contact": lambda args, count: {
        "ok": True,
        "id": 100 + count,
        "name": args.get("name", "Новий лід"),
        "stage": args.get("stage", "lead")
    },
    "crm_search": lambda args, count: [
        {"id": 1, "name": "Олена Мельник", "snippet": "Запитувала про інтеграцію з CRM та ціни"}
    ],
    "crm_report": lambda args, count: {
        "period_days": args.get("days", 7),
        "total_chats": 48,
        "new_leads": 12,
        "orders": 6,
        "revenue_eur": 1840.00,
        "unanswered_gaps": 2
    },
    "products_list": lambda args, count: [
        {"id": 1, "name": "AI Консультація 60 хв", "price": 80.00, "currency": "EUR"},
        {"id": 2, "name": "Налаштування бота 'Під ключ'", "price": 450.00, "currency": "EUR"},
        {"id": 3, "name": "Місячна підтримка Farm", "price": 120.00, "currency": "EUR"}
    ],
    "order_create": lambda args, count: {
        "ok": True,
        "order_id": 2000 + count,
        "customer": args.get("name", "Клієнт"),
        "total": args.get("total", 80.00),
        "status": "pending_payment"
    },
    "payment_link": lambda args, count: {
        "ok": True,
        "link": f"https://pay.ai-agents-farm.de/order/mock_{2000 + count}",
        "order_id": args.get("order_id", 2000 + count)
    },
    "customer_message": lambda args, count: {
        "sent": True,
        "channel": args.get("channel", "telegram"),
        "recipient": args.get("to", "customer")
    },
    "shop_overview": lambda args, count: {
        "paid_30d_eur": 4250.00,
        "orders_to_ship": 3,
        "waiting_payment": 2,
        "top_product": "AI Консультація"
    },
    "shop_fulfil": lambda args, count: {
        "ok": True,
        "order_id": args.get("order_id"),
        "status": "shipped",
        "ttn": args.get("ttn", "20450012345678")
    },
    # Nova Poshta
    "np_track": lambda args, count: [
        {
            "ttn": args.get("ttn", "20450987654321"),
            "status": "Прибув у відділення",
            "city_recipient": "Київ",
            "warehouse_recipient": "Відділення №42 (вул. Саксаганського, 119)",
            "delivery_date": "2026-11-03",
            "cost": 85.00
        }
    ],
    "np_cities": lambda args, count: [
        {"city_ref": "8d5a980d-391c-11dd-90d9-001a92567626", "name": "Київ"}
    ],
    "np_warehouses": lambda args, count: [
        {"warehouse_ref": "16f72886-4b3a-11e4-ab6d-005056801329", "number": 42, "description": "Відділення №42 (до 30 кг)"}
    ],
    "np_price": lambda args, count: {
        "cost": 85.00,
        "estimated_days": 1
    },
    "np_create_ttn": lambda args, count: {
        "ok": True,
        "ttn": f"20450{10000000 + count}",
        "cost": 85.00
    },
    # Lexware Office (Invoicing)
    "lx_contacts": lambda args, count: [
        {"id": f"lx_cnt_{count}", "name": "Lindgren Design UG", "email": "info@lindgren-design.example"}
    ],
    "lx_create_contact": lambda args, count: {
        "id": f"lx_cnt_{count}",
        "name": args.get("name", "New Client")
    },
    "lx_create_invoice": lambda args, count: {
        "id": f"lx_inv_{100 + count}",
        "voucher_number": f"RE-2026-{100 + count}",
        "total_gross": args.get("total", 1200.00),
        "status": "draft",
        "link": f"https://app.lexoffice.de/invoices/{100 + count}"
    },
    "lx_finalize_invoice": lambda args, count: {
        "id": args.get("invoice_id", f"lx_inv_{100 + count}"),
        "voucher_number": f"RE-2026-{100 + count}",
        "status": "open"
    },
    "lx_invoices": lambda args, count: [
        {"id": f"lx_inv_{100 + count}", "number": f"RE-2026-{100 + count}", "total": 1200.00, "status": "draft"}
    ],
    # Cal.com
    "cal_event_types": lambda args, count: [
        {"id": 8901, "title": "Стратегічна сесія AI (45 хв)", "slug": "ai-strategy", "link": "https://cal.com/owner/ai-strategy"},
        {"id": 8902, "title": "Експрес-діагностика (15 хв)", "slug": "intro", "link": "https://cal.com/owner/intro"}
    ],
    "cal_bookings": lambda args, count: [
        {"id": f"booking_{count}", "title": "Стратегічна сесія", "start": "2026-11-04T15:00:00Z", "attendee": "m.koval@example.com"}
    ],
    "cal_create_booking": lambda args, count: {
        "id": f"booking_{count}",
        "confirmed": True,
        "link": "https://cal.com/booking/mock"
    },
    # Brevo
    "br_send_email": lambda args, count: {
        "ok": True,
        "message_id": f"brevo_{count}",
        "to": args.get("to")
    },
    "br_contacts": lambda args, count: [
        {"email": "contact@example.com", "attributes": {"FIRSTNAME": "Anna"}}
    ],
    "br_campaigns": lambda args, count: [
        {"id": 101, "name": "Monthly Newsletter", "status": "sent", "sent_date": "2026-11-01"}
    ],
    # WhatsApp
    "wa_inbox": lambda args, count: [
        {"id": f"wa_msg_{count}", "from": "+380671234567", "text": "Добрий день, підкажіть вартість підключення?"}
    ],
    "wa_send": lambda args, count: {
        "ok": True,
        "message_id": f"wa_out_{count}",
        "to": args.get("to")
    },
    "wa_templates": lambda args, count: [
        {"name": "booking_confirmation_uk", "language": "uk", "status": "APPROVED"}
    ],
    # Instagram & Facebook
    "ig_media": lambda args, count: [
        {"id": "ig_media_1", "caption": "Пост про автоматизацію бізнесу", "like_count": 84, "comments_count": 6}
    ],
    "ig_comments": lambda args, count: [
        {"id": f"ig_c_{count}", "text": "Скільки коштує такий бот?", "from": {"username": "client_kyiv"}}
    ],
    "ig_reply_comment": lambda args, count: {
        "ok": True,
        "id": f"ig_c_reply_{count}",
        "comment_id": args.get("comment_id")
    },
    "ig_insights": lambda args, count: {
        "reach": 4200,
        "impressions": 6100,
        "profile_views": 310,
        "follower_count": 1850
    },
    "ig_send_dm": lambda args, count: {
        "ok": True,
        "recipient_id": args.get("recipient_id"),
        "message_id": f"ig_dm_{count}"
    },
    "fb_page": lambda args, count: {
        "id": "12345678",
        "name": "AI Agents Farm",
        "followers_count": 3200
    },
    "fb_posts": lambda args, count: [
        {"id": f"fb_post_{count}", "message": "Новий реліз платформи!", "shares": 12, "comments": 4}
    ],
    "fb_publish": lambda args, count: {
        "id": f"fb_post_{count}",
        "post_id": f"12345678_fb_post_{count}",
        "link": f"https://facebook.com/12345678/posts/{count}"
    },
    "fb_insights": lambda args, count: {
        "page_impressions": 8400,
        "page_engaged_users": 640
    },
    # LinkedIn
    "li_profile": lambda args, count: {
        "name": "Alex Weber",
        "headline": "Founder & AI Architect at AI Agents Farm",
        "vanity_name": "alex-weber"
    },
    "li_post": lambda args, count: {
        "ok": True,
        "urn": f"urn:li:share:{890000 + count}",
        "link": f"https://linkedin.com/feed/update/urn:li:share:{890000 + count}"
    },
    # WooCommerce
    "wc_orders": lambda args, count: [
        {"id": 400 + count, "order_number": 400 + count, "total": "65.00", "status": "processing", "customer": "Марія Шевченко"}
    ],
    "wc_products": lambda args, count: [
        {"id": 81, "name": "Натуральна сироватка для обличчя", "price": "32.00", "stock_status": "instock", "stock_quantity": 18}
    ],
    "wc_set_order_status": lambda args, count: {
        "id": args.get("id"),
        "status": args.get("status", "completed"),
        "ok": True
    },
    # Team & Handover
    "team_delegate": lambda args, count: {
        "ok": True,
        "task_id": f"tsk_{count}",
        "delegated_to": args.get("agent", "specialist"),
        "status": "dispatched"
    },
    "team_list": lambda args, count: [
        {"name": "foxy", "role": "Sales & Support", "status": "active"},
        {"name": "creator", "role": "Content & SMM", "status": "active"},
        {"name": "researcher", "role": "Web Research & Intelligence", "status": "active"}
    ]
}


# Connectors whose tools only read / write the farm's own (sandbox) database or files — these may run for real in a test.
LOCAL_CONNECTORS = {"notes", "knowledge", "board", "team", "routines", "subagents", "missions", "reminders", "farmcfg", "social", "miniapps", "automations", "workflows"}
NET_ALLOWED = {"api.deepseek.com"}          # live-AI mode only (mock_ai) — every other outgoing request is refused inside a test


class HarnessNetworkBlocked(RuntimeError):
    pass


def block_network(allow_ai: bool):
    """Refuse every outgoing HTTP request (httpx sync + async) except DeepSeek in live-AI mode. → undo()"""
    import httpx
    orig_a, orig_s = httpx.AsyncClient.send, httpx.Client.send

    def _ok(req) -> bool:
        host = req.url.host or ""
        return host in ("127.0.0.1", "localhost", "testserver") or (allow_ai and host in NET_ALLOWED)

    async def a_send(self, request, *a, **k):
        if not _ok(request):
            raise HarnessNetworkBlocked(f"harness: no real network ({request.url.host}) — mock this tool")
        return await orig_a(self, request, *a, **k)

    def s_send(self, request, *a, **k):
        if not _ok(request):
            raise HarnessNetworkBlocked(f"harness: no real network ({request.url.host}) — mock this tool")
        return orig_s(self, request, *a, **k)
    httpx.AsyncClient.send, httpx.Client.send = a_send, s_send

    def undo():
        httpx.AsyncClient.send, httpx.Client.send = orig_a, orig_s
    return undo


class MockConnectorHarness:
    """Context manager and interceptor for connectors."""

    def __init__(self, mode: ConnectorMockMode = ConnectorMockMode.HAPPY,
                 custom_responses: Optional[Dict[str, Any]] = None,
                 error_tools: Optional[List[str]] = None,
                 simulated_latency_sec: float = 0.0):
        self.mode = mode
        self.custom_responses = custom_responses or {}
        self.error_tools = set(error_tools or [])
        self.simulated_latency_sec = simulated_latency_sec
        self.calls: List[ToolCallRecord] = []
        self._orig_tools: Dict[str, Callable] = {}
        self._active = False

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()

    def start(self):
        if self._active:
            return
        self.calls.clear()
        self.__dict__.pop("_started", None)
        self._orig_tools.clear()
        self._orig_connected: Dict[str, Callable] = {}

        # Mock connected status and intercept all connector methods
        for cname, conn in connectors.load_all().items():
            self._orig_connected[cname] = (conn.connected, "connected" in conn.__dict__)
            conn.connected = lambda account_uid=111: True

            for attr in dir(conn):
                try:
                    fn = getattr(conn, attr)
                except Exception:
                    continue
                t = getattr(fn, "_tool", None)
                if t and callable(fn):
                    tool_name = t.name
                    self._orig_tools[(cname, attr)] = (fn, attr in conn.__dict__)
                    mock_fn = self._build_mock_fn(tool_name, fn, t, cname)
                    mock_fn._tool = t
                    setattr(conn, attr, mock_fn)

        self._active = True

    def stop(self):
        if not self._active:
            return
        for (cname, attr), (orig_fn, own) in self._orig_tools.items():
            conn = connectors.get(cname)
            if conn:
                if own:
                    setattr(conn, attr, orig_fn)
                else:                                   # was the class method → remove our instance attribute (no shadowing left behind)
                    conn.__dict__.pop(attr, None)
        for cname, (orig_conn, own) in getattr(self, "_orig_connected", {}).items():
            conn = connectors.get(cname)
            if conn:
                if own:
                    conn.connected = orig_conn
                else:
                    conn.__dict__.pop("connected", None)
        self._orig_tools.clear()
        self._active = False

    def _build_mock_fn(self, tool_name: str, orig_fn: Callable, tool_obj: Tool, cname: str = "") -> Callable:
        @functools.wraps(orig_fn)
        async def _mock_tool_fn(ctx: Ctx, **kwargs) -> Any:
            if self.simulated_latency_sec > 0:
                await asyncio.sleep(self.simulated_latency_sec)

            # ⚡ numbered when the call STARTS (batched look-ups run at the same time → the n-th call still gets the n-th recorded result)
            seen_n = self.__dict__.setdefault("_started", {})
            seen_n[tool_name] = max(seen_n.get(tool_name, 0), len([c for c in self.calls if c.tool == tool_name])) + 1
            count = seen_n[tool_name]
            call_rec = ToolCallRecord(
                tool=tool_name,
                args=kwargs,
                caller_uid=ctx.uid,
                account_uid=ctx.account_uid,
                action_id=ctx.action_id
            )

            # Check if this tool is configured to simulate an error
            risk = tool_obj.risk_for(kwargs) if callable(tool_obj.risk) else tool_obj.risk
            is_mutating_or_send = (risk in ("send", "change")) or tool_name.startswith(("th_publish", "ig_publish", "fb_post", "tg_post", "email_send"))

            if self.error_tools:
                should_error = (tool_name in self.error_tools)
            elif cname in LOCAL_CONNECTORS:
                should_error = False               # «error mode» = outside services fail; the farm's own DB tools still work
            else:
                # In generic ERROR mode, simulate failure on outward mutating/send actions
                should_error = (self.mode == ConnectorMockMode.ERROR and is_mutating_or_send)

            if should_error:
                err_msg = f"Simulated failure for {tool_name}: Service unavailable (503)"
                call_rec.error = err_msg
                self.calls.append(call_rec)
                raise ToolError(err_msg)

            # Check for custom mock response specified in usecase fixture
            if tool_name in self.custom_responses:
                resp = self.custom_responses[tool_name]
                res = resp(kwargs, count) if callable(resp) else resp
                if isinstance(res, dict) and isinstance(res.get("_sequence"), list) and res["_sequence"]:     # recorded: n-th call → n-th result
                    seq = res["_sequence"]
                    res = seq[min(count, len(seq)) - 1]
                if isinstance(res, dict) and res.get("_recorded_error"):                                        # recorded failure → same failure
                    call_rec.error = str(res.get("error") or "recorded error")
                    self.calls.append(call_rec)
                    raise ToolError(call_rec.error)
                if isinstance(res, dict) and res.get("_out_files"):        # the fixture says: this tool MADE these files (pictures, reports)
                    ctx.out_files.extend(str(x) for x in res["_out_files"])
                    res = {k: v for k, v in res.items() if k != "_out_files"}
                call_rec.result = res
                self.calls.append(call_rec)
                return res

            # Tool webhook_send safely delegates to orig_fn since transport is mocked in runner
            if tool_name == "webhook_send":
                try:
                    res = await orig_fn(ctx, **kwargs)
                    call_rec.result = res
                    self.calls.append(call_rec)
                    return res
                except Exception as e:
                    call_rec.error = str(e)
                    self.calls.append(call_rec)
                    raise

            # Check if tool is outward / risky (Threads, Meta, Email, etc.)
            # Outward tools must never touch real networks
            risk = tool_obj.risk_for(kwargs) if callable(tool_obj.risk) else tool_obj.risk
            is_outward = risk in ("send", "change") or tool_name.startswith(("th_", "ig_", "fb_", "tg_", "email_"))
            if cname in LOCAL_CONNECTORS and risk != "send":
                is_outward = False         # farm-local changes (routines, board, notes…) run for real in the sandbox → fixtures test real effects

            if is_outward:
                generator = DEFAULT_MOCK_RETURNS.get(tool_name)
                if generator:
                    res = generator(kwargs, count) if callable(generator) else generator
                else:
                    res = {"ok": True, "id": f"mock_{tool_name}_{count}", "message": "Executed via MockConnectorHarness"}
                call_rec.result = res
                self.calls.append(call_rec)
                return res

            # Only FARM-LOCAL connectors run their real logic (against the sandbox DB). A read tool of any outside service (web, mail,
            # calendar, MCP, brokers, APIs…) is mocked too — a test never touches a real network or a real account.
            if cname not in LOCAL_CONNECTORS:
                generator = DEFAULT_MOCK_RETURNS.get(tool_name)
                res = (generator(kwargs, count) if callable(generator) else generator) if generator else \
                    {"ok": True, "items": [], "mock": True, "note": f"{tool_name}: harness mock (no real data) — add mock_connector_responses for real-looking data"}
                call_rec.result = res
                self.calls.append(call_rec)
                return res
            try:
                res = await orig_fn(ctx, **kwargs)
                call_rec.result = res
                self.calls.append(call_rec)
                return res
            except Exception as e:
                call_rec.error = str(e)
                self.calls.append(call_rec)
                raise

        return _mock_tool_fn

    def get_calls(self, tool_name: Optional[str] = None) -> List[ToolCallRecord]:
        if not tool_name:
            return list(self.calls)
        return [c for c in self.calls if c.tool == tool_name]
