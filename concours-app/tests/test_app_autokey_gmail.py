"""Clé API auto-générée (sans .env) et envoi des fichiers Gmail depuis l'interface."""
import json

import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import create_app


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("API_KEY_AUTO", raising=False)
    monkeypatch.setenv("SCHEDULER_ENABLED", "0")
    return tmp_path


def test_cle_generee_puis_stable(env):
    k1 = config.api_key()
    assert len(k1) >= 32 and (env / "api_key").read_text().strip() == k1
    assert config.api_key() == k1
    assert oct((env / "api_key").stat().st_mode & 0o777) == "0o600"


def test_variable_prioritaire(env, monkeypatch):
    monkeypatch.setenv("API_KEY", "ma-cle")
    assert config.api_key() == "ma-cle"
    assert not (env / "api_key").exists()


def test_api_accepte_la_cle_generee(env):
    with TestClient(create_app()) as c:
        key = config.api_key()
        assert c.get("/api/health").status_code == 401
        assert c.get("/api/health", headers={"X-API-Key": key}).status_code == 200


def _login(c):
    r = c.post("/login", data={"key": config.api_key()}, follow_redirects=False)
    assert r.status_code == 303


def test_envoi_fichiers_gmail(env):
    with TestClient(create_app()) as c:
        _login(c)
        tok = json.dumps({"refresh_token": "r", "client_id": "x"})
        cred = json.dumps({"installed": {"client_id": "x"}})
        r = c.post("/settings/gmail", files={"token": ("token.json", tok), "credentials": ("credentials.json", cred)},
                   follow_redirects=False)
        assert r.status_code == 303
        assert (env / "gmail" / "token.json").read_text() == tok
        assert (env / "gmail" / "credentials.json").is_file()
        assert "présent" in c.get("/settings").text


@pytest.mark.parametrize("fname,content", [
    ("token.json", "pas du json"),
    ("token.json", json.dumps({"access_token": "a"})),       # refresh_token manquant
    ("credentials.json", json.dumps({"foo": 1})),            # pas un client OAuth
])
def test_fichiers_gmail_invalides(env, fname, content):
    with TestClient(create_app()) as c:
        _login(c)
        field = "token" if fname == "token.json" else "credentials"
        r = c.post("/settings/gmail", files={field: (fname, content)}, follow_redirects=False)
        assert r.status_code == 422
        assert not (env / "gmail" / fname).exists()


def test_envoi_gmail_exige_connexion(env):
    with TestClient(create_app()) as c:
        r = c.post("/settings/gmail", files={"token": ("token.json", "{}")}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"
