"""Tests de l'API HTTP (sans réseau) : authentification, concours, profil, tâches."""
from __future__ import annotations

import time
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import config, db, jobs, security, services

KEY = "cle-de-test"
H = {"X-API-Key": KEY}


def insert_contest(conn, source_id="1", **over):
    base = dict(
        source="jeu-concours.biz", source_id=source_id, source_url=f"https://www.jeu-concours.biz/concours/{source_id}.html",
        participate_url=None, title=f"Concours {source_id}", organizer="Orga", prize="Un lot", mechanic="tirage_au_sort",
        frequency="unique", rating=4.0, requires_purchase=0, ends_at=None, added_at="2026-12-20", status="new",
    )
    base.update(over)
    cols = ",".join(base)
    conn.execute(f"INSERT INTO contests ({cols}) VALUES ({','.join('?' * len(base))})", list(base.values()))
    conn.commit()
    return conn.execute("SELECT id FROM contests WHERE source_id = ?", (source_id,)).fetchone()["id"]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "concours.db"))
    monkeypatch.setenv("API_KEY", KEY)
    monkeypatch.setenv("SCHEDULER_ENABLED", "0")
    monkeypatch.setenv("TZ", "Europe/Paris")
    security.reset_attempts()
    db.init_db()
    return tmp_path


@pytest.fixture()
def client(env):
    from app.main import create_app
    with TestClient(create_app(), follow_redirects=False) as c:
        yield c


@pytest.fixture()
def conn(env):
    c = db.get_conn()
    yield c
    c.close()


# --- auth ------------------------------------------------------------------
def test_api_requires_key(client):
    assert client.get("/api/health").status_code == 401
    assert client.get("/api/health", headers={"X-API-Key": "mauvaise"}).status_code == 401
    r = client.get("/api/health", headers=H)
    assert r.status_code == 200 and r.json()["ok"] is True and "version" in r.json()


def test_api_refuses_when_key_not_configured(env, monkeypatch):
    monkeypatch.setenv("API_KEY", "")
    monkeypatch.setenv("API_KEY_AUTO", "0")
    from app.main import create_app
    with TestClient(create_app()) as c:
        assert c.get("/api/health", headers={"X-API-Key": ""}).status_code == 503


def test_cors_for_extension_only(client):
    ok = client.options("/api/health", headers={
        "Origin": "chrome-extension://abcdefghijklmnop", "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "x-api-key"})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == "chrome-extension://abcdefghijklmnop"
    ko = client.options("/api/health", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in ko.headers


# --- profil ----------------------------------------------------------------
def test_profile_roundtrip(client):
    r = client.get("/api/profile", headers=H)
    assert r.status_code == 200 and r.json()["email"] == "" and "date_naissance" in r.json()
    r = client.put("/api/profile", headers=H, json={"prenom": "Anthony", "email": "a@example.org", "ville": "Igoville"})
    assert r.json()["prenom"] == "Anthony" and r.json()["ville"] == "Igoville"
    r = client.put("/api/profile", headers=H, json={"ville": ""})  # vide = suppression, le reste est conservé
    assert r.json()["ville"] == "" and r.json()["email"] == "a@example.org"


# --- concours --------------------------------------------------------------
def test_list_filter_sort_and_total(client, conn):
    insert_contest(conn, "1", title="Voyage à Rome", ends_at="2026-12-30", status="todo")
    insert_contest(conn, "2", title="Console de jeux", ends_at="2026-12-25", status="new")
    insert_contest(conn, "3", title="Sans date", ends_at=None, status="new")
    r = client.get("/api/contests", headers=H, params={"sort": "ends_at"})
    assert [c["source_id"] for c in r.json()] == ["2", "1", "3"]  # NULL en dernier
    assert r.headers["x-total-count"] == "3"
    assert [c["source_id"] for c in client.get("/api/contests", headers=H, params={"status": "todo"}).json()] == ["1"]
    assert len(client.get("/api/contests", headers=H, params={"status": "todo,new"}).json()) == 3
    assert [c["source_id"] for c in client.get("/api/contests", headers=H, params={"q": "rome"}).json()] == ["1"]
    assert len(client.get("/api/contests", headers=H, params={"limit": 1, "offset": 1}).json()) == 1
    assert client.get("/api/contests", headers=H, params={"status": "bidon"}).status_code == 422
    assert client.get("/api/contests", headers=H, params={"sort": "bidon"}).status_code == 422


def test_get_patch_and_validation(client, conn):
    cid = insert_contest(conn, "1")
    assert client.get(f"/api/contests/{cid}", headers=H).json()["requires_purchase"] is False
    assert client.get("/api/contests/9999", headers=H).status_code == 404
    r = client.patch(f"/api/contests/{cid}", headers=H, json={
        "status": "todo", "notes": "à faire", "answer": "42", "participate_url": "https://orga.example/jeu"})
    assert r.status_code == 200 and r.json()["status"] == "todo" and r.json()["answer"] == "42"
    assert client.patch(f"/api/contests/{cid}", headers=H, json={"status": "nimporte"}).status_code == 422
    assert client.patch(f"/api/contests/{cid}", headers=H, json={"title": "x"}).status_code == 422
    assert client.patch(f"/api/contests/{cid}", headers=H, json={"participate_url": "javascript:alert(1)"}).status_code == 422
    assert client.patch(f"/api/contests/{cid}", headers=H, json={"next_play_at": "pas-une-date"}).status_code == 422
    assert client.patch("/api/contests/9999", headers=H, json={"notes": "x"}).status_code == 404


def test_lookup(client, conn):
    a = insert_contest(conn, "1", participate_url="https://www.orga.example/jeu/noel/?utm=1")
    insert_contest(conn, "2", participate_url="https://orga.example/autre")
    r = client.get("/api/contests/lookup", headers=H, params={"url": "https://orga.example/jeu/noel?x=2#haut"})
    assert r.status_code == 200 and r.json()["id"] == a  # www., slash final, requête ignorés
    r = client.get("/api/contests/lookup", headers=H, params={"url": "https://www.jeu-concours.biz/concours/2.html"})
    assert r.status_code == 200 and r.json()["source_id"] == "2"  # via source_url
    assert client.get("/api/contests/lookup", headers=H, params={"url": "https://inconnu.example/x"}).status_code == 404


@pytest.mark.parametrize("freq,delta_days", [("quotidien", 1), ("hebdomadaire", 7)])
def test_played_next_play(client, conn, freq, delta_days):
    cid = insert_contest(conn, "1", frequency=freq, status="todo")
    r = client.post(f"/api/contests/{cid}/played", headers=H).json()
    assert r["status"] == "played" and r["last_played_at"]
    assert date.fromisoformat(r["next_play_at"]) == config.today() + __import__("datetime").timedelta(days=delta_days)


def test_played_monthly_unique_and_end_date(client, conn):
    m = insert_contest(conn, "1", frequency="mensuel")
    r = client.post(f"/api/contests/{m}/played", headers=H).json()
    assert date.fromisoformat(r["next_play_at"]) == services.add_months(config.today(), 1) and r["status"] == "played"
    u = insert_contest(conn, "2", frequency="unique")
    r = client.post(f"/api/contests/{u}/played", headers=H).json()
    assert r["status"] == "waiting" and r["next_play_at"] is None
    e = insert_contest(conn, "3", frequency="quotidien", ends_at=config.today().isoformat())  # finit aujourd'hui
    r = client.post(f"/api/contests/{e}/played", headers=H).json()
    assert r["status"] == "waiting" and r["next_play_at"] is None
    assert client.post("/api/contests/9999/played", headers=H).status_code == 404


def test_add_months_edge_cases():
    assert services.add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert services.add_months(date(2026, 12, 15), 1) == date(2027, 1, 15)
    assert services.add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)


def test_stats(client, conn):
    today = config.today()
    iso = lambda n: (today + __import__("datetime").timedelta(days=n)).isoformat()
    insert_contest(conn, "1", status="todo", ends_at=iso(1))
    insert_contest(conn, "2", status="played", next_play_at=iso(0), ends_at=iso(30))      # échu -> à jouer
    insert_contest(conn, "3", status="played", next_play_at=iso(3), ends_at=iso(30))      # pas encore
    insert_contest(conn, "4", status="todo", ends_at=iso(-1))                             # expiré
    insert_contest(conn, "5", status="new", ends_at=iso(2))
    insert_contest(conn, "6", status="ignored", ends_at=iso(1))
    s = client.get("/api/stats", headers=H).json()
    assert s["by_status"]["todo"] == 2 and s["by_status"]["played"] == 2 and s["by_status"]["ignored"] == 1
    assert s["total"] == 6 and s["to_play_today"] == 2 and s["ending_48h"] == 2


# --- tâches ----------------------------------------------------------------
def test_jobs_skipped_when_modules_missing(env, conn, monkeypatch):
    """Module absent / Gmail non configuré : exécution ignorée proprement, visible dans job_runs."""
    def boom(module, attr):
        raise ImportError(f"No module named {module!r}")
    monkeypatch.setattr(jobs, "_load", boom)
    assert jobs.run_job("collect")["status"] == "skipped"
    assert jobs.run_job("gmail_sort")["status"] == "skipped"  # pas de token.json
    runs = jobs.list_runs(conn)
    assert [r["state"] for r in runs] == ["skipped", "skipped"] and all(r["finished_at"] for r in runs)
    assert "token.json" in runs[0]["stats"]["reason"]


def test_jobs_run_with_fake_modules(env, conn, monkeypatch):
    (env / "gmail").mkdir()
    (env / "gmail" / "token.json").write_text("{}")
    calls = {}
    def fake_load(module, attr):
        if attr == "run_collect":
            return lambda db_path, **kw: calls.update(collect=(db_path, kw)) or {"fetched": 3, "inserted": 2, "filtered_out": 1, "errors": []}
        if attr == "run_sort":
            return lambda db_path, data_dir, **kw: calls.update(sort=(db_path, data_dir)) or {"processed": 4}
        raise ImportError
    monkeypatch.setattr(jobs, "_load", fake_load)
    assert jobs.run_job("collect")["inserted"] == 2
    assert calls["collect"] == (config.db_path(), {"max_days_back": 1})
    assert jobs.run_job("gmail_sort")["processed"] == 4
    assert calls["sort"] == (config.db_path(), str(env))
    assert {r["state"] for r in jobs.list_runs(conn)} == {"ok"}


def test_job_exception_is_logged_not_raised(env, conn, monkeypatch):
    def fake_load(module, attr):
        def run(*a, **k):
            raise RuntimeError("panne")
        return run
    monkeypatch.setattr(jobs, "_load", fake_load)
    out = jobs.run_job("collect")
    assert out["status"] == "error" and "panne" in out["error"]
    assert jobs.list_runs(conn)[0]["state"] == "error"


def test_trigger_endpoints(client, conn, monkeypatch):
    monkeypatch.setattr(jobs, "_load", lambda m, a: (_ for _ in ()).throw(ImportError("absent")))
    assert client.post("/api/jobs/inconnu", headers=H).status_code == 404
    assert client.post("/api/jobs/collect", headers=H).status_code == 202
    for _ in range(50):  # thread asynchrone
        runs = client.get("/api/jobs", headers=H).json()["runs"]
        if runs and runs[0]["finished_at"]:
            break
        time.sleep(0.05)
    body = client.get("/api/jobs", headers=H).json()
    assert body["runs"][0]["state"] == "skipped" and body["modules"]["collect"]["available"] is False


def test_close_stale_runs(env, conn):
    conn.execute("INSERT INTO job_runs(job, started_at) VALUES ('collect', '2026-12-01T01:30:00')")
    conn.commit()
    assert jobs.close_stale_runs() == 1
    assert jobs.list_runs(conn)[0]["state"] == "error"


# --- planification ---------------------------------------------------------
def test_scheduler_configuration(env, conn):
    from app import scheduler
    from apscheduler.schedulers.background import BackgroundScheduler
    s = BackgroundScheduler(timezone=config.get_tz())
    scheduler.configure(s)
    s.start(paused=True)
    try:
        assert {j.id for j in s.get_jobs()} == {"collect", "gmail_sort"}
        assert scheduler.read_schedule()["collect_cron"] == "30 1 * * *"
        db.set_setting(conn, "collect_time", "04:05")
        db.set_setting(conn, "gmail_every_hours", 6)
        sc = scheduler.read_schedule()
        assert sc["collect_cron"] == "5 4 * * *" and sc["gmail_every_hours"] == 6
        scheduler.configure(s)
        assert len(s.get_jobs()) == 2
    finally:
        s.shutdown(wait=False)
