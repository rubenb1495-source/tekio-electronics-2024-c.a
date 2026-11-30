from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_health_expone_entorno_production_y_staging(monkeypatch):
    client = TestClient(app)

    monkeypatch.delenv("APP_ENV", raising=False)
    r_prod = client.get("/api/health")
    assert r_prod.status_code == 200
    assert r_prod.json()["entorno"] == "production"
    assert r_prod.json()["estado"] == "activo"

    monkeypatch.setenv("APP_ENV", "staging")
    r_stg = client.get("/api/health")
    assert r_stg.status_code == 200
    assert r_stg.json()["entorno"] == "staging"

    r_sal = client.get("/api/salud")
    assert r_sal.status_code == 200
    assert r_sal.json()["entorno"] == "staging"
