"""Tests de gmail_sorter.sorter avec un faux client Gmail et une base SQLite temporaire (sans réseau)."""
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pytest

from gmail_sorter import gmail_client, sorter
from gmail_sorter.gmail_client import GmailNotConfigured
from gmail_sorter.models import MailMessage
from gmail_sorter.rules import classify
from gmail_sorter.sorter import ALL_LABELS, find_contest, labels_for, next_status, run_sort


class FakeGmail:
    """Faux client : ne sait que lister, lire, créer et appliquer des libellés.
    Toute tentative de suppression/envoi lèverait AttributeError."""

    def __init__(self, mails):
        self.mails = {m.gmail_id: m for m in mails}
        self.labels = {}
        self.applied = {}  # gmail_id -> [noms de libellés]
        self.created = []
        self.get_calls = 0

    def list_message_ids(self, query="", limit=None):
        yield from list(self.mails)

    def get_message(self, gmail_id):
        self.get_calls += 1
        return self.mails[gmail_id]

    def ensure_labels(self, names):
        for n in names:
            if n not in self.labels:
                self.labels[n] = f"L{len(self.labels) + 1}"
                self.created.append(n)
        return {n: self.labels[n] for n in names}

    def add_labels(self, gmail_id, label_ids):
        inverse = {v: k for k, v in self.labels.items()}
        self.applied.setdefault(gmail_id, []).extend(inverse[i] for i in label_ids)


def msg(gid, sender, subject, body, **headers):
    return MailMessage(gmail_id=gid, thread_id="t" + gid, sender=sender, subject=subject, body=body,
                       headers={k.lower().replace("_", "-"): v for k, v in headers.items()},
                       received_at="2026-12-20T10:00:00+00:00")


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "concours.db")
    conn = sqlite3.connect(path)
    with open(os.path.join(ROOT, "shared", "schema.sql"), encoding="utf-8") as fh:
        conn.executescript(fh.read())
    conn.executemany(
        "INSERT INTO contests (id, source, source_id, source_url, title, organizer, status, added_at) VALUES (?,?,?,?,?,?,?,?)",
        [
            (1, "s", "1", "http://x/1", "Gagnez un panier garni", "Fromagerie Dupont", "played", "2026-12-01"),
            (2, "s", "2", "http://x/2", "Gagnez un séjour au spa", "Spa des Lumières SAS", "todo", "2026-12-01"),
            (3, "s", "3", "http://x/3", "Concours photo été", "Radio Pomme", "new", "2026-12-01"),
        ],
    )
    conn.commit()
    conn.close()
    return path


def rows(db, sql, args=()):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


CONFIRMATION = msg("m1", "Fromagerie Dupont <jeux@fromagerie-dupont.fr>", "Participation enregistrée",
                   "Merci d'avoir participé. Votre participation a bien été enregistrée. Bonne chance !")
VRAI_GAGNANT = msg("m2", "Spa des Lumières <contact@spa-lumieres.fr>", "Félicitations, vous avez gagné",
                   "Félicitations ! Vous avez gagné un séjour. Répondez avec votre adresse postale. https://www.spa-lumieres.fr/reglement")
FAUX_GAGNANT = msg("m3", "Radio Pomme <gagnant@radio-pomme-jeux.top>", "URGENT vous avez gagné",
                   "Vous avez gagné ! Réglez 3,50 € de frais de port sous 24h : https://bit.ly/abc")
NEWSLETTER = msg("m4", "Concours Malin <news@concours-malin.fr>", "Les jeux de la semaine",
                 "Voici les jeux. Se désinscrire ici.", List_Unsubscribe="<mailto:u@concours-malin.fr>")
AUTRE = msg("m5", "Maman <maman@orange.fr>", "Dimanche", "On mange à midi chez nous ?")


def test_run_sort_complet(db, tmp_path):
    fake = FakeGmail([CONFIRMATION, VRAI_GAGNANT, FAUX_GAGNANT, NEWSLETTER, AUTRE])
    res = run_sort(db, str(tmp_path), client=fake)

    assert res["processed"] == 5
    assert res["by_category"] == {"confirmation": 1, "gagnant": 2, "newsletter": 1, "autre": 1}
    assert res["suspicious"] == 1
    assert res["linked"] == 3 and res["errors"] == []

    # Libellés créés une fois, tous préfixés Concours/
    assert set(fake.created) == set(ALL_LABELS) and all(n.startswith("Concours/") for n in fake.created)
    assert fake.applied["m1"] == ["Concours/Confirmation"]
    assert fake.applied["m2"] == ["Concours/Gagnant"]
    assert fake.applied["m3"] == ["Concours/Suspect"]          # faux gagnant : pas de libellé « Gagnant »
    assert fake.applied["m4"] == ["Concours/Newsletter"]
    assert "m5" not in fake.applied or fake.applied["m5"] == []

    status = {r["id"]: r["status"] for r in rows(db, "SELECT id, status FROM contests")}
    assert status[1] == "waiting"   # confirmation d'un concours « played »
    assert status[2] == "won"       # vrai gagnant, non suspect
    assert status[3] == "new"       # faux gagnant : statut inchangé

    em = {r["gmail_id"]: r for r in rows(db, "SELECT * FROM emails")}
    assert em["m3"]["suspicious"] == 1 and em["m3"]["contest_id"] == 3
    reasons = json.loads(em["m3"]["suspicious_reasons"])
    assert any("frais de port" in r for r in reasons) and any("bit.ly" in r for r in reasons)
    assert em["m2"]["suspicious"] == 0 and em["m2"]["suspicious_reasons"] is None
    assert em["m1"]["contest_id"] == 1 and em["m5"]["contest_id"] is None
    assert em["m1"]["received_at"] == "2026-12-20T10:00:00+00:00"
    # le faux gagnant est signalé dans les notes du concours, sans changer son statut
    assert "suspect" in rows(db, "SELECT notes FROM contests WHERE id=3")[0]["notes"]


def test_idempotence(db, tmp_path):
    fake = FakeGmail([CONFIRMATION, VRAI_GAGNANT])
    run_sort(db, str(tmp_path), client=fake)
    appels = fake.get_calls
    res2 = run_sort(db, str(tmp_path), client=fake)
    assert res2["processed"] == 0 and fake.get_calls == appels  # pas même relu
    assert len(rows(db, "SELECT * FROM emails")) == 2


def test_dry_run_n_ecrit_rien(db, tmp_path):
    fake = FakeGmail([CONFIRMATION, VRAI_GAGNANT, FAUX_GAGNANT])
    res = run_sort(db, str(tmp_path), client=fake, dry_run=True)
    assert res["processed"] == 3 and res["dry_run"] is True and res["status_updates"] == 2
    assert fake.created == [] and fake.applied == {}
    assert rows(db, "SELECT * FROM emails") == []
    assert {r["status"] for r in rows(db, "SELECT status FROM contests")} == {"played", "todo", "new"}
    # un vrai passage ensuite traite bien les mêmes mails
    assert run_sort(db, str(tmp_path), client=fake)["processed"] == 3


def test_max_messages(db, tmp_path):
    fake = FakeGmail([CONFIRMATION, VRAI_GAGNANT, FAUX_GAGNANT, NEWSLETTER, AUTRE])
    assert run_sort(db, str(tmp_path), client=fake, max_messages=2)["processed"] == 2
    assert run_sort(db, str(tmp_path), client=fake, max_messages=10)["processed"] == 3


def test_un_mail_defaillant_ne_bloque_pas_les_autres(db, tmp_path):
    class Casse(FakeGmail):
        def get_message(self, gmail_id):
            if gmail_id == "m1":
                raise RuntimeError("API en panne")
            return super().get_message(gmail_id)

    fake = Casse([CONFIRMATION, VRAI_GAGNANT])
    res = run_sort(db, str(tmp_path), client=fake)
    assert res["processed"] == 1 and len(res["errors"]) == 1 and "m1" in res["errors"][0]
    assert [r["gmail_id"] for r in rows(db, "SELECT gmail_id FROM emails")] == ["m2"]


def test_gagnant_non_rattache_ne_change_aucun_statut(db, tmp_path):
    inconnu = msg("m9", "Jeux <jeux@societe-inconnue.fr>", "Vous avez gagné", "Vous avez gagné un lot ! https://www.societe-inconnue.fr/lot")
    res = run_sort(db, str(tmp_path), client=FakeGmail([inconnu]))
    assert res["by_category"] == {"gagnant": 1} and res["linked"] == 0 and res["status_updates"] == 0


def test_statut_won_jamais_degrade_par_confirmation(db, tmp_path):
    conn = sqlite3.connect(db)
    conn.execute("UPDATE contests SET status='won' WHERE id=1")
    conn.commit(); conn.close()
    run_sort(db, str(tmp_path), client=FakeGmail([CONFIRMATION]))
    assert rows(db, "SELECT status FROM contests WHERE id=1")[0]["status"] == "won"


def test_sans_token_leve_gmail_not_configured(db, tmp_path):
    assert gmail_client.is_configured(str(tmp_path)) is False
    with pytest.raises(GmailNotConfigured):
        run_sort(db, str(tmp_path))


# --------------------------------------------------------------------------- #
# Décisions pures
# --------------------------------------------------------------------------- #
def test_next_status_regles():
    gagnant_ok = classify(VRAI_GAGNANT)
    gagnant_suspect = classify(FAUX_GAGNANT)
    confirmation = classify(CONFIRMATION)
    assert next_status("todo", gagnant_ok, 2) == "won"
    assert next_status("won", gagnant_ok, 2) is None
    assert next_status("todo", gagnant_suspect, 2) is None
    assert next_status("played", confirmation, 1) == "waiting"
    assert next_status("lost", confirmation, 1) is None
    assert next_status("played", confirmation, None) is None


def test_labels_for():
    assert labels_for(classify(FAUX_GAGNANT)) == ["Concours/Suspect"]
    piege = classify(msg("p", "Info <i@gain.top>", "Confirmez votre participation", "Confirmez votre participation avec votre carte bancaire https://bit.ly/x"))
    assert labels_for(piege) == ["Concours/Indésirable", "Concours/Suspect"]


# --------------------------------------------------------------------------- #
# Rattachement
# --------------------------------------------------------------------------- #
CONTESTS = [
    {"id": 1, "title": "Gagnez un panier garni", "organizer": "Fromagerie Dupont", "status": "played"},
    {"id": 2, "title": "Gagnez un séjour au spa", "organizer": "Spa des Lumières SAS", "status": "todo"},
    {"id": 4, "title": "Tirage des fêtes", "organizer": "Carrefour", "status": "played"},
    {"id": 5, "title": "Gagnez un vélo électrique", "organizer": "Carrefour", "status": "played"},
]


def test_find_contest_par_expediteur_ou_domaine():
    assert find_contest(msg("a", "Fromagerie Dupont <x@y.fr>", "Salut", ""), CONTESTS) == 1
    assert find_contest(msg("b", "Jeux <jeux@fromagerie-dupont.fr>", "Salut", ""), CONTESTS) == 1
    assert find_contest(msg("c", "Jeux <jeux@mail.spa-lumieres.fr>", "Salut", ""), CONTESTS) == 2


def test_find_contest_par_objet_et_corps():
    assert find_contest(msg("d", "Plateforme <n@plateforme.fr>", "Jeu Fromagerie Dupont", ""), CONTESTS) == 1
    assert find_contest(msg("e", "Plateforme <n@plateforme.fr>", "Résultat", "Organisé par le Spa des Lumières."), CONTESTS) == 2


def test_find_contest_ambigu_donne_none_et_titre_departage():
    assert find_contest(msg("f", "Carrefour <n@carrefour.fr>", "Bravo", ""), CONTESTS) is None
    assert find_contest(msg("g", "Carrefour <n@carrefour.fr>", "Bravo", "Concours : Gagnez un vélo électrique"), CONTESTS) == 5


def test_find_contest_aucun_faux_positif():
    assert find_contest(msg("h", "Maman <maman@orange.fr>", "Dimanche", "À midi"), CONTESTS) is None
    # mot court dans un autre mot : pas de rattachement
    assert find_contest(msg("i", "X <x@y.fr>", "Fromagerie Dupontel", ""), CONTESTS) is None
