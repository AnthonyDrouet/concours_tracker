"""Logique métier : concours, calcul de la prochaine participation, statistiques."""
from __future__ import annotations

import calendar
import logging
import sqlite3
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from . import config

log = logging.getLogger(__name__)

STATUSES = ("new", "todo", "played", "waiting", "won", "lost", "ignored")
STATUS_LABELS = {
    "new": "Nouveau", "todo": "À jouer", "played": "Joué", "waiting": "En attente",
    "won": "Gagné", "lost": "Perdu", "ignored": "Ignoré",
}
SORTS = {
    # colonne -> (expression ORDER BY, valeurs NULL en dernier)
    "ends_at": "ends_at IS NULL, ends_at ASC",
    "next_play_at": "next_play_at IS NULL, next_play_at ASC",
    "added_at": "added_at DESC",
}
# Champs modifiables via PATCH
PATCHABLE = ("status", "notes", "answer", "participate_url", "next_play_at", "categories")

# Catégories (plusieurs possibles par concours). Les identifiants sont aussi produits par le collecteur.
CATEGORIES = {
    "tirage_au_sort": "Tirage au sort", "instant_gagnant": "Instant gagnant",
    "instagram": "Instagram", "facebook": "Facebook", "x_twitter": "X / Twitter",
    "tiktok": "TikTok", "youtube": "YouTube", "test_produit": "Test de produit",
    "creatif": "Créatif", "score": "Meilleur score", "calendrier_avent": "Calendrier de l'Avent",
    "mail": "Par e-mail",
}


def parse_categories(value: Any) -> list[str]:
    """',a,b,' | 'a,b' | ['a','b'] | None -> ['a','b'] (ordre du catalogue, inconnus ignorés)."""
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    wanted = {str(i).strip() for i in items if str(i).strip()}
    return [k for k in CATEGORIES if k in wanted]


def format_categories(slugs: list[str]) -> str:
    """Forme stockée : ',a,b,' ; une sélection vide s'écrit ',' (choix explicite, jamais ré-rempli par le collecteur)."""
    return "," + "".join(f"{k}," for k in slugs) if slugs else ","


class ValidationError(ValueError):
    """Valeur refusée (statut inconnu, URL non http(s), date invalide...)."""


# --- dates / fréquences ----------------------------------------------------
def add_months(d: date, months: int) -> date:
    """Ajoute des mois calendaires (jour ramené à la fin du mois si besoin)."""
    idx = d.month - 1 + months
    year, month = d.year + idx // 12, idx % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def compute_next_play(frequency: str | None, today: date, ends_at: str | None = None) -> str | None:
    """Prochaine date de participation (YYYY-MM-DD) ou None.

    quotidien -> demain ; hebdomadaire -> +7 jours ; mensuel -> +1 mois.
    Pas de prochaine participation pour « unique »/inconnu ni si elle dépasse la date de fin.
    """
    if frequency == "quotidien":
        nxt = today + timedelta(days=1)
    elif frequency == "hebdomadaire":
        nxt = today + timedelta(days=7)
    elif frequency == "mensuel":
        nxt = add_months(today, 1)
    else:
        return None
    if ends_at:
        try:
            if nxt > date.fromisoformat(ends_at[:10]):
                return None
        except ValueError:
            pass  # date de fin illisible : on ne bloque pas
    return nxt.isoformat()


# --- URL -------------------------------------------------------------------
def is_http_url(value: str | None) -> bool:
    if not value:
        return False
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def normalize_url(value: str | None) -> tuple[str, str] | None:
    """(domaine sans « www. », chemin sans « / » final) pour comparer deux URL."""
    if not value:
        return None
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return None
    return host, parts.path.rstrip("/") or "/"


# --- lecture ---------------------------------------------------------------
def row_to_contest(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["requires_purchase"] = bool(d.get("requires_purchase"))
    d["categories"] = parse_categories(d.get("categories"))
    return d


def get_contest(conn: sqlite3.Connection, contest_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM contests WHERE id = ?", (contest_id,)).fetchone()
    return row_to_contest(row) if row else None


def list_contests(
    conn: sqlite3.Connection, *, status: str | None = None, q: str | None = None,
    limit: int = 50, offset: int = 0, sort: str = "added_at",
    category: str | None = None, has_answer: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    """Liste filtrée/triée. `status` accepte plusieurs valeurs séparées par des virgules."""
    where, params = [], []
    if status:
        wanted = [s.strip() for s in status.split(",") if s.strip()]
        bad = [s for s in wanted if s not in STATUSES]
        if bad:
            raise ValidationError(f"Statut inconnu : {', '.join(bad)}")
        where.append(f"status IN ({','.join('?' * len(wanted))})")
        params += wanted
    if q and q.strip():
        like = f"%{q.strip()}%"
        where.append("(title LIKE ? OR organizer LIKE ? OR prize LIKE ?)")
        params += [like, like, like]
    if category:
        if category not in CATEGORIES:
            raise ValidationError(f"Catégorie inconnue : {category}")
        where.append("categories LIKE ?")
        params.append(f"%,{category},%")
    if has_answer:
        where.append("answer IS NOT NULL AND TRIM(answer) <> ''")
    if sort not in SORTS:
        raise ValidationError(f"Tri inconnu : {sort}")
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) FROM contests{clause}", params).fetchone()[0]
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    rows = conn.execute(
        f"SELECT * FROM contests{clause} ORDER BY {SORTS[sort]}, id DESC LIMIT ? OFFSET ?",
        [*params, limit, offset],
    ).fetchall()
    return [row_to_contest(r) for r in rows], total


def to_play_today(conn: sqlite3.Connection, today: date | None = None) -> list[dict[str, Any]]:
    """Concours à jouer aujourd'hui : « À jouer » + « Joué » dont la prochaine date est échue."""
    day = (today or config.today()).isoformat()
    rows = conn.execute(
        """SELECT * FROM contests
           WHERE (status = 'todo'
                  OR (status = 'played' AND next_play_at IS NOT NULL AND substr(next_play_at,1,10) <= ?))
             AND (ends_at IS NULL OR ends_at >= ?)
           ORDER BY ends_at IS NULL, ends_at ASC, id DESC""",
        (day, day),
    ).fetchall()
    return [row_to_contest(r) for r in rows]


def ending_soon(conn: sqlite3.Connection, hours: int = 48, today: date | None = None) -> list[dict[str, Any]]:
    """Concours encore actifs qui se terminent dans la fenêtre donnée (date de fin = jour entier)."""
    t = today or config.today()
    limit = (t + timedelta(days=hours // 24)).isoformat()
    rows = conn.execute(
        """SELECT * FROM contests
           WHERE ends_at IS NOT NULL AND ends_at >= ? AND ends_at <= ?
             AND status IN ('new','todo','played')
           ORDER BY ends_at ASC, id DESC""",
        (t.isoformat(), limit),
    ).fetchall()
    return [row_to_contest(r) for r in rows]


def get_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    by_status = {s: 0 for s in STATUSES}
    for row in conn.execute("SELECT status, COUNT(*) AS n FROM contests GROUP BY status"):
        by_status[row["status"]] = row["n"]
    return {
        "by_status": by_status,
        "total": sum(by_status.values()),
        "to_play_today": len(to_play_today(conn)),
        "ending_48h": len(ending_soon(conn, 48)),
    }


def lookup_by_url(conn: sqlite3.Connection, url: str) -> dict[str, Any] | None:
    """Concours dont participate_url ou source_url correspond (domaine + chemin)."""
    target = normalize_url(url)
    if target is None:
        return None
    host = target[0]
    rows = conn.execute(
        "SELECT * FROM contests WHERE participate_url LIKE ? OR source_url LIKE ? ORDER BY id DESC",
        (f"%{host}%", f"%{host}%"),
    ).fetchall()
    # participate_url prioritaire sur source_url
    for field in ("participate_url", "source_url"):
        for row in rows:
            if normalize_url(row[field]) == target:
                return row_to_contest(row)
    return None


# --- écriture --------------------------------------------------------------
def _validate_patch(changes: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, val in changes.items():
        if key not in PATCHABLE:
            raise ValidationError(f"Champ non modifiable : {key}")
        if key == "categories":
            items = val if isinstance(val, (list, tuple, set)) else str(val or "").split(",")
            bad = [str(i).strip() for i in items if str(i).strip() and str(i).strip() not in CATEGORIES]
            if bad:
                raise ValidationError(f"Catégorie inconnue : {', '.join(bad)}")
            clean[key] = format_categories(parse_categories(items))
            continue
        if isinstance(val, str):
            val = val.strip() or None
        if key == "status":
            if val not in STATUSES:
                raise ValidationError(f"Statut inconnu : {val}")
        elif key == "participate_url" and val is not None and not is_http_url(val):
            raise ValidationError("participate_url doit être une URL http(s)")
        elif key == "next_play_at" and val is not None:
            try:
                date.fromisoformat(str(val)[:10])
            except ValueError:
                raise ValidationError("next_play_at doit être une date ISO 8601") from None
        clean[key] = val
    return clean


def update_contest(conn: sqlite3.Connection, contest_id: int, changes: dict[str, Any]) -> dict[str, Any] | None:
    """Met à jour les champs autorisés ; None si le concours n'existe pas."""
    clean = _validate_patch(changes)
    if get_contest(conn, contest_id) is None:
        return None
    if clean:
        sets = ", ".join(f"{k} = ?" for k in clean)
        conn.execute(
            f"UPDATE contests SET {sets}, updated_at = datetime('now') WHERE id = ?",
            [*clean.values(), contest_id],
        )
        conn.commit()
    return get_contest(conn, contest_id)


def mark_played(conn: sqlite3.Connection, contest_id: int) -> dict[str, Any] | None:
    """Marque comme joué : last_played_at = maintenant, next_play_at selon la fréquence.

    Concours récurrent -> statut « played » (revient dans « à jouer » à l'échéance) ;
    sinon -> « waiting » (attente du résultat).
    """
    contest = get_contest(conn, contest_id)
    if contest is None:
        return None
    nxt = compute_next_play(contest.get("frequency"), config.today(), contest.get("ends_at"))
    conn.execute(
        """UPDATE contests SET status = ?, last_played_at = ?, next_play_at = ?,
                  updated_at = datetime('now') WHERE id = ?""",
        ("played" if nxt else "waiting", config.now().isoformat(timespec="seconds"), nxt, contest_id),
    )
    conn.commit()
    return get_contest(conn, contest_id)
