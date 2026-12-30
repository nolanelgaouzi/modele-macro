"""Le journal des idées : un fichier local où l'on ajoute, et où l'on ne modifie rien.

Chaque ligne porte l'empreinte de la précédente. Changer ou retirer une ligne casse la chaîne : le
journal le voit à la lecture, reprend la copie de secours, garde le fichier modifié à côté et inscrit
une alerte qui reste affichée. Il n'existe aucune fonction pour modifier ou supprimer une idée.

Limite honnête : c'est votre ordinateur. Quelqu'un qui efface tout le dossier, ou qui réécrit les deux
fichiers en recalculant toutes les empreintes, n'est pas arrêté par ce mécanisme.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import threading
from pathlib import Path

from . import parametres as P
from .chemins import JOURNAL
from .fichiers import ecrire_texte

HORIZONS = (5, 20, 60)
VIDE = "0" * 64
VERROU = threading.Lock()

# champ : (minimum, maximum). Tout ce qui est chiffré et figé avec l'idée.
NOMBRES = {
    "capital": (1, 1e9), "perteAcceptee": (0.0001, 1), "marge": (0.0001, 0.9), "margeProposee": (0.0001, 0.9),
    "montant": (0, 1e9), "pertePrevue": (0, 1e9), "pirePerte": (0, 1e9),
    "coursReference": (1e-6, 1e6), "coursSortie": (1e-6, 1e6), "jourReference": (0, 1e5),
    "score": (-100, 100), "tendance": (-1, 10), "ecartTaux": (-100, 100),
    "tauxBase": (-10, 100), "tauxBaseDepuis": (0, 1e5), "tauxCotee": (-10, 100), "tauxCoteeDepuis": (0, 1e5),
}
TAUX = {"tauxBase", "tauxBaseDepuis", "tauxCotee", "tauxCoteeDepuis"}  # les deux taux de l'écart, et leur entrée en vigueur
FACULTATIFS = {"score", "tendance", "ecartTaux"} | TAUX  # vides si la donnée manque ce jour-là


class Refus(ValueError):
    """Ce qui est demandé n'est pas permis, avec une explication à montrer telle quelle."""


def _maintenant() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _texte(brut, nom: str, maxi: int) -> str:
    if not isinstance(brut, str) or not brut.strip():
        raise Refus(f"« {nom} » est obligatoire.")
    t = re.sub(r"[\s\x00-\x1f\x7f]+", " ", brut.encode("utf-8", "ignore").decode()).strip()
    if len(t) > maxi:
        raise Refus(f"« {nom} » dépasse {maxi} caractères.")
    return t


def _nombre(contenu: dict, nom: str) -> float | None:
    x = contenu.get(nom)
    if x is None and nom in FACULTATIFS:
        return None
    mini, maxi = NOMBRES[nom]
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not mini <= x <= maxi:  # faux aussi pour « NaN »
        raise Refus(f"valeur incorrecte : {nom}")
    return x


def verifier_idee(contenu) -> dict:
    """Ne garde que les champs attendus, et refait les comptes du risque avant de les figer."""
    if not isinstance(contenu, dict):
        raise Refus("idée illisible")
    if contenu.get("paire") not in P.PAIRES:
        raise Refus("paire inconnue")
    if contenu.get("sens") not in (1, -1) or isinstance(contenu.get("sens"), bool):
        raise Refus("direction inconnue")
    if contenu.get("horizon") not in HORIZONS or isinstance(contenu.get("horizon"), bool):
        raise Refus("horizon inconnu")
    if contenu.get("modele") not in (1, 0, -1) or isinstance(contenu.get("modele"), bool):
        raise Refus("direction du modèle inconnue")
    i = {"paire": contenu["paire"], "sens": int(contenu["sens"]), "horizon": int(contenu["horizon"]), "modele": int(contenu["modele"]),
         "pourquoi": _texte(contenu.get("pourquoi"), "Pourquoi, en une phrase", 400),
         "tort": _texte(contenu.get("tort"), "Ce qui prouverait que j'ai tort", 400)}
    i |= {n: _nombre(contenu, n) for n in NOMBRES if n in contenu or n not in TAUX}

    def proche(a, b):
        return abs(a - b) <= 1e-6 * max(1.0, abs(b))
    montant = min(i["capital"], i["capital"] * i["perteAcceptee"] / i["marge"])
    if not (proche(i["montant"], montant) and proche(i["pertePrevue"], montant * i["marge"])
            and abs(i["coursSortie"] / (i["coursReference"] * (1 - i["sens"] * i["marge"])) - 1) < 1e-6):
        raise Refus("les calculs du risque ne se recoupent pas, rechargez la page")
    if i["jourReference"] > (_maintenant().date() - dt.date(1970, 1, 1)).days:
        raise Refus("le dernier cours connu est dans le futur : vérifiez l'horloge de l'ordinateur")
    return i


def _empreinte(ligne: dict) -> str:
    sans = {k: v for k, v in ligne.items() if k != "empreinte"}
    return hashlib.sha256(json.dumps(sans, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _lignes(fichier: Path) -> tuple[list[dict], bool]:
    """Les lignes intactes du début du fichier, et s'il est intact en entier."""
    try:
        brut = fichier.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return [], False
    bonnes, avant = [], VIDE
    for t in brut.rstrip("\n").split("\n") if brut else []:
        try:
            x = json.loads(t)
            juste = x["n"] == len(bonnes) + 1 and x["precedent"] == avant and x["empreinte"] == _empreinte(x)
        except (ValueError, KeyError, TypeError):
            juste = False
        if not juste:
            return bonnes, False
        bonnes.append(x)
        avant = x["empreinte"]
    return bonnes, True


class Journal:
    def __init__(self, dossier: Path | None = None):
        self.dossier = Path(dossier or JOURNAL)
        self.fichier = self.dossier / "journal.jsonl"
        self.copie = self.dossier / "journal.copie.jsonl"

    # --- lecture ---
    def lire(self) -> list[dict]:
        with VERROU:
            return self._ouvrir()

    def _ouvrir(self) -> list[dict]:
        """Lit les deux fichiers. S'ils ne se valent pas, garde la meilleure version et laisse une trace."""
        a, b = self.fichier.exists(), self.copie.exists()
        if not a and not b:
            return []
        principal, sain = _lignes(self.fichier)
        copie, copie_saine = _lignes(self.copie)
        if a and sain and principal[:len(copie)] == copie and (copie_saine or not b):
            if len(copie) < len(principal):  # coupure entre les deux écritures : la copie rattrape son retard
                self._ecrire(self.copie, principal)
            return principal
        if a and sain and not copie_saine:
            quoi, garde = "la copie de secours a été modifiée ou abîmée", principal if len(principal) >= len(copie) else copie
        else:
            quoi = ("le fichier du journal a été supprimé" if not a else "le fichier du journal a été raccourci"
                    if sain and copie[:len(principal)] == principal else "le fichier du journal a été modifié ou abîmé")
            garde = copie if len(copie) >= len(principal) else principal
        heure = _maintenant()
        for f in (self.fichier, self.copie):  # rien n'est jeté : les fichiers douteux restent à côté
            if f.exists():
                ecarte = f.with_name(f"{f.stem}.ecarte-{heure:%Y%m%d-%H%M%S}.jsonl")
                if not ecarte.exists():
                    ecarte.write_bytes(f.read_bytes())
        lignes = garde + [self._sceller(garde, "alerte", {"texte": f"Hors de l'application, {quoi}. "
                                                           f"La version intacte la plus complète a été reprise ({len(garde)} lignes)."}, heure)]
        self._ecrire(self.fichier, lignes)
        self._ecrire(self.copie, lignes)
        return lignes

    # --- écriture ---
    @staticmethod
    def _sceller(lignes: list[dict], genre: str, contenu: dict, heure: dt.datetime) -> dict:
        x = {"n": len(lignes) + 1, "genre": genre, "date": f"{heure:%Y-%m-%dT%H:%M:%SZ}", "contenu": contenu,
             "precedent": lignes[-1]["empreinte"] if lignes else VIDE}
        x["empreinte"] = _empreinte(x)
        return x

    @staticmethod
    def _ecrire(fichier: Path, lignes: list[dict]) -> None:
        ecrire_texte(fichier, "".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n" for x in lignes))

    def _ajouter(self, genre: str, verifier) -> list[dict]:
        with VERROU:
            lignes = self._ouvrir()
            contenu = verifier(lignes)
            heure = _maintenant()
            if lignes and f"{heure:%Y-%m-%dT%H:%M:%SZ}" < lignes[-1]["date"]:
                raise Refus("L'horloge de l'ordinateur est en retard sur la dernière écriture du journal. Remettez-la à l'heure.")
            lignes = lignes + [self._sceller(lignes, genre, contenu, heure)]
            self._ecrire(self.fichier, lignes)
            try:
                self._ecrire(self.copie, lignes)
            except OSError:
                pass  # le journal est écrit ; la copie rattrapera son retard à la prochaine lecture
            return lignes

    def enregistrer(self, contenu) -> list[dict]:
        return self._ajouter("idee", lambda _: verifier_idee(contenu))

    def cloturer(self, demande) -> list[dict]:
        def verifier(lignes):
            n = demande.get("idee") if isinstance(demande, dict) else None
            if isinstance(n, bool) or not any(x["n"] == n and x["genre"] == "idee" for x in lignes):
                raise Refus("idée introuvable")
            if any(x["genre"] == "cloture" and x["contenu"]["idee"] == n for x in lignes):
                raise Refus("Cette idée est déjà clôturée.")
            return {"idee": n, "commentaire": _texte(demande.get("commentaire"), "Commentaire", 600)}
        return self._ajouter("cloture", verifier)


__all__ = ["Journal", "Refus", "HORIZONS", "verifier_idee"]
