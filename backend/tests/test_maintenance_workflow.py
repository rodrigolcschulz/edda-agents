from hashlib import sha256
import json
from pathlib import Path
from typing import Any

import pytest

from app.graph.hello import ModelResponse
from app.graph.runtime import AgentRuntime
from app.graph.workflow import WorkflowOutputValidationError, WorkflowRuntime
from app.memory.store import InMemoryStore
from app.models.agent import AgentDefinition
from app.models.processing import GeneratedTextOutput
from app.models.workflow import Artifact
from app.processors.audio import AudioTranscriptionProcessor
from app.processors.registry import ProcessorRegistry
from app.processors.tools import register_artifact_text_tool
from app.processors.vision import VisionModelProcessor
from app.tools.registry import ToolRegistry
from app.workflows.maintenance import (
    MAINTENANCE_AGENT_ID,
    MaintenanceExtractionOutputError,
    build_maintenance_workflow,
    ensure_maintenance_workflow,
    maintenance_extraction_agent,
    register_maintenance_validation_tool,
    validate_maintenance_extraction,
)
from app.workflows.store import WorkflowDefinitionStore


_ARTIFACT_ID = "9bea97b5-2377-42f0-a3c5-0beb78f8cb89"
_SOURCE_TEXT = "Trocar o filtro. Custo total de 650 reais."


class MemoryArtifactStore:
    def __init__(self) -> None:
        self.records: dict[str, dict[str, Any]] = {}
        self.content: dict[str, bytes] = {}
        self.links: list[tuple[str, str, str]] = []
        self.outputs: list[Artifact] = []

    def add(self, content_type: str, content: bytes, filename: str, kind: str = "input_file") -> None:
        self.records[_ARTIFACT_ID] = {
            "id": _ARTIFACT_ID,
            "kind": kind,
            "content_type": content_type,
            "filename": filename,
            "size_bytes": len(content),
            "sha256": sha256(content).hexdigest(),
            "metadata": {},
        }
        self.content[_ARTIFACT_ID] = content

    def get_metadata(self, artifact_id: str) -> dict[str, Any] | None:
        return self.records.get(artifact_id)

    def read_content(self, artifact_id: str) -> bytes:
        return self.content[artifact_id]

    def link_to_run(self, run_id: str, artifact_id: str, role: str) -> None:
        self.links.append((run_id, artifact_id, role))

    def store_content(self, artifact: Artifact, _run_id: str) -> Artifact:
        self.outputs.append(artifact)
        return artifact


def _tools(
    store: MemoryArtifactStore | None,
    processors: ProcessorRegistry,
) -> ToolRegistry:
    registry = ToolRegistry()
    register_artifact_text_tool(registry, lambda: store, processors)
    register_maintenance_validation_tool(registry)
    return registry


def _run(
    workflow_input: dict[str, Any],
    output: str,
    store: MemoryArtifactStore | None,
    processors: ProcessorRegistry,
):
    tools = _tools(store, processors)
    model_name = "test-model"
    agent = maintenance_extraction_agent(model_name)
    runtime = AgentRuntime(
        tools=tools,
        memory=InMemoryStore(),
        models={model_name: lambda _prompt: ModelResponse(content=output, usage={"input": 8, "output": 5})},
    )
    workflow = build_maintenance_workflow()

    def resolve_agent(agent_id: str) -> AgentDefinition:
        if agent_id != MAINTENANCE_AGENT_ID:
            raise ValueError(f"Unexpected agent ID '{agent_id}'.")
        return agent

    result = WorkflowRuntime(
        runtime,
        resolve_agent,
        tools=tools,
        artifact_store=store,
    ).run(workflow, workflow_input)
    return result


def _valid_output(evidence: str = "Trocar o filtro.") -> str:
    return json.dumps(
        {
            "services": [{"description": "Trocar o filtro", "evidence": evidence}],
            "total_amount": 650,
            "currency": "BRL",
            "needs_review": False,
        }
    )


def test_maintenance_workflow_is_registered_and_versioned() -> None:
    store = WorkflowDefinitionStore()

    first = ensure_maintenance_workflow(store)
    second = ensure_maintenance_workflow(store)
    updated = ensure_maintenance_workflow(store, "other-model")

    assert first.id == "maintenance-service-extractor"
    assert first.version == second.version == 1
    assert updated.version == 2
    assert [node.kind for node in first.nodes] == ["tool", "agent", "tool"]
    assert first.nodes[1].output_schema is not None
    assert first.nodes[1].agent_id == MAINTENANCE_AGENT_ID


def test_text_runs_through_the_general_workflow_and_preserves_contract() -> None:
    result = _run({"text": _SOURCE_TEXT}, _valid_output(), None, ProcessorRegistry())

    assert result.run.status == "completed"
    assert [node.kind for node in result.run.node_runs] == ["tool", "agent", "tool"]
    assert result.output.type == "maintenance_extraction"
    assert result.output.content == {
        "contract_version": "1.0",
        "result": {
            "maintenance_date": None,
            "vehicle": None,
            "services": [
                {
                    "description": "Trocar o filtro",
                    "action": None,
                    "system": None,
                    "parts_or_materials": [],
                    "amount": None,
                    "evidence": "Trocar o filtro.",
                    "evidence_page": None,
                    "confidence": None,
                }
            ],
            "total_amount": "650",
            "currency": "BRL",
            "needs_review": False,
            "review_reasons": [],
        },
    }


def test_markdown_artifact_runs_as_text_and_keeps_source_artifact() -> None:
    store = MemoryArtifactStore()
    store.add("text/markdown", _SOURCE_TEXT.encode("utf-8"), "whatsapp-message.md")

    result = _run(
        {"artifact_id": _ARTIFACT_ID},
        _valid_output(),
        store,
        ProcessorRegistry(),
    )
    prepared = next(item.content for item in result.run.artifacts if item.source_node_id == "prepare-source")

    assert prepared["modality"] == "text"
    assert prepared["source_text"] == _SOURCE_TEXT
    assert prepared["source_artifact_id"] == _ARTIFACT_ID


def test_audio_artifact_uses_registered_transcription_and_keeps_provenance() -> None:
    store = MemoryArtifactStore()
    audio_content = b"RIFF\x04\x00\x00\x00WAVE"
    store.add("audio/wav", audio_content, "recording.wav")
    temporary_paths: list[Path] = []

    def transcribe(argument: str) -> str:
        request = json.loads(argument)
        audio_path = Path(request["audio_path"])
        temporary_paths.append(audio_path)
        assert audio_path.read_bytes() == audio_content
        assert request["language"] == "pt"
        return json.dumps({"type": "transcript", "text": _SOURCE_TEXT, "language": "pt"})

    processors = ProcessorRegistry()
    processors.register("audio.transcribe", AudioTranscriptionProcessor(transcribe))
    result = _run({"artifact_id": _ARTIFACT_ID, "language": "pt"}, _valid_output(), store, processors)
    prepared = next(item.content for item in result.run.artifacts if item.source_node_id == "prepare-source")

    assert prepared["modality"] == "audio"
    assert prepared["source_text"] == _SOURCE_TEXT
    assert prepared["source_artifact_id"] == _ARTIFACT_ID
    assert prepared["processor_result"]["output"]["kind"] == "transcript"
    assert result.run.node_runs[0].input_artifact_ids == [_ARTIFACT_ID]
    assert len(temporary_paths) == 1
    assert not temporary_paths[0].exists()


def test_image_artifact_uses_generic_vision_processor_before_extraction() -> None:
    store = MemoryArtifactStore()
    image_content = b"\xff\xd8\xffimage"
    store.add("image/jpeg", image_content, "receipt.jpg")
    received: list[tuple[bytes, str, dict[str, Any]]] = []

    def read_image(request, prompt: str, image: bytes, content_type: str) -> str:
        received.append((image, prompt, request.options))
        assert content_type == "image/jpeg"
        return _SOURCE_TEXT

    processors = ProcessorRegistry()
    processors.register(
        "image.vision",
        VisionModelProcessor(read_image, provider="test", model="vision-test"),
    )
    result = _run({"artifact_id": _ARTIFACT_ID}, _valid_output(), store, processors)
    prepared = next(item.content for item in result.run.artifacts if item.source_node_id == "prepare-source")

    assert prepared["modality"] == "image"
    assert prepared["source_text"] == _SOURCE_TEXT
    assert prepared["processor_result"]["output"]["kind"] == "generated_text"
    assert received[0][0] == image_content
    assert "Transcribe all legible text" in received[0][1]
    assert received[0][2]["run_id"] == result.run.id
    assert received[0][2]["trace_id"] == result.run.trace_id


def test_workflow_validates_the_maintenance_reference_without_splitting_total_cost() -> None:
    source_path = Path(__file__).resolve().parents[2] / "data" / "16_12_26_ar.md"
    source = source_path.read_text(encoding="utf-8")
    expected = {
        "services": [
            {
                "description": "Substituir as válvulas de carga de alta e baixa",
                "evidence": source.split(" Fazer a carga")[0],
            },
            {"description": "Fazer a carga de gás", "evidence": "Fazer a carga de gás."},
            {
                "description": "Adicionar óleo PAG100",
                "evidence": "Aproveitamos e colocamos óleo no sistema de ar condicionado PAG100.",
            },
        ],
        "maintenance_date": "2026-12-16",
        "vehicle": {"model": "HB20x", "year": 2017, "license_plate": "QAG72C2"},
        "total_amount": 650,
        "currency": "BRL",
        "needs_review": False,
    }

    result = _run({"text": source}, json.dumps(expected, ensure_ascii=False), None, ProcessorRegistry())
    extraction = result.output.content["result"]

    assert extraction["total_amount"] == "650"
    assert all(service["amount"] is None for service in extraction["services"])
    assert extraction["maintenance_date"] == "2026-12-16"
    assert extraction["vehicle"]["license_plate"] == "QAG72C2"


def test_maintenance_workflow_rejects_invalid_model_output_and_ungrounded_evidence() -> None:
    with pytest.raises(WorkflowOutputValidationError, match="does not match its schema"):
        _run({"text": _SOURCE_TEXT}, "not JSON", None, ProcessorRegistry())

    with pytest.raises(MaintenanceExtractionOutputError, match="verbatim"):
        _run({"text": _SOURCE_TEXT}, _valid_output("Trocar a correia."), None, ProcessorRegistry())


@pytest.mark.parametrize(
    ("model_output", "expected_detail"),
    [
        ("not JSON", r"\$: Invalid JSON"),
        (
            json.dumps(
                {"services": [{"description": "Trocar o filtro", "evidence": "Trocar o filtro.", "confidence": 1.2}]}
            ),
            r"services\.0\.confidence: Input should be less than or equal to 1",
        ),
    ],
)
def test_extraction_validation_reports_json_or_field_error(
    model_output: str,
    expected_detail: str,
) -> None:
    argument = json.dumps(
        {
            "prepared_source": {"source_text": _SOURCE_TEXT, "modality": "text"},
            "extraction": model_output,
        }
    )

    with pytest.raises(MaintenanceExtractionOutputError, match=expected_detail):
        validate_maintenance_extraction(argument)


def test_pdf_evidence_is_tied_to_its_source_page() -> None:
    argument = json.dumps(
        {
            "prepared_source": {
                "source_text": "[Página 1]\nTrocar o filtro.\n\n[Página 2]\nTrocar a correia.",
                "source_artifact_id": _ARTIFACT_ID,
                "modality": "pdf",
                "source_pages": [
                    {"page_number": 1, "text": "Trocar o filtro.", "extraction_method": "native_text"},
                    {"page_number": 2, "text": "Trocar a correia.", "extraction_method": "native_text"},
                ],
            },
            "extraction": json.dumps(
                {"services": [{"description": "Trocar o filtro", "evidence": "Trocar o filtro."}]}
            ),
        }
    )

    result = json.loads(validate_maintenance_extraction(argument))

    assert result["result"]["services"][0]["evidence_page"] == 1
