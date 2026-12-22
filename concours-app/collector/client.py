"""Client HTTP poli : robots.txt, User-Agent explicite, pause >= 2 s, arrêt sur 403/429."""

from __future__ import annotations

import logging
import time
import urllib.robotparser
from typing import Callable
from urllib.parse import urljoin, urlparse

import httpx

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://www.jeu-concours.biz/"
DEFAULT_USER_AGENT = "ConcoursTrackerBot/1.0 (usage personnel, 1 passe/jour; collecteur local sur NAS)"
MIN_DELAY = 2.0
MAX_BYTES = 5_000_000


class CollectorBlocked(Exception):
    """Le site refuse l'accès (403/429, robots.txt, etc.) : le run doit s'arrêter immédiatement."""


class FetchError(Exception):
    """Erreur réseau ou HTTP non bloquante pour une page donnée."""


class PoliteClient:
    """Récupère des pages en respectant robots.txt et un délai minimal entre requêtes.

    ``transport`` et ``sleep``/``clock`` sont injectables pour les tests (aucun réseau).
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        user_agent: str = DEFAULT_USER_AGENT,
        delay: float = MIN_DELAY,
        timeout: float = 20.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.base_url = base_url if base_url.endswith("/") else base_url + "/"
        self.host = urlparse(self.base_url).netloc.lower()
        self.user_agent = user_agent
        self.delay = max(MIN_DELAY, float(delay))  # jamais en dessous de 2 s
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None
        self._robots: urllib.robotparser.RobotFileParser | None = None
        self.requests_made = 0
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml"},
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "PoliteClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- interne -----------------------------------------------------------------
    def _throttle(self) -> None:
        if self._last is not None:
            wait = self.delay - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()

    def _request(self, url: str) -> httpx.Response:
        self._throttle()
        self.requests_made += 1
        try:
            resp = self._client.get(url)
        except httpx.HTTPError as exc:
            raise FetchError(f"{url} : {exc}") from exc
        if resp.status_code in (403, 429):
            raise CollectorBlocked(f"HTTP {resp.status_code} sur {url} : arrêt du collecteur")
        return resp

    def _load_robots(self) -> urllib.robotparser.RobotFileParser:
        url = urljoin(self.base_url, "robots.txt")
        try:
            resp = self._request(url)
        except FetchError as exc:  # robots.txt injoignable : prudence, on ne collecte pas
            raise CollectorBlocked(f"robots.txt injoignable : {exc}") from exc
        rp = urllib.robotparser.RobotFileParser()
        if resp.status_code == 200:
            rp.parse(resp.text.splitlines())
        elif resp.status_code in (404, 410):
            log.info("robots.txt absent (%s) : tout est autorisé", resp.status_code)
            rp.parse([])
        else:
            # Prudence : robots.txt illisible (5xx, 401...) => on ne collecte pas.
            raise CollectorBlocked(f"robots.txt illisible (HTTP {resp.status_code}) : arrêt")
        return rp

    def allowed(self, url: str) -> bool:
        if self._robots is None:
            self._robots = self._load_robots()
        return self._robots.can_fetch(self.user_agent, url)

    # -- API publique ------------------------------------------------------------
    def get(self, url: str) -> str:
        """Retourne le HTML de ``url``.

        Lève CollectorBlocked (arrêt du run) ou FetchError (page ignorée).
        """
        if urlparse(url).netloc.lower() != self.host:
            raise FetchError(f"hôte non autorisé : {url}")
        if not self.allowed(url):
            raise CollectorBlocked(f"robots.txt interdit {url} : arrêt")
        for _ in range(3):  # redirections manuelles, même hôte uniquement
            resp = self._request(url)
            if resp.status_code in (301, 302, 303, 307, 308):
                url = urljoin(url, resp.headers.get("location", ""))
                if urlparse(url).netloc.lower() != self.host or not self.allowed(url):
                    raise FetchError(f"redirection refusée vers {url}")
                continue
            break
        else:
            raise FetchError("trop de redirections")
        if resp.status_code != 200:
            raise FetchError(f"HTTP {resp.status_code} sur {url}")
        if len(resp.content) > MAX_BYTES:
            raise FetchError(f"réponse trop volumineuse sur {url}")
        return resp.text
