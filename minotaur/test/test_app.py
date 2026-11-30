from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app as module_app
from app.main import create_app


def test_module_exposes_an_app_for_uvicorn():
    assert "/health" in {route.path for route in module_app.routes}


def test_health_reports_service_and_build():
    with TestClient(create_app(build="12")) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "minotaur", "build": "12"}


def test_build_defaults_to_environment(monkeypatch):
    monkeypatch.setenv("BUILD_NUMBER", "34")
    with TestClient(create_app()) as client:
        assert client.get("/health").json()["build"] == "34"


def test_build_is_dev_when_unset(monkeypatch):
    monkeypatch.delenv("BUILD_NUMBER", raising=False)
    with TestClient(create_app()) as client:
        assert client.get("/health").json()["build"] == "dev"


def test_no_decision_api_yet():
    """Phase 1 is an empty shell; the decision API is Phase 2."""
    paths = {route.path for route in create_app(build="1").routes}
    assert paths - {"/health", "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"} == set()
