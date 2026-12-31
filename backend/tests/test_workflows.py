import json
from decimal import Decimal

import pytest

from app.graph.runtime import AgentRuntime
from app.graph.hello import ModelResponse
from app.graph.workflow import WorkflowRuntime
from app.memory.store import InMemoryStore
from app.models.agent import AgentDefinition, ToolDescriptor
from app.models.workflow import WorkflowDefinition, WorkflowEdge, WorkflowNode
from app.observability.pricing import estimate_cost
from app.tools.registry import ToolRegistry


def test_runs_project_manager_then_data_architect() -> None:
    agents = {
        "project-manager": AgentDefinition(
            id="project-manager",
            name="Gerente de Projetos",
            system_prompt="Create a structured project backlog.",
        ),
        "data-architect": AgentDefinition(
            id="data-architect",
            name="Arquiteto de Dados",
            system_prompt="Create a technical ETL architecture from the project plan.",
        ),
    }
    runtime = AgentRuntime(
        tools=ToolRegistry(),
        memory=InMemoryStore(),
        model=lambda prompt: f"model output: {prompt}",
    )
    workflow_runtime = WorkflowRuntime(runtime, agents.__getitem__)
    workflow = WorkflowDefinition(
        id="sales-etl-planning",
        name="Planejamento do ETL de vendas",
        nodes=[
            WorkflowNode(id="project-plan", kind="agent", agent_id="project-manager"),
            WorkflowNode(
                id="architecture",
                kind="agent",
                agent_id="data-architect",
                input_mapping={"project_plan": "project-plan", "source_problem": "input"},
            ),
        ],
        edges=[WorkflowEdge(source_node_id="project-plan", target_node_id="architecture")],
        entry_node="project-plan",
        output_node="architecture",
    )

    result = workflow_runtime.run(
        workflow,
        {
            "problem": "Construir um pipeline diário de vendas a partir de CSVs.",
            "architecture_context": "Validar, deduplicar, enriquecer e carregar vendas aprovadas.",
        },
        user_id="user-1",
    )

    assert result.run.status == "completed"
    assert [node_run.node_id for node_run in result.run.node_runs] == ["project-plan", "architecture"]
    assert result.output.source_node_id == "architecture"
    assert "project_plan" in result.output.content
    assert "model output" in result.output.content
    assert len(result.run.artifacts) == 2
    assert result.run.workflow_version == 1
    assert result.run.trace_id
    assert result.run.total_tokens == 0
    assert result.run.estimated_cost == 0
    assert result.run.duration_ms >= 0
    assert all(node_run.duration_ms >= 0 for node_run in result.run.node_runs)


def test_aggregates_tokens_and_costs_by_workflow_and_node() -> None:
    agents = {
        "first": AgentDefinition(id="first", name="First", system_prompt="Help.", model="gpt-4o-mini"),
        "second": AgentDefinition(id="second", name="Second", system_prompt="Help.", model="gpt-4o-mini"),
    }
    runtime = AgentRuntime(
        tools=ToolRegistry(),
        memory=InMemoryStore(),
        models={"gpt-4o-mini": lambda _prompt: ModelResponse(content="answer", usage={"input": 10, "output": 4})},
    )
    workflow = WorkflowDefinition(
        id="usage",
        name="Usage",
        nodes=[
            WorkflowNode(id="first", kind="agent", agent_id="first"),
            WorkflowNode(id="second", kind="agent", agent_id="second"),
        ],
        edges=[WorkflowEdge(source_node_id="first", target_node_id="second")],
        entry_node="first",
        output_node="second",
    )

    result = WorkflowRuntime(runtime, agents.__getitem__).run(workflow, {"problem": "hello"})

    assert result.run.input_tokens == 20
    assert result.run.output_tokens == 8
    assert result.run.total_tokens == 28
    assert result.run.estimated_cost == 0.0000078
    assert result.run.models_used == ["gpt-4o-mini"]
    assert [node_run.total_tokens for node_run in result.run.node_runs] == [14, 14]


def test_estimates_cost_for_benchmarked_maintenance_models() -> None:
    assert estimate_cost("gpt-5.4-mini", 1560, 1515) == Decimal("0.0079875")
    assert estimate_cost("gpt-6-luna", 1560, 3104) == Decimal("0.001708")


def test_runs_tool_node_before_agent_node() -> None:
    agents = {
        "project-manager": AgentDefinition(
            id="project-manager",
            name="Gerente de Projetos",
            system_prompt="Create a plan from the transcript.",
        )
    }
    tools = ToolRegistry()
    tools.register("transcribe", lambda argument: f"transcript: {argument}")
    runtime = AgentRuntime(
        tools=tools,
        memory=InMemoryStore(),
        model=lambda prompt: f"model output: {prompt}",
    )
    workflow = WorkflowDefinition(
        id="audio-planning",
        name="Audio planning",
        nodes=[
            WorkflowNode(
                id="transcription",
                kind="tool",
                tool_name="transcribe",
                config={"output_type": "transcript"},
            ),
            WorkflowNode(
                id="project-plan",
                kind="agent",
                agent_id="project-manager",
                input_mapping={"transcript": "transcription"},
            ),
        ],
        edges=[WorkflowEdge(source_node_id="transcription", target_node_id="project-plan")],
        entry_node="transcription",
        output_node="project-plan",
    )

    result = WorkflowRuntime(runtime, agents.__getitem__, tools=tools).run(
        workflow,
        {"audio_artifact_id": "audio-123"},
    )

    assert result.run.status == "completed"
    assert [node_run.kind for node_run in result.run.node_runs] == ["tool", "agent"]
    assert result.run.node_runs[0].tool_name == "transcribe"
    assert result.run.node_runs[0].agent_run_id is None
    assert result.run.artifacts[0].type == "transcript"
    assert "transcript:" in result.run.artifacts[0].content
    assert "transcript" in result.output.content


def test_rejects_non_linear_workflow() -> None:
    workflow = WorkflowDefinition(
        id="invalid",
        name="Invalid",
        nodes=[
            WorkflowNode(id="first", kind="agent", agent_id="agent"),
            WorkflowNode(id="second", kind="agent", agent_id="agent"),
            WorkflowNode(id="third", kind="agent", agent_id="agent"),
        ],
        edges=[
            WorkflowEdge(source_node_id="first", target_node_id="second"),
            WorkflowEdge(source_node_id="first", target_node_id="third"),
        ],
        entry_node="first",
        output_node="third",
    )

    try:
        WorkflowRuntime._linear_order(workflow)
    except ValueError as error:
        assert "linear" in str(error)
    else:
        raise AssertionError("Expected non-linear workflow to be rejected")


def test_validates_workflow_input_schema_before_running_nodes() -> None:
    calls: list[str] = []
    agent = AgentDefinition(id="agent", name="Agent", system_prompt="Help.")
    runtime = AgentRuntime(
        tools=ToolRegistry(),
        memory=InMemoryStore(),
        model=lambda prompt: calls.append(prompt) or "answer",
    )
    workflow = WorkflowDefinition(
        id="input-contract",
        name="Input contract",
        nodes=[WorkflowNode(id="step", kind="agent", agent_id="agent")],
        entry_node="step",
        output_node="step",
        input_schema={
            "type": "object",
            "properties": {"problem": {"type": "string"}},
            "required": ["problem"],
            "additionalProperties": False,
        },
    )

    with pytest.raises(ValueError, match="Workflow input does not match"):
        WorkflowRuntime(runtime, lambda _: agent).run(workflow, {"unexpected": True})

    assert calls == []


def test_rejects_forward_node_references_before_running_workflow() -> None:
    calls: list[str] = []
    agent = AgentDefinition(id="agent", name="Agent", system_prompt="Help.")
    runtime = AgentRuntime(
        tools=ToolRegistry(),
        memory=InMemoryStore(),
        model=lambda prompt: calls.append(prompt) or "answer",
    )
    workflow = WorkflowDefinition(
        id="forward-reference",
        name="Forward reference",
        nodes=[
            WorkflowNode(
                id="first",
                kind="agent",
                agent_id="agent",
                input_mapping={"later": "second"},
            ),
            WorkflowNode(id="second", kind="agent", agent_id="agent"),
        ],
        edges=[WorkflowEdge(source_node_id="first", target_node_id="second")],
        entry_node="first",
        output_node="second",
    )

    with pytest.raises(ValueError, match="before it is available"):
        WorkflowRuntime(runtime, lambda _: agent).run(workflow, {"problem": "hello"})

    assert calls == []


def test_agent_node_validates_structured_extraction_output() -> None:
    expected = {"services": ["replace filter"]}
    agent = AgentDefinition(id="extractor", name="Extractor", system_prompt="Return JSON.")
    runtime = AgentRuntime(
        tools=ToolRegistry(),
        memory=InMemoryStore(),
        model=lambda _prompt: json.dumps(expected),
    )
    workflow = WorkflowDefinition(
        id="structured-extraction",
        name="Structured extraction",
        nodes=[
            WorkflowNode(
                id="extract",
                kind="agent",
                agent_id="extractor",
                output_schema={
                    "type": "object",
                    "properties": {"services": {"type": "array", "items": {"type": "string"}}},
                    "required": ["services"],
                    "additionalProperties": False,
                },
            )
        ],
        entry_node="extract",
        output_node="extract",
    )

    result = WorkflowRuntime(runtime, lambda _: agent).run(workflow, {"text": "Replace filter."})

    assert json.loads(result.output.content) == expected


def test_tool_node_uses_registered_input_and_output_contracts() -> None:
    tools = ToolRegistry()
    tools.register(
        "normalize",
        lambda argument: json.dumps({"normalized": json.loads(argument)["payload"]["text"].upper()}),
        ToolDescriptor(
            name="normalize",
            display_name="Normalize",
            description="Normalizes text.",
            source="native",
            input_schema={
                "type": "object",
                "properties": {
                    "payload": {
                        "type": "object",
                        "properties": {"text": {"type": "string"}},
                        "required": ["text"],
                        "additionalProperties": False,
                    }
                },
                "required": ["payload"],
                "additionalProperties": False,
            },
            output_type="normalized-text",
            output_schema={
                "type": "object",
                "properties": {"normalized": {"type": "string"}},
                "required": ["normalized"],
                "additionalProperties": False,
            },
        ),
    )
    runtime = AgentRuntime(tools=tools, memory=InMemoryStore(), model=lambda _prompt: "unused")
    workflow = WorkflowDefinition(
        id="tool-contracts",
        name="Tool contracts",
        nodes=[
            WorkflowNode(
                id="normalize",
                kind="tool",
                tool_name="normalize",
                input_mapping={"payload": "input"},
            )
        ],
        entry_node="normalize",
        output_node="normalize",
    )

    unused_agent = AgentDefinition(id="unused", name="Unused", system_prompt="Unused.")
    result = WorkflowRuntime(runtime, lambda _: unused_agent, tools=tools).run(
        workflow,
        {"text": "service"},
    )

    assert result.output.type == "normalized-text"
    assert json.loads(result.output.content) == {"normalized": "SERVICE"}


def test_rejects_invalid_node_schema_and_external_schema_references() -> None:
    with pytest.raises(ValueError, match="valid JSON Schema"):
        WorkflowNode(
            id="invalid",
            kind="agent",
            agent_id="agent",
            output_schema={"type": "not-a-json-schema-type"},
        )

    with pytest.raises(ValueError, match="local JSON Schema references"):
        WorkflowNode(
            id="external-ref",
            kind="agent",
            agent_id="agent",
            output_schema={"$ref": "https://example.invalid/schema.json"},
        )


def test_rejects_invalid_tool_output_before_running_following_node() -> None:
    tools = ToolRegistry()
    tool_calls: list[str] = []
    tools.register(
        "extract",
        lambda _argument: tool_calls.append("extract") or '{"valid":false}',
        ToolDescriptor(
            name="extract",
            display_name="Extract",
            description="Returns structured extraction.",
            source="native",
            output_type="result",
            output_schema={
                "type": "object",
                "properties": {"valid": {"const": True}},
                "required": ["valid"],
            },
        ),
    )
    agent_calls: list[str] = []
    agents = {
        "next": AgentDefinition(id="next", name="Next", system_prompt="Use extracted data.")
    }
    runtime = AgentRuntime(
        tools=tools,
        memory=InMemoryStore(),
        model=lambda prompt: agent_calls.append(prompt) or "answer",
    )
    workflow = WorkflowDefinition(
        id="invalid-output",
        name="Invalid output",
        nodes=[
            WorkflowNode(id="extract", kind="tool", tool_name="extract"),
            WorkflowNode(
                id="next",
                kind="agent",
                agent_id="next",
                input_mapping={"extraction": "extract"},
            ),
        ],
        edges=[WorkflowEdge(source_node_id="extract", target_node_id="next")],
        entry_node="extract",
        output_node="next",
    )

    with pytest.raises(ValueError, match="Output from workflow node 'extract' does not match"):
        WorkflowRuntime(runtime, agents.__getitem__, tools=tools).run(workflow, {"text": "source"})

    assert tool_calls == ["extract"]
    assert agent_calls == []


def test_rejects_invalid_tool_input_before_calling_tool() -> None:
    tools = ToolRegistry()
    calls: list[str] = []
    tools.register(
        "requires-text",
        lambda argument: calls.append(argument) or "done",
        ToolDescriptor(
            name="requires-text",
            display_name="Requires text",
            description="Requires a text property.",
            source="native",
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            output_type="result",
        ),
    )
    runtime = AgentRuntime(tools=tools, memory=InMemoryStore(), model=lambda _prompt: "unused")
    workflow = WorkflowDefinition(
        id="invalid-tool-input",
        name="Invalid tool input",
        nodes=[WorkflowNode(id="tool", kind="tool", tool_name="requires-text")],
        entry_node="tool",
        output_node="tool",
    )

    with pytest.raises(ValueError, match="Input to workflow node 'tool' does not match"):
        WorkflowRuntime(runtime, lambda _: AgentDefinition(
            id="unused",
            name="Unused",
            system_prompt="Unused.",
        ), tools=tools).run(workflow, {"unexpected": True})

    assert calls == []
