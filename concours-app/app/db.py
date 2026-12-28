"""Accès SQLite : connexions, initialisation du schéma, petits helpers réglages/profil."""
from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any, Iterator

from . import config

log = logging.getLogger(__name__)

# Clés standard du profil (cf. SPEC.md)
PROFILE_KEYS = [
    "civilite", "prenom", "nom", "email", "telephone", "adresse",
    "complement", "code_postal", "ville", "pays", "date_naissance",
]


def get_conn(db_path: str | None = None) -> sqlite3.Connection:
    """Ouvre une connexion (row_factory=Row, clés étrangères actives)."""
    path = db_path or config.db_path()
    # check_same_thread=False : FastAPI peut exécuter dépendance et route dans deux threads.
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(db_path: str | None = None) -> None:
    """Crée le dossier et exécute le schéma partagé (idempotent)."""
    path = db_path or config.db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sql = config.schema_path().read_text(encoding="utf-8")
    conn = get_conn(path)
    try:
        conn.executescript(sql)
        migrate(conn)
        conn.commit()
    finally:
        conn.close()


def migrate(conn: sqlite3.Connection) -> None:
    """Ajoute les colonnes apparues après la première version (bases existantes)."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(contests)")}
    if "categories" not in cols:
        conn.execute("ALTER TABLE contests ADD COLUMN categories TEXT")
        log.info("Migration : colonne contests.categories ajoutée")


def get_db() -> Iterator[sqlite3.Connection]:
    """Dépendance FastAPI : une connexion par requête."""
    conn = get_conn()
    try:
        yield conn
    finally:
        conn.close()


# --- réglages (JSON) -------------------------------------------------------
def get_setting(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value"])
    except (TypeError, ValueError):
        log.warning("Réglage %s illisible, valeur par défaut utilisée", key)
        return default


def set_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )
    conn.commit()


# --- profil ----------------------------------------------------------------
def get_profile(conn: sqlite3.Connection) -> dict[str, str]:
    """Profil complet : clés standard (vides si absentes) + clés personnalisées."""
    data = {k: "" for k in PROFILE_KEYS}
    for row in conn.execute("SELECT key, value FROM profile ORDER BY key"):
        data[row["key"]] = row["value"]
    return data


def update_profile(conn: sqlite3.Connection, values: dict[str, Any]) -> None:
    """Fusionne des valeurs dans le profil ; une valeur vide supprime la clé."""
    for key, val in values.items():
        key = str(key).strip()
        if not key or len(key) > 64:
            continue
        text = "" if val is None else str(val).strip()
        if text:
            conn.execute(
                "INSERT INTO profile(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, text),
            )
        else:
            conn.execute("DELETE FROM profile WHERE key = ?", (key,))
    conn.commit()
