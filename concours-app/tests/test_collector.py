"""Tests du collecteur : aucun réseau (fixtures HTML synthétiques + transport httpx simulé)."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

import httpx
import pytest

from collector import filters as flt
from collector.__main__ import main as cli_main
from collector.client import CollectorBlocked, FetchError, PoliteClient
from collector.parser import detect_purchase, parse_detail, parse_listing
from collector.run import run_collect

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures"
BASE = "https://www.jeu-concours.biz/"
TODAY = date(2026, 10, 27)


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class FakeFetcher:
    """Remplace PoliteClient : sert les fixtures selon l'URL."""

    def __init__(self, pages: dict[str, str] | None = None):
        self.pages = pages or {
            BASE + "nouveaux-concours.html": fx("nouveaux-concours.html"),
            BASE + "nouveaux-concours-26-10-2026.html": fx("nouveaux-concours-26-10-2026.html"),
            BASE + "concours/479875.html": fx("fiche-479875.html"),
        }
        self.calls: list[str] = []

    def get(self, url: str) -> str:
        self.calls.append(url)
        if url not in self.pages:
            raise FetchError(f"HTTP 404 sur {url}")
        return self.pages[url]


@pytest.fixture()
def db(tmp_path) -> str:
    path = str(tmp_path / "concours.db")
    conn = sqlite3.connect(path)
    conn.executescript((ROOT / "shared" / "schema.sql").read_text(encoding="utf-8"))
    conn.commit()
    conn.close()
    return path


def rows(db_path: str) -> list[sqlite3.Row]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute("SELECT * FROM contests ORDER BY source_id").fetchall()
    finally:
        conn.close()


# --------------------------------------------------------------------- parseur
def test_parse_listing_fields():
    contests, errors = parse_listing(fx("nouveaux-concours.html"), BASE, TODAY)
    by_id = {c["source_id"]: c for c in contests}
    assert set(by_id) == {"479875", "480194", "479941", "480300", "480310", "480320"}
    r6 = by_id["479875"]
    assert r6["organizer"] == "Rainbow Six Siege"
    assert r6["source_url"] == BASE + "concours/479875.html"
    assert r6["ends_at"] == "2026-11-03"
    assert r6["added_at"] == "2026-10-27"
    assert r6["mechanic"] == "tirage_au_sort"
    assert r6["rating"] == 4.0
    assert "PC gamer" in r6["prize"]
    assert r6["requires_purchase"] == 0
    assert r6["answer"] is None
    assert r6["title"].startswith("Rainbow Six Siege")
    # le bloc cassé est signalé, pas fatal
    assert any("999999" in e for e in errors)


def test_parse_listing_mechanics_frequency_answers_purchase():
    contests, _ = parse_listing(fx("nouveaux-concours.html"), BASE, TODAY)
    by_id = {c["source_id"]: c for c in contests}
    assert by_id["480194"]["frequency"] == "quotidien"
    assert by_id["480194"]["requires_purchase"] == 0  # « Sans obligation d'achat »
    assert by_id["480194"]["answer"] == "R1 : Black Friday"
    assert by_id["480300"]["mechanic"] == "test_produit"
    assert by_id["480310"]["mechanic"] == "instant_gagnant"
    assert by_id["480310"]["requires_purchase"] == 1
    assert by_id["480320"]["frequency"] == "hebdomadaire"
    assert by_id["480320"]["answer"].startswith("R1")


def test_ends_at_fallback_from_relative_text():
    html = """<div><h3><a href='/o.html'>Orga</a> <span>se termine dans 5 jours</span></h3>
    <h5>Cadeaux à gagner</h5><p>Un lot</p><h5>Principe du concours</h5><p>Tirage au sort</p>
    <a href="/concours/1.html">PARTICIPER</a></div>"""
    contests, errors = parse_listing(html, BASE, TODAY)
    assert not errors
    assert contests[0]["ends_at"] == "2026-11-01"


def test_parse_listing_garbage_never_raises():
    assert parse_listing("<html><body>rien</body></html>", BASE, TODAY)[0] == []
    contests, errors = parse_listing("", BASE, TODAY)
    assert contests == [] and errors


def test_parse_detail_external_link():
    d = parse_detail(fx("fiche-479875.html"), BASE)
    assert d["participate_url"] == "https://www.exemple-organisateur.fr/concours/r6?utm=jc"
    assert "requires_purchase" not in d


def test_detect_purchase_negation():
    assert not detect_purchase("Sans obligation d'achat, tirage au sort")
    assert not detect_purchase("Aucun achat n'est requis")
    assert detect_purchase("Achat obligatoire d'un produit")
    assert detect_purchase("Joignez votre ticket de caisse")


# --------------------------------------------------------------------- filtres
def test_filter_defaults_exclude_purchase():
    f = flt.Filters.from_dict(None)
    assert f.exclude_purchase is True and f.max_new_per_run == 200 and f.min_rating == 0
    assert flt.check({"requires_purchase": 1}, f) == "obligation_achat"
    assert flt.check({"requires_purchase": 0, "title": "x"}, f) is None


def test_filter_rules():
    base = {"title": "Un café", "prize": "Machine à Café", "mechanic": "tirage_au_sort", "frequency": "quotidien", "rating": 3.0}
    assert flt.check(base, flt.Filters.from_dict({"mechanics": ["instant_gagnant"]})) == "mecanique"
    assert flt.check(base, flt.Filters.from_dict({"frequencies": ["unique"]})) == "frequence"
    assert flt.check(base, flt.Filters.from_dict({"min_rating": 4})) == "note"
    assert flt.check(base, flt.Filters.from_dict({"keywords_include": ["voyage"]})) == "mot_cle_absent"
    assert flt.check(base, flt.Filters.from_dict({"keywords_include": ["cafe"]})) is None  # sans accents/casse
    assert flt.check(base, flt.Filters.from_dict({"keywords_exclude": ["CAFÉ"]})) == "mot_cle_exclu"
    assert flt.check({**base, "requires_purchase": 1}, flt.Filters.from_dict({"exclude_purchase": False})) is None


def test_filter_invalid_values_fall_back_to_safe_defaults():
    f = flt.Filters.from_dict({"exclude_purchase": "non", "min_rating": "abc", "max_new_per_run": None})
    assert f.exclude_purchase is True and f.min_rating == 0 and f.max_new_per_run == 200


def test_load_filters_from_settings_and_bad_json(db):
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO settings VALUES ('collector_filters', ?)", (json.dumps({"min_rating": 4}),))
    assert flt.load_filters(conn).min_rating == 4
    assert flt.load_filters(conn, {"min_rating": 1}).min_rating == 1  # surcharge
    conn.execute("UPDATE settings SET value='{pas du json' WHERE key='collector_filters'")
    assert flt.load_filters(conn).exclude_purchase is True
    conn.close()


# ------------------------------------------------------------------- run_collect
def test_run_collect_inserts_and_is_idempotent(db):
    fetcher = FakeFetcher()
    s1 = run_collect(db, max_days_back=2, fetcher=fetcher, today=TODAY, config={"fetch_details": True})
    # 6 de aujourd'hui + 479800 d'hier (479875 en doublon)
    assert s1["fetched"] == 7
    # rejetés : 480310 (achat) ; 480300 etc. acceptés
    assert s1["inserted"] == 6
    assert s1["filtered_out"] == 1
    assert any("999999" in e for e in s1["errors"])
    data = {r["source_id"]: r for r in rows(db)}
    assert "480310" not in data
    assert data["479875"]["participate_url"] == "https://www.exemple-organisateur.fr/concours/r6?utm=jc"
    assert data["479875"]["status"] == "new" and data["479875"]["source"] == "jeu-concours.biz"

    s2 = run_collect(db, max_days_back=2, fetcher=FakeFetcher(), today=TODAY)
    assert s2["inserted"] == 0 and s2["already_known"] == 6
    assert len(rows(db)) == 6


def test_run_collect_keeps_existing_user_data(db):
    run_collect(db, fetcher=FakeFetcher(), today=TODAY)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE contests SET status='played', notes='ok' WHERE source_id='479875'")
    conn.commit()
    conn.close()
    run_collect(db, fetcher=FakeFetcher(), today=TODAY)
    r = {x["source_id"]: x for x in rows(db)}["479875"]
    assert r["status"] == "played" and r["notes"] == "ok"


def test_run_collect_allow_purchase_and_max_new(db):
    s = run_collect(db, config={"filters": {"exclude_purchase": False, "max_new_per_run": 2}}, fetcher=FakeFetcher(), today=TODAY)
    assert s["inserted"] == 2
    ids = [r["source_id"] for r in rows(db)]
    assert ids == ["480310", "480320"]  # id décroissant : les plus récents d'abord


def test_run_collect_filters_from_settings(db):
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO settings VALUES ('collector_filters', ?)", (json.dumps({"mechanics": ["test_produit"]}),))
    conn.commit()
    conn.close()
    s = run_collect(db, fetcher=FakeFetcher(), today=TODAY)
    assert [r["source_id"] for r in rows(db)] == ["480300"]
    assert s["inserted"] == 1


def test_run_collect_skips_expired(db):
    s = run_collect(db, fetcher=FakeFetcher(), today=date(2026, 11, 2))  # 479941 (fin 28/10) expiré
    assert "479941" not in [r["source_id"] for r in rows(db)]
    assert s["filtered_out"] >= 1


def test_dry_run_writes_nothing(db):
    fetcher = FakeFetcher()
    s = run_collect(db, dry_run=True, fetcher=fetcher, today=TODAY)
    assert rows(db) == [] and s["inserted"] == 0 and s["would_insert"] == 5
    assert all("/concours/" not in u for u in fetcher.calls)  # pas de fiches en dry-run
    assert len(s["preview"]) == 5


def test_missing_table_reported_not_raised(tmp_path):
    path = str(tmp_path / "vide.db")
    sqlite3.connect(path).close()
    s = run_collect(path, fetcher=FakeFetcher(), today=TODAY)
    assert s["errors"] and s["inserted"] == 0


def test_detail_failure_not_blocking(db):
    pages = FakeFetcher().pages
    del pages[BASE + "concours/479875.html"]  # fiche en 404
    s = run_collect(db, fetcher=FakeFetcher(pages), today=TODAY, config={"fetch_details": True})
    assert s["inserted"] == 5
    assert any("fiche 479875" in e for e in s["errors"])


def test_blocked_on_listing_stops(db):
    class Blocked:
        calls = 0

        def get(self, url):
            Blocked.calls += 1
            raise CollectorBlocked("HTTP 429")

    s = run_collect(db, max_days_back=3, fetcher=Blocked(), today=TODAY)
    assert Blocked.calls == 1  # arrêt immédiat
    assert s["inserted"] == 0 and any("429" in e for e in s["errors"])


# ------------------------------------------------------------------- client HTTP
def make_client(handler, sleeps):
    clock = {"t": 0.0}
    return PoliteClient(
        BASE,
        transport=httpx.MockTransport(handler),
        sleep=lambda s: (sleeps.append(s), clock.__setitem__("t", clock["t"] + s)),
        clock=lambda: clock["t"],
    )


def ok_handler(request: httpx.Request) -> httpx.Response:
    assert "ConcoursTrackerBot" in request.headers["user-agent"]
    if request.url.path == "/robots.txt":
        return httpx.Response(200, text=fx("robots.txt"))
    return httpx.Response(200, text="<html>ok</html>")


def test_client_delay_and_robots():
    sleeps: list[float] = []
    c = make_client(ok_handler, sleeps)
    c.get(BASE + "nouveaux-concours.html")
    c.get(BASE + "concours/1.html")
    assert len(sleeps) == 2 and all(s >= 2.0 - 1e-9 for s in sleeps)  # robots->page, page->page
    with pytest.raises(CollectorBlocked):
        c.get(BASE + "admin/x.html")  # Disallow: /admin/
    with pytest.raises(FetchError):
        c.get("https://autre-site.example/x")


def test_client_min_delay_is_enforced():
    c = PoliteClient(BASE, delay=0.1, transport=httpx.MockTransport(ok_handler))
    assert c.delay >= 2.0


@pytest.mark.parametrize("status", [403, 429])
def test_client_stops_on_403_429(status):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="")
        return httpx.Response(status)

    c = make_client(handler, [])
    with pytest.raises(CollectorBlocked):
        c.get(BASE + "nouveaux-concours.html")


def test_client_robots_403_blocks_and_404_allows():
    c = make_client(lambda r: httpx.Response(403), [])
    with pytest.raises(CollectorBlocked):
        c.get(BASE + "nouveaux-concours.html")

    def h404(request):
        return httpx.Response(404) if request.url.path == "/robots.txt" else httpx.Response(200, text="ok")

    assert make_client(h404, []).get(BASE + "a.html") == "ok"

    c500 = make_client(lambda r: httpx.Response(503), [])
    with pytest.raises(CollectorBlocked):  # robots illisible : prudence
        c500.get(BASE + "a.html")


# --------------------------------------------------------------------------- CLI
def test_cli_dry_run(db, monkeypatch, capsys):
    import collector.__main__ as main_mod
    import collector.run as run_mod

    monkeypatch.setattr(run_mod, "PoliteClient", lambda *a, **k: _FakeClient())
    real = run_mod.run_collect
    monkeypatch.setattr(main_mod, "run_collect", lambda *a, **k: real(*a, today=TODAY, **k))
    code = cli_main(["--db", db, "--days", "1", "--dry-run"])
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["would_insert"] == 5  # 1 : bloc cassé signalé and rows(db) == []


class _FakeClient(FakeFetcher):
    def close(self):
        pass
