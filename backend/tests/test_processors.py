from hashlib import sha256
from typing import Any
from uuid import uuid4

from app.models.processing import ProcessorInput
from app.processors.artifacts import normalize_artifact
from app.processors.audio import AudioTranscriptionProcessor
from app.processors.registry import ProcessorRegistry
from app.processors.vision import VisionModelProcessor


class MemoryArtifactStore:
    def __init__(self, *, content_type: str, filename: str, content: bytes) -> None:
        self.content = content
        self.artifact_id = str(uuid4())
        self.metadata = {
            "id": self.artifact_id,
            "kind": "input_file",
            "content_type": content_type,
            "filename": filename,
            "size_bytes": len(content),
            "sha256": sha256(content).hexdigest(),
            "metadata": {"purpose": "test"},
        }

    def get_metadata(self, _artifact_id: str) -> dict[str, Any]:
        return self.metadata

    def read_content(self, _artifact_id: str) -> bytes:
        return self.content


def test_normalization_routes_image_and_keeps_original_provenance() -> None:
    store = MemoryArtifactStore(
        content_type="application/octet-stream",
        filename="receipt.png",
        content=b"\x89PNG\r\n\x1a\nimage",
    )

    normalized = normalize_artifact(store, store.artifact_id)
    assert isinstance(normalized.content, bytes)

    assert normalized.modality == "image"
    assert normalized.content_type == "image/png"
    assert normalized.request.source_artifact.content_type == "application/octet-stream"
    assert normalized.request.options["content_type"] == "image/png"
    assert normalized.request.source_artifact.metadata == {"purpose": "test"}


def test_registered_transcription_adapter_returns_typed_source_linked_result() -> None:
    received_arguments: list[str] = []

    def transcribe(argument: str) -> str:
        received_arguments.append(argument)
        return (
            '{"type":"transcript","text":"Trocar o filtro.","language":"pt",'
            '"confidence":0.9,"model":"small","provider":"faster-whisper"}'
        )

    store = MemoryArtifactStore(
        content_type="audio/wav",
        filename="recording.wav",
        content=b"audio",
    )
    normalized = normalize_artifact(store, store.artifact_id)
    assert isinstance(normalized.content, bytes)
    registry = ProcessorRegistry()
    registry.register("audio.transcribe", AudioTranscriptionProcessor(transcribe))

    result = registry.execute("audio.transcribe", normalized.request, normalized.content)

    assert result.source_artifact.artifact_id == normalized.request.source_artifact.artifact_id
    assert result.processor.name == "audio.transcribe"
    assert result.processor.provider == "faster-whisper"
    assert result.output.kind == "transcript"
    assert result.output.text == "Trocar o filtro."
    assert len(received_arguments) == 1


def test_vision_adapter_uses_request_prompt_and_source_media_type() -> None:
    store = MemoryArtifactStore(
        content_type="image/png",
        filename="receipt.png",
        content=b"\x89PNG\r\n\x1a\nimage",
    )
    normalized = normalize_artifact(store, store.artifact_id)
    assert isinstance(normalized.content, bytes)
    received: list[tuple[str, bytes, str]] = []

    def generate(_request, prompt: str, content: bytes, content_type: str) -> str:
        received.append((prompt, content, content_type))
        return '{"services":[]}'

    processor = VisionModelProcessor(generate, provider="test", model="vision-test")
    request = ProcessorInput(
        source_artifact=normalized.request.source_artifact,
        options={"prompt": "Extract visible text.", "content_type": normalized.content_type},
    )

    result = processor.process(request, normalized.content)

    assert result.output.kind == "generated_text"
    assert result.output.text == '{"services":[]}'
    assert result.processor.name == "image.vision"
    assert received == [("Extract visible text.", store.content, "image/png")]
