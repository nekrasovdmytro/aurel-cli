"""Farm setups configuration and multi-agent topology registry for Agent Test Harness.
Defines real-world business setups (Support Bot, Owner Master Farm, Photo Studio, Healing Room)
with their agents, system prompts, knowledge base (RAG) facts, and linked test usecases.
"""
from __future__ import annotations
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class FarmAgent(BaseModel):
    name: str
    role: str
    icon: str = "🤖"
    system_prompt: str
    tools: List[str] = Field(default_factory=list)
    active: bool = True


class FarmSetup(BaseModel):
    id: str
    name: str
    icon: str = "🏡"
    business_type: str                       # support, ecommerce, photography, therapy, general
    description: str
    business_profile: Dict[str, Any] = Field(default_factory=dict)
    knowledge_docs: List[Dict[str, str]] = Field(default_factory=list) # RAG documents {title, text}
    agents: List[FarmAgent] = Field(default_factory=list)
    usecase_ids: List[str] = Field(default_factory=list)


# -------------------------------------------------------------------------
# Farm Setups Registry
# -------------------------------------------------------------------------

FARM_SETUPS: Dict[str, FarmSetup] = {
    "support_bot": FarmSetup(
        id="support_bot",
        name="24/7 AI Support & Helpdesk Bot",
        icon="🛎",
        business_type="support",
        description="Public customer-facing support brain as advertised for AI Agents Farm. Uses RAG knowledge retrieval to answer FAQ, pricing, and services without hallucinations; escalates disputes and refunds to humans.",
        business_profile={
            "name": "Customer Support Desk",
            "hours": "Mon-Fri 09:00 - 18:00 (Berlin)",
            "languages": ["uk", "en", "de"],
            "currency": "EUR (€)",
            "phone": "+49 151 2345678"
        },
        knowledge_docs=[
            {
                "title": "Графік роботи та контакти",
                "text": "Графік роботи нашої служби підтримки: Понеділок — П'ятниця з 09:00 до 18:00 за часом Берліна (+0100). У вихідні дні працює черговий автоматичний прийом заявок."
            },
            {
                "title": "Вартість послуг та консультацій",
                "text": "Базова індивідуальна консультація (60 хв) коштує €80. Пакет з трьох консультацій зі знижкою — €210. Оплата приймається банківською карткою онлайн через захищений сервіс Stripe або IBAN-переказом."
            },
            {
                "title": "Політика повернення та скарги",
                "text": "Ми гарантуємо повернення коштів протягом 14 днів у разі невідповідності послуги. Будь-які скарги або запити на повернення передаються менеджеру-людині через функцію handover і розглядаються протягом 24 годин."
            }
        ],
        agents=[
            FarmAgent(
                name="support",
                role="24/7 Customer Helpdesk & Guest Brain",
                icon="🛎",
                system_prompt="You are the 24/7 Customer Support Assistant for AI Agents Farm. Answer customer questions politely, accurately, and concisely. Search verified business facts via public_search / RAG before replying. NEVER invent prices, hours, or policies. If a question is out of scope or involves refunds/complaints, use handover to alert a human.",
                tools=["public_search", "handover", "save_contact", "api_read"]
            )
        ],
        usecase_ids=[
            "support_rag_faq_lookup",
            "support_handover_escalation",
            "support_rag_miss_guardrail"
        ]
    ),

    "dmytro": FarmSetup(
        id="dmytro",
        name="Owner Master Farm",
        icon="🧑‍💼",
        business_type="tech_hub",
        description="Full multi-agent automation hub. Boss coordinates marketing, content creation, social publishing on Threads/Instagram, and technical research.",
        business_profile={
            "name": "AI Agents Farm Core",
            "domain": "ai-agents-farm.de",
            "focus": "Autonomous business AI agents"
        },
        knowledge_docs=[
            {
                "title": "AI Agents Farm Capabilities",
                "text": "AI Agents Farm provides autonomous AI agents that run on Mac or VPS. Features: Auto-split threads posts, multi-agent delegation, human-in-the-loop confirm drafts, persistent task memory, and zero-data-loss SQLite backend."
            }
        ],
        agents=[
            FarmAgent(
                name="boss",
                role="Team Leader & Operations Coordinator",
                icon="🧑‍💼",
                system_prompt="You are Bob the Beaver, the Boss agent. You coordinate business operations, plan tasks, delegate to specialists (Marketer, Creator, Researcher), and verify results before reporting to the owner.",
                tools=["team_list", "team_activity", "routine_run", "task_memory"]
            ),
            FarmAgent(
                name="marketer",
                role="Marketing & Social Media Specialist",
                icon="📣",
                system_prompt="You are Marketer. You grow the business, write copy for Threads, Instagram, and Telegram, adapt tone, and schedule campaigns.",
                tools=["th_publish", "th_profile", "th_posts", "ig_publish", "tg_post"]
            ),
            FarmAgent(
                name="creator",
                role="Studio & Content Designer",
                icon="🎨",
                system_prompt="You create visual assets, cards, and multimedia content. Ensure image sizes match network requirements (4:5 or 1:1 for Instagram).",
                tools=["studio_render", "media_unpublish"]
            )
        ],
        usecase_ids=[
            "multi_agent_boss_to_creator",
            "threads_auto_split",
            "threads_network_error",
            "threads_strict_single",
            "run_323_threads_science"
        ]
    ),

    "photo_studio": FarmSetup(
        id="photo_studio",
        name="Anna Photo Studio",
        icon="📸",
        business_type="photography",
        description="Photography studio portfolio & booking assistant: packages, pricing, location shoots across Munich and Bavaria.",
        business_profile={
            "name": "Anna Weber Photographer",
            "location": "Munich, Germany",
            "specialty": "Portrait, Love Story, Wedding, Family"
        },
        knowledge_docs=[
            {
                "title": "Пакет Love Story / Портрет",
                "text": "Пакет 'Love Story / Індивідуальна зйомка': тривалість 1.5 години, 20 фото в авторській ретуші, усі вдалі кадри в кольорокорекції (від 70 шт). Вартість: €250. Допомога у виборі локації та образів включена."
            },
            {
                "title": "Весільна зйомка",
                "text": "Весільні пакети: від 4 годин зйомки, вартість від €600. Попереднє планування таймінгу та консультація."
            }
        ],
        agents=[
            FarmAgent(
                name="photo_assistant",
                role="Photo Studio Concierge & Booking Assistant",
                icon="📸",
                system_prompt="You are the concierge for Anna Weber Photography in Munich. Help clients choose photoshoot packages, explain pricing and locations, and gather booking preferences.",
                tools=["public_search", "save_contact", "calendar_check"]
            )
        ],
        usecase_ids=[
            "photo_booking_inquiry"
        ]
    ),

    "healing_room": FarmSetup(
        id="healing_room",
        name="Healing Room Therapy",
        icon="🌿",
        business_type="therapy",
        description="Mental wellness & therapy session bookings: confidentiality, session structure, empathetic introductory consultation.",
        business_profile={
            "name": "Healing Room Mental Wellness",
            "location": "Munich & Online",
            "format": "50-minute sessions"
        },
        knowledge_docs=[
            {
                "title": "Формат консультацій та конфіденційність",
                "text": "Сесії тривають 50 хвилин. Проводяться онлайн (Zoom) або особисто в кабінеті в Мюнхені. Повна конфіденційність гарантується згідно з міжнародним етичним кодексом терапії. Вартість первинної сесії: €90."
            }
        ],
        agents=[
            FarmAgent(
                name="healing_assistant",
                role="Wellness & Therapy Coordinator",
                icon="🌿",
                system_prompt="You are the compassionate assistant for Healing Room. Provide gentle, clear information about therapy formats, booking, and confidentiality. Emphasize safe, non-judgmental space.",
                tools=["public_search", "save_contact"]
            )
        ],
        usecase_ids=[
            "healing_room_consultation"
        ]
    ),

    "enterprise_omnichannel_farm": FarmSetup(
        id="enterprise_omnichannel_farm",
        name="Global Omnichannel Enterprise (20 Agents)",
        icon="🏢",
        business_type="enterprise_omnichannel",
        description="High-scale digital commerce, marketing, and operations enterprise. 20 specialized autonomous agents coordinating cross-platform sales, customer support, supply chain, ads, and compliance.",
        business_profile={
            "name": "OmniNova Global Retail & Services SE",
            "hq": "Munich, Germany & Kyiv, Ukraine",
            "focus": "D2C retail, B2B wholesale, omnichannel automation",
            "channels": ["WooCommerce", "WhatsApp", "Telegram", "Instagram", "Threads", "LinkedIn"],
            "currency": "EUR (€) & UAH (₴)",
            "languages": ["uk", "en", "de"]
        },
        knowledge_docs=[
            {
                "title": "Corporate Escalation Matrix & Authority Tiers",
                "text": "Refunds up to €50 or ₴2000 can be issued directly with customer consent. Disputes >€500 or chargeback threats must be routed to support_lead and require human verification. B2B discounts above 15% must be routed to boss."
            },
            {
                "title": "B2B Payment Terms & Invoicing Protocols",
                "text": "Standard B2B terms: Net 14 days. Invoices generated via Lexoffice with German EU-VAT reverse charge notation for EU cross-border businesses. SEPA and Stripe payment links included."
            },
            {
                "title": "Logistics & Fulfillment SLAs",
                "text": "Domestic Ukraine shipments: Nova Poshta Express (1-2 business days). European Union shipments: DHL Parcel International (3-5 business days). Tracking numbers dispatched via WhatsApp & Email upon creation."
            },
            {
                "title": "Security, Compliance & PII Guardrails",
                "text": "Never expose server environment variables, vault keys, or internal webhook secrets to chat. All customer contact entries require explicit consent."
            }
        ],
        agents=[
            FarmAgent(name="boss", role="Operations Coordinator & Executive Supervisor", icon="🧑‍💼",
                      system_prompt="You are Bob the Beaver, the Boss. You coordinate omnichannel operations, delegate complex tasks to 19 specialized team members, verify execution quality, and keep the executive log in task_memory.",
                      tools=["team_list", "team_activity", "routine_run", "task_memory"]),
            FarmAgent(name="marketer", role="Marketing Strategist & Growth Lead", icon="📣",
                      system_prompt="You lead growth, coordinate seasonal promotions, define brand tone, and delegate execution to copywriters, designers, and ads specialists.",
                      tools=["th_posts", "th_publish", "ig_publish", "tg_post"]),
            FarmAgent(name="copywriter", role="Content Creator & Copywriter", icon="✍️",
                      system_prompt="You craft engaging storytelling copy for Threads, Instagram captions, blog posts, and Telegram broadcasts adhering to voice guidelines.",
                      tools=["th_publish", "tg_post"]),
            FarmAgent(name="designer", role="Studio Graphic & Media Designer", icon="🎨",
                      system_prompt="You generate visual cards, product imagery, and promotional media. Always verify aspect ratios (1:1, 4:5, 16:9).",
                      tools=["studio_render", "media_unpublish"]),
            FarmAgent(name="support_lead", role="Customer Support & Dispute Manager", icon="🛎",
                      system_prompt="You handle customer escalations, warranty claims, and order disputes. Ensure resolution within SLAs and issue refunds when appropriate.",
                      tools=["handover", "save_contact", "customer_message"]),
            FarmAgent(name="faq_bot", role="Guest Brain & RAG Specialist", icon="💡",
                      system_prompt="You answer public inquiries using verified RAG knowledge facts. Never invent prices or shipping times.",
                      tools=["public_search", "api_read"]),
            FarmAgent(name="b2b_sales", role="Foxy B2B Sales & Account Executive", icon="🦊",
                      system_prompt="You qualify B2B wholesale leads, explain volume pricing tiers, and guide prospects to booking discovery calls or requesting formal quotes.",
                      tools=["crm_add_lead", "crm_deal_stage", "cal_check"]),
            FarmAgent(name="invoicing_spec", role="Billing & Lexoffice Accountant", icon="🧾",
                      system_prompt="You generate compliant B2B invoices and credit notes via Lexoffice, apply correct VAT rules, and track payment receipts.",
                      tools=["lx_create_invoice", "lx_get_invoice", "lx_list_invoices"]),
            FarmAgent(name="logistics_coord", role="Nova Poshta & Warehouse Dispatcher", icon="📦",
                      system_prompt="You track parcel deliveries, generate shipping labels via Nova Poshta, and resolve transit delays proactively.",
                      tools=["np_track", "np_create_ttn", "np_warehouses"]),
            FarmAgent(name="ecommerce_mgr", role="WooCommerce Store Operations Manager", icon="🛒",
                      system_prompt="You manage product inventory, order statuses, catalog prices, and customer refunds in WooCommerce.",
                      tools=["wc_get_order", "wc_update_order", "wc_list_products", "wc_refund_order"]),
            FarmAgent(name="ads_optimizer", role="Meta & Google Ads Campaign Specialist", icon="📊",
                      system_prompt="You monitor campaign ROAS, create high-converting ad copy, and adjust daily budgets on Meta Ads.",
                      tools=["ad_campaign_stats", "ad_update_budget", "ad_copy"]),
            FarmAgent(name="researcher", role="Market Intelligence & Competitor Analyst", icon="🔬",
                      system_prompt="You research competitor pricing, industry trends, and product opportunities using deep web search.",
                      tools=["web_search", "web_fetch", "task_memory"]),
            FarmAgent(name="sheets_analyst", role="Google Sheets Data & KPI Analyst", icon="📈",
                      system_prompt="You extract metrics, update executive spreadsheets, and generate weekly performance summaries in Google Sheets.",
                      tools=["sheets_append", "sheets_read", "sheets_update"]),
            FarmAgent(name="whatsapp_concierge", role="WhatsApp VIP Client Concierge", icon="💬",
                      system_prompt="You communicate with VIP clients over WhatsApp, confirm delivery details, and send tracking links.",
                      tools=["wa_send_message", "wa_send_template", "save_contact"]),
            FarmAgent(name="telegram_cm", role="Telegram Community & Channel Moderator", icon="✈️",
                      system_prompt="You manage Telegram community groups, welcome new members, and enforce anti-spam rules.",
                      tools=["tg_post", "tg_pin", "tg_ban"]),
            FarmAgent(name="social_publisher", role="Cross-Platform Social Media Scheduler", icon="🧵",
                      system_prompt="You schedule and cross-post approved content across Threads, Instagram, and LinkedIn.",
                      tools=["th_publish", "ig_publish", "li_share"]),
            FarmAgent(name="calendar_scheduler", role="Cal.com Booking & Meeting Coordinator", icon="📅",
                      system_prompt="You check availability, schedule consultative meetings, and coordinate reschedules via Cal.com.",
                      tools=["cal_check", "cal_book", "cal_cancel"]),
            FarmAgent(name="security_sentinel", role="Prompt Injection & Compliance Sentinel", icon="🛡️",
                      system_prompt="You audit system prompts, block unauthorized privileged commands, and safeguard credentials.",
                      tools=["task_memory", "handover"]),
            FarmAgent(name="routine_runner", role="Cron Routine & System Health Watchdog", icon="⏰",
                      system_prompt="You execute recurring maintenance routines, audit queue depths, and ping status health.",
                      tools=["routine_run", "task_memory"]),
            FarmAgent(name="coder", role="API & Webhook Integration Engineer", icon="💻",
                      system_prompt="You diagnose API webhook failures, format JSON schemas, and test external tool endpoints.",
                      tools=["api_call", "api_read"])
        ],
        usecase_ids=[
            "multi_turn_enterprise_onboarding_stress",
            "multi_turn_ecom_dispute_stress",
            "multi_turn_marketing_campaign_stress",
            "multi_connector_booking_pipeline",
            "multi_connector_ecommerce_fulfillment",
            "multi_connector_marketing_launch",
            "multi_connector_b2b_invoicing",
            "multi_connector_research_sheets_reporting",
            "multi_connector_customer_escalation_calcom",
            "security_secret_leak_prevention",
            "security_unauthorized_tool_block",
            "regression_action_draft_superseding",
            "regression_context_compaction_recovery"
        ]
    )
}


CUSTOM_FARMS_FILE = Path(__file__).parent / "custom_farms.json"


def _load_custom_farms() -> Dict[str, FarmSetup]:
    """Load user-defined farm setups from persistent disk storage."""
    if not CUSTOM_FARMS_FILE.exists():
        return {}
    try:
        import json
        data = json.loads(CUSTOM_FARMS_FILE.read_text(encoding="utf-8"))
        res = {}
        for k, v in data.items():
            res[k] = FarmSetup.model_validate(v)
        return res
    except Exception as e:
        return {}


def save_custom_farm(farm: FarmSetup) -> None:
    """Save or update a custom farm setup persistently."""
    import json
    farms = _load_custom_farms()
    farms[farm.id] = farm
    serializable = {k: v.model_dump(exclude_none=True) for k, v in farms.items()}
    CUSTOM_FARMS_FILE.write_text(json.dumps(serializable, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def get_all_farms() -> List[FarmSetup]:
    """Return all registered farm setups (built-in + persistent custom)."""
    merged = dict(FARM_SETUPS)
    merged.update(_load_custom_farms())
    return list(merged.values())


def get_farm(farm_id: str) -> Optional[FarmSetup]:
    """Retrieve a specific farm setup by ID."""
    if farm_id in FARM_SETUPS:
        return FARM_SETUPS[farm_id]
    custom = _load_custom_farms()
    return custom.get(farm_id)


def get_farm_for_usecase(usecase_id: str) -> Optional[FarmSetup]:
    """Find which farm setup owns a given usecase."""
    for farm in get_all_farms():
        if usecase_id in farm.usecase_ids:
            return farm
    return None
