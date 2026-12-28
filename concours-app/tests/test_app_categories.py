"""Catégories : migration, API (PATCH / filtre), action UI, filtre « avec réponse »."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import config, services
from app.db import init_db
from app.main import create_app

KEY = "k" * 40


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setenv("API_KEY", KEY)
    monkeypatch.setenv("SCHEDULER_ENABLED", "0")
    return tmp_path


def _add(conn, sid, **kw):
    cols = dict(source="jeu-concours.biz", source_id=sid, source_url=f"https://x/{sid}", title=f"T{sid}",
                added_at="2026-12-28", **kw)
    conn.execute(f"INSERT INTO contests ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", list(cols.values()))
    conn.commit()


def test_migration_ancienne_base(env):
    conn = sqlite3.connect(env / "c.db")
    conn.executescript("""CREATE TABLE contests (id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL,
        source_id TEXT NOT NULL, source_url TEXT NOT NULL, participate_url TEXT, title TEXT NOT NULL, organizer TEXT,
        prize TEXT, mechanic TEXT, frequency TEXT, rating REAL, requires_purchase INTEGER NOT NULL DEFAULT 0,
        ends_at TEXT, added_at TEXT NOT NULL, answer TEXT, status TEXT NOT NULL DEFAULT 'new', notes TEXT,
        last_played_at TEXT, next_play_at TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now')), UNIQUE (source, source_id));""")
    conn.commit(); conn.close()
    init_db()
    cols = {r[1] for r in sqlite3.connect(env / "c.db").execute("PRAGMA table_info(contests)")}
    assert "categories" in cols
    init_db()  # idempotent


def test_api_categories_et_filtres(env):
    init_db()
    conn = sqlite3.connect(env / "c.db")
    _add(conn, "1", categories=",instagram,tirage_au_sort,", answer="R1 : C")
    _add(conn, "2", categories=",facebook,")
    _add(conn, "3")
    conn.close()
    h = {"X-API-Key": KEY}
    with TestClient(create_app()) as c:
        r = c.get("/api/contests?category=instagram", headers=h).json()
        assert [x["source_id"] for x in r] == ["1"] and r[0]["categories"] == ["tirage_au_sort", "instagram"]
        assert c.get("/api/contests?has_answer=true", headers=h).json()[0]["source_id"] == "1"
        assert c.get("/api/contests?category=nimporte", headers=h).status_code == 422
        cid = c.get("/api/contests?category=facebook", headers=h).json()[0]["id"]
        r = c.patch(f"/api/contests/{cid}", headers=h, json={"categories": ["instant_gagnant", "tiktok"]})
        assert r.status_code == 200 and r.json()["categories"] == ["instant_gagnant", "tiktok"]
        assert c.patch(f"/api/contests/{cid}", headers=h, json={"categories": ["inconnu"]}).status_code == 422
        assert c.patch(f"/api/contests/{cid}", headers=h, json={"categories": []}).json()["categories"] == []


def test_action_ui_categories(env):
    init_db()
    conn = sqlite3.connect(env / "c.db")
    _add(conn, "1", categories=",instagram,")
    conn.close()
    with TestClient(create_app()) as c:
        assert c.post("/login", data={"key": KEY}, follow_redirects=False).status_code == 303
        r = c.post("/ui/contests/1/action", data={"action": "categories", "categories": ["facebook", "mail"]},
                   headers={"X-Requested-With": "fetch"})
        assert r.status_code == 200
        assert "Facebook" in r.text and "Par e-mail" in r.text
        assert 'value="facebook" checked' in r.text and 'value="instagram" checked' not in r.text
        r = c.get("/contests?category=facebook&answer=0")
        assert "T1" in r.text
        assert "T1" not in c.get("/contests?category=instagram").text
        assert c.post("/ui/contests/1/action", data={"action": "categories", "categories": ["zzz"]}).status_code == 422


def test_parse_format_categories():
    assert services.parse_categories(",instagram,facebook,") == ["instagram", "facebook"]
    assert services.parse_categories(",") == [] and services.parse_categories(None) == []
    assert services.format_categories(["instagram"]) == ",instagram," and services.format_categories([]) == ","
