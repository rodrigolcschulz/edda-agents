from collections.abc import Callable
import json
from pathlib import Path
import tempfile
from typing import Any

from pydantic import ValidationError

from app.models.processing import (
    ProcessorExecution,
    ProcessorInput,
    ProcessorMetadata,
    ProcessorResult,
    TranscriptOutput,
)


ToolHandler = Callable[[str], str]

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


class AudioTranscriptionProcessor:
    def __init__(self, transcribe: ToolHandler) -> None:
        self._transcribe = transcribe

    def process(self, request: ProcessorInput, content: bytes) -> ProcessorResult:
        language = request.options.get("language")
        if language is not None and not isinstance(language, str):
            raise ValueError("Transcription option 'language' must be a string.")
        suffix = self._audio_suffix(request.source_artifact.content_type, request.source_artifact.filename)
        execution = self.process_bytes(content, suffix, language)
        return ProcessorResult(
            source_artifact=request.source_artifact,
            processor=execution.processor,
            output=execution.output,
        )

    def process_bytes(self, content: bytes, suffix: str, language: str | None = None) -> ProcessorExecution:
        temporary_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temporary_file:
                temporary_path = temporary_file.name
                temporary_file.write(content)
            return self.process_file(temporary_path, language)
        finally:
            if temporary_path:
                Path(temporary_path).unlink(missing_ok=True)

    def process_file(self, path: str | Path, language: str | None = None) -> ProcessorExecution:
        argument = json.dumps({"audio_path": str(path), "language": language})
        response_text = self._transcribe(argument)
        try:
            response: Any = json.loads(response_text)
        except json.JSONDecodeError as error:
            raise RuntimeError("Audio transcription returned invalid JSON.") from error
        if not isinstance(response, dict) or response.get("type") != "transcript":
            raise RuntimeError("Audio transcription response must have type 'transcript'.")
        try:
            output = TranscriptOutput.model_validate(
                {
                    "kind": response["type"],
                    "text": response["text"],
                    "language": response.get("language"),
                    "confidence": response.get("confidence"),
                    "segments": response.get("segments", []),
                }
            )
            if not output.text.strip():
                raise RuntimeError("Audio transcription returned an empty transcript.")
            processor = ProcessorMetadata(
                name="audio.transcribe",
                version="1.0",
                provider=response.get("provider"),
                model=response.get("model"),
            )
        except (KeyError, ValidationError) as error:
            raise RuntimeError("Audio transcription response does not match the processor contract.") from error
        return ProcessorExecution(processor=processor, output=output)

    @staticmethod
    def legacy_response(execution: ProcessorExecution) -> dict[str, Any]:
        if not isinstance(execution.output, TranscriptOutput):
            raise RuntimeError("Audio transcription processor returned an unexpected output type.")
        response = execution.output.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
        response["type"] = response.pop("kind", execution.output.kind)
        if execution.processor.model is not None:
            response["model"] = execution.processor.model
        if execution.processor.provider is not None:
            response["provider"] = execution.processor.provider
        return response

    @staticmethod
    def _audio_suffix(content_type: str, filename: str | None) -> str:
        suffix = Path(filename).suffix.lower() if filename else ""
        if suffix in _AUDIO_SUFFIXES:
            return suffix
        if content_type == "application/octet-stream":
            raise ValueError("Audio artifact filename must have a supported audio extension.")
        try:
            return _AUDIO_TYPES[content_type]
        except KeyError as error:
            raise ValueError(f"Audio transcription does not support '{content_type}'.") from error
