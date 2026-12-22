"""CLI : ``python -m collector --db /data/concours.db --days 1 [--dry-run]``."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from .run import run_collect


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m collector", description="Collecte les nouveaux concours de jeu-concours.biz")
    p.add_argument("--db", default=os.environ.get("DB_PATH", "/data/concours.db"), help="chemin de la base SQLite")
    p.add_argument("--days", type=int, default=1, help="nombre de pages quotidiennes (1 = aujourd'hui)")
    p.add_argument("--dry-run", action="store_true", help="n'écrit rien en base, n'ouvre pas les fiches")
    p.add_argument("--no-details", action="store_true", help="ne télécharge pas les fiches individuelles")
    p.add_argument("--delay", type=float, default=2.0, help="pause entre requêtes en secondes (minimum 2)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
    config = {"delay": args.delay, "fetch_details": not args.no_details}
    stats = run_collect(args.db, max_days_back=args.days, config=config, dry_run=args.dry_run)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    # Code de sortie : 0 ok, 1 erreurs non bloquantes, 2 accès refusé (403/429/robots) ou base inutilisable
    if any(("HTTP 403" in e or "HTTP 429" in e or "robots" in e or "base" in e.lower()) for e in stats["errors"]):
        return 2
    return 1 if stats["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
