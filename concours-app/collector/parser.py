"""Parseurs HTML de jeu-concours.biz (pages quotidiennes et fiches).

IMPORTANT : la structure a été reconstituée à partir de la page d'accueil
(organisateur en h3, lien « se termine dans N jours » vers concours-clos-le-JJ-MM-AAAA.html,
pictos, h5 « Cadeaux à gagner » / « Principe du concours » / « Réponses »,
bouton PARTICIPER, « jeu n°<id> » et « ajouté le JJ/MM/AAAA »). Les parseurs sont donc
volontairement tolérants : ils s'ancrent sur les textes et les URL plutôt que sur des classes CSS.
Une fiche illisible produit une erreur dans la liste retournée, jamais une exception.
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

log = logging.getLogger(__name__)

SOURCE = "jeu-concours.biz"
CONTEST_HREF = re.compile(r"(?:^|/)concours/(\d+)\.html")
CLOSE_HREF = re.compile(r"concours-clos-le-(\d{2})-(\d{2})-(\d{4})\.html")
ADDED_RE = re.compile(r"ajout[ée]+\s+le\s+(\d{2})/(\d{2})/(\d{4})", re.I)
GAME_NO_RE = re.compile(r"jeu\s*n[°o]\s*(\d+)", re.I)
RATING_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:/\s*\d+\s*)?[ée]toiles?", re.I)
IN_DAYS_RE = re.compile(r"se\s+termine\s+dans\s+(\d+)\s+jours?", re.I)

# Mots-clés de mécanique recherchés dans noms d'images / alt / title (pictos), par ordre de priorité.
PICTO_MECHANICS = [
    ("instant", "instant_gagnant"),
    ("gagnant", "instant_gagnant"),
    ("test", "test_produit"),
    ("cr[ée]atif", "creatif"),
    ("score", "score"),
    ("tas", "tirage_au_sort"),
    ("tirage", "tirage_au_sort"),
]
# Catégories (plusieurs possibles) lues dans les libellés des pictos du site ; l'ordre est celui de l'interface.
CATEGORY_PATTERNS = [
    ("tirage_au_sort", re.compile(r"tirage au sort")),
    ("instant_gagnant", re.compile(r"instant gagnant")),
    ("instagram", re.compile(r"instagram")),
    ("facebook", re.compile(r"facebook")),
    ("x_twitter", re.compile(r"twitter|concours sur x\b")),
    ("tiktok", re.compile(r"tiktok")),
    ("youtube", re.compile(r"youtube")),
    ("test_produit", re.compile(r"test de produit|tests? produit")),
    ("creatif", re.compile(r"cr[ée]atif")),
    ("score", re.compile(r"meilleurs? scores?|concours [àa] score")),
    ("calendrier_avent", re.compile(r"calendrier de l.avent")),
    ("mail", re.compile(r"par (?:e-?)?mail")),
]
# Fréquence déduite des pictos / textes.
FREQUENCY_PATTERNS = [
    (re.compile(r"quotidien|tous les jours|chaque jour|par jour|1 fois/jour|daily", re.I), "quotidien"),
    (re.compile(r"hebdo|chaque semaine|par semaine|toutes les semaines|weekly", re.I), "hebdomadaire"),
    (re.compile(r"mensuel|chaque mois|par mois|tous les mois|monthly", re.I), "mensuel"),
]
# Mécanique de repli déduite du texte « Principe du concours ».
TEXT_MECHANICS = [
    (re.compile(r"instant gagnant", re.I), "instant_gagnant"),
    (re.compile(r"test(?:er|ez)?\b.{0,30}produit|produits? (?:à|a) tester", re.I), "test_produit"),
    (re.compile(r"tirage au sort", re.I), "tirage_au_sort"),
    (re.compile(r"pronostic|\bscore\b|\bprono\b", re.I), "score"),
    (re.compile(r"meilleure? (?:photo|vid[ée]o|dessin|slogan|id[ée]e)|cr[ée]atif|dessin|slogan|concours photo", re.I), "creatif"),
    (re.compile(r"instagram|facebook|tiktok|twitter|retweet|youtube|snapchat|abonn", re.I), "reseau_social"),
    (re.compile(r"par (?:e-?)?mail|par courriel", re.I), "mail"),
]
# Obligation d'achat : formulations positives, après suppression des négations.
NO_PURCHASE_RE = re.compile(
    r"sans\s+(?:aucune?\s+)?(?:obligation\s+d['’]\s*)?achat|aucun\s+achat(?:\s+(?:n['’]est|requis|obligatoire|necessaire|nécessaire))?"
    r"|pas\s+d['’]\s*(?:obligation\s+d['’]\s*)?achat|achat\s+non\s+(?:requis|obligatoire)",
    re.I,
)
PURCHASE_RE = re.compile(
    r"obligation\s+d['’]\s*achat|achat\s+(?:obligatoire|requis|n[ée]cessaire)|avec\s+achat"
    r"|n[ée]cessite\s+(?:un\s+)?achat|pour\s+tout\s+achat|preuve\s+d['’]\s*achat|justificatif\s+d['’]\s*achat"
    r"|ticket\s+de\s+caisse|acheter\s+(?:un|une|le|la|les|des)\b|achetez\b",
    re.I,
)


def _clean(text: str | None) -> str:
    """Normalise les espaces (y compris insécables)."""
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()


def detect_purchase(text: str) -> bool:
    """Heuristique prudente : True si une obligation d'achat semble exigée."""
    stripped = NO_PURCHASE_RE.sub(" ", text or "")
    return bool(PURCHASE_RE.search(stripped))


def detect_categories(hints: str) -> str | None:
    """Catégories détectées dans les libellés de pictos, au format stocké ',a,b,' (None si aucune)."""
    low = (hints or "").casefold()
    found = [slug for slug, pattern in CATEGORY_PATTERNS if pattern.search(low)]
    return "," + "".join(f"{k}," for k in found) if found else None


def detect_frequency(*texts: str) -> str | None:
    for text in texts:
        for pattern, value in FREQUENCY_PATTERNS:
            if pattern.search(text or ""):
                return value
    return None


def day_page_url(base_url: str, day: date, today: date) -> str:
    """URL de la page des nouveautés d'un jour (page « courante » pour aujourd'hui)."""
    if day == today:
        return urljoin(base_url, "nouveaux-concours.html")
    return urljoin(base_url, f"nouveaux-concours-{day:%d-%m-%Y}.html")


def _section(block: Tag, heading_prefix: str) -> str:
    """Texte placé sous un h5 dont le libellé commence par ``heading_prefix``."""
    prefix = heading_prefix.casefold()
    for h in block.find_all(re.compile(r"^h[3-6]$")):
        if _clean(h.get_text()).casefold().startswith(prefix):
            parts: list[str] = []
            node = h
            # Les frères suivants, sinon ceux du parent (titre enveloppé dans un div).
            for _ in range(2):
                for sib in node.find_next_siblings():
                    if isinstance(sib, Tag) and re.match(r"^h[1-6]$", sib.name):
                        break
                    if isinstance(sib, Tag) and sib.find(re.compile(r"^h[3-6]$")):
                        break
                    if isinstance(sib, Tag) and sib.find("a", string=re.compile("participer", re.I)):
                        break
                    parts.append(_clean(sib.get_text(" ")))
                if parts:
                    break
                if node.parent is None or node.parent is block:
                    break
                node = node.parent
            return _clean(" ".join(p for p in parts if p))
    return ""


def _find_blocks(soup: BeautifulSoup) -> list[tuple[str, Tag]]:
    """Retourne [(id, bloc)] : le plus grand ancêtre d'un bouton PARTICIPER qui ne contient qu'un seul id."""
    anchors: list[tuple[str, Tag]] = []
    for a in soup.find_all("a", href=CONTEST_HREF):
        if re.search(r"participer", a.get_text(), re.I):
            anchors.append((CONTEST_HREF.search(a["href"]).group(1), a))

    def ids_in(tag: Tag) -> set[str]:
        return {
            CONTEST_HREF.search(x["href"]).group(1)
            for x in tag.find_all("a", href=CONTEST_HREF)
            if re.search(r"participer", x.get_text(), re.I)
        }

    blocks: dict[str, Tag] = {}
    for cid, a in anchors:
        block = a
        while block.parent is not None and block.parent.name not in ("body", "html", "[document]"):
            if ids_in(block.parent) - {cid}:
                break
            block = block.parent
        # Un bloc qui n'a pas de titre h3 : on remonte jusqu'à en trouver un (sans mélanger d'autres ids).
        while block.find("h3") is None and block.parent is not None and block.parent.name not in ("body", "html", "[document]"):
            if ids_in(block.parent) - {cid}:
                break
            block = block.parent
        blocks.setdefault(cid, block)
    return list(blocks.items())


def _parse_block(cid: str, block: Tag, base_url: str, page_date: date) -> dict:
    """Extrait un concours d'un bloc. Lève ValueError si l'essentiel manque."""
    text = _clean(block.get_text(" "))

    # Organisateur : premier lien du h3 qui n'est ni le compte à rebours ni un tag éditorial.
    organizer = ""
    h3 = block.find("h3")
    if h3 is not None:
        for a in h3.find_all("a"):
            if CLOSE_HREF.search(a.get("href", "")) or IN_DAYS_RE.search(a.get_text()):
                continue
            organizer = _clean(a.get_text())
            if organizer:
                break
        if not organizer:
            clone = _clean(h3.get_text(" "))
            clone = IN_DAYS_RE.sub("", clone)
            clone = re.sub(r"coup de c[oœ]eur de la r[ée]daction", "", clone, flags=re.I)
            organizer = _clean(clone)
    if not organizer:
        raise ValueError(f"jeu {cid} : organisateur introuvable")

    # Date de fin : lien concours-clos-le-..., sinon « se termine dans N jours ».
    ends_at = None
    m = CLOSE_HREF.search(str(block))
    if m:
        d, mo, y = (int(x) for x in m.groups())
        try:
            ends_at = date(y, mo, d).isoformat()
        except ValueError:
            log.warning("jeu %s : date de fin invalide %s", cid, m.group(0))
    if ends_at is None:
        m2 = IN_DAYS_RE.search(text)
        if m2:
            ends_at = (page_date + timedelta(days=int(m2.group(1)))).isoformat()
        elif re.search(r"se termine demain", text, re.I):
            ends_at = (page_date + timedelta(days=1)).isoformat()
        elif re.search(r"se termine aujourd", text, re.I):
            ends_at = page_date.isoformat()

    prize = _section(block, "Cadeaux")
    principle = _section(block, "Principe")
    answer = _section(block, "Réponse") or None
    if not prize:
        raise ValueError(f"jeu {cid} : section « Cadeaux à gagner » introuvable")

    # Pictos : libellés réels (« Tirage au sort », « Concours sur Instagram », « Concours avec obligation
    # d'achat »…) lus dans <ul class="picto-bulle"> ; en complément, src/alt/title des images éventuelles.
    picto_text = " ".join(
        _clean(li.get("data-original-title") or li.get("title") or li.get_text(" "))
        for li in block.select("ul.picto-bulle li")
    )
    hints = (picto_text + " " + " ".join(
        f"{img.get('src', '').rsplit('/', 1)[-1]} {img.get('alt', '')} {img.get('title', '')}"
        for img in block.find_all("img")
    )).casefold()
    mechanic = None
    for key, value in PICTO_MECHANICS:
        if re.search(rf"(?<![a-z]){key}", hints):
            mechanic = value
            break
    if mechanic is None:
        for pattern, value in TEXT_MECHANICS:
            if pattern.search(principle) or pattern.search(prize):
                mechanic = value
                break
    mechanic = mechanic or "autre"

    frequency = detect_frequency(hints, principle)

    # Note : « 4 étoiles » dans un alt/title/aria-label ou dans le texte.
    rating = None
    attrs = " ".join(
        " ".join(str(el.get(k, "")) for k in ("alt", "title", "aria-label")) for el in block.find_all(True)
    )
    mr = RATING_RE.search(attrs) or RATING_RE.search(text)
    if mr:
        rating = min(6.0, max(0.0, float(mr.group(1).replace(",", "."))))

    requires_purchase = (
        detect_purchase(f"{principle} {prize}")
        or detect_purchase(picto_text)
        or bool(re.search(r"achat", hints) and not re.search(r"sans[-_ ]?achat", hints) and not NO_PURCHASE_RE.search(hints))
    )

    # Date d'ajout.
    added = page_date.isoformat()
    ma = ADDED_RE.search(text)
    if ma:
        d, mo, y = (int(x) for x in ma.groups())
        try:
            added = date(y, mo, d).isoformat()
        except ValueError:
            pass

    # Vérification de cohérence avec « jeu n°<id> ».
    mg = GAME_NO_RE.search(text)
    if mg and mg.group(1) != cid:
        log.warning("jeu %s : numéro affiché %s différent de l'id du lien", cid, mg.group(1))

    first_prize = re.split(r"\s*[;•\n]\s*|\s+\+\s+", prize)[0]
    title = f"{organizer} – {first_prize}"[:140]

    return {
        "source": SOURCE,
        "source_id": cid,
        "source_url": urljoin(base_url, f"concours/{cid}.html"),
        "participate_url": None,  # complété par la fiche si disponible
        "title": title,
        "organizer": organizer,
        "prize": prize,
        "principle": principle,
        "mechanic": mechanic,
        "frequency": frequency,
        "categories": detect_categories(hints),
        "rating": rating,
        "requires_purchase": 1 if requires_purchase else 0,
        "ends_at": ends_at,
        "added_at": added,
        "answer": answer,
    }


def parse_listing(html: str, base_url: str, page_date: date) -> tuple[list[dict], list[str]]:
    """Parse une page quotidienne. Retourne (concours, erreurs). Ne lève jamais."""
    contests: list[dict] = []
    errors: list[str] = []
    try:
        soup = BeautifulSoup(html, "html.parser")
        blocks = _find_blocks(soup)
    except Exception as exc:  # parseur tolérant : on ne bloque jamais le run
        return [], [f"page illisible : {exc}"]
    if not blocks:
        errors.append("aucun bloc de concours trouvé (structure modifiée ?)")
    for cid, block in blocks:
        try:
            contests.append(_parse_block(cid, block, base_url, page_date))
        except Exception as exc:
            errors.append(f"jeu {cid} : {exc}")
    return contests, errors


def parse_next_page(html: str, page_url: str) -> str | None:
    """URL de la page suivante (lien « SUIVANT », ex. ``?page=2``) ou None s'il n'y en a plus."""
    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception:
        return None
    for a in soup.find_all("a", href=True):
        if _clean(a.get_text()).casefold() in ("suivant", "page suivante", "suivant »", "›", "»"):
            nxt = urljoin(page_url, a["href"].strip())
            if nxt != page_url:
                return nxt
    return None


def parse_detail(html: str, base_url: str) -> dict:
    """Extrait d'une fiche /concours/<id>.html : lien de participation externe, achat, fréquence.

    Retourne un dict (clés optionnelles : participate_url, requires_purchase, frequency, answer).
    """
    out: dict = {}
    soup = BeautifulSoup(html, "html.parser")
    site_host = urlparse(base_url).netloc.lower()
    for a in soup.find_all("a", href=True):
        if not re.search(r"participer", a.get_text(), re.I):
            continue
        href = urljoin(base_url, a["href"].strip())
        parsed = urlparse(href)
        if parsed.scheme not in ("http", "https"):
            continue
        # Lien vers l'organisateur : hôte externe (on ignore les liens vers la fiche elle-même).
        if parsed.netloc.lower() != site_host:
            out["participate_url"] = href
            break
    text = _clean(soup.get_text(" "))
    principle = _section(soup, "Principe")
    if principle and detect_purchase(principle):
        out["requires_purchase"] = 1
    freq = detect_frequency(principle)
    if freq:
        out["frequency"] = freq
    answer = _section(soup, "Réponse")
    if answer:
        out["answer"] = answer
    if "participate_url" not in out:
        log.debug("fiche sans lien de participation externe (%d caractères)", len(text))
    return out
