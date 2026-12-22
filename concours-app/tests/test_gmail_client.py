"""Tests de gmail_sorter.gmail_client : décodage et appels d'API simulés (aucun réseau)."""
import base64
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gmail_sorter import auth_setup, gmail_client, sorter
from gmail_sorter.gmail_client import GmailClient, extract_body, html_to_text, parse_message, write_private


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


RAW = {
    "id": "abc", "threadId": "th1", "labelIds": ["INBOX"], "internalDate": "1766224800000",
    "payload": {
        "mimeType": "multipart/alternative",
        "headers": [
            {"name": "From", "value": "Jeux <jeux@dupont.fr>"},
            {"name": "Subject", "value": "Félicitations"},
            {"name": "List-Unsubscribe", "value": "<mailto:u@dupont.fr>"},
            {"name": "X-Inutile", "value": "ignoré"},
        ],
        "parts": [
            {"mimeType": "text/plain", "body": {"data": b64("Bonjour, vous avez gagné é")}},
            {"mimeType": "text/html", "body": {"data": b64("<p>HTML ignoré</p>")}},
        ],
    },
}


def test_parse_message():
    m = parse_message(RAW)
    assert (m.gmail_id, m.thread_id, m.sender, m.subject) == ("abc", "th1", "Jeux <jeux@dupont.fr>", "Félicitations")
    assert m.body == "Bonjour, vous avez gagné é"
    assert m.header("List-Unsubscribe") and "x-inutile" not in m.headers
    assert m.received_at.startswith("2025-12-20")


def test_extract_body_html_garde_les_urls_sans_les_ouvrir():
    payload = {"mimeType": "text/html", "body": {"data": b64(
        "<html><head><style>p{}</style></head><body><p>Salut</p><a href='https://bit.ly/x'>cliquez</a><script>x()</script></body></html>")}}
    text = extract_body(payload)
    assert "Salut" in text and "https://bit.ly/x" in text and "x()" not in text and "p{}" not in text


def test_html_to_text_tolere_html_casse():
    assert "bonjour" in html_to_text("<div><b>bonjour").lower()


class _Call:
    def __init__(self, log, name, result):
        self.log, self.name, self.result = log, name, result

    def execute(self):
        return self.result


class FakeService:
    """Imite service.users().messages()/labels() et enregistre les appels."""

    def __init__(self):
        self.log = []
        self.pages = [{"messages": [{"id": "1"}, {"id": "2"}], "nextPageToken": "p2"}, {"messages": [{"id": "3"}]}]
        self.label_list = [{"name": "INBOX", "id": "INBOX"}, {"name": "Concours/Gagnant", "id": "Label_9"}]

    def users(self): return self
    def messages(self): return _Messages(self)
    def labels(self): return _Labels(self)


class _Messages:
    def __init__(self, s): self.s = s
    def list(self, **kw):
        self.s.log.append(("list", kw))
        return _Call(self.s.log, "list", self.s.pages[1 if kw.get("pageToken") else 0])
    def get(self, **kw):
        self.s.log.append(("get", kw)); return _Call(self.s.log, "get", RAW)
    def modify(self, **kw):
        self.s.log.append(("modify", kw)); return _Call(self.s.log, "modify", {})


class _Labels:
    def __init__(self, s): self.s = s
    def list(self, **kw): return _Call(self.s.log, "labels.list", {"labels": self.s.label_list})
    def create(self, **kw):
        self.s.log.append(("label_create", kw))
        return _Call(self.s.log, "create", {"id": "Label_new", "name": kw["body"]["name"]})


def test_list_pagination_et_limite():
    svc = FakeService()
    assert list(GmailClient(svc).list_message_ids("in:inbox")) == ["1", "2", "3"]
    assert list(GmailClient(FakeService()).list_message_ids(limit=2)) == ["1", "2"]


def test_get_message_demande_le_format_full():
    svc = FakeService()
    GmailClient(svc).get_message("abc")
    assert ("get", {"userId": "me", "id": "abc", "format": "full"}) in svc.log


def test_ensure_labels_cree_uniquement_les_absents():
    svc = FakeService()
    ids = GmailClient(svc).ensure_labels(["Concours/Gagnant", "Concours/Suspect"])
    assert ids == {"Concours/Gagnant": "Label_9", "Concours/Suspect": "Label_new"}
    assert [c for c in svc.log if c[0] == "label_create"][0][1]["body"]["name"] == "Concours/Suspect"
    assert len([c for c in svc.log if c[0] == "label_create"]) == 1


def test_add_labels_ajoute_seulement():
    svc = FakeService()
    c = GmailClient(svc)
    c.add_labels("abc", ["Label_9"])
    c.add_labels("abc", [])  # rien à faire : aucun appel
    mods = [x for x in svc.log if x[0] == "modify"]
    assert mods == [("modify", {"userId": "me", "id": "abc", "body": {"addLabelIds": ["Label_9"]}})]
    assert "removeLabelIds" not in mods[0][1]["body"]


def test_portee_minimale_et_aucune_operation_destructrice():
    assert gmail_client.SCOPES == ["https://www.googleapis.com/auth/gmail.modify"]
    code = "".join(inspect.getsource(m) for m in (gmail_client, sorter, auth_setup))
    # le code n'appelle jamais ces méthodes de l'API Gmail
    for interdit in (r"\.delete\(", r"\.trash\(", r"\.untrash\(", r"\.send\(", r"batchDelete", r"\.drafts\(", r"removeLabelIds"):
        assert not re.search(interdit, code), interdit


def test_write_private_permissions(tmp_path):
    p = tmp_path / "gmail" / "token.json"
    write_private(str(p), "{}")
    assert p.read_text() == "{}"
    if os.name == "posix":
        assert oct(p.stat().st_mode & 0o777) == "0o600"
