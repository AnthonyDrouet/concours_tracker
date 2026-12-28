"""Parseur sur la structure RÉELLE de jeu-concours.biz (relevée dans le navigateur le 28/12/2026) :
liens relatifs `concours/<id>.html`, <article class="bloc-concours">, pictos <ul class="picto-bulle">, pagination ?page=N."""
from datetime import date

from collector.parser import parse_listing, parse_next_page
from collector.run import run_collect
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def make_db(tmp_path) -> str:
    path = str(tmp_path / 'concours.db')
    conn = sqlite3.connect(path)
    conn.executescript((ROOT / 'shared' / 'schema.sql').read_text(encoding='utf-8'))
    conn.commit()
    conn.close()
    return path

BASE = "https://www.jeu-concours.biz/"

ARTICLE = """
<article class="bloc-concours " id="fiche-concours-{id}">
 <div class="accent-bar" id="accent-{id}"></div>
 <header class="fiche-concours" id="bandeau-{id}">
  <h3 class="concours-title"><span class="concours-nom"><a href="jeux-concours/x/" class="concours-title-link">{org}</a></span>
   <svg></svg><span class="texte-date-fin"> se termine </span>
   <span><strong><a href="concours-clos-le-{end}.html" class="concours-end-link">dans 6 jours</a></strong></span></h3>
  <div class="concours-head"><ul class="picto-bulle">{pictos}</ul></div>
 </header>
 <section class="collapse in concours-infos" id="concours-infos-{id}">
  <h5>Cadeaux à gagner</h5><div class="concours-cadeaux"><p>• {prize}</p></div>
  <div class="row"><div class="col-md-12"><h5>Principe du concours</h5>
   <div class="concours-principe"><p>{principle}</p></div></div>{answers}</div>
 </section>
 <nav class="bg-nav"><ul class="nav nav-tabs">
  <li><ul class="stars"><li class="active"></li></ul><span class="sr-only">Concours noté {stars} étoiles sur 5</span></li>
  <li><a href="concours/{id}.html" class="link-concours participate " title="Jouez au jeu-concours {org} n°{id}" target="_blank">Participer</a></li>
 </ul></nav>
 <footer class="concours-meta"><a href="2026/12/28/x.html" class="concours-id">jeu n°{id}</a> · ajouté le
  <a href="nouveaux-concours-28-12-2026.html" class="concours-date-ajout">28/12/2026</a></footer>
</article>"""


def reponses(text):
    return f'<div class="col-md-6"><h5>Réponses</h5><div class="concours-reponses"><p>{text}</p></div></div>'


def picto(label):
    return f'<li data-original-title="{label}"><svg></svg><span class="sr-only">{label}</span></li>'


def page(*articles, nxt=True):
    pager = '<ul class="pagination"><li><a href="/nouveaux-concours.html?page=2">SUIVANT</a></li></ul>' if nxt else ""
    return f"<html><body><div class='bloc-selection'>{''.join(articles)}</div>{pager}</body></html>"


A1 = ARTICLE.format(id=489553, org="Barebells", end="03-01-2027", stars=4, answers="",
                    pictos=picto("Tirage au sort") + picto("Concours sur Instagram"),
                    prize="1 lot composé d'un iPhone 18 Pro Max et de 8 boîtes de Barebells",
                    principle="Concours Instagram : suivez le compte + aimez la publication.")
A2 = ARTICLE.format(id=489554, org="Vitamin Well", end="03-01-2027", stars=5, answers="",
                    pictos=picto("Tirage au sort") + picto("Concours avec obligation d'achat"),
                    prize="1 panier de boissons", principle="Jouez avec votre ticket de caisse.")
A3 = ARTICLE.format(id=489555, org="Diverto", end="04-01-2027", stars=3, answers="",
                    pictos=picto("Instant gagnant"), prize="3 cartes cadeaux", principle="Tentez votre chance chaque jour.")


def test_categories_et_reponses():
    a = ARTICLE.format(id=489600, org="Decathlon", end="10-01-2027", stars=4, answers=reponses("R1 : Sherpa Fleece MH500"),
                       pictos=picto("Tirage au sort") + picto("Concours sur Instagram") + picto("Concours sur X (ex Twitter)")
                       + picto("Concours quotidien : vous pouvez jouer tous les jours !"),
                       prize="1 polaire", principle="Commentez en indiquant le nom du produit.")
    c = parse_listing(page(a), BASE, date(2026, 12, 28))[0][0]
    assert c["answer"] == "R1 : Sherpa Fleece MH500"
    assert c["categories"] == ",tirage_au_sort,instagram,x_twitter,"
    assert c["frequency"] == "quotidien"
    c2 = parse_listing(page(A3), BASE, date(2026, 12, 28))[0][0]
    assert c2["categories"] == ",instant_gagnant,"
    assert c2["answer"] is None


def test_parse_listing_structure_reelle():
    contests, errors = parse_listing(page(A1, A2, A3), BASE, date(2026, 12, 28))
    assert errors == []
    by_id = {c["source_id"]: c for c in contests}
    assert set(by_id) == {"489553", "489554", "489555"}
    c = by_id["489553"]
    assert c["organizer"] == "Barebells"
    assert c["mechanic"] == "tirage_au_sort"
    assert c["ends_at"] == "2027-01-03"
    assert c["rating"] == 4.0
    assert c["requires_purchase"] == 0
    assert c["source_url"] == "https://www.jeu-concours.biz/concours/489553.html"
    assert c["added_at"] == "2026-12-28"
    assert "iPhone 18 Pro Max" in c["prize"]
    assert by_id["489554"]["requires_purchase"] == 1          # picto « obligation d'achat »
    assert by_id["489555"]["mechanic"] == "instant_gagnant"


def test_page_suivante():
    html = page(A1)
    assert parse_next_page(html, BASE + "nouveaux-concours.html") == BASE + "nouveaux-concours.html?page=2"
    assert parse_next_page(page(A1, nxt=False), BASE + "nouveaux-concours.html") is None


class FakeSite:
    """Faux site : 2 pages pour aujourd'hui ; compte les requêtes (aucune fiche /concours/ ne doit être ouverte)."""
    def __init__(self):
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        if url.endswith("nouveaux-concours.html"):
            return page(A1, A2, nxt=True)
        if url.endswith("?page=2"):
            return page(A3, nxt=False)
        if url.endswith("/jeux-concours/"):
            return page(A1, A2, A3, nxt=False)
        raise AssertionError(f"URL inattendue : {url}")


def test_run_collect_suit_les_pages_et_n_ouvre_pas_les_fiches(tmp_path):
    db = make_db(tmp_path)
    site = FakeSite()
    stats = run_collect(db, max_days_back=1, fetcher=site, today=date(2026, 12, 28),
                        config={"filters": {"exclude_purchase": True}})
    assert stats["errors"] == []
    assert stats["pages"] == 3 and stats["fetched"] == 3   # 2 pages du jour + la liste des concours en cours
    assert stats["inserted"] == 2 and stats["filtered_out"] == 1     # l'obligation d'achat est écartée
    assert not any("/concours/" in u and "jeux-concours" not in u for u in site.urls)  # aucun faux « clic » organisateur


def test_reponse_publiee_apres_coup_et_categories_remplies(tmp_path):
    db = make_db(tmp_path)
    run_collect(db, fetcher=FakeSite(), today=date(2026, 12, 28), config={"refresh": False})
    conn = sqlite3.connect(db)
    conn.execute("UPDATE contests SET categories = NULL")
    conn.execute("UPDATE contests SET categories = ',' WHERE source_id = '489555'")      # choix explicite de l'utilisateur
    conn.execute("UPDATE contests SET answer = 'ma réponse' WHERE source_id = '489553'")  # saisie manuelle
    conn.commit()
    a1_rep = ARTICLE.format(id=489553, org="Barebells", end="03-01-2027", stars=4, answers=reponses("R1 : C"),
                            pictos=picto("Tirage au sort"), prize="x", principle="y")
    a3_rep = ARTICLE.format(id=489555, org="Diverto", end="04-01-2027", stars=3, answers=reponses("R1 : B"),
                            pictos=picto("Instant gagnant"), prize="x", principle="y")

    class Site(FakeSite):
        def get(self, url):
            if url.endswith("/jeux-concours/"):
                return page(a1_rep, a3_rep, nxt=False)
            return super().get(url)

    stats = run_collect(db, fetcher=Site(), today=date(2026, 12, 28))
    rows = {r[0]: r[1:] for r in conn.execute("SELECT source_id, answer, categories FROM contests")}
    assert rows["489553"] == ("ma réponse", ",tirage_au_sort,instagram,")        # réponse manuelle conservée, catégories remplies
    assert rows["489555"] == ("R1 : B", ",")                           # réponse ajoutée, catégories vides choisies conservées
    assert stats["answers_added"] == 1 and stats["categories_filled"] >= 1
