"""Exécution des tâches (collecte, tri Gmail) avec journalisation dans `job_runs`.

Les modules `collector` et `gmail_sorter` sont écrits par d'autres agents : ils sont importés
paresseusement ; absents ou non configurés, la tâche est « ignorée » avec une raison visible.
"""
from __future__ import annotations

import importlib
import json
import logging
import threading
from pathlib import Path
from typing import Any, Callable

from . import config
from .db import get_conn

log = logging.getLogger(__name__)

JOBS = ("collect", "gmail_sort")
JOB_LABELS = {"collect": "Collecte des concours", "gmail_sort": "Tri de la boîte Gmail"}

# Un verrou par tâche : pas de chevauchement (planifié + manuel)
_LOCKS = {name: threading.Lock() for name in JOBS}


def gmail_token_path(data_dir: str | Path | None = None) -> Path:
    return Path(data_dir or config.data_dir()) / "gmail" / "token.json"


def gmail_configured(data_dir: str | Path | None = None) -> bool:
    return gmail_token_path(data_dir).is_file()


def _load(module: str, attr: str) -> Callable[..., Any]:
    """Import paresseux ; lève ImportError/AttributeError si indisponible."""
    return getattr(importlib.import_module(module), attr)


def module_status(data_dir: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """État de disponibilité de chaque tâche (pour l'UI)."""
    out: dict[str, dict[str, Any]] = {}
    try:
        _load("collector.run", "run_collect")
        out["collect"] = {"available": True, "reason": ""}
    except Exception as exc:  # noqa: BLE001 - module d'un autre agent, toute erreur = indisponible
        out["collect"] = {"available": False, "reason": f"module collecteur indisponible ({exc})"}
    if not gmail_configured(data_dir):
        out["gmail_sort"] = {"available": False, "reason": "Gmail non configuré (token.json absent de /data/gmail/)"}
    else:
        try:
            _load("gmail_sorter.sorter", "run_sort")
            out["gmail_sort"] = {"available": True, "reason": ""}
        except Exception as exc:  # noqa: BLE001
            out["gmail_sort"] = {"available": False, "reason": f"module Gmail indisponible ({exc})"}
    return out


def _execute(name: str, db_path: str, data_dir: str) -> tuple[int | None, dict[str, Any]]:
    """Lance la tâche ; retourne (ok, stats). ok=None => ignorée."""
    if name == "collect":
        try:
            run_collect = _load("collector.run", "run_collect")
        except Exception as exc:  # noqa: BLE001
            return None, {"status": "skipped", "reason": f"module collecteur indisponible ({exc})"}
        result = run_collect(db_path, max_days_back=1)
        result = dict(result or {})
        errors = result.get("errors") or []
        failed = bool(errors) and not result.get("fetched") and not result.get("inserted")
        result["status"] = "error" if failed else "ok"
        return (0 if failed else 1), result

    if name == "gmail_sort":
        if not gmail_configured(data_dir):
            return None, {"status": "skipped", "reason": "Gmail non configuré (token.json absent)"}
        try:
            run_sort = _load("gmail_sorter.sorter", "run_sort")
        except Exception as exc:  # noqa: BLE001
            return None, {"status": "skipped", "reason": f"module Gmail indisponible ({exc})"}
        result = dict(run_sort(db_path, data_dir) or {})
        result["status"] = "ok"
        return 1, result

    raise ValueError(f"Tâche inconnue : {name}")


def run_job(name: str, db_path: str | None = None, data_dir: str | None = None) -> dict[str, Any]:
    """Exécute une tâche en journalisant dans `job_runs`. Ne lève jamais d'exception."""
    if name not in _LOCKS:
        raise ValueError(f"Tâche inconnue : {name}")
    lock = _LOCKS[name]
    if not lock.acquire(blocking=False):
        log.info("Tâche %s déjà en cours, exécution ignorée", name)
        return {"status": "busy"}
    db_path = db_path or config.db_path()
    data_dir = str(data_dir or config.data_dir())
    conn = get_conn(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO job_runs(job, started_at) VALUES (?, ?)",
            (name, config.now().isoformat(timespec="seconds")),
        )
        run_id = cur.lastrowid
        conn.commit()
        try:
            ok, stats = _execute(name, db_path, data_dir)
        except Exception as exc:  # noqa: BLE001 - une tâche ne doit jamais faire tomber le process
            log.exception("Tâche %s en erreur", name)
            ok, stats = 0, {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
        conn.execute(
            "UPDATE job_runs SET finished_at = ?, ok = ?, stats = ? WHERE id = ?",
            (config.now().isoformat(timespec="seconds"), ok, json.dumps(stats, ensure_ascii=False, default=str), run_id),
        )
        conn.commit()
        log.info("Tâche %s terminée : %s", name, stats.get("status"))
        return stats
    finally:
        conn.close()
        lock.release()


def start_async(name: str, db_path: str | None = None, data_dir: str | None = None) -> bool:
    """Lance la tâche dans un thread. False si elle est déjà en cours."""
    if name not in _LOCKS:
        raise ValueError(f"Tâche inconnue : {name}")
    if _LOCKS[name].locked():
        return False
    threading.Thread(target=run_job, args=(name, db_path, data_dir), name=f"job-{name}", daemon=True).start()
    return True


def close_stale_runs(db_path: str | None = None) -> int:
    """Au démarrage : les exécutions jamais terminées (arrêt brutal) sont marquées en erreur."""
    conn = get_conn(db_path)
    try:
        cur = conn.execute(
            "UPDATE job_runs SET finished_at = ?, ok = 0, stats = ? WHERE finished_at IS NULL",
            (config.now().isoformat(timespec="seconds"),
             json.dumps({"status": "error", "error": "interrompue (redémarrage du serveur)"})),
        )
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def list_runs(conn, limit: int = 50) -> list[dict[str, Any]]:
    """Derniers job_runs, `stats` décodé et `state` (running|ok|error|skipped) calculé."""
    out = []
    for row in conn.execute("SELECT * FROM job_runs ORDER BY id DESC LIMIT ?", (limit,)):
        d = dict(row)
        try:
            d["stats"] = json.loads(d["stats"]) if d.get("stats") else {}
        except ValueError:
            d["stats"] = {}
        if d["finished_at"] is None:
            d["state"] = "running"
        else:
            d["state"] = d["stats"].get("status") or ("ok" if d["ok"] else "error")
        out.append(d)
    return out
