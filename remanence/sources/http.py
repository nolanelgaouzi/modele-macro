"""Client HTTP poli : cache disque, débit limité par site, reprises espacées.

Règles suivies :
* une seule requête à la fois par site, avec un délai minimal entre deux ;
* quand un site demande une pause entre deux lectures, elle est toujours respectée ;
* tout est mis en cache, rien n'est retéléchargé avant expiration ;
* un refus (401, 403, 404) n'est jamais contourné ni répété.
"""
from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import requests

from ..chemins import CACHE

AGENT = "Remanence/1.0 (modele macro local, usage personnel)"

# Délai minimal, en secondes, entre deux requêtes vers un même site.
DELAIS = {
    "www.ons.gov.uk": 0.8,
    "sdmx.oecd.org": 3.0,
    "www150.statcan.gc.ca": 0.12,
    "www.abs.gov.au": 0.5,
    "ec.europa.eu": 0.5,
}
DELAI_DEFAUT = 0.4

# Sites dont le fichier robots.txt demande une pause : nom à l'écran, secondes entre la fin d'une lecture et la suivante.
PAUSES = {
    "www.stats.govt.nz": ("Statistics NZ", 10),
    "www.ecb.europa.eu": ("BCE", 5),
}
JOUR = 86400
JAMAIS = 10**12


class SourceIndisponible(RuntimeError):
    """La source n'a pas répondu, ou a refusé la requête."""


_verrous: dict[str, threading.Lock] = {}
_dernier: dict[str, float] = {}
_etapes: dict[str, float | None] = {}  # site à pause en cours de lecture -> fin de la pause, ou None pendant la lecture
_verrou_global = threading.Lock()
_session = threading.local()
journal: list[dict] = []


def _obtenir_session() -> requests.Session:
    if not hasattr(_session, "s"):
        s = requests.Session()
        s.headers.update({"User-Agent": AGENT, "Accept-Language": "en,fr;q=0.8"})
        _session.s = s
    return _session.s


def _attendre(hote: str) -> None:
    with _verrou_global:
        verrou = _verrous.setdefault(hote, threading.Lock())
    with verrou:
        reste = _dernier.get(hote, 0.0) + DELAIS.get(hote, DELAI_DEFAUT) - time.monotonic()
        if reste > 0:
            time.sleep(reste)
        _dernier[hote] = time.monotonic()


@contextmanager
def _tour(hote: str):
    """Une lecture d'un site à pause. Les autres fils attendent leur tour, et la pause part de la fin de la lecture.

    L'heure est aussi gardée sur le disque : fermer puis rouvrir l'application ne raccourcit pas la pause.
    """
    with _verrou_global:
        verrou = _verrous.setdefault(hote, threading.Lock())
    nom, pause = PAUSES[hote]
    temoin = CACHE / hote / "derniere_lecture.txt"
    with verrou:
        reste = _dernier.get(hote, -math.inf) + pause - time.monotonic()
        try:
            reste = max(reste, min(pause, float(temoin.read_text()) + pause - time.time()))
        except (OSError, ValueError):  # aucune lecture notée
            pass
        fin = time.monotonic() + reste
        try:
            if reste > 0:
                _etapes[hote] = fin
                print(f"  {nom} : pause de {pause} secondes entre deux lectures, demandée par ce site")
                while (reste := fin - time.monotonic()) > 0:
                    time.sleep(reste)
            _etapes[hote] = None
            yield
        finally:
            _dernier[hote] = time.monotonic()
            _etapes.pop(hote, None)
            try:
                temoin.parent.mkdir(parents=True, exist_ok=True)
                temoin.write_text(str(time.time()))
            except OSError:  # disque plein ou protégé : la pause tient quand même tant que l'application est ouverte
                pass


def attente() -> str:
    """Ce que l'application fait en ce moment sur un site à pause, pour l'écran. Vide s'il n'y a rien à en dire."""
    etapes = _etapes.copy()
    if not etapes:
        return ""
    hote = max(etapes, key=lambda h: etapes[h] or 0)  # la plus longue attente
    if etapes[hote] is None:
        return f"{PAUSES[hote][0]}, lecture en cours"
    return f"{PAUSES[hote][0]}, prochaine lecture dans {max(1, math.ceil(etapes[hote] - time.monotonic()))} s (pause demandée par ce site)"


def _lire(url: str, delai: int, entetes: dict | None, suivre: bool) -> requests.Response:
    """Une requête, à son tour. Sur un site à pause, un renvoi vers une autre page compte comme une nouvelle lecture."""
    for _ in range(6):
        hote = urlsplit(url).netloc
        if hote not in PAUSES:
            _attendre(hote)
            return _obtenir_session().get(url, timeout=delai, headers=entetes, allow_redirects=suivre)
        with _tour(hote):
            rep = _obtenir_session().get(url, timeout=delai, headers=entetes, allow_redirects=False)
        if not (suivre and rep.is_redirect):
            return rep
        url = rep.next.url
    raise requests.TooManyRedirects(url)


def chemin_cache(url: str) -> Path:
    hote = urlsplit(url).netloc
    return CACHE / hote / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".bin")


def telecharger(url: str, validite: float = JOUR, essais: int = 3, delai: int = 90,
                accepter_404: bool = False, entetes: dict | None = None, suivre: bool = True) -> bytes:
    """Renvoie le contenu de l'URL, depuis le cache s'il a moins de `validite` secondes.

    Avec suivre=False, un renvoi vers une autre adresse n'est pas suivi : il compte comme une page absente.
    """
    fichier = chemin_cache(url)
    if fichier.exists() and time.time() - fichier.stat().st_mtime < validite:
        return fichier.read_bytes()
    hote = urlsplit(url).netloc
    erreur = ""
    for essai in range(essais):
        try:
            rep = _lire(url, delai, entetes, suivre)
        except requests.RequestException as exc:
            erreur = type(exc).__name__
            time.sleep(2 * (essai + 1))
            continue
        if rep.status_code == 200:
            fichier.parent.mkdir(parents=True, exist_ok=True)
            tmp = fichier.with_suffix(f".tmp{threading.get_ident()}")
            tmp.write_bytes(rep.content)
            tmp.replace(fichier)
            journal.append({"url": url, "octets": len(rep.content)})
            return rep.content
        erreur = f"HTTP {rep.status_code}"
        if accepter_404 and (rep.status_code == 404 or rep.is_redirect):
            fichier.parent.mkdir(parents=True, exist_ok=True)
            fichier.write_bytes(b"")
            return b""
        if rep.status_code in (400, 401, 403, 404, 410):
            break
        time.sleep(3 * (essai + 1))
    if fichier.exists():  # mieux vaut une copie datée, signalée, qu'un trou
        journal.append({"url": url, "perime": True, "erreur": erreur})
        return fichier.read_bytes()
    raise SourceIndisponible(f"{hote} : {erreur} ({url})")


def texte(url: str, codage: str = "utf-8", **kw) -> str:
    return telecharger(url, **kw).decode(codage, errors="replace")


def en_json(url: str, **kw):
    return json.loads(telecharger(url, **kw).decode("utf-8-sig"))
