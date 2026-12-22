"""Orchestration : lecture des mails, classification, libellés Gmail, écriture SQLite,
rattachement au concours et mise à jour du statut.

Règles de sûreté :
  - jamais de suppression ni d'envoi, aucun lien n'est ouvert ;
  - idempotent : un mail déjà présent dans `emails.gmail_id` n'est plus retraité ;
  - `dry_run=True` : aucun libellé appliqué/créé ET aucune écriture en base (sinon les mails
    seraient marqués « traités » et jamais étiquetés lors du vrai passage).
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any

from .gmail_client import GmailClient, MailboxClient
from .models import MailMessage
from .rules import Classification, classify, normalize, parse_sender, registered_domain

log = logging.getLogger(__name__)

LABEL_BY_CATEGORY = {
    "confirmation": "Concours/Confirmation",
    "gagnant": "Concours/Gagnant",
    "newsletter": "Concours/Newsletter",
    "organisateur": "Concours/Organisateur",
    "indesirable": "Concours/Indésirable",
}
LABEL_SUSPECT = "Concours/Suspect"
ALL_LABELS = [*LABEL_BY_CATEGORY.values(), LABEL_SUSPECT]

DEFAULT_QUERY = "in:inbox"
MAX_SCANNED = 5000  # garde-fou : nombre maximal d'identifiants parcourus par passage

_STOP_WORDS = {"de", "du", "des", "la", "le", "les", "et", "and", "the", "d", "l"}
_LEGAL_WORDS = {"sas", "sarl", "sa", "sasu", "eurl", "france", "groupe", "group", "the", "le", "la", "les",
                "de", "du", "des", "et", "and", "jeu", "concours", "officiel", "official"}


# --------------------------------------------------------------------------- #
# Rattachement mail -> concours
# --------------------------------------------------------------------------- #
def _organizer_key(organizer: str | None) -> str:
    """Nom d'organisateur sans les mentions juridiques ou génériques en début/fin de nom
    (« Spa des Lumières SAS » -> « spa des lumieres »)."""
    words = re.findall(r"[a-z0-9]+", normalize(organizer or ""))
    while words and words[-1] in _LEGAL_WORDS:
        words.pop()
    while words and words[0] in _LEGAL_WORDS:
        words.pop(0)
    return " ".join(words) if words else normalize(organizer or "").strip()


def _phrase_in(phrase: str, haystack: str) -> bool:
    if not phrase:
        return False
    pattern = r"(?<![a-z0-9])" + re.escape(phrase).replace(r"\ ", r"\s+") + r"(?![a-z0-9])"
    return re.search(pattern, haystack) is not None


def _best_match(key: str, is_organizer: bool, sender: str, squashed_domain: str,
                subject: str, body: str) -> tuple[int, int] | None:
    """Meilleur indice (niveau, longueur) : 3 expéditeur/domaine, 2 objet, 1 corps."""
    # le domaine omet souvent les petits mots : « spa des lumières » -> spa-lumieres.fr
    variants = {re.sub(r"[^a-z0-9]", "", key),
                "".join(w for w in re.findall(r"[a-z0-9]+", key) if w not in _STOP_WORDS)}
    found: list[tuple[int, int]] = []
    domain_hit = is_organizer and any(len(v) >= 5 and v in squashed_domain for v in variants)
    if _phrase_in(key, sender) or domain_hit:
        found.append((3, len(key)))
    if _phrase_in(key, subject):
        found.append((2, len(key)))
    if _phrase_in(key, body):
        found.append((1, len(key)))
    return max(found) if found else None


def find_contest(mail: MailMessage, contests: list[dict[str, Any]]) -> int | None:
    """Identifiant du concours auquel le mail se rapporte, ou None si absent/ambigu.

    Indices (du plus fiable au moins fiable) : expéditeur (nom affiché ou domaine), objet, corps.
    En cas d'égalité entre plusieurs concours, on ne garde que ceux déjà joués ou en attente ;
    s'il en reste plusieurs, on ne rattache rien (mieux vaut ne pas marquer le mauvais concours « gagné »).
    """
    name, _addr, domain = parse_sender(mail.sender)
    sender_norm = normalize(name)
    squashed_domain = re.sub(r"[^a-z0-9]", "", normalize(registered_domain(domain)))
    subject_norm = normalize(mail.subject)
    body_norm = normalize((mail.body or "")[:3000])

    scored: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
    for contest in contests:
        org_key = _organizer_key(contest.get("organizer"))
        title_key = normalize(contest.get("title") or "").strip()
        org_best = _best_match(org_key, True, sender_norm, squashed_domain, subject_norm, body_norm) if len(org_key) >= 4 else None
        title_best = _best_match(title_key, False, sender_norm, squashed_domain, subject_norm, body_norm) if len(title_key) >= 8 else None
        if org_best or title_best:
            # un titre complet cité l'emporte sur un simple nom d'organisateur
            score = (1 if title_best else 0, *max(x for x in (org_best, title_best) if x))
            scored.append((score, contest))

    if not scored:
        return None
    top_score = max(s for s, _ in scored)
    top = [c for s, c in scored if s == top_score]
    if len(top) == 1:
        return int(top[0]["id"])
    active = [c for c in top if c.get("status") in ("played", "waiting")]
    return int(active[0]["id"]) if len(active) == 1 else None


# --------------------------------------------------------------------------- #
# Décisions (fonctions pures)
# --------------------------------------------------------------------------- #
def labels_for(cls: Classification) -> list[str]:
    """Libellés à appliquer. Un mail suspect reçoit « Suspect » ; un faux gagnant ne reçoit PAS
    le libellé « Gagnant » pour ne pas être confondu avec un vrai gain."""
    labels: list[str] = []
    if cls.category in LABEL_BY_CATEGORY and not (cls.suspicious and cls.category == "gagnant"):
        labels.append(LABEL_BY_CATEGORY[cls.category])
    if cls.suspicious:
        labels.append(LABEL_SUSPECT)
    return labels


def next_status(current: str, cls: Classification, contest_id: int | None) -> str | None:
    """Nouveau statut du concours, ou None si inchangé.

    - confirmation (non suspecte) : new/todo/played -> waiting ;
    - gagnant ET non suspect : -> won (sauf déjà won) ;
    - tout le reste (dont gagnant suspect) : jamais de changement de statut."""
    if contest_id is None or cls.suspicious:
        return None
    if cls.category == "gagnant" and current != "won":
        return "won"
    if cls.category == "confirmation" and current in ("new", "todo", "played"):
        return "waiting"
    return None


# --------------------------------------------------------------------------- #
# Passage principal
# --------------------------------------------------------------------------- #
def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def run_sort(
    db_path: str,
    data_dir: str,
    *,
    max_messages: int = 200,
    dry_run: bool = False,
    client: MailboxClient | None = None,
    query: str = DEFAULT_QUERY,
) -> dict[str, Any]:
    """Classe les mails non encore traités de la boîte dédiée.

    Retourne {"processed", "by_category", "suspicious", "linked", ...} ; clés additionnelles :
    "status_updates", "errors", "dry_run". Lève `GmailNotConfigured` si token.json est absent
    et `GmailAuthError` si le jeton est expiré (l'appelant journalise l'échec).
    `client` permet d'injecter un faux client (tests)."""
    if client is None:
        client = GmailClient.from_data_dir(data_dir)

    result: dict[str, Any] = {
        "processed": 0, "by_category": {}, "suspicious": 0, "linked": 0,
        "status_updates": 0, "errors": [], "dry_run": dry_run,
    }
    conn = _connect(db_path)
    try:
        contests = [dict(r) for r in conn.execute("SELECT id, title, organizer, status FROM contests")]
        label_ids: dict[str, str] = {} if dry_run else client.ensure_labels(ALL_LABELS)

        scanned = 0
        for gmail_id in client.list_message_ids(query):
            scanned += 1
            if result["processed"] >= max_messages or scanned > MAX_SCANNED:
                break
            if conn.execute("SELECT 1 FROM emails WHERE gmail_id = ?", (gmail_id,)).fetchone():
                continue  # déjà traité : idempotence
            try:
                _process_one(conn, client, gmail_id, contests, label_ids, dry_run, result)
            except Exception as exc:  # un mail défaillant ne bloque pas les autres
                log.exception("Échec sur le message %s", gmail_id)
                conn.rollback()
                result["errors"].append(f"{gmail_id}: {exc}")
    finally:
        conn.close()
    log.info("Tri Gmail terminé : %s", {k: v for k, v in result.items() if k != "errors"})
    return result


def _process_one(
    conn: sqlite3.Connection,
    client: MailboxClient,
    gmail_id: str,
    contests: list[dict[str, Any]],
    label_ids: dict[str, str],
    dry_run: bool,
    result: dict[str, Any],
) -> None:
    mail = client.get_message(gmail_id)
    cls = classify(mail)
    contest_id = None if cls.category == "indesirable" else find_contest(mail, contests)
    contest = next((c for c in contests if c["id"] == contest_id), None)
    new_status = next_status(contest["status"], cls, contest_id) if contest else None

    if not dry_run:
        # Libellés d'abord : si l'écriture en base échoue, le mail sera simplement retraité
        # (appliquer deux fois un libellé est sans effet).
        client.add_labels(gmail_id, [label_ids[name] for name in labels_for(cls)])
        conn.execute(
            """INSERT OR IGNORE INTO emails
               (gmail_id, thread_id, contest_id, category, suspicious, suspicious_reasons,
                sender, subject, received_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                mail.gmail_id, mail.thread_id, contest_id, cls.category, int(cls.suspicious),
                json.dumps(cls.reasons, ensure_ascii=False) if cls.suspicious else None,
                mail.sender, mail.subject, mail.received_at,
            ),
        )
        if contest and new_status:
            conn.execute(
                "UPDATE contests SET status = ?, updated_at = datetime('now') WHERE id = ?",
                (new_status, contest["id"]),
            )
        elif contest and cls.suspicious and cls.category == "gagnant":
            note = "Mail « gagnant » suspect reçu, non pris en compte : " + " ; ".join(cls.reasons)
            conn.execute(
                "UPDATE contests SET notes = CASE WHEN notes IS NULL OR notes = '' THEN ? ELSE notes || char(10) || ? END,"
                " updated_at = datetime('now') WHERE id = ?",
                (note, note, contest["id"]),
            )
        conn.commit()

    if contest and new_status:
        contest["status"] = new_status  # visible pour les mails suivants du même passage
        result["status_updates"] += 1
    result["processed"] += 1
    result["by_category"][cls.category] = result["by_category"].get(cls.category, 0) + 1
    result["suspicious"] += int(cls.suspicious)
    result["linked"] += int(contest_id is not None)
