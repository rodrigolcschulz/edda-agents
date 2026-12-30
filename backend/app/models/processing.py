from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ArtifactReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_id: UUID
    kind: str = Field(min_length=1)
    content_type: str = Field(min_length=1)
    size_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    filename: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProcessorInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_artifact: ArtifactReference
    options: dict[str, Any] = Field(default_factory=dict)


class ProcessorMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    provider: str | None = None
    model: str | None = None


class BoundingBox(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def fit_within_page(self) -> "BoundingBox":
        if self.x + self.width > 1 or self.y + self.height > 1:
            raise ValueError("Bounding box must fit within normalized page coordinates.")
        return self


class SourceLocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int | None = Field(default=None, ge=1)
    start_ms: float | None = Field(default=None, ge=0)
    end_ms: float | None = Field(default=None, ge=0)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)
    bounding_box: BoundingBox | None = None

    @model_validator(mode="after")
    def validate_ranges(self) -> "SourceLocation":
        if (self.start_ms is None) != (self.end_ms is None):
            raise ValueError("Audio locations must include both start_ms and end_ms.")
        if self.start_ms is not None and self.end_ms < self.start_ms:
            raise ValueError("Audio location end_ms must not precede start_ms.")
        if (self.start_offset is None) != (self.end_offset is None):
            raise ValueError("Text locations must include both start_offset and end_offset.")
        if self.start_offset is not None and self.end_offset <= self.start_offset:
            raise ValueError("Text location end_offset must be greater than start_offset.")
        return self


class TranscriptSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    start_ms: float = Field(ge=0)
    end_ms: float = Field(ge=0)
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def validate_time_range(self) -> "TranscriptSegment":
        if self.end_ms < self.start_ms:
            raise ValueError("Transcript segment end_ms must not precede start_ms.")
        return self


class TranscriptOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["transcript"] = "transcript"
    text: str
    language: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    segments: list[TranscriptSegment] = Field(default_factory=list)


class OCRBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    location: SourceLocation
    confidence: float | None = Field(default=None, ge=0, le=1)


class OCRTextOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["ocr_text"] = "ocr_text"
    text: str
    blocks: list[OCRBlock] = Field(default_factory=list)


class VisualObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1)
    location: SourceLocation | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


class VisualAnalysisOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["visual_analysis"] = "visual_analysis"
    summary: str | None = None
    observations: list[VisualObservation] = Field(default_factory=list)


class GeneratedTextOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["generated_text"] = "generated_text"
    text: str


class PDFPageText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    extraction_method: Literal["native_text", "vision_ocr"]
    text: str = Field(min_length=1)


class PDFTextOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["pdf_text"] = "pdf_text"
    text: str = Field(min_length=1)
    pages: list[PDFPageText] = Field(min_length=1)


ProcessorOutput = Annotated[
    TranscriptOutput | OCRTextOutput | VisualAnalysisOutput | GeneratedTextOutput | PDFTextOutput,
    Field(discriminator="kind"),
]


class ProcessorExecution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    processor: ProcessorMetadata
    output: ProcessorOutput


class ProcessorResult(ProcessorExecution):
    schema_version: Literal["1.0"] = "1.0"
    source_artifact: ArtifactReference
    output_artifact: ArtifactReference | None = None
