from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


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
