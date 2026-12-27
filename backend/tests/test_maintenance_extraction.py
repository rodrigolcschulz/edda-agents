from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.models.maintenance import MaintenanceExtraction


def test_maintenance_extraction_preserves_reference_services_and_total() -> None:
    source = (
        "As válvulas de carga de alta e baixa estão com micro vazamento e precisam ser substituídas. "
        "Fazer a carga de gás. Aproveitamos e colocamos óleo no sistema de ar condicionado PAG100. "
        "Custo de 650 reais. Manutenção do carro HB20x 2017 placa QAG72C2, data 16/12/26."
    )

    extraction = MaintenanceExtraction.model_validate(
        {
            "maintenance_date": "2026-12-16",
            "vehicle": {
                "model": "HB20x",
                "year": 2017,
                "license_plate": "QAG72C2",
            },
            "services": [
                {
                    "description": "Substituir as válvulas de carga de alta e baixa",
                    "action": "substituir",
                    "system": "ar-condicionado",
                    "parts_or_materials": ["válvulas de carga de alta e baixa"],
                    "evidence": source.split("Fazer a carga")[0].strip(),
                    "confidence": 0.96,
                },
                {
                    "description": "Fazer a carga de gás",
                    "action": "carregar",
                    "system": "ar-condicionado",
                    "parts_or_materials": ["gás refrigerante"],
                    "evidence": "Fazer a carga de gás.",
                    "confidence": 0.96,
                },
                {
                    "description": "Adicionar óleo PAG100 ao sistema de ar-condicionado",
                    "action": "adicionar",
                    "system": "ar-condicionado",
                    "parts_or_materials": ["óleo PAG100"],
                    "evidence": "Aproveitamos e colocamos óleo no sistema de ar condicionado PAG100.",
                    "confidence": 0.96,
                },
            ],
            "total_amount": 650,
            "currency": "BRL",
            "needs_review": False,
        }
    )

    assert len(extraction.services) == 3
    assert extraction.total_amount == Decimal("650")
    assert extraction.currency == "BRL"
    assert all(service.amount is None for service in extraction.services)
    assert extraction.maintenance_date == date(2026, 12, 16)
    assert extraction.vehicle is not None
    assert extraction.vehicle.model == "HB20x"
    assert extraction.vehicle.year == 2017
    assert extraction.vehicle.license_plate == "QAG72C2"


def test_maintenance_extraction_allows_unknown_vehicle_and_date() -> None:
    extraction = MaintenanceExtraction.model_validate({"services": []})

    assert extraction.maintenance_date is None
    assert extraction.vehicle is None

    partial_vehicle = MaintenanceExtraction.model_validate({"vehicle": {"model": "HB20x"}})

    assert partial_vehicle.vehicle is not None
    assert partial_vehicle.vehicle.model == "HB20x"
    assert partial_vehicle.vehicle.year is None
    assert partial_vehicle.vehicle.license_plate is None


@pytest.mark.parametrize(
    "payload",
    [
        {"services": [{"description": "Serviço", "evidence": "Texto", "confidence": 1.1}]},
        {"services": [{"description": "Serviço", "evidence": "Texto", "amount": -1}]},
        {"services": [], "total_amount": 10, "currency": "reais"},
        {"maintenance_date": "2026-13-16"},
        {"vehicle": {"model": "HB20x", "year": 1885}},
        {"unexpected": True},
    ],
)
def test_maintenance_extraction_rejects_invalid_contract_values(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        MaintenanceExtraction.model_validate(payload)
