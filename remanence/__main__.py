"""Commandes : ouvrir (par défaut), servir, collecter, calculer, livrer, demo, controler."""
import sys


def main() -> int:
    commande = sys.argv[1] if len(sys.argv) > 1 else "ouvrir"
    if commande == "collecter":
        from .collecte import collecter
        collecter(complet="--complet" in sys.argv)
    elif commande == "calculer":
        from .export import exporter
        from .instantane import existe
        if not existe():
            print("Pas encore de données : lancez d'abord « python -m remanence collecter ».")
            return 1
        exporter()
    elif commande == "livrer":
        from .instantane import livrer
        from .chemins import DONNEES
        from .droits import document
        d = livrer()
        (DONNEES / "SOURCES.md").write_text(document(), encoding="utf-8", newline="\n")
        print(f"  donnees/livrees : {d.evenements['indicateur'].nunique()} séries d'annonces librement republiables")
    elif commande in ("demo", "controler"):
        from pathlib import Path
        from . import demo
        site = Path(sys.argv[2] if len(sys.argv) > 2 else "site")
        if commande == "demo":
            demo.construire(site)
            print(f"  Site construit dans {site}. À contrôler avant de publier : python -m remanence controler {site}")
            return 0
        problemes = demo.controler(site)
        for p in problemes:
            print("  REFUSÉ :", p)
        print("  Ce site ne doit pas être publié." if problemes else "  Aucune donnée interdite : ce site peut être publié.")
        return 1 if problemes else 0
    elif commande in ("servir", "ouvrir"):
        from .serveur import lancer
        lancer(ouvrir=commande == "ouvrir")
    else:
        print("Usage : python -m remanence [ouvrir | servir | collecter [--complet] | calculer | livrer | demo [dossier] | controler [dossier]]")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
