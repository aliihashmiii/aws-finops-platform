"""API contract tests. They run where FastAPI and httpx are installed (CI does this)."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from backend.main import app  # noqa: E402

client = TestClient(app)


@pytest.mark.parametrize("path", ["/api/health", "/api/dashboard", "/api/costs", "/api/cost-history", "/api/waste", "/api/recommendations", "/api/forecast", "/api/governance", "/api/settings", "/api/focus", "/api/kubernetes/overview", "/api/kubernetes/namespaces", "/api/ai/overview", "/api/ai/anomalies", "/api/ai/unit-economics"])
def test_every_view_responds(path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.json().get("status", "ok") in {"ok", "partial"}


def test_focus_csv_download():
    response = client.get("/api/focus?format=csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.text.splitlines()[0].startswith("BillingAccountId,BillingCurrency")


def test_settings_are_read_only_when_the_owner_says_so(monkeypatch):
    monkeypatch.setenv("FINOPS_SETTINGS_WRITABLE", "false")
    response = client.patch("/api/settings", json={"idle_cpu_threshold": 4})
    assert response.status_code == 403


def test_settings_validation_rejects_out_of_range_values(monkeypatch):
    monkeypatch.setenv("FINOPS_SETTINGS_WRITABLE", "true")
    assert client.patch("/api/settings", json={"safety_margin": 5}).status_code == 422


def test_unknown_recommendation_returns_404():
    assert client.get("/api/recommendations/does-not-exist").status_code == 404
    first = client.get("/api/recommendations").json()["recommendations"][0]["id"]
    assert client.get(f"/api/recommendations/{first}").status_code == 200
