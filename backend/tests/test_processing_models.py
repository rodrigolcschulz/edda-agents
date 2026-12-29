from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.processing import (
    ArtifactReference,
    ProcessorInput,
    ProcessorMetadata,
    ProcessorResult,
)


def _artifact_reference() -> ArtifactReference:
    return ArtifactReference(
        artifact_id=uuid4(),
        kind="input_file",
        content_type="audio/wav",
        size_bytes=128,
        sha256="a" * 64,
        filename="recording.wav",
        metadata={"purpose": "workflow_input"},
    )


def _processor_result(output: dict[str, object]) -> ProcessorResult:
    return ProcessorResult(
        source_artifact=_artifact_reference(),
        processor=ProcessorMetadata(name="test-processor", version="1"),
        output=output,
    )


def test_processor_input_references_artifact_without_redefining_upload_rules() -> None:
    artifact = ArtifactReference(
        artifact_id=uuid4(),
        kind="input_file",
        content_type="application/x-custom",
        size_bytes=30 * 1024 * 1024,
        sha256="b" * 64,
    )

    request = ProcessorInput(source_artifact=artifact, options={"language": "pt-BR"})

    assert request.source_artifact == artifact
    assert request.options == {"language": "pt-BR"}


@pytest.mark.parametrize(
    ("output", "expected_kind"),
    [
        (
            {
                "kind": "transcript",
                "text": "Trocar o filtro.",
                "language": "pt",
                "segments": [
                    {"text": "Trocar o filtro.", "start_ms": 200, "end_ms": 900}
                ],
            },
            "transcript",
        ),
        (
            {
                "kind": "ocr_text",
                "text": "Nota de serviço",
                "blocks": [
                    {
                        "text": "Nota de serviço",
                        "location": {
                            "page_number": 1,
                            "bounding_box": {
                                "x": 0.1,
                                "y": 0.2,
                                "width": 0.4,
                                "height": 0.1,
                            },
                        },
                    }
                ],
            },
            "ocr_text",
        ),
        (
            {
                "kind": "visual_analysis",
                "observations": [
                    {
                        "description": "Há uma peça metálica sobre a bancada.",
                        "location": {
                            "bounding_box": {
                                "x": 0.2,
                                "y": 0.3,
                                "width": 0.25,
                                "height": 0.2,
                            }
                        },
                        "confidence": 0.86,
                    }
                ],
            },
            "visual_analysis",
        ),
    ],
)
def test_processor_result_preserves_source_and_typed_evidence(
    output: dict[str, object],
    expected_kind: str,
) -> None:
    source_artifact = _artifact_reference()
    result = ProcessorResult(
        source_artifact=source_artifact,
        processor=ProcessorMetadata(name="test-processor", version="1"),
        output=output,
    )

    assert result.source_artifact.artifact_id == source_artifact.artifact_id
    assert result.output.kind == expected_kind
    assert result.model_dump(mode="json")["source_artifact"]["metadata"] == {
        "purpose": "workflow_input"
    }


def test_processor_result_rejects_invalid_source_checksum() -> None:
    with pytest.raises(ValidationError, match="sha256"):
        ArtifactReference(
            artifact_id=uuid4(),
            kind="input_file",
            content_type="image/png",
            size_bytes=128,
            sha256="not-a-checksum",
        )


def test_processor_result_rejects_invalid_evidence_location() -> None:
    with pytest.raises(ValidationError, match="normalized page coordinates"):
        _processor_result(
            {
                "kind": "ocr_text",
                "text": "texto",
                "blocks": [
                    {
                        "text": "texto",
                        "location": {
                            "bounding_box": {
                                "x": 0.8,
                                "y": 0.2,
                                "width": 0.4,
                                "height": 0.1,
                            }
                        },
                    }
                ],
            }
        )
