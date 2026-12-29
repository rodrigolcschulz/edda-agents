from hashlib import sha256
import json
from pathlib import Path
from typing import Any

import pytest

from app.graph.maintenance_extraction import (
    MaintenanceExtractionOutputError,
    build_maintenance_extraction_graph,
)
from app.processors.audio import AudioTranscriptionProcessor
from app.processors.registry import ProcessorRegistry
from app.processors.vision import VisionModelProcessor


class MemoryArtifactStore:
    def __init__(self) -> None:
        self.records: dict[str, dict[str, Any]] = {}
        self.content: dict[str, bytes] = {}

    def add(
        self,
        artifact_id: str,
        content_type: str,
        content: bytes,
        filename: str,
        kind: str = "input_file",
    ) -> None:
        self.records[artifact_id] = {
            "id": artifact_id,
            "kind": kind,
            "content_type": content_type,
            "filename": filename,
            "size_bytes": len(content),
            "sha256": sha256(content).hexdigest(),
            "metadata": {},
        }
        self.content[artifact_id] = content

    def get_metadata(self, artifact_id: str) -> dict[str, Any] | None:
        return self.records.get(artifact_id)

    def read_content(self, artifact_id: str) -> bytes:
        return self.content[artifact_id]


def _valid_output(evidence: str = "Trocar o filtro.") -> str:
    return json.dumps(
        {
            "services": [
                {
                    "description": "Trocar o filtro",
                    "evidence": evidence,
                    "confidence": 0.95,
                }
            ],
            "total_amount": 650,
            "currency": "BRL",
            "needs_review": False,
        }
    )


def test_extracts_text_into_the_maintenance_contract() -> None:
    prompts: list[str] = []
    graph = build_maintenance_extraction_graph(
        lambda prompt: prompts.append(prompt) or _valid_output(),
        MemoryArtifactStore(),
    )
    source = "Trocar o filtro. Custo total de 650 reais."

    result = graph.invoke({"text": source})

    assert result["extraction"]["services"][0]["evidence"] == "Trocar o filtro."
    assert result["extraction"]["total_amount"] == "650"
    assert "Source text" in prompts[0]
    assert result.get("source_artifact_id") is None


def test_extracts_text_artifact_by_id() -> None:
    store = MemoryArtifactStore()
    artifact_id = "fdf533e0-25dc-457f-b3df-3d6e88794bfa"
    source = "Trocar o filtro. Custo total de 650 reais."
    store.add(artifact_id, "text/plain; charset=utf-8", source.encode("utf-8"), "", kind="input_text")
    graph = build_maintenance_extraction_graph(lambda _prompt: _valid_output(), store)

    result = graph.invoke({"artifact_id": artifact_id})

    assert result["modality"] == "text"
    assert result["normalized_text"] == source
    assert result["source_artifact_id"] == artifact_id


def test_transcribes_audio_artifact_and_preserves_source_reference() -> None:
    store = MemoryArtifactStore()
    artifact_id = "fdf533e0-25dc-457f-b3df-3d6e88794bfa"
    audio_content = b"RIFF\x04\x00\x00\x00WAVE"
    store.add(artifact_id, "audio/wav", audio_content, "recording.wav")
    temporary_paths: list[Path] = []

    def transcribe(argument: str) -> str:
        request = json.loads(argument)
        audio_path = Path(request["audio_path"])
        temporary_paths.append(audio_path)
        assert audio_path.read_bytes() == audio_content
        assert request["language"] == "pt"
        return json.dumps(
            {
                "type": "transcript",
                "text": "Trocar o filtro. Custo total de 650 reais.",
                "language": "pt",
            }
        )

    processors = ProcessorRegistry()
    processors.register("audio.transcribe", AudioTranscriptionProcessor(transcribe))
    graph = build_maintenance_extraction_graph(
        lambda _prompt: _valid_output(),
        store,
        processors=processors,
    )

    result = graph.invoke({"artifact_id": artifact_id, "language": "pt"})

    assert result["modality"] == "audio"
    assert result["normalized_text"] == "Trocar o filtro. Custo total de 650 reais."
    assert result["source_artifact_id"] == artifact_id
    assert result["processor_result"]["source_artifact"]["artifact_id"] == artifact_id
    assert result["processor_result"]["output"]["kind"] == "transcript"
    assert len(temporary_paths) == 1
    assert not temporary_paths[0].exists()


def test_extracts_image_artifact_with_vision_model() -> None:
    store = MemoryArtifactStore()
    artifact_id = "9bea97b5-2377-42f0-a3c5-0beb78f8cb89"
    image_content = b"\xff\xd8\xffimage"
    store.add(artifact_id, "image/jpeg", image_content, "receipt.jpg")
    received: list[tuple[bytes, str, str, str]] = []

    def vision_model(request, prompt: str, image: bytes, content_type: str) -> str:
        received.append((image, content_type, prompt, request.source_artifact.artifact_id.hex))
        return _valid_output()

    processors = ProcessorRegistry()
    processors.register(
        "image.vision",
        VisionModelProcessor(vision_model, provider="test", model="test-vision"),
    )
    graph = build_maintenance_extraction_graph(
        lambda _prompt: _valid_output(),
        store,
        processors=processors,
    )

    result = graph.invoke({"artifact_id": artifact_id})

    assert result["modality"] == "image"
    assert result["source_artifact_id"] == artifact_id
    assert result["image_content"] is None
    assert received[0][0:2] == (image_content, "image/jpeg")
    assert "attached image" in received[0][2]
    assert received[0][3] == artifact_id.replace("-", "")
    assert result["processor_result"]["source_artifact"]["artifact_id"] == artifact_id


def test_rejects_missing_input_and_invalid_model_output() -> None:
    graph = build_maintenance_extraction_graph(lambda _prompt: "not JSON", MemoryArtifactStore())

    with pytest.raises(ValueError, match="exactly one"):
        graph.invoke({})
    with pytest.raises(MaintenanceExtractionOutputError, match="valid JSON"):
        graph.invoke({"text": "Trocar o filtro."})


def test_rejects_service_evidence_not_present_in_text() -> None:
    graph = build_maintenance_extraction_graph(
        lambda _prompt: _valid_output("Trocar a correia."),
        MemoryArtifactStore(),
    )

    with pytest.raises(MaintenanceExtractionOutputError, match="verbatim"):
        graph.invoke({"text": "Trocar o filtro."})


def test_rejects_cost_not_explicitly_supported_by_source() -> None:
    graph = build_maintenance_extraction_graph(
        lambda _prompt: _valid_output(),
        MemoryArtifactStore(),
    )

    with pytest.raises(MaintenanceExtractionOutputError, match="total amount"):
        graph.invoke({"text": "Trocar o filtro."})


def test_rejects_service_price_not_in_its_evidence() -> None:
    unsupported_result = json.dumps(
        {
            "services": [
                {
                    "description": "Trocar o filtro",
                    "amount": 200,
                    "evidence": "Trocar o filtro.",
                }
            ],
            "total_amount": 650,
            "currency": "BRL",
        }
    )
    graph = build_maintenance_extraction_graph(
        lambda _prompt: unsupported_result,
        MemoryArtifactStore(),
    )

    with pytest.raises(MaintenanceExtractionOutputError, match="service amount"):
        graph.invoke({"text": "Trocar o filtro. Custo total de 650 reais."})


def test_rejects_vehicle_and_date_values_not_grounded_in_text() -> None:
    source = "Manutenção do carro HB20x 2017 placa QAG72C2, data 16/12/26."
    unsupported_result = json.dumps(
        {
            "maintenance_date": "2026-12-16",
            "vehicle": {"model": "HB20x", "year": 2018, "license_plate": "QAG72C2"},
            "services": [],
        }
    )
    graph = build_maintenance_extraction_graph(lambda _prompt: unsupported_result, MemoryArtifactStore())

    with pytest.raises(MaintenanceExtractionOutputError, match="vehicle year"):
        graph.invoke({"text": source})


def test_accepts_reference_vehicle_and_two_digit_date_when_source_supports_them() -> None:
    source = "Manutenção do carro HB20x 2017 placa QAG72C2, data 16/12/26."
    output = json.dumps(
        {
            "maintenance_date": "2026-12-16",
            "vehicle": {"model": "HB20x", "year": 2017, "license_plate": "QAG72C2"},
            "services": [],
        }
    )
    graph = build_maintenance_extraction_graph(lambda _prompt: output, MemoryArtifactStore())

    result = graph.invoke({"text": source})

    assert result["extraction"]["maintenance_date"] == "2026-12-16"
    assert result["extraction"]["vehicle"]["license_plate"] == "QAG72C2"


def test_graph_validates_the_updated_maintenance_reference() -> None:
    source_path = Path(__file__).resolve().parents[2] / "data" / "16_12_26_ar.md"
    source = source_path.read_text(encoding="utf-8")
    first_service_evidence = source.split(" Fazer a carga")[0]
    expected = {
        "services": [
            {
                "description": "Substituir as válvulas de carga de alta e baixa",
                "evidence": first_service_evidence,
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
    graph = build_maintenance_extraction_graph(
        lambda _prompt: json.dumps(expected, ensure_ascii=False),
        MemoryArtifactStore(),
    )

    result = graph.invoke({"text": source})

    assert result["extraction"]["total_amount"] == "650"
    assert all(service.get("amount") is None for service in result["extraction"]["services"])
    assert result["extraction"]["maintenance_date"] == "2026-12-16"
    assert result["extraction"]["vehicle"]["license_plate"] == "QAG72C2"


def test_image_artifact_requires_vision_capability() -> None:
    store = MemoryArtifactStore()
    artifact_id = "c03d23f3-76fc-4ae3-8c73-b4792a0147c5"
    store.add(artifact_id, "image/png", b"\x89PNG\r\n\x1a\nimage", "receipt.png")
    graph = build_maintenance_extraction_graph(lambda _prompt: _valid_output(), store)

    with pytest.raises(RuntimeError, match="image-capable model"):
        graph.invoke({"artifact_id": artifact_id})
