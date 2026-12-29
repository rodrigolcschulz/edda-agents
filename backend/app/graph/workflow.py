import json
from collections.abc import Callable, Mapping
from time import perf_counter
from typing import Any

from app.artifacts.store import ArtifactStore
from app.graph.runtime import AgentRuntime
from app.models.agent import AgentDefinition, RunRequest
from app.models.json_schema import ContractValidationError, validate_schema_value
from app.models.workflow import (
    Artifact,
    NodeRun,
    WorkflowDefinition,
    WorkflowNode,
    WorkflowRun,
    WorkflowRunResponse,
)
from app.observability.runs import RunStore
from app.tools.registry import ToolRegistry


AgentResolver = Callable[[str], AgentDefinition]


class WorkflowOutputValidationError(ValueError):
    pass


class WorkflowRuntime:
    def __init__(
        self,
        agent_runtime: AgentRuntime,
        resolve_agent: AgentResolver,
        run_store: RunStore | None = None,
        tools: ToolRegistry | None = None,
        artifact_store: ArtifactStore | None = None,
    ) -> None:
        self._agent_runtime = agent_runtime
        self._resolve_agent = resolve_agent
        self._run_store = run_store
        self._tools = tools
        self._artifact_store = artifact_store

    def run(
        self,
        workflow: WorkflowDefinition,
        input_data: Mapping[str, Any],
        user_id: str = "workflow-user",
        *,
        workflow_run: WorkflowRun | None = None,
        persisted_input: dict[str, Any] | None = None,
    ) -> WorkflowRunResponse:
        if workflow_run is None:
            workflow_run = WorkflowRun(
                workflow_id=workflow.id,
                workflow_version=workflow.version,
                status="running",
                input=dict(input_data),
            )
        elif (
            workflow_run.workflow_id != workflow.id
            or workflow_run.workflow_version != workflow.version
            or workflow_run.status != "running"
            or workflow_run.input != dict(input_data)
        ):
            raise ValueError("Provided workflow run does not match the workflow execution.")
        started_at = perf_counter()
        try:
            if self._run_store:
                self._run_store.start_workflow(workflow, workflow_run, user_id, persisted_input)
            ordered_nodes = self._linear_order(workflow)
            if workflow.input_schema is not None:
                validate_schema_value(workflow.input_schema, workflow_run.input, "Workflow input")
            external_input_artifact_ids = self._input_artifact_ids(workflow_run.input)
            if self._artifact_store:
                for artifact_id in external_input_artifact_ids:
                    self._artifact_store.link_to_run(workflow_run.id, artifact_id, "input")
            artifacts: dict[str, Artifact] = {}
            for node in ordered_nodes:
                if workflow_run.status != "running":
                    raise RuntimeError("Workflow run was marked failed before completion.")
                workflow_run.current_node = node.id
                node_started_at = perf_counter()
                tool_descriptor = None
                if node.kind == "tool":
                    if self._tools is None:
                        raise RuntimeError("Workflow tools are not configured.")
                    if node.tool_name is None:
                        raise ValueError(f"Tool node '{node.id}' must define tool_name.")
                    tool_descriptor = self._tools.get_descriptor(node.tool_name)

                node_input = self._build_node_context(node, workflow_run.input, artifacts)
                if node.kind == "tool" and node.config.get("include_run_context"):
                    node_input["_workflow_context"] = {
                        "run_id": workflow_run.id,
                        "trace_id": workflow_run.trace_id,
                    }
                input_schema = node.input_schema
                if input_schema is None and tool_descriptor is not None:
                    input_schema = tool_descriptor.input_schema
                if input_schema is not None:
                    validate_schema_value(input_schema, node_input, f"Input to workflow node '{node.id}'")
                message = json.dumps(node_input, ensure_ascii=False, indent=2, default=str)
                response = None
                if node.kind == "agent":
                    if node.agent_id is None:
                        raise ValueError(f"Agent node '{node.id}' must define agent_id.")
                    agent = self._resolve_agent(node.agent_id)
                    response = self._agent_runtime.run(
                        agent,
                        RunRequest(
                            thread_id=f"{workflow_run.id}:{node.id}",
                            user_id=user_id,
                            message=message,
                            metadata={
                                "workflow_id": workflow.id,
                                "parent_run_id": workflow_run.id,
                                "parent_trace_id": workflow_run.trace_id,
                            },
                        ),
                    )
                    if response.status != "completed":
                        raise RuntimeError(f"Workflow node '{node.id}' ended with status '{response.status}'.")
                    content = response.answer
                else:
                    if self._tools is None:
                        raise RuntimeError("Workflow tools are not configured.")
                    if node.tool_name is None:
                        raise ValueError(f"Tool node '{node.id}' must define tool_name.")
                    content = self._tools.execute(node.tool_name, message)

                output_schema = node.output_schema
                if output_schema is None and tool_descriptor is not None:
                    output_schema = tool_descriptor.output_schema
                if output_schema is not None:
                    try:
                        validate_schema_value(
                            output_schema,
                            self._structured_value(content),
                            f"Output from workflow node '{node.id}'",
                        )
                    except ContractValidationError as error:
                        raise WorkflowOutputValidationError(str(error)) from error
                if node.config.get("structured_output"):
                    if not isinstance(content, str):
                        raise WorkflowOutputValidationError(
                            f"Workflow node '{node.id}' expected a JSON-encoded object output."
                        )
                    try:
                        content = json.loads(content)
                    except json.JSONDecodeError as error:
                        raise WorkflowOutputValidationError(
                            f"Workflow node '{node.id}' did not return valid JSON."
                        ) from error

                input_artifact_ids = [artifact.id for artifact in artifacts.values()]
                artifact = Artifact(
                    type=node.config.get(
                        "output_type",
                        tool_descriptor.output_type if tool_descriptor is not None else f"{node.id}-output",
                    ),
                    content=content,
                    source_node_id=node.id,
                )
                if self._artifact_store:
                    artifact = self._artifact_store.store_content(artifact, workflow_run.id)
                artifacts[node.id] = artifact
                workflow_run.artifacts.append(artifact)
                workflow_run.node_runs.append(
                    NodeRun(
                        workflow_run_id=workflow_run.id,
                        node_id=node.id,
                        kind=node.kind,
                        agent_run_id=response.run_id if response else None,
                        tool_name=node.tool_name,
                        status=response.status if response else "completed",
                        model_name=response.model_name if response else node.config.get("model_name"),
                        input_tokens=response.input_tokens if response else 0,
                        output_tokens=response.output_tokens if response else 0,
                        total_tokens=response.total_tokens if response else 0,
                        estimated_cost=response.estimated_cost if response else 0,
                        cost_currency=response.cost_currency if response else "USD",
                        duration_ms=(perf_counter() - node_started_at) * 1000,
                        input_artifact_ids=(
                            [*external_input_artifact_ids, *input_artifact_ids]
                            if node.id == ordered_nodes[0].id
                            else input_artifact_ids
                        ),
                        output_artifact_ids=[artifact.id],
                        trace_id=response.trace_id if response else workflow_run.trace_id,
                    )
                )
                if response:
                    self._accumulate_usage(workflow_run, response)

            if workflow_run.status != "running":
                raise RuntimeError("Workflow run was marked failed before completion.")
            output = artifacts[workflow.output_node]
            workflow_run.output_artifact_id = output.id
            workflow_run.current_node = None
            workflow_run.status = "completed"
            workflow_run.duration_ms = (perf_counter() - started_at) * 1000
            if self._run_store:
                self._run_store.finish_workflow(workflow_run, output.content)
            return WorkflowRunResponse(run=workflow_run, output=output)
        except Exception as error:
            if workflow_run.status != "failed":
                workflow_run.status = "failed"
                workflow_run.error = str(error)
            elif workflow_run.error is None:
                workflow_run.error = str(error)
            workflow_run.duration_ms = (perf_counter() - started_at) * 1000
            if self._run_store:
                self._run_store.fail_workflow(workflow_run)
            raise

    @staticmethod
    def _accumulate_usage(workflow_run: WorkflowRun, response: Any) -> None:
        workflow_run.input_tokens += response.input_tokens
        workflow_run.output_tokens += response.output_tokens
        workflow_run.total_tokens += response.total_tokens
        if response.estimated_cost is not None:
            workflow_run.estimated_cost = (workflow_run.estimated_cost or 0) + response.estimated_cost
        if response.model_name and response.model_name not in workflow_run.models_used:
            workflow_run.models_used.append(response.model_name)

    @staticmethod
    def _linear_order(workflow: WorkflowDefinition) -> list[WorkflowNode]:
        nodes = {node.id: node for node in workflow.nodes}
        if len(nodes) != len(workflow.nodes):
            raise ValueError("Workflow node IDs must be unique.")
        if workflow.entry_node not in nodes or workflow.output_node not in nodes:
            raise ValueError("Workflow entry_node and output_node must reference existing nodes.")

        outgoing: dict[str, str] = {}
        for edge in workflow.edges:
            if edge.source_node_id in outgoing:
                raise ValueError("Only linear workflows are supported in this version.")
            if edge.source_node_id not in nodes or edge.target_node_id not in nodes:
                raise ValueError("Workflow edges must reference existing nodes.")
            outgoing[edge.source_node_id] = edge.target_node_id

        ordered: list[WorkflowNode] = []
        visited: set[str] = set()
        current = workflow.entry_node
        while current not in visited:
            visited.add(current)
            ordered.append(nodes[current])
            if current == workflow.output_node:
                break
            if current not in outgoing:
                raise ValueError("Workflow has no edge from a non-terminal node.")
            current = outgoing[current]

        if ordered[-1].id != workflow.output_node or len(ordered) != len(nodes):
            raise ValueError("Workflow must be a single linear path from entry_node to output_node.")

        available_sources = {"input"}
        for node in ordered:
            for source in node.input_mapping.values():
                if source not in available_sources:
                    raise ValueError(
                        f"Workflow node '{node.id}' references input '{source}' before it is available."
                    )
            available_sources.add(node.id)
        return ordered

    @staticmethod
    def _build_node_context(
        node: WorkflowNode,
        input_data: dict[str, Any],
        artifacts: dict[str, Artifact],
    ) -> dict[str, Any]:
        context: dict[str, Any] = {}
        for output_name, source in node.input_mapping.items():
            if source == "input":
                context[output_name] = input_data
            elif source in artifacts:
                context[output_name] = artifacts[source].content
            else:
                raise ValueError(f"Workflow node '{node.id}' references unknown input '{source}'.")
        if not context:
            context = {"input": input_data, "artifacts": {key: value.content for key, value in artifacts.items()}}
        return context

    @staticmethod
    def _structured_value(content: Any) -> Any:
        if isinstance(content, str):
            try:
                return json.loads(content)
            except json.JSONDecodeError:
                return content
        return content

    @staticmethod
    def _input_artifact_ids(value: Any) -> list[str]:
        artifact_ids: list[str] = []

        def visit(item: Any) -> None:
            if isinstance(item, dict):
                for key, nested_value in item.items():
                    if key == "artifact_id" or key.endswith("_artifact_id"):
                        if isinstance(nested_value, str) and nested_value not in artifact_ids:
                            artifact_ids.append(nested_value)
                    else:
                        visit(nested_value)
            elif isinstance(item, list):
                for nested_value in item:
                    visit(nested_value)

        visit(value)
        return artifact_ids
