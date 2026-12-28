"""Filtre « réseaux sociaux » du collecteur, réglages, et en-têtes renvoyés aux actions rapides."""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.db import init_db
from app.main import create_app
from collector import filters as flt

KEY = "k" * 40


def contest(**kw):
    return {"title": "t", "organizer": "o", "prize": "p", "mechanic": "tirage_au_sort", "frequency": None,
            "rating": 3.0, "requires_purchase": 0, **kw}


def test_filtre_categories_exclues():
    f = flt.Filters.from_dict({"categories_exclude": ["Instagram", "x_twitter"]})
    assert flt.check(contest(categories=",tirage_au_sort,instagram,"), f) == "categorie_exclue"
    assert flt.check(contest(categories=",x_twitter,"), f) == "categorie_exclue"
    assert flt.check(contest(categories=",tirage_au_sort,facebook,"), f) is None
    assert flt.check(contest(categories=None), f) is None
    assert flt.check(contest(categories=",instagram,"), flt.Filters.from_dict({})) is None  # aucune exclusion par défaut


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setenv("API_KEY", KEY)
    monkeypatch.setenv("SCHEDULER_ENABLED", "0")
    init_db()
    return tmp_path


def test_reglages_reseaux(env):
    form = {"collect_time": "01:30", "gmail_every_hours": "2", "min_rating": "0", "max_new_per_run": "200",
            "exclude_purchase": "1", "networks": ["facebook", "tiktok", "youtube"]}  # Instagram et X décochés
    with TestClient(create_app()) as c:
        c.post("/login", data={"key": KEY}, follow_redirects=False)
        r = c.post("/settings", data=form, follow_redirects=False)
        assert r.status_code == 303
        saved = json.loads(sqlite3.connect(env / "c.db").execute(
            "SELECT value FROM settings WHERE key='collector_filters'").fetchone()[0])
        assert saved["categories_exclude"] == ["instagram", "x_twitter"]
        page = c.get("/settings").text
        assert 'value="facebook" checked' in page and 'value="instagram" checked' not in page
        form["networks"] = ["instagram", "facebook", "x_twitter", "tiktok", "youtube"]   # tout recoché
        c.post("/settings", data=form, follow_redirects=False)
        saved = json.loads(sqlite3.connect(env / "c.db").execute(
            "SELECT value FROM settings WHERE key='collector_filters'").fetchone()[0])
        assert "categories_exclude" not in saved


def test_action_renvoie_statut_et_compteurs(env):
    conn = sqlite3.connect(env / "c.db")
    for i in (1, 2):
        conn.execute("INSERT INTO contests (source,source_id,source_url,title,added_at,status) VALUES "
                     "('s',?,'https://x',?,'2026-12-28','todo')", (str(i), f"T{i}"))
    conn.commit(); conn.close()
    with TestClient(create_app()) as c:
        c.post("/login", data={"key": KEY}, follow_redirects=False)
        r = c.post("/ui/contests/1/action", data={"action": "ignored"}, headers={"X-Requested-With": "fetch"})
        assert r.headers["X-Contest-Status"] == "ignored"
        stats = json.loads(r.headers["X-Stats"])
        assert stats["status:ignored"] == 1 and stats["status:todo"] == 1
        assert "to_play_today" in stats and "ending_48h" in stats
        page = c.get("/").text
        assert 'data-stat="status:ignored">1<' in page
