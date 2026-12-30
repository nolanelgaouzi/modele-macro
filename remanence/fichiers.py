"""Écriture sûre : on prépare le nouveau fichier à côté, puis il prend la place de l'ancien d'un seul coup.

Une coupure pendant l'écriture laisse l'ancien fichier intact.
"""
from __future__ import annotations

import os
import time
from pathlib import Path


def ecrire_texte(fichier: Path, texte: str) -> None:
    fichier.parent.mkdir(parents=True, exist_ok=True)
    tmp = fichier.with_name(fichier.name + ".nouveau")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(texte)
        f.flush()
        os.fsync(f.fileno())
    for essai in range(8):
        try:
            os.replace(tmp, fichier)
            return
        except PermissionError:  # sous Windows, un antivirus peut tenir le fichier un court instant
            if essai == 7:
                raise
            time.sleep(0.05 * 2 ** essai)
