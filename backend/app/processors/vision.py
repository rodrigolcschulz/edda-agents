from collections.abc import Callable

from app.models.processing import (
    GeneratedTextOutput,
    ProcessorInput,
    ProcessorMetadata,
    ProcessorResult,
)


ImageGenerator = Callable[[ProcessorInput, str, bytes, str], str]


class VisionModelProcessor:
    def __init__(
        self,
        generate: ImageGenerator,
        *,
        provider: str,
        model: str,
    ) -> None:
        self._generate = generate
        self._metadata = ProcessorMetadata(
            name="image.vision",
            version="1.0",
            provider=provider,
            model=model,
        )

    def process(self, request: ProcessorInput, content: bytes) -> ProcessorResult:
        prompt = request.options.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Vision processor option 'prompt' must be a non-empty string.")
        content_type = request.options.get("content_type", request.source_artifact.content_type)
        if not isinstance(content_type, str):
            raise ValueError("Vision processor content type must be a string.")
        result = self._generate(
            request,
            prompt,
            content,
            content_type,
        )
        if not isinstance(result, str):
            raise RuntimeError("Vision model returned a non-text response.")
        return ProcessorResult(
            source_artifact=request.source_artifact,
            processor=self._metadata,
            output=GeneratedTextOutput(text=result),
        )
