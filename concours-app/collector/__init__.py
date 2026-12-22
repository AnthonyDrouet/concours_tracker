"""Collecteur de jeux concours (source : jeu-concours.biz).

Point d'entrée principal : :func:`collector.run.run_collect`.
"""

from .run import run_collect

__all__ = ["run_collect"]
