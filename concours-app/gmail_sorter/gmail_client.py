"""Fine couche autour de l'API Gmail. Facile à remplacer par un faux client dans les tests.

Ce module n'expose volontairement QUE : lister, lire, créer/appliquer des libellés.
Aucune suppression, aucune mise à la corbeille, aucun envoi, et aucun lien n'est suivi.
Les bibliothèques Google sont importées à la demande : le reste du paquet (et les tests)
fonctionne sans elles.
"""
from __future__ import annotations

import base64
import logging
import os
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Iterator, Protocol

from .models import MailMessage

log = logging.getLogger(__name__)

# Portée minimale : lecture + libellés (jamais d'envoi, jamais de suppression par notre code).
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

MAX_BODY_CHARS = 30_000
HEADERS_KEPT = {
    "from", "to", "subject", "date", "reply-to", "return-path", "list-unsubscribe", "list-id",
    "precedence", "authentication-results", "x-mailer", "message-id",
}


class GmailNotConfigured(RuntimeError):
    """Pas de token.json : le module Gmail n'est pas encore configuré (tâche à ignorer)."""


class GmailAuthError(RuntimeError):
    """Jeton refusé ou expiré (typiquement après 7 jours en mode Test) : relancer auth_setup.py."""


class MailboxClient(Protocol):
    """Contrat minimal attendu par `sorter.run_sort` (un faux client le respecte en test)."""

    def list_message_ids(self, query: str = "", limit: int | None = None) -> Iterator[str]: ...
    def get_message(self, gmail_id: str) -> MailMessage: ...
    def ensure_labels(self, names: list[str]) -> dict[str, str]: ...
    def add_labels(self, gmail_id: str, label_ids: list[str]) -> None: ...


# --------------------------------------------------------------------------- #
# Fichiers de configuration
# --------------------------------------------------------------------------- #
def gmail_dir(data_dir: str) -> str:
    return os.path.join(data_dir, "gmail")


def token_path(data_dir: str) -> str:
    return os.path.join(gmail_dir(data_dir), "token.json")


def credentials_path(data_dir: str) -> str:
    return os.path.join(gmail_dir(data_dir), "credentials.json")


def is_configured(data_dir: str) -> bool:
    """Vrai si un token.json existe (l'ordonnanceur ignore la tâche sinon)."""
    return os.path.isfile(token_path(data_dir))


def write_private(path: str, content: str) -> None:
    """Écrit un fichier lisible par le seul propriétaire (jeton = secret)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(content)
    try:
        os.chmod(path, 0o600)
    except OSError:  # volume réseau / Windows : pas bloquant
        pass


# --------------------------------------------------------------------------- #
# Décodage des messages (fonctions pures, testées sans réseau)
# --------------------------------------------------------------------------- #
class _TextExtractor(HTMLParser):
    """HTML -> texte. Les URL des liens sont conservées entre crochets pour l'analyse,
    jamais ouvertes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "head"):
            self._skip += 1
        elif tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3"):
            self.parts.append("\n")
        elif tag == "a":
            href = dict(attrs).get("href")
            if href and href.lower().startswith(("http://", "https://")):
                self.parts.append(f" {href} ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # HTML cassé : on garde ce qui a été lu
        log.debug("HTML mal formé, extraction partielle")
    return "".join(parser.parts)


def _b64(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")


def _walk_parts(payload: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield payload
    for part in payload.get("parts") or []:
        yield from _walk_parts(part)


def extract_body(payload: dict[str, Any]) -> str:
    """Corps texte : text/plain si présent, sinon text/html converti."""
    plain: list[str] = []
    html: list[str] = []
    for part in _walk_parts(payload):
        data = (part.get("body") or {}).get("data")
        if not data:
            continue
        mime = part.get("mimeType", "")
        if mime == "text/plain":
            plain.append(_b64(data))
        elif mime == "text/html":
            html.append(_b64(data))
    text = "\n".join(plain) if plain else html_to_text("\n".join(html))
    return text[:MAX_BODY_CHARS]


def parse_message(raw: dict[str, Any]) -> MailMessage:
    """Convertit la réponse de `users.messages.get(format=full)` en `MailMessage`."""
    payload = raw.get("payload") or {}
    headers = {
        h["name"].lower(): h.get("value", "")
        for h in payload.get("headers", [])
        if h.get("name", "").lower() in HEADERS_KEPT
    }
    received = None
    if raw.get("internalDate"):
        try:
            received = datetime.fromtimestamp(int(raw["internalDate"]) / 1000, tz=timezone.utc).isoformat(timespec="seconds")
        except (ValueError, OSError):
            received = None
    return MailMessage(
        gmail_id=raw["id"],
        thread_id=raw.get("threadId", ""),
        sender=headers.get("from", ""),
        subject=headers.get("subject", ""),
        body=extract_body(payload),
        headers=headers,
        received_at=received,
        label_ids=list(raw.get("labelIds", [])),
    )


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #
class GmailClient:
    """Enveloppe de la ressource `service` de googleapiclient (injectable pour les tests)."""

    def __init__(self, service: Any) -> None:
        self._svc = service
        self._labels: dict[str, str] | None = None

    @classmethod
    def from_data_dir(cls, data_dir: str) -> "GmailClient":
        """Construit le client depuis DATA_DIR/gmail/token.json (rafraîchit le jeton si besoin)."""
        path = token_path(data_dir)
        if not os.path.isfile(path):
            raise GmailNotConfigured(f"Gmail non configuré : {path} introuvable (lancer auth_setup.py).")
        try:
            from google.auth.exceptions import RefreshError
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build
        except ImportError as exc:  # dépendances non installées
            raise GmailNotConfigured(f"Bibliothèques Google manquantes : {exc}") from exc

        creds = Credentials.from_authorized_user_file(path, SCOPES)
        if not creds.valid:
            if creds.refresh_token:
                try:
                    creds.refresh(Request())
                except RefreshError as exc:
                    raise GmailAuthError(
                        "Jeton Gmail refusé ou expiré (en mode Test il expire après 7 jours). "
                        "Relancer auth_setup.py sur le PC puis recopier token.json."
                    ) from exc
                write_private(path, creds.to_json())  # conserve le nouveau jeton d'accès
            else:
                raise GmailAuthError("token.json sans refresh_token : relancer auth_setup.py.")
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return cls(service)

    # -- lecture ------------------------------------------------------------
    def list_message_ids(self, query: str = "", limit: int | None = None) -> Iterator[str]:
        """Identifiants des messages, du plus récent au plus ancien, page après page."""
        token: str | None = None
        returned = 0
        while True:
            resp = self._svc.users().messages().list(
                userId="me", q=query or None, pageToken=token, maxResults=100
            ).execute()
            for item in resp.get("messages", []):
                yield item["id"]
                returned += 1
                if limit is not None and returned >= limit:
                    return
            token = resp.get("nextPageToken")
            if not token:
                return

    def get_message(self, gmail_id: str) -> MailMessage:
        raw = self._svc.users().messages().get(userId="me", id=gmail_id, format="full").execute()
        return parse_message(raw)

    # -- libellés -----------------------------------------------------------
    def _load_labels(self) -> dict[str, str]:
        resp = self._svc.users().labels().list(userId="me").execute()
        self._labels = {lab["name"]: lab["id"] for lab in resp.get("labels", [])}
        return self._labels

    def ensure_labels(self, names: list[str]) -> dict[str, str]:
        """Retourne {nom: id} en créant les libellés absents."""
        labels = self._labels if self._labels is not None else self._load_labels()
        for name in names:
            if name in labels:
                continue
            created = self._svc.users().labels().create(
                userId="me",
                body={"name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show"},
            ).execute()
            labels[name] = created["id"]
            log.info("Libellé Gmail créé : %s", name)
        return {name: labels[name] for name in names}

    def add_labels(self, gmail_id: str, label_ids: list[str]) -> None:
        """Ajoute des libellés au message (le message reste dans la boîte de réception)."""
        if not label_ids:
            return
        self._svc.users().messages().modify(
            userId="me", id=gmail_id, body={"addLabelIds": list(label_ids)}
        ).execute()
