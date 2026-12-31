from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.json_schema import validate_schema_definition


WorkflowNodeKind = Literal["agent", "tool"]
JsonSchema = dict[str, Any]


class WorkflowNode(BaseModel):
    id: str
    kind: WorkflowNodeKind
    agent_id: str | None = None
    tool_name: str | None = None
    input_mapping: dict[str, str] = Field(default_factory=dict)
    input_schema: JsonSchema | None = None
    output_schema: JsonSchema | None = None
    config: dict[str, Any] = Field(default_factory=dict)

    @field_validator("input_schema", "output_schema")
    @classmethod
    def validate_contract_schema(cls, value: JsonSchema | None) -> JsonSchema | None:
        if value is not None:
            validate_schema_definition(value, "Workflow node schema")
        return value

    @model_validator(mode="after")
    def validate_node_kind(self) -> "WorkflowNode":
        if self.kind == "agent" and (self.agent_id is None or self.tool_name is not None):
            raise ValueError("Agent workflow nodes require agent_id and must not define tool_name.")
        if self.kind == "tool" and (self.tool_name is None or self.agent_id is not None):
            raise ValueError("Tool workflow nodes require tool_name and must not define agent_id.")
        return self

class WorkflowEdge(BaseModel):
    source_node_id: str
    target_node_id: str


class WorkflowDefinition(BaseModel):
    id: str
    name: str
    version: int = Field(default=1, ge=1)
    nodes: list[WorkflowNode] = Field(min_length=1)
    edges: list[WorkflowEdge] = Field(default_factory=list)
    entry_node: str
    output_node: str
    input_schema: JsonSchema | None = None

    @field_validator("input_schema")
    @classmethod
    def validate_input_schema(cls, value: JsonSchema | None) -> JsonSchema | None:
        if value is not None:
            validate_schema_definition(value, "Workflow input_schema")
        return value


class WorkflowDraftResponse(BaseModel):
    workflow: WorkflowDefinition
    version: int


class WorkflowSummary(BaseModel):
    id: str
    name: str
    version: int
    managed: bool = False


class Artifact(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    type: str
    content: Any
    source_node_id: str | None = None
    bucket: str | None = None
    object_key: str | None = None
    content_type: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None


class NodeRun(BaseModel):
    workflow_run_id: str
    node_id: str
    kind: WorkflowNodeKind
    agent_run_id: str | None = None
    tool_name: str | None = None
    status: str
    model_name: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost: float | None = None
    cost_currency: str | None = None
    duration_ms: float = 0
    input_artifact_ids: list[str] = Field(default_factory=list)
    output_artifact_ids: list[str] = Field(default_factory=list)
    trace_id: str | None = None


class WorkflowRun(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    workflow_id: str
    workflow_version: int = 1
    status: str
    input: dict[str, Any]
    trace_id: str = Field(default_factory=lambda: str(uuid4()))
    current_node: str | None = None
    artifacts: list[Artifact] = Field(default_factory=list)
    node_runs: list[NodeRun] = Field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost: float | None = 0
    cost_currency: str | None = "USD"
    models_used: list[str] = Field(default_factory=list)
    duration_ms: float = 0
    output_artifact_id: str | None = None
    error: str | None = None


class WorkflowRunResponse(BaseModel):
    run: WorkflowRun
    output: Artifact


class WorkflowExecutionRequest(BaseModel):
    workflow: WorkflowDefinition
    input: dict[str, Any]
    user_id: str = "workflow-user"
