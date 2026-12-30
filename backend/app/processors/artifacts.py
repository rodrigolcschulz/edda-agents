from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import ValidationError

from app.models.processing import ArtifactReference, ProcessorInput


class ArtifactReader(Protocol):
    def get_metadata(self, artifact_id: str) -> dict[str, Any] | None: ...

    def read_content(self, artifact_id: str) -> bytes: ...


_AUDIO_TYPES = {
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/ogg": ".ogg",
    "application/ogg": ".ogg",
    "audio/opus": ".opus",
}
_AUDIO_SUFFIXES = set(_AUDIO_TYPES.values())
_IMAGE_TYPES = {
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
    "image/png": "image/png",
    "image/webp": "image/webp",
}
_IMAGE_SUFFIXES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


@dataclass(frozen=True)
class NormalizedArtifact:
    request: ProcessorInput
    modality: Literal["text", "audio", "image", "pdf"]
    content_type: str
    content: str | bytes
    suffix: str | None = None


def normalize_artifact(artifact_store: ArtifactReader, artifact_id: str) -> NormalizedArtifact:
    metadata = artifact_store.get_metadata(artifact_id)
    if metadata is None:
        raise KeyError(f"Artifact '{artifact_id}' not found.")

    content_type = metadata.get("content_type")
    if not isinstance(content_type, str):
        raise ValueError(f"Artifact '{artifact_id}' has no content type.")

    filename = metadata.get("filename")
    artifact_metadata = metadata.get("metadata", {})
    if artifact_metadata is None:
        artifact_metadata = {}
    suffix = Path(filename).suffix.lower() if isinstance(filename, str) else ""
    try:
        source_artifact = ArtifactReference(
            artifact_id=artifact_id,
            kind=metadata["kind"],
            content_type=content_type,
            size_bytes=metadata["size_bytes"],
            sha256=metadata["sha256"],
            filename=filename,
            metadata=artifact_metadata,
        )
    except (KeyError, ValidationError) as error:
        raise RuntimeError(f"Artifact '{artifact_id}' has invalid processing metadata.") from error
    request = ProcessorInput(source_artifact=source_artifact)
    content = artifact_store.read_content(artifact_id)

    if source_artifact.kind == "input_text" or content_type.startswith("text/"):
        try:
            source_text = content.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(f"Text artifact '{artifact_id}' is not valid UTF-8.") from error
        if not source_text.strip():
            raise ValueError(f"Text artifact '{artifact_id}' is empty.")
        return NormalizedArtifact(request, "text", content_type, source_text)

    if content_type == "application/pdf" or (
        content_type == "application/octet-stream" and suffix == ".pdf"
    ):
        return NormalizedArtifact(request, "pdf", "application/pdf", content, ".pdf")

    if content_type in _AUDIO_TYPES or (
        content_type == "application/octet-stream" and suffix in _AUDIO_SUFFIXES
    ):
        audio_suffix = suffix if suffix in _AUDIO_SUFFIXES else _AUDIO_TYPES[content_type]
        normalized_type = next(
            mime_type for mime_type, known_suffix in _AUDIO_TYPES.items() if known_suffix == audio_suffix
        )
        return NormalizedArtifact(request, "audio", normalized_type, content, audio_suffix)

    image_type = _IMAGE_TYPES.get(content_type)
    if image_type is None and content_type == "application/octet-stream":
        image_type = _IMAGE_SUFFIXES.get(suffix)
    if image_type is not None:
        if not content:
            raise ValueError(f"Image artifact '{artifact_id}' is empty.")
        request = request.model_copy(update={"options": {"content_type": image_type}})
        return NormalizedArtifact(request, "image", image_type, content)

    raise ValueError(f"Artifact '{artifact_id}' has unsupported modality '{content_type}'.")
