"""Tests de l'interface web (cookie de session, pages, actions, réglages)."""
from __future__ import annotations

import json

import pytest

from app import db, security
from test_app_api import KEY, client, conn, env, insert_contest  # noqa: F401 (fixtures)


@pytest.fixture()
def logged(client):
    r = client.post("/login", data={"key": KEY})
    assert r.status_code == 303
    return client


def test_pages_redirect_to_login_without_session(client):
    for path in ("/", "/contests", "/profile", "/settings", "/journal"):
        r = client.get(path)
        assert r.status_code == 303 and r.headers["location"] == "/login", path
    assert client.get("/login").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_login_wrong_key_and_rate_limit(client):
    assert client.post("/login", data={"key": "non"}).status_code == 401
    for _ in range(5):
        client.post("/login", data={"key": "non"})
    assert client.post("/login", data={"key": KEY}).status_code == 429  # verrouillé même avec la bonne clé
    security.reset_attempts()
    assert client.post("/login", data={"key": KEY}).status_code == 303


def test_session_cookie_flags_and_logout(client):
    r = client.post("/login", data={"key": KEY})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and KEY not in cookie
    assert client.get("/").status_code == 200
    client.post("/logout")
    client.cookies.clear()
    assert client.get("/").status_code == 303


def test_forged_cookie_rejected(client):
    client.cookies.set(security.COOKIE_NAME, "n'importe-quoi")
    assert client.get("/").status_code == 303


def test_dashboard_and_list(logged, conn):
    insert_contest(conn, "1", title="Voyage <b>Rome</b>", status="todo", participate_url="javascript:alert(1)")
    insert_contest(conn, "2", title="Console", status="new", frequency="quotidien")
    html = logged.get("/").text
    assert "À jouer aujourd'hui" in html and "Voyage &lt;b&gt;Rome&lt;/b&gt;" in html  # échappement
    assert 'href="javascript:' not in html  # URL non http(s) neutralisée
    assert "tâche ignorée" in html or "Collecte" in html
    page = logged.get("/contests", params={"status": "new", "q": "Console", "sort": "ends_at"}).text
    assert "Console" in page and "Voyage" not in page
    assert logged.get("/contests", params={"status": "bidon", "sort": "bidon"}).status_code == 200  # valeurs ignorées


def test_row_actions_fetch_and_fallback(logged, conn):
    cid = insert_contest(conn, "1", frequency="quotidien")
    r = logged.post(f"/ui/contests/{cid}/action", data={"action": "played"}, headers={"X-Requested-With": "fetch"})
    assert r.status_code == 200 and r.text.lstrip().startswith("<article") and "Joué" in r.text
    row = conn.execute("SELECT status, next_play_at FROM contests WHERE id=?", (cid,)).fetchone()
    assert row["status"] == "played" and row["next_play_at"]
    r = logged.post(f"/ui/contests/{cid}/action", data={"action": "ignored"}, headers={"referer": "/contests"})
    assert r.status_code == 303 and r.headers["location"] == "/contests"
    assert conn.execute("SELECT status FROM contests WHERE id=?", (cid,)).fetchone()["status"] == "ignored"
    logged.post(f"/ui/contests/{cid}/action", data={"action": "notes", "notes": "  ma note "})
    assert conn.execute("SELECT notes FROM contests WHERE id=?", (cid,)).fetchone()["notes"] == "ma note"
    assert logged.post(f"/ui/contests/{cid}/action", data={"action": "supprimer"}).status_code == 422
    assert logged.post("/ui/contests/999/action", data={"action": "won"}).status_code == 404


def test_profile_page(logged, conn):
    r = logged.post("/profile", data={"prenom": "Anthony", "civilite": "M", "ville": "Igoville", "code_postal": "27460"})
    assert r.status_code == 303
    assert db.get_profile(conn)["ville"] == "Igoville"
    assert 'value="Igoville"' in logged.get("/profile?saved=1").text


def test_settings_save_and_validation(logged, conn):
    r = logged.post("/settings", data={
        "mechanics": ["tirage_au_sort", "instant_gagnant"], "frequencies": list(["unique", "quotidien", "hebdomadaire", "mensuel"]),
        "exclude_purchase": "1", "min_rating": "3,5", "keywords_include": "voyage, console\nvélo", "keywords_exclude": "",
        "max_new_per_run": "100", "collect_time": "03:15", "gmail_every_hours": "4"})
    assert r.status_code == 303
    f = db.get_setting(conn, "collector_filters")
    assert f["mechanics"] == ["tirage_au_sort", "instant_gagnant"] and "frequencies" not in f  # tout coché = pas de restriction
    assert f["min_rating"] == 3.5 and f["exclude_purchase"] is True and f["keywords_include"] == ["voyage", "console", "vélo"]
    assert f["max_new_per_run"] == 100
    assert db.get_setting(conn, "collect_time") == "03:15" and db.get_setting(conn, "gmail_every_hours") == 4
    page = logged.get("/settings").text
    assert 'value="03:15"' in page and "voyage, console, vélo" in page
    bad = logged.post("/settings", data={"min_rating": "9", "collect_time": "25:00", "max_new_per_run": "0", "gmail_every_hours": "x"})
    assert bad.status_code == 422 and bad.text.count("flash err") == 4
    assert db.get_setting(conn, "collect_time") == "03:15"  # inchangé


def test_journal_page(logged, conn):
    cid = insert_contest(conn, "1", title="Gros lot")
    conn.execute("INSERT INTO job_runs(job, started_at, finished_at, ok, stats) VALUES ('collect','2026-12-20T01:30:00','2026-12-20T01:31:00',1,?)",
                 (json.dumps({"status": "ok", "fetched": 5, "inserted": 2, "errors": []}),))
    conn.execute("INSERT INTO job_runs(job, started_at, finished_at, ok, stats) VALUES ('gmail_sort','2026-12-20T02:00:00','2026-12-20T02:00:01',NULL,?)",
                 (json.dumps({"status": "skipped", "reason": "Gmail non configuré"}),))
    conn.execute("INSERT INTO emails(gmail_id, contest_id, category, suspicious, suspicious_reasons, sender, subject) VALUES ('g1',?,'gagnant',1,?,'x@evil.example','Vous avez gagné <script>')",
                 (cid, json.dumps(["demande de paiement", "lien raccourci"])))
    conn.commit()
    html = logged.get("/journal").text
    assert "fetched : 5" in html and "Gmail non configuré" in html and "Ignorée" in html
    assert "demande de paiement, lien raccourci" in html and "&lt;script&gt;" in html and "<script>" not in html.replace('<script src="/static/app.js" defer></script>', "")
    r = logged.post("/ui/jobs/collect")
    assert r.status_code == 303 and r.headers["location"] == "/journal?started=collect"
    assert logged.post("/ui/jobs/inconnu").status_code == 404
