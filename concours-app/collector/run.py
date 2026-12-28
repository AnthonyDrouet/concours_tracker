"""Orchestration du collecte : pages quotidiennes -> filtres -> insertion idempotente."""

from __future__ import annotations

import logging
import sqlite3
from datetime import date, datetime, timedelta
from typing import Protocol
from urllib.parse import urljoin

from . import filters as flt
from .client import DEFAULT_BASE_URL, DEFAULT_USER_AGENT, CollectorBlocked, FetchError, PoliteClient
from .parser import SOURCE, day_page_url, parse_detail, parse_listing, parse_next_page

log = logging.getLogger(__name__)

# Colonnes insérées (le reste est géré par les valeurs par défaut du schéma).
COLUMNS = [
    "source", "source_id", "source_url", "participate_url", "title", "organizer", "prize",
    "mechanic", "frequency", "categories", "rating", "requires_purchase", "ends_at", "added_at", "answer", "status",
]


class Fetcher(Protocol):
    def get(self, url: str) -> str: ...


def _connect(db_path: str, read_only: bool) -> sqlite3.Connection:
    uri = f"file:{db_path}?mode={'ro' if read_only else 'rw'}"
    conn = sqlite3.connect(uri, uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _ensure_columns(conn: sqlite3.Connection) -> None:
    """Base créée avant l'ajout des catégories : on ajoute la colonne (l'application le fait aussi au démarrage)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(contests)")}
    if cols and "categories" not in cols:
        conn.execute("ALTER TABLE contests ADD COLUMN categories TEXT")
        conn.commit()


def _refresh_known(conn: sqlite3.Connection, seen: dict[str, dict], known: set[str], stats: dict) -> None:
    """Pour les concours déjà en base : ajoute une réponse publiée après coup et remplit les catégories absentes.

    Ne remplace jamais une valeur existante (réponse ou catégories modifiées à la main)."""
    with conn:
        for cid, c in seen.items():
            if cid not in known:
                continue
            if c.get("answer"):
                cur = conn.execute(
                    "UPDATE contests SET answer = ?, updated_at = datetime('now') "
                    "WHERE source = ? AND source_id = ? AND (answer IS NULL OR TRIM(answer) = '')",
                    (c["answer"], SOURCE, cid))
                stats["answers_added"] += cur.rowcount
            if c.get("categories"):
                cur = conn.execute(
                    "UPDATE contests SET categories = ? WHERE source = ? AND source_id = ? AND categories IS NULL",
                    (c["categories"], SOURCE, cid))
                stats["categories_filled"] += cur.rowcount


def run_collect(
    db_path: str,
    *,
    max_days_back: int = 1,
    config: dict | None = None,
    dry_run: bool = False,
    fetcher: Fetcher | None = None,
    today: date | None = None,
) -> dict:
    """Récupère les nouveaux concours, filtre et insère (INSERT OR IGNORE sur (source, source_id)).

    ``max_days_back`` = nombre de pages quotidiennes lues : 1 = aujourd'hui seulement,
    2 = aujourd'hui + hier, etc. (le chevauchement est sans risque : insertion idempotente).

    ``config`` (optionnel) : ``filters`` (dict qui surcharge settings.collector_filters),
    ``base_url``, ``user_agent``, ``delay`` (>= 2 s), ``max_pages`` (pages lues par jour, défaut 15),
    ``refresh`` (défaut True : relit la liste des concours en cours pour compléter réponses et catégories des
    concours déjà connus) et ``refresh_max_pages`` (défaut 30),
    ``fetch_details`` (défaut False : ouvrir une fiche /concours/<id>.html compte comme un clic pour l'organisateur).
    ``fetcher`` / ``today`` : injectables pour les tests.
    En ``dry_run`` : aucune écriture, et les fiches individuelles ne sont pas téléchargées.

    Retourne {"fetched", "inserted", "filtered_out", "errors", ...}.
    """
    config = config or {}
    stats: dict = {"fetched": 0, "inserted": 0, "filtered_out": 0, "errors": [], "already_known": 0, "pages": 0,
                   "answers_added": 0, "categories_filled": 0}
    if dry_run:
        stats["preview"] = []
    today = today or datetime.now().date()
    base_url = config.get("base_url", DEFAULT_BASE_URL)
    days = max(1, int(max_days_back))

    try:
        conn = _connect(db_path, read_only=dry_run)
    except sqlite3.Error as exc:
        stats["errors"].append(f"base inaccessible ({db_path}) : {exc}")
        return stats

    own_client = None
    try:
        try:
            known = {r[0] for r in conn.execute("SELECT source_id FROM contests WHERE source = ?", (SOURCE,))}
        except sqlite3.Error as exc:
            stats["errors"].append(f"table contests absente ? (init_db non exécuté) : {exc}")
            return stats
        if not dry_run:
            _ensure_columns(conn)
        f = flt.load_filters(conn, config.get("filters"))

        if fetcher is None:
            fetcher = own_client = PoliteClient(
                base_url,
                user_agent=config.get("user_agent", DEFAULT_USER_AGENT),
                delay=config.get("delay", 2.0),
            )

        # 1. Pages quotidiennes
        found: dict[str, dict] = {}
        blocked = False
        for offset in range(days):
            day = today - timedelta(days=offset)
            url = day_page_url(base_url, day, today)
            seen_pages: set[str] = set()
            max_pages = max(1, int(config.get("max_pages", 15)))
            while url and url not in seen_pages and len(seen_pages) < max_pages:
                seen_pages.add(url)
                try:
                    html = fetcher.get(url)
                except CollectorBlocked as exc:
                    stats["errors"].append(str(exc))
                    blocked = True
                    break
                except FetchError as exc:
                    stats["errors"].append(f"page {url} : {exc}")
                    break
                stats["pages"] += 1
                contests, errs = parse_listing(html, base_url, day)
                stats["errors"] += [f"{url} : {e}" for e in errs]
                for c in contests:
                    found.setdefault(c["source_id"], c)
                url = parse_next_page(html, url) if contests else None
            if blocked:
                break
        stats["fetched"] = len(found)

        # 1bis. Concours déjà connus : réponses publiées après coup + catégories (liste des concours en cours)
        seen_all = dict(found)
        if not dry_run and not blocked and config.get("refresh", True):
            url = urljoin(base_url, "jeux-concours/")
            visited: set[str] = set()
            limit_pages = max(1, int(config.get("refresh_max_pages", 30)))
            while url and url not in visited and len(visited) < limit_pages:
                visited.add(url)
                try:
                    html = fetcher.get(url)
                except CollectorBlocked as exc:
                    stats["errors"].append(str(exc))
                    blocked = True
                    break
                except FetchError as exc:
                    stats["errors"].append(f"page {url} : {exc}")
                    break
                stats["pages"] += 1
                contests, errs = parse_listing(html, base_url, today)
                stats["errors"] += [f"{url} : {e}" for e in errs]
                for c in contests:
                    prev = seen_all.setdefault(c["source_id"], c)
                    if prev is not c:  # déjà vu sur une page du jour : on complète ce qui manque
                        for key in ("answer", "categories"):
                            if not prev.get(key) and c.get(key):
                                prev[key] = c[key]
                url = parse_next_page(html, url) if contests else None
        if not dry_run:
            _refresh_known(conn, seen_all, known, stats)

        # 2. Filtrage + limite par run (les plus récents d'abord : id décroissant)
        candidates: list[dict] = []
        today_iso = today.isoformat()
        for cid in sorted(found, key=lambda x: int(x), reverse=True):
            c = found[cid]
            if cid in known:
                stats["already_known"] += 1
                continue
            if c.get("ends_at") and c["ends_at"] < today_iso:
                stats["filtered_out"] += 1
                continue
            if flt.check(c, f):
                stats["filtered_out"] += 1
                continue
            candidates.append(c)
        if len(candidates) > f.max_new_per_run:
            log.info("Limite max_new_per_run=%d atteinte (%d candidats)", f.max_new_per_run, len(candidates))
            candidates = candidates[: f.max_new_per_run]

        # 3. Fiches (lien de participation, achat) puis refiltrage, puis insertion
        to_insert: list[dict] = []
        for c in candidates:
            if not dry_run and not blocked and config.get("fetch_details", False):
                try:
                    detail = parse_detail(fetcher.get(c["source_url"]), base_url)
                    c.update({k: v for k, v in detail.items() if v})
                    if c.get("answer") is None and detail.get("answer"):
                        c["answer"] = detail["answer"]
                except CollectorBlocked as exc:
                    stats["errors"].append(str(exc))
                    blocked = True
                except FetchError as exc:
                    stats["errors"].append(f"fiche {c['source_id']} : {exc}")
                except Exception as exc:  # fiche illisible : jamais bloquant
                    stats["errors"].append(f"fiche {c['source_id']} illisible : {exc}")
            if flt.check(c, f):
                stats["filtered_out"] += 1
                continue
            to_insert.append(c)
            if dry_run:
                stats["preview"].append({k: c.get(k) for k in ("source_id", "title", "mechanic", "frequency", "categories", "rating", "requires_purchase", "ends_at")})

        if dry_run:
            stats["would_insert"] = len(to_insert)
            return stats

        placeholders = ", ".join("?" for _ in COLUMNS)
        sql = f"INSERT OR IGNORE INTO contests ({', '.join(COLUMNS)}) VALUES ({placeholders})"
        with conn:  # une transaction pour tout le lot
            for c in to_insert:
                row = {**c, "status": "new"}
                cur = conn.execute(sql, [row.get(k) for k in COLUMNS])
                stats["inserted"] += cur.rowcount
        return stats
    except sqlite3.Error as exc:
        stats["errors"].append(f"erreur base de données : {exc}")
        return stats
    finally:
        if own_client is not None:
            own_client.close()
        conn.close()
