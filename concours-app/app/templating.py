"""Moteur Jinja2 et filtres d'affichage de l'UI."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from fastapi.templating import Jinja2Templates

from . import config, services

BASE_DIR = Path(__file__).resolve().parent

MECHANICS = {
    "tirage_au_sort": "Tirage au sort", "instant_gagnant": "Instant gagnant", "test_produit": "Test produit",
    "creatif": "Créatif", "score": "Score", "reseau_social": "Réseau social", "mail": "Par mail", "autre": "Autre",
}
FREQUENCIES = {"unique": "Unique", "quotidien": "Quotidien", "hebdomadaire": "Hebdomadaire", "mensuel": "Mensuel"}

# Réseaux sociaux proposés dans les filtres du collecteur (identifiants = catégories)
NETWORKS = ("instagram", "facebook", "x_twitter", "tiktok", "youtube")

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def fr_date(value: str | None) -> str:
    """2026-12-31 -> 31/12/2026 (vide si illisible)."""
    if not value:
        return ""
    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(value)


def fr_datetime(value: str | None) -> str:
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(str(value))
        return dt.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return str(value)


def safe_url(value: str | None) -> str:
    """Seules les URL http(s) sont rendues cliquables (jamais javascript:)."""
    return value.strip() if services.is_http_url(value) else "#"


def days_left(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return (date.fromisoformat(str(value)[:10]) - config.today()).days
    except ValueError:
        return None


templates.env.filters.update(
    fr_date=fr_date, fr_datetime=fr_datetime, safe_url=safe_url, days_left=days_left,
    mechanic_label=lambda v: MECHANICS.get(v, v or ""),
    frequency_label=lambda v: FREQUENCIES.get(v, v or ""),
)
templates.env.globals.update(
    STATUSES=services.STATUSES, STATUS_LABELS=services.STATUS_LABELS,
    MECHANICS=MECHANICS, FREQUENCIES=FREQUENCIES, CATEGORIES=services.CATEGORIES,
    NETWORKS=NETWORKS,
)
