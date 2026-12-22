"""Classification des mails et détection d'arnaques : fonctions pures, sans réseau ni base.

Principe : des règles transparentes (mots-clés, expéditeur, en-têtes). Chaque signal de
suspicion a un poids (1 = indice, 2 = signal fort) et un message lisible en français.

Seuils de décision (voir `classify`) :
  - mail « gagnant » : suspect dès 1 point (un vrai mail de gain doit être irréprochable) ;
  - newsletter       : suspecte à partir de 3 points (les newsletters légitimes
                       multiplient liens de suivi et raccourcisseurs) ;
  - autres           : suspects à partir de 2 points.
Un mail suspect qui n'est pas « gagnant » est reclassé « indesirable ».
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from email.utils import parseaddr
from urllib.parse import urlsplit

from .models import MailMessage

CATEGORIES = ("confirmation", "gagnant", "newsletter", "organisateur", "indesirable", "autre")


# --------------------------------------------------------------------------- #
# Utilitaires de texte
# --------------------------------------------------------------------------- #
def normalize(text: str) -> str:
    """Minuscules sans accents, **en conservant la longueur** (les indices restent valides
    pour extraire un extrait du texte d'origine)."""
    out: list[str] = []
    for ch in text or "":
        if ch in "\u2019\u2018\u02bc":
            out.append("'")
        elif ch in "\u00a0\u202f\t\r\n":
            out.append(" ")
        else:
            decomposed = unicodedata.normalize("NFKD", ch)
            base = "".join(c for c in decomposed if not unicodedata.combining(c))
            out.append(base[:1].lower() if base else ch.lower())
    return "".join(out)


def _c(pattern: str) -> re.Pattern[str]:
    """Compile un motif sur texte normalisé ; les espaces littéraux tolèrent tout blanc."""
    return re.compile(pattern.replace(" ", r"\s+"), re.IGNORECASE)


def _excerpt(original: str, match: re.Match[str], limit: int = 60) -> str:
    snippet = re.sub(r"\s+", " ", original[match.start():match.end()]).strip()
    return snippet if len(snippet) <= limit else snippet[: limit - 1] + "…"


# --------------------------------------------------------------------------- #
# Adresses et liens
# --------------------------------------------------------------------------- #
_MULTI_SUFFIXES = {"co.uk", "org.uk", "com.au", "com.br", "gouv.fr", "asso.fr", "com.fr", "co.jp"}

# Services d'envoi en masse : leurs domaines n'apportent aucune information sur l'organisateur.
ESP_DOMAINS = {
    "sendgrid.net", "mailchimp.com", "mcsv.net", "rsgsv.net", "list-manage.com", "sendinblue.com",
    "brevo.com", "mailjet.com", "mailgun.org", "amazonses.com", "klaviyomail.com", "sparkpostmail.com",
    "mandrillapp.com", "sfmc-content.com", "exacttarget.com", "emarsys.net", "cmail19.com", "cmail20.com",
    "createsend.com", "hubspotemail.net", "mktomail.com", "dotdigital.com", "ctrk.klclick.com",
    "e-monsite.com", "sg-mail.com", "newsletter-mailing.com",
}

# Liens de pied de page courants, sans valeur pour juger l'origine du mail.
COMMON_SAFE_DOMAINS = {
    "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "linkedin.com",
    "tiktok.com", "pinterest.com", "apple.com", "google.com", "w3.org", "schema.org",
}

URL_SHORTENERS = {
    "bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "is.gd", "cutt.ly", "rb.gy", "shorturl.at",
    "buff.ly", "tiny.cc", "s.id", "lnkd.in", "rebrand.ly", "t.ly", "urlz.fr", "x.co", "bl.ink",
    "v.gd", "short.io", "shorte.st", "adf.ly", "clck.ru", "qrco.de", "l.ead.me", "linktr.ee",
}

FREE_WEBMAIL = {
    "gmail.com", "googlemail.com", "hotmail.com", "hotmail.fr", "outlook.com", "outlook.fr", "live.fr",
    "live.com", "msn.com", "yahoo.fr", "yahoo.com", "orange.fr", "wanadoo.fr", "free.fr", "sfr.fr",
    "laposte.net", "icloud.com", "me.com", "protonmail.com", "proton.me", "gmx.fr", "gmx.com", "aol.com",
    "neuf.fr", "bbox.fr", "mail.com",
}

SUSPICIOUS_TLDS = {
    "xyz", "top", "click", "icu", "buzz", "shop", "online", "site", "club", "live", "vip", "cyou",
    "monster", "rest", "cfd", "sbs", "gq", "tk", "ml", "ga", "cf", "work", "loan", "win", "bid",
}

_URL_RE = re.compile(r"""(?:https?://|www\.)[^\s<>"'\])]+""", re.IGNORECASE)


def parse_sender(sender: str) -> tuple[str, str, str]:
    """Retourne (nom affiché, adresse, domaine) en minuscules pour l'adresse et le domaine."""
    name, addr = parseaddr(sender or "")
    addr = addr.strip().lower()
    domain = addr.rsplit("@", 1)[1] if "@" in addr else ""
    return name.strip(), addr, domain


def registered_domain(host: str) -> str:
    """Domaine « enregistrable » approximatif : mail.carrefour.fr -> carrefour.fr."""
    host = (host or "").lower().strip(".")
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    if ".".join(labels[-2:]) in _MULTI_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def extract_urls(text: str) -> list[str]:
    """Liste (sans doublon, dans l'ordre) des URL trouvées dans un texte. Aucune n'est ouverte."""
    seen: dict[str, None] = {}
    for m in _URL_RE.finditer(text or ""):
        url = m.group(0).rstrip(".,;:!?»”’")
        seen.setdefault(url, None)
    return list(seen)


def url_host(url: str) -> str:
    """Nom d'hôte d'une URL (minuscules, sans port ni identifiants)."""
    if url.lower().startswith("www."):
        url = "http://" + url
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def is_shortener(host: str) -> bool:
    return host in URL_SHORTENERS or registered_domain(host) in URL_SHORTENERS


# --------------------------------------------------------------------------- #
# Motifs de classification (sur texte normalisé)
# --------------------------------------------------------------------------- #
_NEGATION_GAIN = [_c(p) for p in (
    r"(?:n'avez|n'as) pas (?:malheureusement )?(?:ete )?(?:tire|gagne|designe|selectionne|retenu)",
    r"malheureusement.{0,80}pas (?:gagne|ete tire|ete selectionne|ete retenu|remporte)",
    r"vous n'etes pas (?:le |la )?(?:gagnant|gagnante|laureat)",
    r"nous sommes (?:au regret|desoles)",
    r"n'a pas (?:ete )?retenu",
    r"pas (?:cette fois|de chance)",
)]

_GAGNANT = [_c(p) for p in (
    r"vous avez gagne",
    r"vous avez remporte",
    r"vous remportez",
    r"vous etes (?:l'|le |la )?(?:heureux |heureuse )?(?:gagnant|gagnante|laureat|laureate)",
    r"vous avez ete (?:tire|tiree|designe|designee|selectionne|selectionnee)\b.{0,40}(?:sort|gagn|lot|tirage)",
    r"felicitations.{0,100}(?:gagn|lot\b|tirage|gain|dotation|remport)",
    r"(?:gagnant|gagnante) du (?:tirage|jeu|concours)",
    r"(?:recuperer|retirer|reclamer|recevoir|recuperation de) (?:votre|ton|vos) (?:lot|gain|prix|cadeau|dotation)",
    r"votre (?:lot|gain|dotation) (?:vous attend|est pret|vous sera)",
)]

_CONFIRMATION = [_c(p) for p in (
    r"(?:votre )?participation (?:a bien ete |a ete |est bien |est )?(?:enregistree|prise en compte|validee|confirmee|bien recue)",
    r"(?:confirmation|validation) de (?:votre )?(?:participation|inscription)",
    r"(?:confirmez|confirmer|valider|validez) (?:votre )?(?:participation|inscription|adresse)",
    r"merci d'avoir participe",
    r"merci pour votre participation",
    r"(?:inscription|participation) (?:bien )?(?:enregistree|confirmee|validee)",
    r"nous avons bien recu votre participation",
    r"\bbonne chance\b",
)]

_NEWSLETTER_TEXT = [_c(p) for p in (
    r"se desinscrire",
    r"vous desinscrire",
    r"desabonner|desabonnement",
    r"unsubscribe",
    r"voir (?:ce mail|cet e-?mail|ce message|la version) (?:dans|en ligne|web)",
    r"afficher (?:ce mail|cet e-?mail|le message) (?:dans|en ligne)",
    r"\bnewsletter\b",
    r"gerer (?:vos|mes) (?:preferences|abonnements)",
)]

_ORGANISATEUR = [_c(p) for p in (
    r"reglement (?:du|de ce) (?:jeu|concours)",
    r"societe organisatrice",
    r"\borganisateur\b",
    r"service (?:consommateurs?|clients?|participants?)",
    r"dotation",
    r"huissier",
    r"resultats? du (?:tirage|jeu|concours)",
    r"jeu[- ]concours",
    r"votre (?:question|demande|message) concernant",
)]

_SPAM = [_c(p) for p in (
    r"viagra|cialis",
    r"casino en ligne",
    r"pret (?:rapide|immediat|sans justificatif)",
    r"gagnez de l'argent (?:facilement|rapidement)",
    r"revenu passif",
    r"rencontres? (?:coquines?|sexy|adultes?)",
    r"investissez (?:dans )?(?:le )?(?:bitcoin|crypto)",
)]

# --------------------------------------------------------------------------- #
# Motifs de suspicion
# --------------------------------------------------------------------------- #
# Formules rassurantes retirées avant recherche (remplacées par des espaces : indices conservés).
_NEUTRALISERS = [_c(p) for p in (
    r"sans (?:aucun |aucuns )?(?:frais|paiement|achat)",
    r"aucun (?:frais|paiement|achat)(?: n'est| ne sera)?(?: requis| necessaire| a payer| a prevoir)?",
    r"frais de (?:port|livraison|expedition) (?:sont |seront |est )?(?:offerts?|gratuits?|a notre charge|pris en charge|rembourses?)",
    r"(?:livraison|port) (?:gratuit|gratuite|offert|offerte)",
    r"(?:nous )?prenons (?:en charge )?(?:tous )?les frais",
    r"n'avez rien a (?:payer|regler)",
    r"(?:aucun|aucune|sans|pas de|jamais) (?:\w+ ){0,3}(?:rib|iban|carte bancaire|carte bleue|coordonnees bancaires|donnees bancaires|mot de passe)",
)]

_PAIEMENT = [_c(p) for p in (
    r"frais de (?:port|livraison|dossier|expedition|douane|douanes|traitement|transport|gestion|transfert|garantie)",
    r"droits? de douane",
    r"\btaxes? (?:de|d'|sur|a (?:payer|regler))",
    r"(?:regler|payer|verser|acquitter|reglement|paiement|virement)\b.{0,50}(?:€|euros?|\beur\b|frais|taxe|droits)",
    r"\b\d+(?:[.,]\d{1,2})?\s?(?:€|euros?)\b.{0,60}(?:frais|port|livraison|regler|payer|verser|taxe)",
    r"mandat cash|western union|moneygram|paysafecard|transcash",
    r"\bbitcoins?\b|crypto-?monnaie",
)]

_BANCAIRE = [_c(p) for p in (
    r"\brib\b",
    r"\biban\b",
    r"coordonnees bancaires|donnees bancaires|informations bancaires",
    r"releve d'identite bancaire",
    r"carte (?:bancaire|bleue|de credit|visa|mastercard)",
    r"cryptogramme|\bcvv\b|\bcvc\b",
    r"code (?:de )?securite",
    r"date d'expiration de (?:votre )?carte",
    r"mot de passe",
)]

_IDENTITE = [_c(p) for p in (
    r"(?:copie|scan|photo|justificatif)s? (?:de |d')?(?:votre |ta )?(?:piece d'identite|carte d'identite|passeport|permis de conduire)",
)]

_URGENCE = [_c(p) for p in (
    r"sous (?:24|48|72)\s?h(?:eures)?",
    r"\burgent(?:e)?\b",
    r"immediatement",
    r"derniere chance",
    r"derniers? (?:delai|rappel)",
    r"faute de quoi",
    r"passe ce delai",
    r"perdrez (?:votre|le) (?:lot|gain|prix)",
    r"avant minuit",
    r"expire(?:ra)? (?:aujourd'hui|dans \d+ ?(?:h|heures|minutes))",
)]

_FORMULES_ARNAQUE = [_c(p) for p in (
    r"cher(?:e)? (?:client|clientele|utilisateur|utilisatrice|membre|beneficiaire|gagnant|gagnante|ami(?:e)?)\b",
    r"\bbeneficiaire\b",
    r"loterie (?:internationale|europeenne|nationale)",
    r"adresse (?:e-?mail|mail|electronique) (?:a ete |a )?(?:selectionnee|tiree|choisie)",
    r"tirage (?:au sort )?aleatoire de (?:votre|vos) (?:adresse|e-?mail)",
    r"cliquez? (?:ici )?pour reclamer",
    r"\bdear (?:winner|customer|user)\b",
    # fautes et tournures typiques des faux messages de gain
    r"\brecompence\b|\bfelicitaion\b|\bgagnat\b|\bvous etes gagnez\b|\bvous avez etes\b|\bgagnan\b",
)]

# --------------------------------------------------------------------------- #
# Résultat
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Signal:
    """Un indice de suspicion : poids 1 (indice) ou 2 (signal fort), et texte français."""

    code: str
    weight: int
    text: str


@dataclass
class Classification:
    category: str
    suspicious: bool
    reasons: list[str] = field(default_factory=list)   # motifs lisibles (français)
    score: int = 0
    matched: list[str] = field(default_factory=list)   # règles de catégorie qui ont déclenché


# --------------------------------------------------------------------------- #
# Détection de suspicion
# --------------------------------------------------------------------------- #
def _first(patterns: list[re.Pattern[str]], norm: str) -> re.Match[str] | None:
    for p in patterns:
        m = p.search(norm)
        if m:
            return m
    return None


def _neutralise(norm: str) -> str:
    """Remplace les formules rassurantes par des espaces (même longueur)."""
    for p in _NEUTRALISERS:
        norm = p.sub(lambda m: " " * (m.end() - m.start()), norm)
    return norm


def _link_domains(urls: list[str]) -> tuple[set[str], list[str]]:
    """(domaines enregistrables « significatifs », raccourcisseurs rencontrés)."""
    domains: set[str] = set()
    shorteners: list[str] = []
    for url in urls:
        host = url_host(url)
        if not host:
            continue
        low = url.lower()
        if is_shortener(host):
            if host not in shorteners:
                shorteners.append(host)
            continue
        reg = registered_domain(host)
        if reg in ESP_DOMAINS or reg in COMMON_SAFE_DOMAINS:
            continue
        if re.search(r"unsubscribe|desinscri|desabonn|optout|opt-out", low):
            continue
        domains.add(reg)
    return domains, shorteners


def collect_signals(mail: MailMessage, claims_gain: bool | None = None) -> list[Signal]:
    """Tous les indices de suspicion relevés sur le mail (sans seuil de décision)."""
    subject = mail.subject or ""
    body = mail.body or ""
    original = f"{subject}\n{body}"
    norm = normalize(original)
    clean = _neutralise(norm)
    name, _addr, sender_domain = parse_sender(mail.sender)
    sender_reg = registered_domain(sender_domain)
    if claims_gain is None:
        claims_gain = _first(_GAGNANT, norm) is not None

    signals: list[Signal] = []

    # 1. Paiement / frais demandés pour recevoir un lot
    m = _first(_PAIEMENT, clean)
    if m:
        signals.append(Signal("paiement", 2, f"Demande de paiement ou de frais (frais de port, taxe, virement…) : « {_excerpt(original, m)} »"))

    # 2. Données bancaires, mots de passe
    m = _first(_BANCAIRE, clean)
    if m:
        signals.append(Signal("bancaire", 2, f"Demande de coordonnées bancaires ou d'informations confidentielles : « {_excerpt(original, m)} »"))

    # 3. Pièce d'identité
    m = _first(_IDENTITE, clean)
    if m:
        signals.append(Signal("identite", 1, f"Demande de copie de pièce d'identité : « {_excerpt(original, m)} »"))

    # 4. Urgence / pression
    m = _first(_URGENCE, clean)
    if m:
        signals.append(Signal("urgence", 1, f"Ton d'urgence ou menace de perdre le lot : « {_excerpt(original, m)} »"))

    # 5. Formules génériques et fautes typiques
    m = _first(_FORMULES_ARNAQUE, clean)
    if m:
        weight = 2 if re.search(r"loterie|adresse|aleatoire|reclamer", m.group(0)) else 1
        signals.append(Signal("formule", weight, f"Formule générique ou faute typique des faux messages de gain : « {_excerpt(original, m)} »"))

    # 6. Liens : raccourcisseurs, domaine incohérent, hôtes douteux
    urls = extract_urls(body)
    domains, shorteners = _link_domains(urls)
    if shorteners:
        signals.append(Signal("raccourcisseur", 1, "Lien raccourci masquant la destination réelle : " + ", ".join(shorteners)))
    if domains and sender_reg and sender_reg not in domains and sender_reg not in ESP_DOMAINS:
        signals.append(Signal(
            "domaine_liens", 1,
            f"Les liens pointent vers {', '.join(sorted(domains))} alors que l'expéditeur écrit depuis {sender_reg}",
        ))
    bad_hosts = [url_host(u) for u in urls if re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", url_host(u))]
    if bad_hosts:
        signals.append(Signal("lien_ip", 2, "Lien vers une adresse IP au lieu d'un nom de site : " + ", ".join(sorted(set(bad_hosts)))))
    bad_tlds = sorted({registered_domain(url_host(u)) for u in urls
                       if url_host(u).rsplit(".", 1)[-1] in SUSPICIOUS_TLDS and not is_shortener(url_host(u))})
    if bad_tlds:
        signals.append(Signal("tld_liens", 1, "Lien vers une extension de domaine souvent utilisée pour les arnaques : " + ", ".join(bad_tlds)))
    if any(h.startswith("xn--") or ".xn--" in h for h in (url_host(u) for u in urls)):
        signals.append(Signal("punycode", 2, "Lien vers un domaine à caractères trompeurs (xn--)"))

    # 7. Expéditeur
    if sender_domain:
        if sender_domain.rsplit(".", 1)[-1] in SUSPICIOUS_TLDS:
            signals.append(Signal("tld_expediteur", 1, f"Expéditeur sur une extension de domaine suspecte ({sender_domain})"))
        label = sender_domain.split(".")[0] if sender_domain.count(".") == 1 else sender_reg.split(".")[0]
        if label.count("-") >= 2 or re.search(r"\d{3,}", label):
            signals.append(Signal("domaine_louche", 1, f"Nom de domaine d'expéditeur d'aspect douteux ({sender_domain})"))
        if sender_domain in FREE_WEBMAIL and (
            claims_gain or re.search(r"officiel|service|jeu|concours|loterie|tirage|organisat|gagnant", normalize(name))
        ):
            signals.append(Signal("webmail", 1, f"Message se présentant comme officiel envoyé depuis une messagerie grand public ({sender_domain})"))
        shown = re.search(
            r"[a-z0-9][a-z0-9.-]*\.(?:com|fr|net|org|eu|info|biz|io|co|be|ch|ca|de|es|it|uk|xyz|top|online|shop|site|club|app)\b",
            name.lower(),
        )
        if shown and registered_domain(shown.group(0)) != sender_reg:
            signals.append(Signal("nom_trompeur", 2, f"Le nom affiché annonce « {shown.group(0)} » mais le vrai domaine d'envoi est {sender_domain}"))
    reply_to = parse_sender(mail.header("reply-to"))[2]
    reply_reg = registered_domain(reply_to)
    if reply_reg and sender_reg and reply_reg != sender_reg and not {reply_reg, sender_reg} & ESP_DOMAINS:
        signals.append(Signal("reply_to", 1, f"L'adresse de réponse ({reply_reg}) n'est pas celle de l'expéditeur ({sender_reg})"))

    # 8. Authentification technique (Gmail ajoute cet en-tête)
    auth = mail.header("authentication-results").lower()
    failed = sorted({m.group(1).upper() for m in re.finditer(r"\b(spf|dkim|dmarc)=(?:fail|softfail)\b", auth)})
    if failed:
        signals.append(Signal("authentification", 1, "Échec de la vérification d'authenticité de l'expéditeur (" + ", ".join(failed) + ")"))

    return signals


def detect_suspicion(mail: MailMessage) -> list[str]:
    """Motifs de suspicion lisibles (français). Liste vide = rien à signaler.

    Contrairement à `classify`, aucun seuil : tous les indices sont listés, même isolés."""
    return [s.text for s in collect_signals(mail)]


# --------------------------------------------------------------------------- #
# Classification
# --------------------------------------------------------------------------- #
def _base_category(mail: MailMessage, norm: str) -> tuple[str, list[str]]:
    """Catégorie « brute » (avant prise en compte de la suspicion) et règles déclenchées."""
    matched: list[str] = []
    if _first(_GAGNANT, norm) and not _first(_NEGATION_GAIN, norm):
        return "gagnant", ["gain annoncé"]
    negated = bool(_first(_NEGATION_GAIN, norm))
    if negated:
        matched.append("résultat négatif du tirage")
    if _first(_CONFIRMATION, norm) and not negated:
        return "confirmation", ["participation confirmée"]
    has_unsub_header = bool(mail.header("list-unsubscribe") or mail.header("list-id")
                            or mail.header("precedence").lower() in {"bulk", "list", "junk"})
    if has_unsub_header:
        return "newsletter", ["en-tête List-Unsubscribe/List-Id"]
    if _first(_NEWSLETTER_TEXT, norm):
        return "newsletter", ["lien de désinscription / mention newsletter"]
    if negated or _first(_ORGANISATEUR, norm):
        return "organisateur", matched or ["vocabulaire d'organisateur de jeu"]
    if _first(_SPAM, norm):
        return "indesirable", ["vocabulaire de spam"]
    return "autre", []


def classify(mail: MailMessage) -> Classification:
    """Classe un mail et évalue sa suspicion (voir les seuils en tête de module)."""
    norm = normalize(f"{mail.subject or ''}\n{mail.body or ''}")
    base, matched = _base_category(mail, norm)
    signals = collect_signals(mail, claims_gain=(base == "gagnant"))
    score = sum(s.weight for s in signals)
    threshold = {"gagnant": 1, "newsletter": 3}.get(base, 2)
    suspicious = score >= threshold
    category = "indesirable" if suspicious and base != "gagnant" else base
    if suspicious and base != "gagnant":
        matched = matched + ["reclassé indésirable : mail suspect"]
    return Classification(
        category=category,
        suspicious=suspicious,
        reasons=[s.text for s in signals],
        score=score,
        matched=matched,
    )
