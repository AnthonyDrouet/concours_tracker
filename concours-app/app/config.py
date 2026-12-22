"""Configuration lue dans l'environnement (relue à chaque appel : pratique pour les tests)."""
from __future__ import annotations

import logging
import os
import secrets
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

log = logging.getLogger(__name__)

# Racine du projet (dossier contenant app/, shared/, ...)
ROOT_DIR = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """Dossier de données (volume Docker `/data`)."""
    return Path(os.environ.get("DATA_DIR", "/data"))


def db_path() -> str:
    """Chemin de la base SQLite."""
    return os.environ.get("DB_PATH") or str(data_dir() / "concours.db")


def schema_path() -> Path:
    """Chemin du schéma SQL partagé."""
    return Path(os.environ.get("SCHEMA_PATH") or ROOT_DIR / "shared" / "schema.sql")


def api_key() -> str:
    """Clé API attendue dans `X-API-Key`.

    Priorité : variable d'environnement `API_KEY`. Si elle est absente ou vide, une clé est générée au
    premier démarrage et conservée dans `DATA_DIR/api_key` (pas besoin de fichier .env). `API_KEY_AUTO=0`
    désactive cette génération (alors, sans variable, l'accès est refusé).
    """
    key = os.environ.get("API_KEY", "").strip()
    if key:
        return key
    if os.environ.get("API_KEY_AUTO", "1") in ("0", "false", "False", ""):
        return ""
    return _auto_key()


def _auto_key() -> str:
    """Lit (ou crée une seule fois) la clé API stockée dans le volume de données."""
    path = data_dir() / "api_key"
    try:
        if path.is_file() and (existing := path.read_text(encoding="utf-8").strip()):
            return existing
        path.parent.mkdir(parents=True, exist_ok=True)
        key = secrets.token_urlsafe(32)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:  # un autre process vient de la créer
            return path.read_text(encoding="utf-8").strip()
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(key + "\n")
        log.warning("Clé API générée au premier démarrage (aussi dans %s) : %s", path, key)
        return key
    except OSError as exc:
        log.error("Impossible de lire/créer la clé API dans %s : %s", path, exc)
        return ""


def get_tz() -> ZoneInfo:
    """Fuseau horaire de l'application (variable `TZ`, défaut Europe/Paris)."""
    name = os.environ.get("TZ", "Europe/Paris") or "Europe/Paris"
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        log.warning("Fuseau horaire %r inconnu, repli sur UTC", name)
        return ZoneInfo("UTC")


def now() -> datetime:
    """Date/heure courante, avec fuseau."""
    return datetime.now(get_tz())


def today() -> date:
    """Date du jour dans le fuseau de l'application."""
    return now().date()


def scheduler_enabled() -> bool:
    return os.environ.get("SCHEDULER_ENABLED", "1") not in ("0", "false", "False", "")


def default_collect_cron() -> str:
    """Expression cron (5 champs) du collecteur, défaut 01:30."""
    return os.environ.get("COLLECT_CRON", "30 1 * * *").strip() or "30 1 * * *"


def default_gmail_every_hours() -> int:
    """Période (en heures) du tri Gmail, défaut 2."""
    try:
        return max(1, int(os.environ.get("GMAIL_SORT_EVERY_HOURS", "2")))
    except ValueError:
        return 2
