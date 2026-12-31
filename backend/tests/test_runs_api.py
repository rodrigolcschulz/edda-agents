from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import main
from app.observability.runs import RunStore


class FakeRunStore:
    def __init__(self) -> None:
        self.list_args: dict[str, object] | None = None
        self.detail: dict[str, object] | None = None

    def list_runs(self, *, limit: int, kind: str | None, status: str | None) -> list[dict[str, object]]:
        self.list_args = {"limit": limit, "kind": kind, "status": status}
        return [{"id": "run-1", "total_tokens": 42, "estimated_cost": None}]

    def get_run(self, run_id: str) -> dict[str, object] | None:
        return self.detail

    def count_runs(self) -> int:
        return 7


class FakeDraftStore:
    def list(self) -> list[tuple[str, str, int]]:
        return [("agent-1", "Agent 1", 1)]


class FakeWorkflowStore:
    def list(self) -> list[tuple[str, str, int]]:
        return [("workflow-1", "Workflow 1", 1)]


def test_overview_returns_agent_workflow_and_run_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "draft_store", FakeDraftStore())
    monkeypatch.setattr(main, "workflow_store", FakeWorkflowStore())
    monkeypatch.setattr(main, "run_store", FakeRunStore())

    response = TestClient(main.app).get("/v1/overview")

    assert response.status_code == 200
    assert response.json() == {"agents_count": 1, "workflows_count": 1, "runs_count": 7}


def test_run_count_is_unavailable_without_database() -> None:
    assert RunStore().count_runs() is None


def test_list_runs_passes_validated_filters_to_store(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FakeRunStore()
    monkeypatch.setattr(main, "run_store", store)

    response = TestClient(main.app).get("/v1/runs?limit=12&kind=agent&status=completed")

    assert response.status_code == 200
    assert response.json() == {"items": [{"id": "run-1", "total_tokens": 42, "estimated_cost": None}]}
    assert store.list_args == {"limit": 12, "kind": "agent", "status": "completed"}


def test_list_runs_rejects_out_of_range_limit() -> None:
    response = TestClient(main.app).get("/v1/runs?limit=0")

    assert response.status_code == 422


def test_get_run_returns_detail_or_404(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FakeRunStore()
    run_id = str(uuid4())
    store.detail = {"run": {"id": run_id}, "generations": [], "steps": [], "nodes": []}
    monkeypatch.setattr(main, "run_store", store)

    response = TestClient(main.app).get(f"/v1/runs/{run_id}")

    assert response.status_code == 200
    assert response.json()["run"]["id"] == run_id

    store.detail = None
    missing_response = TestClient(main.app).get(f"/v1/runs/{run_id}")
    assert missing_response.status_code == 404


def test_get_run_rejects_invalid_uuid() -> None:
    response = TestClient(main.app).get("/v1/runs/not-a-uuid")

    assert response.status_code == 422
