"""Pages web (Jinja2 + un peu de JS) : tableau de bord, concours, profil, réglages, journal."""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from . import __version__, config, jobs, scheduler as sched, services, security
from .db import PROFILE_KEYS, get_db, get_profile, get_setting, set_setting, update_profile
from .templating import FREQUENCIES, MECHANICS, NETWORKS, templates

log = logging.getLogger(__name__)

# Pages protégées par le cookie de session
router = APIRouter(dependencies=[Depends(security.require_ui_login)], include_in_schema=False)
# Pages publiques (connexion)
public = APIRouter(include_in_schema=False)

PAGE_SIZE = 50
ROW_ACTIONS = {"played", "todo", "ignored", "won", "lost", "new", "waiting", "notes", "categories"}


def render(request: Request, name: str, status_code: int = 200, **ctx: Any) -> HTMLResponse:
    ctx.update(version=__version__, page=ctx.get("page", ""))
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


# --- connexion -------------------------------------------------------------
@public.get("/login")
def login_form(request: Request):
    return render(request, "login.html", error=None, configured=bool(config.api_key()))


@public.post("/login")
def login(request: Request, key: str = Form("")):
    ip = request.client.host if request.client else "?"
    if security.login_blocked(ip):
        return render(request, "login.html", 429, error="Trop d'essais, réessayez dans quelques minutes.",
                      configured=True)
    if not security.key_matches(key.strip()):
        security.register_failure(ip)
        return render(request, "login.html", 401, error="Clé invalide.", configured=bool(config.api_key()))
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(security.COOKIE_NAME, security.session_token(), max_age=security.COOKIE_MAX_AGE,
                    httponly=True, samesite="strict")
    return resp


@public.post("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(security.COOKIE_NAME)
    return resp


# --- tableau de bord -------------------------------------------------------
@router.get("/")
def dashboard(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    return render(
        request, "dashboard.html", page="dashboard",
        stats=services.get_stats(conn),
        today_list=services.to_play_today(conn),
        ending=services.ending_soon(conn, 48),
        modules=jobs.module_status(),
    )


# --- concours --------------------------------------------------------------
@router.get("/contests")
def contests(
    request: Request, status: str = "", q: str = "", sort: str = "added_at",
    category: str = "", answer: int = 0,
    page: int = Query(1, ge=1), conn: sqlite3.Connection = Depends(get_db),
):
    if sort not in services.SORTS:
        sort = "added_at"
    if status and status not in services.STATUSES:
        status = ""
    if category and category not in services.CATEGORIES:
        category = ""
    items, total = services.list_contests(
        conn, status=status or None, q=q, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE, sort=sort,
        category=category or None, has_answer=bool(answer))
    pages = max(1, -(-total // PAGE_SIZE))
    return render(request, "contests.html", page="contests", items=items, total=total, status=status,
                  q=q, sort=sort, category=category, answer=int(bool(answer)), pg=page, pages=pages)


@router.post("/ui/contests/{contest_id}/action")
def contest_action(
    request: Request, contest_id: int, action: str = Form(...), notes: str = Form(""),
    categories: list[str] = Form(default=[]),
    conn: sqlite3.Connection = Depends(get_db),
):
    """Action rapide sur un concours. Appel fetch -> renvoie la carte HTML ; sinon redirection."""
    if action not in ROW_ACTIONS:
        raise HTTPException(status_code=422, detail="Action inconnue")
    if action == "played":
        contest = services.mark_played(conn, contest_id)
    elif action == "notes":
        contest = services.update_contest(conn, contest_id, {"notes": notes})
    elif action == "categories":
        try:
            contest = services.update_contest(conn, contest_id, {"categories": categories})
        except services.ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    else:
        contest = services.update_contest(conn, contest_id, {"status": action})
    if contest is None:
        raise HTTPException(status_code=404, detail="Concours introuvable")
    if request.headers.get("x-requested-with") == "fetch":
        # Statut et compteurs à jour : le script masque la carte si besoin et rafraîchit les tuiles sans recharger.
        stats = services.get_stats(conn)
        counters = {"to_play_today": stats["to_play_today"], "ending_48h": stats["ending_48h"]}
        counters.update({f"status:{k}": v for k, v in stats["by_status"].items()})
        return templates.TemplateResponse(
            request, "_contest.html", {"c": contest},
            headers={"X-Contest-Status": contest["status"], "X-Stats": json.dumps(counters)})
    return RedirectResponse(request.headers.get("referer") or "/contests", status_code=303)


# --- profil ----------------------------------------------------------------
@router.get("/profile")
def profile_form(request: Request, saved: int = 0, conn: sqlite3.Connection = Depends(get_db)):
    return render(request, "profile.html", page="profile", profile=get_profile(conn), keys=PROFILE_KEYS, saved=bool(saved))


@router.post("/profile")
async def profile_save(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    form = await request.form()
    update_profile(conn, {k: form.get(k, "") for k in PROFILE_KEYS})
    return RedirectResponse("/profile?saved=1", status_code=303)


# --- réglages --------------------------------------------------------------
def _split_keywords(text: str) -> list[str]:
    return [w.strip() for w in re.split(r"[,\n;]", text) if w.strip()]


def _settings_context(conn: sqlite3.Connection) -> dict[str, Any]:
    filters = get_setting(conn, "collector_filters", {}) or {}
    schedule = sched.read_schedule()
    return {
        "filters": filters,
        "mechanics_sel": filters.get("mechanics") or list(MECHANICS),
        "frequencies_sel": filters.get("frequencies") or list(FREQUENCIES),
        "networks_sel": [n for n in NETWORKS if n not in (filters.get("categories_exclude") or [])],
        "exclude_purchase": filters.get("exclude_purchase", True),
        "min_rating": filters.get("min_rating", 0),
        "max_new": filters.get("max_new_per_run", 200),
        "kw_include": ", ".join(filters.get("keywords_include") or []),
        "kw_exclude": ", ".join(filters.get("keywords_exclude") or []),
        "collect_time": schedule["collect_time"] or "01:30",
        "collect_cron": schedule["collect_cron"],
        "gmail_every": schedule["gmail_every_hours"],
        "gmail_token": (config.data_dir() / "gmail" / "token.json").is_file(),
        "gmail_credentials": (config.data_dir() / "gmail" / "credentials.json").is_file(),
    }


@router.get("/settings")
def settings_form(request: Request, saved: int = 0, conn: sqlite3.Connection = Depends(get_db)):
    return render(request, "settings.html", page="settings", saved=bool(saved), errors=[], **_settings_context(conn))


@router.post("/settings")
async def settings_save(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    form = await request.form()
    errors: list[str] = []
    filters = dict(get_setting(conn, "collector_filters", {}) or {})

    for key, allowed in (("mechanics", MECHANICS), ("frequencies", FREQUENCIES)):
        chosen = [v for v in form.getlist(key) if v in allowed]
        # Tout coché (ou rien) = pas de restriction : la clé est omise
        if chosen and len(chosen) < len(allowed):
            filters[key] = chosen
        else:
            filters.pop(key, None)
    # Réseaux sociaux : une case décochée = ce réseau n'est plus collecté
    excluded = [n for n in NETWORKS if n not in form.getlist("networks")]
    if excluded:
        filters["categories_exclude"] = excluded
    else:
        filters.pop("categories_exclude", None)
    filters["exclude_purchase"] = form.get("exclude_purchase") == "1"
    try:
        rating = float(str(form.get("min_rating", "0")).replace(",", ".") or 0)
        if not 0 <= rating <= 6:
            raise ValueError
        filters["min_rating"] = rating
    except ValueError:
        errors.append("La note minimale doit être comprise entre 0 et 6.")
    try:
        mx = int(form.get("max_new_per_run", "200") or 200)
        if not 1 <= mx <= 2000:
            raise ValueError
        filters["max_new_per_run"] = mx
    except ValueError:
        errors.append("Le maximum de nouveaux concours par passe doit être compris entre 1 et 2000.")
    filters["keywords_include"] = _split_keywords(str(form.get("keywords_include", "")))
    filters["keywords_exclude"] = _split_keywords(str(form.get("keywords_exclude", "")))

    collect_time = str(form.get("collect_time", "")).strip()
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", collect_time)
    if not m:
        errors.append("L'heure de passage doit être au format HH:MM.")
    try:
        every = int(form.get("gmail_every_hours", "2") or 2)
        if not 1 <= every <= 168:
            raise ValueError
    except ValueError:
        every = None
        errors.append("La période du tri Gmail doit être de 1 à 168 heures.")

    if errors:
        ctx = _settings_context(conn)
        ctx.update(
            mechanics_sel=form.getlist("mechanics"), frequencies_sel=form.getlist("frequencies"),
            networks_sel=form.getlist("networks"),
            exclude_purchase=filters["exclude_purchase"], kw_include=form.get("keywords_include", ""),
            kw_exclude=form.get("keywords_exclude", ""), collect_time=collect_time or ctx["collect_time"],
        )
        return render(request, "settings.html", 422, page="settings", saved=False, errors=errors, **ctx)

    set_setting(conn, "collector_filters", filters)
    set_setting(conn, "collect_time", f"{int(m[1]):02d}:{m[2]}")
    set_setting(conn, "gmail_every_hours", every)
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is not None:
        try:
            sched.configure(scheduler)
        except Exception:  # noqa: BLE001 - la sauvegarde reste valide, effet au prochain démarrage
            log.exception("Replanification impossible")
    return RedirectResponse("/settings?saved=1", status_code=303)


# --- journal ---------------------------------------------------------------
@router.get("/journal")
def journal(request: Request, started: str = "", conn: sqlite3.Connection = Depends(get_db)):
    runs = jobs.list_runs(conn, 50)
    emails = conn.execute(
        """SELECT e.*, c.title AS contest_title FROM emails e LEFT JOIN contests c ON c.id = e.contest_id
           WHERE e.suspicious = 1 ORDER BY e.id DESC LIMIT 50"""
    ).fetchall()
    suspicious = []
    for row in emails:
        d = dict(row)
        try:
            d["reasons"] = json.loads(d["suspicious_reasons"] or "[]")
        except ValueError:
            d["reasons"] = [d["suspicious_reasons"]]
        suspicious.append(d)
    return render(
        request, "journal.html", page="journal", runs=runs, suspicious=suspicious,
        modules=jobs.module_status(), job_labels=jobs.JOB_LABELS, started=started,
        running=any(r["state"] == "running" for r in runs),
        next_runs=sched.next_runs(getattr(request.app.state, "scheduler", None)),
    )


@router.post("/ui/jobs/{name}")
def launch_job(name: str):
    if name not in jobs.JOBS:
        raise HTTPException(status_code=404, detail="Tâche inconnue")
    jobs.start_async(name)
    return RedirectResponse(f"/journal?started={name}", status_code=303)


# --- fichiers Gmail (envoi depuis l'interface : pas besoin d'accéder au volume) -----------------------
GMAIL_MAX_BYTES = 64 * 1024


async def _read_json_upload(up: UploadFile | None) -> str | None:
    """Renvoie le contenu d'un fichier JSON envoyé (None si aucun fichier choisi), ou lève ValueError."""
    if up is None or not up.filename:
        return None
    raw = await up.read(GMAIL_MAX_BYTES + 1)
    if len(raw) > GMAIL_MAX_BYTES:
        raise ValueError(f"{up.filename} : fichier trop volumineux")
    try:
        text = raw.decode("utf-8")
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError(f"{up.filename} : ce n'est pas un fichier JSON valide")
    if not isinstance(data, dict):
        raise ValueError(f"{up.filename} : contenu inattendu")
    return text


@router.post("/settings/gmail")
async def settings_gmail(request: Request, token: UploadFile | None = File(None),
                         credentials: UploadFile | None = File(None),
                         conn: sqlite3.Connection = Depends(get_db)):
    errors: list[str] = []
    to_write: dict[str, str] = {}
    for field, up, must_have in (("token.json", token, "refresh_token"),
                                 ("credentials.json", credentials, None)):
        try:
            text = await _read_json_upload(up)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if text is None:
            continue
        data = json.loads(text)
        if must_have and must_have not in data:
            errors.append("token.json : jeton incomplet (refresh_token manquant). Relancez auth_setup.py.")
            continue
        if field == "credentials.json" and not ({"installed", "web"} & set(data)):
            errors.append("credentials.json : ce n'est pas un client OAuth Google.")
            continue
        to_write[field] = text
    if not to_write and not errors:
        errors.append("Aucun fichier choisi.")
    if errors:
        return render(request, "settings.html", 422, page="settings", saved=False, errors=errors,
                      **_settings_context(conn))
    from gmail_sorter import gmail_client  # import tardif : module facultatif
    for name, text in to_write.items():
        gmail_client.write_private(str(config.data_dir() / "gmail" / name), text)
    log.info("Fichiers Gmail mis à jour : %s", ", ".join(to_write))
    return RedirectResponse("/settings?saved=1", status_code=303)
