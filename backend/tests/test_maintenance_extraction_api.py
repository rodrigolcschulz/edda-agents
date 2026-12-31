import asyncio
from hashlib import sha256
import json
import time
from threading import Event
from typing import Any
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import main
from app.agents.store import AgentDraftStore
from app.graph.hello import ModelResponse
from app.models.agent import AgentDefinition
from app.models.maintenance import MaintenanceExtractionRequest
from app.models.workflow import Artifact, WorkflowDefinition, WorkflowExecutionRequest, WorkflowRun
from app.workflows.maintenance import (
    DEFAULT_MAINTENANCE_MODEL,
    MAINTENANCE_WORKFLOW_ID,
    build_maintenance_workflow,
    ensure_maintenance_workflow,
)
from app.workflows.store import WorkflowDefinitionStore


_SOURCE = "Trocar o filtro."
_MODEL_OUTPUT = json.dumps(
    {
        "services": [
            {
                "description": "Trocar o filtro",
                "evidence": _SOURCE,
            }
        ]
    }
)
_ARTIFACT_ID = "7e5f88c1-3a4d-4479-a809-82f5ca3f07f1"


def test_maintenance_default_uses_openai_but_ollama_override_is_supported() -> None:
    assert DEFAULT_MAINTENANCE_MODEL == "gpt-6-luna"
    assert isinstance(main._create_maintenance_model(DEFAULT_MAINTENANCE_MODEL), main.OpenAIModel)
    assert isinstance(main._create_maintenance_model("gpt-5.4-mini"), main.OpenAIModel)
    assert isinstance(main._create_maintenance_model("qwen3:8b"), main.OllamaModel)
    assert isinstance(main.runtime._models["gpt-5.4-mini"], main.OpenAIModel)
    assert isinstance(main.runtime._models["gpt-6-luna"], main.OpenAIModel)


class FakeModel:
    model = "test-model"

    def generate(self, _prompt: str) -> ModelResponse:
        return ModelResponse(content=_MODEL_OUTPUT, usage={"input": 10, "output": 5})


class FakeRunStore:
    def __init__(self) -> None:
        self.started: list[tuple[WorkflowDefinition, WorkflowRun, str, dict[str, Any] | None]] = []
        self.finished: list[tuple[WorkflowRun, Any]] = []
        self.failed: list[WorkflowRun] = []
        self.agent_runs: list[str] = []

    def start_workflow(
        self,
        workflow: WorkflowDefinition,
        workflow_run: WorkflowRun,
        user_id: str,
        persisted_input: dict[str, Any] | None = None,
    ) -> None:
        self.started.append((workflow, workflow_run, user_id, persisted_input))

    def finish_workflow(
        self,
        workflow_run: WorkflowRun,
        output: Any,
    ) -> None:
        self.finished.append((workflow_run, output))

    def fail_workflow(self, workflow_run: WorkflowRun) -> None:
        self.failed.append(workflow_run)

    def start(self, _agent: Any, _request: Any, run_id: str, _trace_id: str) -> None:
        self.agent_runs.append(run_id)

    def finish(self, *_args: Any) -> None:
        return

    def fail(self, *_args: Any) -> None:
        return


class FakeArtifactStore:
    def __init__(self) -> None:
        self.links: list[tuple[str, str, str]] = []
        self.stored: list[Artifact] = []

    def get_metadata(self, artifact_id: str) -> dict[str, Any] | None:
        if artifact_id != _ARTIFACT_ID:
            return None
        content = _SOURCE.encode("utf-8")
        return {
            "id": artifact_id,
            "kind": "input_text",
            "content_type": "text/plain; charset=utf-8",
            "filename": "",
            "size_bytes": len(content),
            "sha256": sha256(content).hexdigest(),
            "metadata": {},
        }

    def read_content(self, _artifact_id: str) -> bytes:
        return _SOURCE.encode("utf-8")

    def link_to_run(self, run_id: str, artifact_id: str, role: str) -> None:
        self.links.append((run_id, artifact_id, role))

    def store_content(self, artifact: Artifact, run_id: str) -> Artifact:
        self.stored.append(artifact)
        output = artifact.model_copy(update={"id": "fd42f0fd-7c44-480e-9af0-969ae57e521b"})
        self.link_to_run(run_id, output.id, "output")
        return output


def _configure(monkeypatch: pytest.MonkeyPatch, run_store: FakeRunStore) -> None:
    monkeypatch.setattr(main, "run_store", run_store)
    monkeypatch.setattr(main, "workflow_store", WorkflowDefinitionStore())
    monkeypatch.setattr(main, "_maintenance_model", FakeModel())
    monkeypatch.setattr(main, "_maintenance_vision_model", None)
    monkeypatch.setattr(main._maintenance_tracer, "record_generation", lambda **_kwargs: None)
    monkeypatch.setattr(main, "artifact_store", None)
    monkeypatch.setattr(main, "_MAINTENANCE_TIMEOUT_SECONDS", 1)


def test_extraction_request_requires_exactly_one_bounded_input() -> None:
    with pytest.raises(ValidationError, match="exactly one"):
        MaintenanceExtractionRequest()
    with pytest.raises(ValidationError, match="exactly one"):
        MaintenanceExtractionRequest(text=_SOURCE, artifact_id=UUID(_ARTIFACT_ID))
    with pytest.raises(ValidationError, match="1 MiB"):
        MaintenanceExtractionRequest(text="é" * 500_001)
    assert len(MaintenanceExtractionRequest(text="x" * 1_000_000).text) == 1_000_000


def test_extraction_api_returns_versioned_validated_result_and_records_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs = FakeRunStore()
    _configure(monkeypatch, runs)

    response = asyncio.run(main.extract_maintenance(MaintenanceExtractionRequest(text=_SOURCE)))

    assert response.contract_version == "1.0"
    assert response.status == "completed"
    assert response.result.services[0].evidence == _SOURCE
    assert response.input_artifact_id is None
    assert response.output_artifact_id is None
    assert len(runs.started) == 1
    assert runs.started[0][0].id == "maintenance-service-extractor"
    assert runs.started[0][0].version == 1
    assert runs.started[0][3] == {
        "modality": "text",
        "text_sha256": sha256(_SOURCE.encode("utf-8")).hexdigest(),
    }
    assert "_workflow_context" not in runs.started[0][1].input
    assert runs.finished[0][0].id == str(response.run_id)
    assert runs.finished[0][1]["result"]["services"][0]["description"] == "Trocar o filtro"
    assert runs.failed == []
    assert len(runs.agent_runs) == 1


def test_builtin_maintenance_workflow_is_listed_but_platform_managed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs = FakeRunStore()
    _configure(monkeypatch, runs)
    workflow_definitions = WorkflowDefinitionStore()
    monkeypatch.setattr(main, "workflow_store", workflow_definitions)
    ensure_maintenance_workflow(workflow_definitions)

    listed_workflow = next(workflow for workflow in main.list_workflows() if workflow.id == MAINTENANCE_WORKFLOW_ID)
    assert listed_workflow.managed
    with pytest.raises(HTTPException) as save_error:
        main.save_workflow(build_maintenance_workflow())
    with pytest.raises(HTTPException) as delete_error:
        main.delete_workflow(MAINTENANCE_WORKFLOW_ID)

    assert save_error.value.status_code == 409
    assert delete_error.value.status_code == 409


def test_builtin_maintenance_agent_is_in_catalog_and_platform_managed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drafts = AgentDraftStore()
    drafts.save(AgentDefinition(id="saved-agent", name="Saved agent", system_prompt="Help."))
    monkeypatch.setattr(main, "draft_store", drafts)
    monkeypatch.setattr(main, "_maintenance_model", FakeModel())

    response = TestClient(main.app).get("/v1/agents/catalog")
    assert response.status_code == 200
    catalog = response.json()

    assert catalog == [
        {"id": "saved-agent", "name": "Saved agent", "version": 1, "managed": False},
        {
            "id": "maintenance-extractor-v1",
            "name": "Maintenance service extractor",
            "version": None,
            "managed": True,
        },
    ]
    with pytest.raises(HTTPException) as save_error:
        main.save_draft(AgentDefinition(
            id="maintenance-extractor-v1",
            name="Override",
            system_prompt="Override.",
        ))
    with pytest.raises(HTTPException) as delete_error:
        main.delete_draft("maintenance-extractor-v1")

    assert save_error.value.status_code == 409
    assert delete_error.value.status_code == 409


def test_managed_maintenance_workflow_runs_through_generic_workflow_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs = FakeRunStore()
    _configure(monkeypatch, runs)
    workflow_store = WorkflowDefinitionStore()
    monkeypatch.setattr(main, "workflow_store", workflow_store)
    ensure_maintenance_workflow(workflow_store)

    response = TestClient(main.app).post(
        "/v1/workflows/run",
        json={
            "workflow": build_maintenance_workflow().model_dump(mode="json"),
            "input": {"text": _SOURCE},
        },
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["run"]["workflow_id"] == MAINTENANCE_WORKFLOW_ID
    assert result["run"]["status"] == "completed"
    assert result["output"]["content"]["result"]["services"][0]["evidence"] == _SOURCE
    assert [node_run["node_id"] for node_run in result["run"]["node_runs"]] == [
        "prepare-source",
        "extract-maintenance",
        "validate-maintenance",
    ]


def test_extraction_api_is_exposed_as_http_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    runs = FakeRunStore()
    _configure(monkeypatch, runs)

    response = TestClient(main.app).post("/v1/maintenance/extractions", json={"text": _SOURCE})

    assert response.status_code == 200
    assert response.json()["contract_version"] == "1.0"
    assert response.json()["result"]["services"][0]["evidence"] == _SOURCE


def test_slow_tracing_does_not_consume_extraction_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    runs = FakeRunStore()
    _configure(monkeypatch, runs)
    trace_started = Event()
    release_trace = Event()

    def slow_trace(**_kwargs: Any) -> None:
        trace_started.set()
        release_trace.wait(timeout=5)

    monkeypatch.setattr(main._maintenance_tracer, "record_generation", slow_trace)
    try:
        response = asyncio.run(main.extract_maintenance(MaintenanceExtractionRequest(text=_SOURCE)))
        assert trace_started.wait(timeout=1)
        assert response.status == "completed"
    finally:
        release_trace.set()


def test_extraction_api_links_source_and_result_artifacts(monkeypatch: pytest.MonkeyPatch) -> None:
    runs = FakeRunStore()
    store = FakeArtifactStore()
    _configure(monkeypatch, runs)
    monkeypatch.setattr(main, "artifact_store", store)

    response = asyncio.run(
        main.extract_maintenance(MaintenanceExtractionRequest(artifact_id=UUID(_ARTIFACT_ID)))
    )

    assert response.input_artifact_id == UUID(_ARTIFACT_ID)
    assert response.output_artifact_id == UUID("fd42f0fd-7c44-480e-9af0-969ae57e521b")
    assert store.links[0] == (str(response.run_id), _ARTIFACT_ID, "input")
    assert store.links[-1] == (
        str(response.run_id),
        str(response.output_artifact_id),
        "output",
    )
    assert store.stored[-1].type == "maintenance_extraction"


def test_extraction_api_persists_failed_model_output_and_returns_run_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs = FakeRunStore()
    store = FakeArtifactStore()
    _configure(monkeypatch, runs)
    monkeypatch.setattr(main, "artifact_store", store)
    monkeypatch.setattr(main, "_maintenance_model", type("InvalidModel", (), {
        "model": "invalid-model",
        "generate": lambda _self, _prompt: ModelResponse(content="not JSON", usage={}),
    })())

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.extract_maintenance(MaintenanceExtractionRequest(artifact_id=UUID(_ARTIFACT_ID))))

    assert error.value.status_code == 502
    assert error.value.detail["code"] == "invalid_model_output"
    assert UUID(error.value.detail["run_id"])
    assert runs.failed[0].id == error.value.detail["run_id"]
    assert store.links[0] == (error.value.detail["run_id"], _ARTIFACT_ID, "input")


def test_extraction_api_times_out_and_records_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    runs = FakeRunStore()
    _configure(monkeypatch, runs)
    monkeypatch.setattr(main, "_maintenance_model", main.OllamaModel("qwen3:14b"))
    monkeypatch.setattr(main, "_MAINTENANCE_TIMEOUT_SECONDS", 0.05)

    def slow_invoke(_workflow: Any, workflow_run: WorkflowRun, _metadata: Any) -> None:
        workflow_run.current_node = "extract-maintenance"
        time.sleep(0.1)

    monkeypatch.setattr(main, "_invoke_maintenance_workflow", slow_invoke)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.extract_maintenance(MaintenanceExtractionRequest(text=_SOURCE)))
    time.sleep(0.06)

    assert error.value.status_code == 504
    assert error.value.detail["code"] == "extraction_timeout"
    assert error.value.detail["message"] == (
        "Workflow execution exceeded its 0.05s timeout while node 'extract-maintenance' was running."
    )
    assert error.value.detail["failed_node"] == "extract-maintenance"
    assert error.value.detail["provider"] == "ollama"
    assert error.value.detail["model_name"] == "qwen3:14b"
    assert error.value.detail["timeout_seconds"] == 0.05
    assert runs.failed[0].id == error.value.detail["run_id"]


def test_managed_workflow_timeout_returns_trace_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    runs = FakeRunStore()
    _configure(monkeypatch, runs)
    monkeypatch.setattr(main, "_maintenance_model", main.OllamaModel("qwen3:14b"))
    monkeypatch.setattr(main, "_MAINTENANCE_TIMEOUT_SECONDS", 0.05)
    assert main.workflow_store is not None
    ensure_maintenance_workflow(main.workflow_store, "qwen3:14b")

    def slow_invoke(_workflow: Any, workflow_run: WorkflowRun, _metadata: Any) -> None:
        workflow_run.current_node = "extract-maintenance"
        time.sleep(0.1)

    monkeypatch.setattr(main, "_invoke_maintenance_workflow", slow_invoke)
    request = WorkflowExecutionRequest(
        workflow=build_maintenance_workflow(),
        input={"text": _SOURCE},
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.run_workflow(request))

    assert error.value.status_code == 504
    assert error.value.detail["failed_node"] == "extract-maintenance"
    assert error.value.detail["provider"] == "ollama"
    assert error.value.detail["model_name"] == "qwen3:14b"
    assert error.value.detail["run_id"] == runs.failed[0].id
    assert error.value.detail["trace_id"]


def test_extraction_api_rejects_response_over_configured_byte_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs = FakeRunStore()
    store = FakeArtifactStore()
    _configure(monkeypatch, runs)
    monkeypatch.setattr(main, "artifact_store", store)
    monkeypatch.setattr(main, "_MAX_MAINTENANCE_RESPONSE_BYTES", len(_MODEL_OUTPUT.encode("utf-8")) + 1)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.extract_maintenance(MaintenanceExtractionRequest(text=_SOURCE)))

    assert error.value.status_code == 502
    assert "response limit" in error.value.detail["message"]
    assert runs.failed[0].id == error.value.detail["run_id"]
    assert all(artifact.type != "maintenance_extraction" for artifact in store.stored)
