"""Tests de gmail_sorter.rules : mails d'exemple en français, sans réseau."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from gmail_sorter.models import MailMessage
from gmail_sorter.rules import (
    classify, detect_suspicion, extract_urls, is_shortener, normalize, parse_sender, registered_domain,
)


def mail(sender, subject, body, **headers):
    return MailMessage(gmail_id="x", sender=sender, subject=subject, body=body,
                       headers={k.lower().replace("_", "-"): v for k, v in headers.items()})


# --------------------------------------------------------------------------- #
# Mails d'exemple
# --------------------------------------------------------------------------- #
CONFIRMATION = mail(
    "Fromagerie Dupont <jeux@fromagerie-dupont.fr>",
    "Votre participation au jeu concours est bien enregistrée",
    "Bonjour Anthony,\n\nMerci d'avoir participé à notre jeu concours « Un panier garni à gagner ».\n"
    "Votre participation a bien été enregistrée. Le tirage au sort aura lieu le 15 janvier.\n"
    "Bonne chance !\n\nRèglement : https://www.fromagerie-dupont.fr/reglement\n",
)

CONFIRMATION_DOUBLE_OPTIN = mail(
    "Radio Pomme <noreply@radio-pomme.fr>",
    "Confirmez votre participation",
    "Pour valider votre participation, cliquez sur le lien suivant :\n"
    "https://www.radio-pomme.fr/confirmer?t=abc123\nMerci !",
)

VRAI_GAGNANT = mail(
    "Fromagerie Dupont <jeux@fromagerie-dupont.fr>",
    "Félicitations, vous avez gagné !",
    "Bonjour Anthony,\n\nFélicitations ! Vous avez été tiré au sort lors du jeu concours « Un panier garni à gagner ». "
    "Vous avez gagné un panier garni d'une valeur de 45 €.\n"
    "Pour recevoir votre lot, merci de répondre à ce mail en indiquant votre adresse postale de livraison. "
    "La livraison est gratuite et aucun frais n'est à prévoir. Vous disposez de 15 jours pour nous répondre.\n"
    "Règlement : https://www.fromagerie-dupont.fr/reglement\n\nCordialement,\nL'équipe Fromagerie Dupont",
    Authentication_Results="mx.google.com; spf=pass; dkim=pass; dmarc=pass",
)

FAUX_GAGNANT_FRAIS = mail(
    "Service Gagnants <info@gagnants-officiel-2024.top>",
    "URGENT : vous avez gagné un iPhone 15 !",
    "Cher client,\n\nFélicitations ! Vous avez gagné un iPhone 15 Pro. Pour recevoir votre lot, "
    "vous devez régler 2,99 € de frais de port sous 24h, faute de quoi vous perdrez votre gain.\n"
    "Cliquez ici : https://bit.ly/3xYzAbC\n",
)

FAUX_GAGNANT_RIB = mail(
    "Jeux Concours <resultats.jeux@gmail.com>",
    "Vous êtes le gagnant du tirage au sort",
    "Bonjour,\n\nVous êtes l'heureux gagnant de notre tirage. Pour le versement de votre gain de 1000 euros, "
    "merci de nous envoyer votre RIB ainsi qu'une copie de votre carte d'identité en répondant à ce mail.",
)

FAUX_GAGNANT_DOMAINE = mail(
    "Carrefour Jeux <gagnant@promo-jeux-carrefour.xyz>",
    "Vous avez gagné une carte cadeau",
    "Bonjour,\n\nVous avez gagné une carte cadeau Carrefour de 500 euros. Récupérez votre lot ici : "
    "https://carrefour-cadeaux.top/reclamer?id=8841",
    Reply_To="support@autre-domaine.ru",
)

NEWSLETTER = mail(
    "Concours Malin <newsletter@concours-malin.fr>",
    "Les 10 jeux concours de la semaine",
    "Cette semaine : un week-end spa, une console de jeux et plus encore.\n"
    "Voir la version en ligne : https://www.concours-malin.fr/n/412\n"
    "Pour vous désinscrire : https://www.concours-malin.fr/desinscription",
    List_Unsubscribe="<mailto:unsub@concours-malin.fr>, <https://www.concours-malin.fr/u/42>",
)

ORGANISATEUR = mail(
    "Service participants <contact@festival-lumieres.fr>",
    "Votre question concernant le règlement du jeu",
    "Bonjour, concernant le règlement du jeu-concours, la dotation est un lot unique non échangeable.",
)

PERDU = mail(
    "Fromagerie Dupont <jeux@fromagerie-dupont.fr>",
    "Résultat du tirage au sort",
    "Bonjour, nous sommes au regret de vous informer que vous n'avez pas été tiré au sort cette fois-ci. "
    "Bonne chance pour un prochain jeu !",
)

AUTRE = mail("Maman <maman@orange.fr>", "Dimanche", "On mange à midi chez nous, tu viens ?")


# --------------------------------------------------------------------------- #
# Classification
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("m,cat,suspect", [
    (CONFIRMATION, "confirmation", False),
    (CONFIRMATION_DOUBLE_OPTIN, "confirmation", False),
    (VRAI_GAGNANT, "gagnant", False),
    (FAUX_GAGNANT_FRAIS, "gagnant", True),
    (FAUX_GAGNANT_RIB, "gagnant", True),
    (FAUX_GAGNANT_DOMAINE, "gagnant", True),
    (NEWSLETTER, "newsletter", False),
    (ORGANISATEUR, "organisateur", False),
    (PERDU, "organisateur", False),
    (AUTRE, "autre", False),
])
def test_classification(m, cat, suspect):
    res = classify(m)
    assert (res.category, res.suspicious) == (cat, suspect), res.reasons


def test_vrai_gagnant_sans_aucun_indice():
    """Les formules rassurantes (« livraison gratuite », « aucun frais ») ne déclenchent rien."""
    assert detect_suspicion(VRAI_GAGNANT) == []


def test_faux_gagnant_frais_motifs_lisibles():
    reasons = classify(FAUX_GAGNANT_FRAIS).reasons
    texte = " | ".join(reasons)
    assert "paiement" in texte and "frais de port" in texte
    assert "raccourci" in texte and "bit.ly" in texte
    assert "urgence" in texte
    assert "extension de domaine suspecte" in texte
    assert all(isinstance(r, str) and r[0].isupper() for r in reasons)


def test_faux_gagnant_rib():
    texte = " | ".join(classify(FAUX_GAGNANT_RIB).reasons)
    assert "bancaires" in texte and "RIB" in texte
    assert "pièce d'identité" in texte
    assert "messagerie grand public" in texte


def test_domaine_incoherent():
    texte = " | ".join(classify(FAUX_GAGNANT_DOMAINE).reasons)
    assert "carrefour-cadeaux.top" in texte and "promo-jeux-carrefour.xyz" in texte
    assert "adresse de réponse" in texte
    assert "extension de domaine" in texte


def test_nom_affiche_trompeur():
    m = mail('"service-client@carrefour.fr" <phishing@boite-louche.com>', "Votre colis", "Bonjour.")
    assert any("nom affiché" in r for r in detect_suspicion(m))


def test_raccourcisseur_seul_ne_suffit_pas_pour_une_confirmation():
    m = mail("Radio Pomme <noreply@radio-pomme.fr>", "Participation enregistrée",
             "Votre participation a bien été enregistrée. Suivez-nous : https://bit.ly/abc")
    res = classify(m)
    assert any("raccourci" in r for r in res.reasons)
    assert res.category == "confirmation" and not res.suspicious


def test_raccourcisseur_dans_un_gagnant_suffit():
    m = mail("Jeux <jeux@marque.fr>", "Vous avez gagné", "Vous avez gagné ! Détails : https://tinyurl.com/xyz")
    assert classify(m).suspicious


def test_confirmation_piegee_devient_indesirable():
    m = mail("Participation <info@gain-rapide.top>", "Confirmez votre participation",
             "Confirmez votre participation en saisissant votre numéro de carte bancaire : https://bit.ly/zz")
    res = classify(m)
    assert res.suspicious and res.category == "indesirable"


def test_newsletter_legitime_avec_trackers_reste_newsletter():
    m = mail("Boutique <promo@boutique.fr>", "Soldes",
             "Profitez-en ! https://bit.ly/soldes https://suivi.boutique-shop.com/x\nSe désinscrire : https://boutique.fr/unsub",
             List_Unsubscribe="<mailto:u@boutique.fr>")
    res = classify(m)
    assert res.category == "newsletter" and not res.suspicious


def test_newsletter_sans_en_tete_mais_avec_desinscription():
    m = mail("Promo <promo@boutique.fr>", "Offre", "Bonjour. Pour vous désabonner, cliquez ici.")
    assert classify(m).category == "newsletter"


def test_echec_authentification_signale():
    m = mail("Jeux <jeux@marque.fr>", "Bonne nouvelle", "Message sans mot-clé.",
             Authentication_Results="mx.google.com; spf=fail smtp.mailfrom=marque.fr; dkim=none; dmarc=fail")
    assert any("SPF" in r and "DMARC" in r for r in detect_suspicion(m))


def test_loterie_adresse_email_selectionnee():
    m = mail("Loterie <win@loto-euro.com>", "Gagnant", "Votre adresse e-mail a été sélectionnée pour la loterie internationale. Cher bénéficiaire, vous avez gagné 1 000 000 euros.")
    res = classify(m)
    assert res.category == "gagnant" and res.suspicious


def test_aucune_carte_bancaire_est_rassurant():
    m = mail("Jeux <jeux@marque.fr>", "Vous avez gagné", "Vous avez gagné ! Aucune carte bancaire ni RIB ne vous sera demandé, sans frais.\nhttps://www.marque.fr/lot")
    assert classify(m).suspicious is False


def test_mail_vide_et_sans_expediteur():
    res = classify(MailMessage(gmail_id="1"))
    assert res.category == "autre" and not res.suspicious


# --------------------------------------------------------------------------- #
# Utilitaires
# --------------------------------------------------------------------------- #
def test_normalize_conserve_la_longueur():
    s = "Félicitations ! Vous avez gagné l’iPhone…\u00a0Œuvre"
    assert len(normalize(s)) == len(s)
    assert normalize("Félicitations").startswith("felicitations")


def test_parse_sender():
    assert parse_sender('"Jeux Dupont" <Jeux@Dupont.FR>') == ("Jeux Dupont", "jeux@dupont.fr", "dupont.fr")
    assert parse_sender("")[2] == ""


def test_registered_domain():
    assert registered_domain("mail.news.carrefour.fr") == "carrefour.fr"
    assert registered_domain("shop.exemple.co.uk") == "exemple.co.uk"


def test_extract_urls_et_raccourcisseurs():
    urls = extract_urls("Voir https://bit.ly/abc, puis (http://www.exemple.fr/page?a=1). Et www.autre.com !")
    assert urls == ["https://bit.ly/abc", "http://www.exemple.fr/page?a=1", "www.autre.com"]
    assert is_shortener("bit.ly") and not is_shortener("exemple.fr")
