"""Filtres configurables du collecteur.

Les filtres sont lus dans la table ``settings`` (clé ``collector_filters``, JSON).
Toute valeur absente ou invalide retombe sur une valeur par défaut sûre
(notamment : pas de concours avec obligation d'achat).
"""

from __future__ import annotations

import json
import logging
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

SETTINGS_KEY = "collector_filters"


def _norm(text: str | None) -> str:
    """Minuscule, sans accents, pour comparer des mots-clés."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        return []
    return [str(v).strip() for v in value if str(v).strip()]


@dataclass(frozen=True)
class Filters:
    """Filtres normalisés. Une liste vide signifie « pas de restriction »."""

    mechanics: list[str] = field(default_factory=list)
    exclude_purchase: bool = True
    min_rating: float = 0.0
    frequencies: list[str] = field(default_factory=list)
    keywords_include: list[str] = field(default_factory=list)
    keywords_exclude: list[str] = field(default_factory=list)
    categories_exclude: list[str] = field(default_factory=list)  # ex. ['facebook', 'x_twitter']
    max_new_per_run: int = 200

    @classmethod
    def from_dict(cls, raw: dict | None) -> "Filters":
        """Construit des filtres à partir d'un dict, en tolérant les valeurs invalides."""
        raw = raw or {}
        d = cls()

        def _num(key: str, default: float) -> float:
            try:
                return float(raw.get(key, default))
            except (TypeError, ValueError):
                log.warning("Filtre %s invalide (%r), valeur par défaut %s", key, raw.get(key), default)
                return default

        exclude_purchase = raw.get("exclude_purchase", d.exclude_purchase)
        if not isinstance(exclude_purchase, bool):
            log.warning("exclude_purchase invalide (%r), valeur par défaut True", exclude_purchase)
            exclude_purchase = True
        max_new = int(_num("max_new_per_run", d.max_new_per_run))
        return cls(
            mechanics=[_norm(m) for m in _str_list(raw.get("mechanics"))],
            exclude_purchase=exclude_purchase,
            min_rating=_num("min_rating", d.min_rating),
            frequencies=[_norm(f) for f in _str_list(raw.get("frequencies"))],
            keywords_include=[_norm(k) for k in _str_list(raw.get("keywords_include"))],
            keywords_exclude=[_norm(k) for k in _str_list(raw.get("keywords_exclude"))],
            categories_exclude=[_norm(c) for c in _str_list(raw.get("categories_exclude"))],
            max_new_per_run=max(0, max_new),
        )


def load_filters(conn: sqlite3.Connection, override: dict | None = None) -> Filters:
    """Lit ``settings.collector_filters`` puis applique ``override`` par-dessus."""
    raw: dict = {}
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (SETTINGS_KEY,)).fetchone()
        if row:
            parsed = json.loads(row[0])
            if isinstance(parsed, dict):
                raw = parsed
            else:
                log.warning("collector_filters n'est pas un objet JSON, valeurs par défaut utilisées")
    except sqlite3.Error as exc:
        log.warning("Lecture des filtres impossible (%s), valeurs par défaut utilisées", exc)
    except json.JSONDecodeError as exc:
        log.warning("collector_filters : JSON invalide (%s), valeurs par défaut utilisées", exc)
    if override:
        raw = {**raw, **override}
    return Filters.from_dict(raw)


def check(contest: dict, f: Filters) -> str | None:
    """Retourne la raison du rejet, ou ``None`` si le concours est accepté.

    Règles pour les valeurs inconnues : mécanique/fréquence inconnues ne sont pas
    rejetées ; une note absente vaut 0 (donc rejetée si ``min_rating`` > 0) ;
    l'obligation d'achat est détectée par le parseur (heuristique prudente).
    """
    if f.exclude_purchase and contest.get("requires_purchase"):
        return "obligation_achat"
    cats = contest.get("categories") or ""  # format « ,instagram,tirage_au_sort, »
    if f.categories_exclude and any(f",{c}," in cats for c in f.categories_exclude):
        return "categorie_exclue"
    mech = _norm(contest.get("mechanic"))
    if f.mechanics and mech and mech not in f.mechanics:
        return "mecanique"
    freq = _norm(contest.get("frequency"))
    if f.frequencies and freq and freq not in f.frequencies:
        return "frequence"
    if f.min_rating > 0 and (contest.get("rating") or 0.0) < f.min_rating:
        return "note"
    haystack = _norm(
        " ".join(str(contest.get(k) or "") for k in ("title", "organizer", "prize", "principle"))
    )
    if f.keywords_include and not any(k in haystack for k in f.keywords_include):
        return "mot_cle_absent"
    if any(k in haystack for k in f.keywords_exclude):
        return "mot_cle_exclu"
    return None
