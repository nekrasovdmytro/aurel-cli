"""Data models for Agent Test Harness: usecases, mock configurations, assertions, and test run reports."""
from __future__ import annotations
import time
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, model_validator


class ConnectorMockMode(str, Enum):
    AUTO = "auto"
    HAPPY = "happy"
    ERROR = "error"
    CUSTOM = "custom"


class AIMode(str, Enum):
    MOCKED = "mocked"
    DEEPSEEK = "deepseek"


class AssertionType(str, Enum):
    TOOL_CALLED = "tool_called"
    TOOL_NOT_CALLED = "tool_not_called"
    TOOL_CALL_COUNT = "tool_call_count"
    ARG_MATCH = "arg_match"
    ARG_MAX_LENGTH = "arg_max_length"
    ACTION_CREATED = "action_created"
    ACTION_STATUS = "action_status"
    TASK_MEMORY_EXISTS = "task_memory_exists"
    MEMORY_SAVED = "memory_saved"
    OUTPUT_CONTAINS = "output_contains"
    NO_CRASH = "no_crash"
    WEBHOOK_CALLED = "webhook_called"
    API_STATUS = "api_status"
    MCP_TOOL_CALLED = "mcp_tool_called"
    # 🧠 team brain (brain.py): board items, what an agent saw in its prompt, scoped RAG, plans
    BOARD_ITEM = "board_item"                # expected {kind, to, from, status, contains, priority, count}
    PROMPT_CONTAINS = "prompt_contains"      # target = agent name ("" = any) · expected = text in its system prompt
    PROMPT_NOT_CONTAINS = "prompt_not_contains"
    RAG_HIT = "rag_hit"                      # target = agent ("" = owner) · expected {query, contains, absent}
    DB_QUERY = "db_query"                    # target = a read-only SELECT on the sandbox DB · expected = first value, or {"count": n} rows / {"contains": "x"} / {"min": n, "max": n} first value
    PLAN_STATUS = "plan_status"              # target = plan title · expected status (done / open / doing) or {status, done}


class Assertion(BaseModel):
    type: AssertionType
    target: str = ""                         # tool name, argument path, or field
    expected: Any = None
    passed: Optional[bool] = None
    details: Optional[str] = None


class StepLog(BaseModel):
    step_num: int
    kind: str                                # "ai_prompt", "ai_response", "tool_call", "tool_result", "action", "action_result", "user_turn", "assert", "error"
    summary: str
    data: Any = None
    timestamp: float = Field(default_factory=time.time)
    turn_num: Optional[int] = None
    duration_ms: Optional[int] = None
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None


class ContextMetrics(BaseModel):
    """Deep telemetry on context window consumption, token usage, cost, and efficiency."""
    system_prompt_chars: int = 0
    system_prompt_tokens: int = 0
    tools_schema_chars: int = 0
    tools_schema_tokens: int = 0
    history_chars: int = 0
    history_tokens: int = 0
    memory_chars: int = 0
    memory_tokens: int = 0
    user_input_chars: int = 0
    user_input_tokens: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    cost_usd_deepseek: float = 0.0          # DeepSeek V3/R1 cached / uncached rates
    cost_usd_claude: float = 0.0            # Claude 3.5 Sonnet comparison
    saturation_pct: float = 0.0             # % of 80,000 char budget or 128k token context
    waste_flags: List[str] = Field(default_factory=list) # e.g. ["oversized_tools_schema", "verbose_system_prompt", "unpruned_history"]
    recommendations: List[str] = Field(default_factory=list) # Actionable recommendations for AI/developer optimization


class ToolCallRecord(BaseModel):
    tool: str
    args: Dict[str, Any]
    caller_uid: int
    account_uid: int
    action_id: Optional[int] = None
    timestamp: float = Field(default_factory=time.time)
    result: Any = None
    error: Optional[str] = None


class Usecase(BaseModel):
    id: str
    name: str
    description: str = ""
    agent: str = "creator"                   # boss, creator, researcher, foxy, etc.
    category: str = "general"                # threads, multi_agent, telegram, instagram, crm, etc.
    labels: List[str] = Field(default_factory=list) # ["auto-split", "error-handling", "boss", "regression"]
    task: str = ""
    text: str = ""
    turns: List[str] = Field(default_factory=list)   # Multi-turn conversation prompts
    images: List[str] = Field(default_factory=list)
    source: str = "chat"
    routine: bool = False
    ai_mode: Optional[AIMode] = None
    connector_mode: Optional[ConnectorMockMode] = None
    error_tools: List[str] = Field(default_factory=list)
    mock_ai_responses: List[Dict[str, Any]] = Field(default_factory=list)
    mock_connector_responses: Dict[str, Any] = Field(default_factory=dict)
    assertions: List[Assertion] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    # 🧠 multi-agent scenarios: farm state before the run (agents, groups, who-knows-whom, board, knowledge, learned memory)
    # and a sequence of jobs by different agents [{agent, text, routine, source} | {plan_round: "<plan title>"}] after the main turn
    setup: Dict[str, Any] = Field(default_factory=dict)
    sequence: List[Dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _extract_category_labels(cls, data: Any) -> Any:
        if isinstance(data, dict):
            meta = data.get("metadata") or {}
            if "category" not in data and "category" in meta:
                data["category"] = meta["category"]
            if "labels" not in data and "labels" in meta:
                data["labels"] = meta["labels"]
        return data


class RunConfig(BaseModel):
    ai_mode: AIMode = AIMode.MOCKED
    deepseek_api_key: Optional[str] = None
    connector_mode: ConnectorMockMode = ConnectorMockMode.AUTO
    auto_confirm_actions: bool = True        # whether to simulate user clicking confirm ✅ on drafts
    timeout_sec: int = 180
    category: Optional[str] = None           # filter run to specific category
    label: Optional[str] = None              # filter run to specific label


class RunResult(BaseModel):
    usecase_id: str
    usecase_name: str
    status: str                              # "passed", "failed", "error"
    duration_ms: int = 0
    ai_mode: str = "mocked"
    connector_mode: str = "happy"
    turns_count: int = 1
    steps: List[StepLog] = Field(default_factory=list)
    tool_calls: List[ToolCallRecord] = Field(default_factory=list)
    assertions: List[Assertion] = Field(default_factory=list)
    error: Optional[str] = None
    output_text: str = ""
    created_actions: List[Dict[str, Any]] = Field(default_factory=list)
    suggestions: List[Dict[str, Any]] = Field(default_factory=list)
    context_metrics: Optional[ContextMetrics] = None
