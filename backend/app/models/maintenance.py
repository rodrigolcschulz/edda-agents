from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class MaintenanceVehicle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str | None = Field(default=None, min_length=1)
    year: int | None = Field(default=None, ge=1886)
    license_plate: str | None = Field(default=None, min_length=1)


class MaintenanceService(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, description="Service identified in the source.")
    action: str | None = Field(default=None, description="Action explicitly stated or clearly implied.")
    system: str | None = Field(default=None, description="Vehicle system, when identified.")
    parts_or_materials: list[str] = Field(default_factory=list)
    amount: Decimal | None = Field(default=None, ge=0, description="Only set when the source assigns a price to this service.")
    evidence: str = Field(min_length=1, description="Verbatim supporting text from the source.")
    evidence_page: int | None = Field(default=None, ge=1, description="One-based source PDF page containing the evidence.")
    confidence: float | None = Field(default=None, ge=0, le=1)


class MaintenanceExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    maintenance_date: date | None = None
    vehicle: MaintenanceVehicle | None = None
    services: list[MaintenanceService] = Field(default_factory=list)
    total_amount: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    needs_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)


class MaintenanceExtractionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str | None = Field(default=None, max_length=1_000_000)
    artifact_id: UUID | None = None
    language: str | None = Field(default=None, min_length=2, max_length=16)

    @model_validator(mode="after")
    def validate_source(self) -> "MaintenanceExtractionRequest":
        if (self.text is None) == (self.artifact_id is None):
            raise ValueError("Provide exactly one of 'text' or 'artifact_id'.")
        if self.text is not None:
            if not self.text.strip():
                raise ValueError("'text' must contain non-whitespace characters.")
            if len(self.text.encode("utf-8")) > 1_000_000:
                raise ValueError("Text input must not exceed 1 MiB.")
        return self


class MaintenanceExtractionRunResponse(BaseModel):
    contract_version: Literal["1.0"] = "1.0"
    run_id: UUID
    trace_id: UUID
    status: Literal["completed"] = "completed"
    input_artifact_id: UUID | None = None
    output_artifact_id: UUID | None = None
    result: MaintenanceExtraction


class MaintenanceExtractionError(BaseModel):
    code: str
    message: str
    run_id: UUID
    trace_id: UUID
    failed_node: str | None = None
    provider: str | None = None
    model_name: str | None = None
    timeout_seconds: float | None = None
