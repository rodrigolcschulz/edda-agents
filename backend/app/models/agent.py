from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.models.json_schema import validate_schema_definition


class RuleStage(StrEnum):
    INPUT = "input"
    OUTPUT = "output"


class AgentRule(BaseModel):
    name: str
    stage: RuleStage
    blocked_terms: list[str] = Field(default_factory=list)


class ToolDefinition(BaseModel):
    name: str
    description: str
    requires_confirmation: bool = False


class ToolDescriptor(BaseModel):
    name: str
    display_name: str
    description: str
    source: Literal["native", "sandbox", "mcp"]
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_type: str
    output_schema: dict[str, Any] | None = None
    requires_confirmation: bool = False
    mcp_server_id: str | None = None

    @field_validator("input_schema", "output_schema")
    @classmethod
    def validate_contract_schema(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            validate_schema_definition(value, "Tool schema")
        return value


class McpServerDefinition(BaseModel):
    name: str
    command: str
    allowed_tools: list[str] = Field(default_factory=list)


class ModelRouterDefinition(BaseModel):
    simple_model: str
    complex_model: str
    complexity_threshold: int = Field(default=120, ge=1)


class AgentDefinition(BaseModel):
    id: str
    name: str
    system_prompt: str
    model: str = "local-deterministic"
    model_router: ModelRouterDefinition | None = None
    tools: list[ToolDefinition] = Field(default_factory=list)
    rules: list[AgentRule] = Field(default_factory=list)
    mcp_servers: list[McpServerDefinition] = Field(default_factory=list)
    max_steps: int = Field(default=3, ge=1, le=10)
    retrieval_enabled: bool = False
    retrieval_top_k: int = Field(default=3, ge=1, le=10)


class DraftResponse(BaseModel):
    agent: AgentDefinition
    version: int


class DraftSummary(BaseModel):
    id: str
    name: str
    version: int


class AgentCatalogSummary(BaseModel):
    id: str
    name: str
    version: int | None = None
    managed: bool = False


class RunRequest(BaseModel):
    thread_id: str
    user_id: str
    message: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    confirmed_tools: list[str] = Field(default_factory=list)


class RunStep(BaseModel):
    name: str
    detail: str


class RunResponse(BaseModel):
    thread_id: str
    run_id: str
    trace_id: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    model_name: str | None = None
    estimated_cost: float | None = None
    cost_currency: str | None = None
    answer: str
    status: str
    steps: list[RunStep]
    memories_used: list[str] = Field(default_factory=list)