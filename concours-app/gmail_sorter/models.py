"""Structures de données partagées par le module Gmail (aucune dépendance externe)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class MailMessage:
    """Un mail lu dans Gmail, réduit à ce dont les règles ont besoin."""

    gmail_id: str
    thread_id: str = ""
    sender: str = ""          # en-tête From brut : « Nom <adresse@domaine> »
    subject: str = ""
    body: str = ""            # corps en texte brut (HTML converti si besoin)
    headers: dict[str, str] = field(default_factory=dict)  # clés en minuscules
    received_at: str | None = None  # ISO 8601 UTC
    label_ids: list[str] = field(default_factory=list)

    def header(self, name: str) -> str:
        """Valeur d'un en-tête (insensible à la casse), chaîne vide si absent."""
        return self.headers.get(name.lower(), "")
