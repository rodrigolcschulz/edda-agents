from typing import Protocol

from app.models.processing import ProcessorInput, ProcessorResult


class ArtifactProcessor(Protocol):
    def process(self, request: ProcessorInput, content: bytes) -> ProcessorResult: ...


class ProcessorRegistry:
    def __init__(self) -> None:
        self._processors: dict[str, ArtifactProcessor] = {}

    def register(self, name: str, processor: ArtifactProcessor) -> None:
        if not name:
            raise ValueError("Processor name must not be empty.")
        self._processors[name] = processor

    def has(self, name: str) -> bool:
        return name in self._processors

    def execute(self, name: str, request: ProcessorInput, content: bytes) -> ProcessorResult:
        try:
            processor = self._processors[name]
        except KeyError as error:
            raise ValueError(f"Processor '{name}' is not registered.") from error
        return processor.process(request, content)
