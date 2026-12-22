"""Autorisation OAuth de la boîte Gmail — à lancer UNE FOIS sur le PC (pas sur le NAS).

    python -m gmail_sorter.auth_setup --data-dir ./data

Lit `credentials.json` (client OAuth « Application de bureau » téléchargé depuis Google Cloud),
ouvre le navigateur pour le consentement, puis écrit `token.json` dans DATA_DIR/gmail/.
Copier ensuite token.json vers /data/gmail/ sur le NAS (voir README.md).
Portée demandée : gmail.modify uniquement (lecture + libellés).
"""
from __future__ import annotations

import argparse
import os
import sys

from .gmail_client import SCOPES, credentials_path, gmail_dir, token_path, write_private


def find_credentials(data_dir: str, explicit: str | None) -> str | None:
    """Cherche credentials.json : option --credentials, puis DATA_DIR/gmail/, puis dossier courant."""
    for candidate in (explicit, credentials_path(data_dir), os.path.join(os.getcwd(), "credentials.json")):
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Autorise l'accès Gmail (flux OAuth application de bureau).")
    parser.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "./data"),
                        help="dossier de données (token.json sera écrit dans <data-dir>/gmail/)")
    parser.add_argument("--credentials", help="chemin de credentials.json (défaut : <data-dir>/gmail/ puis dossier courant)")
    parser.add_argument("--no-browser", action="store_true",
                        help="n'ouvre pas le navigateur : affiche l'adresse à ouvrir à la main")
    parser.add_argument("--port", type=int, default=0, help="port local de retour OAuth (0 = automatique)")
    args = parser.parse_args(argv)

    creds_file = find_credentials(args.data_dir, args.credentials)
    if not creds_file:
        print(f"credentials.json introuvable. Placez-le dans {gmail_dir(args.data_dir)} "
              "ou indiquez --credentials (voir README.md, étape 4).", file=sys.stderr)
        return 2

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError:
        print("Dépendances manquantes : pip install google-api-python-client google-auth-oauthlib google-auth-httplib2",
              file=sys.stderr)
        return 3

    flow = InstalledAppFlow.from_client_secrets_file(creds_file, SCOPES)
    # access_type=offline + prompt=consent : garantit l'émission d'un refresh_token
    creds = flow.run_local_server(port=args.port, open_browser=not args.no_browser,
                                  access_type="offline", prompt="consent")
    path = token_path(args.data_dir)
    write_private(path, creds.to_json())
    print(f"Jeton écrit dans {path}")

    # Vérification : identité de la boîte + création des libellés (gmail.modify suffit)
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    profile = service.users().getProfile(userId="me").execute()
    print(f"Boîte autorisée : {profile.get('emailAddress')}")
    from .gmail_client import GmailClient
    from .sorter import ALL_LABELS
    GmailClient(service).ensure_labels(ALL_LABELS)
    print("Libellés Concours/* prêts.")
    print(f"\nProchaine étape : copiez {path} vers /data/gmail/token.json sur le NAS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
