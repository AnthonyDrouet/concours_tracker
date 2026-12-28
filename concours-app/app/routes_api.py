"""Routes JSON /api/* (consommées par l'extension Chrome). Toutes exigent X-API-Key."""
from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse

from . import __version__, jobs, services
from .db import get_db, get_profile, update_profile
from .security import require_api_key

router = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)], tags=["api"])


def _bad_request(exc: services.ValidationError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


@router.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "version": __version__}


# --- profil ----------------------------------------------------------------
@router.get("/profile")
def read_profile(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, str]:
    return get_profile(conn)


@router.put("/profile")
def write_profile(values: dict[str, Any] = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict[str, str]:
    """Fusionne les clés reçues dans le profil (valeur vide = suppression)."""
    update_profile(conn, values)
    return get_profile(conn)


# --- concours --------------------------------------------------------------
@router.get("/contests")
def list_contests(
    response: Response,
    status: str | None = None,
    q: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    sort: str = "added_at",
    category: str | None = None,
    has_answer: bool = False,
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    """Liste de concours (tableau JSON). Total disponible dans l'en-tête X-Total-Count."""
    try:
        items, total = services.list_contests(conn, status=status, q=q, limit=limit, offset=offset, sort=sort,
                                              category=category, has_answer=has_answer)
    except services.ValidationError as exc:
        raise _bad_request(exc) from exc
    response.headers["X-Total-Count"] = str(total)
    return items


# NB : déclarée avant /contests/{contest_id} pour ne pas être capturée par le paramètre.
@router.get("/contests/lookup")
def lookup(url: str = Query(..., min_length=1), conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    found = services.lookup_by_url(conn, url)
    if found is None:
        raise HTTPException(status_code=404, detail="Aucun concours ne correspond à cette URL")
    return found


@router.get("/contests/{contest_id}")
def read_contest(contest_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    contest = services.get_contest(conn, contest_id)
    if contest is None:
        raise HTTPException(status_code=404, detail="Concours introuvable")
    return contest


@router.patch("/contests/{contest_id}")
def patch_contest(
    contest_id: int, changes: dict[str, Any] = Body(...), conn: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    """Champs modifiables : status, notes, answer, participate_url, next_play_at, categories (liste)."""
    try:
        contest = services.update_contest(conn, contest_id, changes)
    except services.ValidationError as exc:
        raise _bad_request(exc) from exc
    if contest is None:
        raise HTTPException(status_code=404, detail="Concours introuvable")
    return contest


@router.post("/contests/{contest_id}/played")
def played(contest_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    contest = services.mark_played(conn, contest_id)
    if contest is None:
        raise HTTPException(status_code=404, detail="Concours introuvable")
    return contest


@router.get("/stats")
def stats(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return services.get_stats(conn)


# --- tâches ----------------------------------------------------------------
@router.get("/jobs")
def list_jobs(limit: int = Query(20, ge=1, le=200), conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return {"runs": jobs.list_runs(conn, limit), "modules": jobs.module_status()}


@router.post("/jobs/{name}", status_code=202)
def trigger_job(name: str) -> JSONResponse:
    """Lancement manuel (asynchrone) : `collect` ou `gmail_sort`."""
    if name not in jobs.JOBS:
        raise HTTPException(status_code=404, detail="Tâche inconnue")
    if not jobs.start_async(name):
        return JSONResponse({"started": False, "job": name, "detail": "déjà en cours"}, status_code=409)
    return JSONResponse({"started": True, "job": name}, status_code=202)
