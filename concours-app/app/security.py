"""Authentification : clé API (en-tête) pour /api/*, cookie de session pour l'UI web."""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
from collections import defaultdict, deque

from fastapi import Header, HTTPException, Request

from . import config

log = logging.getLogger(__name__)

COOKIE_NAME = "ct_session"
COOKIE_MAX_AGE = 30 * 24 * 3600


class LoginRequired(Exception):
    """Levée quand une page UI est demandée sans session valide."""


def key_matches(provided: str | None) -> bool:
    expected = config.api_key()
    return bool(expected) and bool(provided) and hmac.compare_digest(provided.encode(), expected.encode())


def session_token() -> str:
    """Valeur du cookie : HMAC dérivé de la clé API (changer la clé invalide les sessions)."""
    return hmac.new(config.api_key().encode(), b"concours-tracker-ui-session-v1", hashlib.sha256).hexdigest()


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Dépendance des routes /api/*."""
    if not config.api_key():
        raise HTTPException(status_code=503, detail="API_KEY non configurée côté serveur")
    if not key_matches(x_api_key):
        raise HTTPException(status_code=401, detail="Clé API absente ou invalide")


def require_ui_login(request: Request) -> None:
    """Dépendance des pages UI : cookie de session valide, sinon redirection vers /login."""
    cookie = request.cookies.get(COOKIE_NAME)
    if config.api_key() and cookie and hmac.compare_digest(cookie, session_token()):
        return
    raise LoginRequired()


# --- limitation simple des essais de connexion (mémoire, par IP) ------------
_ATTEMPTS: dict[str, deque] = defaultdict(deque)
MAX_ATTEMPTS, WINDOW = 5, 300


def login_blocked(ip: str) -> bool:
    q = _ATTEMPTS[ip]
    now = time.monotonic()
    while q and now - q[0] > WINDOW:
        q.popleft()
    return len(q) >= MAX_ATTEMPTS


def register_failure(ip: str) -> None:
    _ATTEMPTS[ip].append(time.monotonic())
    log.warning("Échec de connexion UI depuis %s", ip)


def reset_attempts() -> None:
    _ATTEMPTS.clear()
