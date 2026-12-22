"""Tri automatique de la boîte Gmail dédiée aux jeux concours.

Trois couches : `gmail_client` (API Gmail), `rules` (classification pure),
`sorter` (orchestration + SQLite).
"""
from .sorter import run_sort

__all__ = ["run_sort"]
