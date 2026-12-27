from pydantic import BaseModel, ConfigDict, Field, field_validator


class TextArtifactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=1_000_000)

    @field_validator("text")
    @classmethod
    def require_non_whitespace(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Text must contain non-whitespace characters.")
        return value


class ArtifactUploadResponse(BaseModel):
    id: str
    kind: str
    filename: str | None
    content_type: str
    size_bytes: int
    sha256: str
