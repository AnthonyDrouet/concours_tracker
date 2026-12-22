"""Lancement manuel : python -m gmail_sorter --db /data/concours.db --data-dir /data [--dry-run]."""
from __future__ import annotations

import argparse
import json
import logging
import os

from .sorter import run_sort


def main() -> int:
    data_dir_default = os.environ.get("DATA_DIR", "/data")
    parser = argparse.ArgumentParser(description="Trie la boîte Gmail des concours.")
    parser.add_argument("--db", default=os.environ.get("DB_PATH", os.path.join(data_dir_default, "concours.db")))
    parser.add_argument("--data-dir", default=data_dir_default)
    parser.add_argument("--max", type=int, default=200, dest="max_messages")
    parser.add_argument("--dry-run", action="store_true", help="n'applique aucun libellé et n'écrit rien en base")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    result = run_sort(args.db, args.data_dir, max_messages=args.max_messages, dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
