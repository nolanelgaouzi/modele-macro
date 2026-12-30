"""Taux directeurs lus chez les banques centrales elles-mêmes, pour l'écran « Préparer une idée ».

La BRI, source du modèle, publie ses taux avec une à deux semaines de retard. Entre-temps, l'écran
complète avec ce relevé : le niveau, et la date où il entre en vigueur, tels que chaque banque les donne.
Le modèle et le test sur le passé ne lisent jamais ce fichier.

La banque de Nouvelle-Zélande refuse la lecture automatique : son taux reste celui de la BRI.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from .sources import http
from .sources.calendriers import _brut

GARDES = 12  # derniers changements conservés


def _suite(points) -> list[tuple[str, float]]:
    """Garde les seuls changements, du plus ancien au plus récent. Une page illisible donne une liste vide."""
    s = []
    for jour, niveau in sorted({(pd.Timestamp(j), round(float(v), 4)) for j, v in points}):
        if not -5 < niveau < 30:
            return []
        if not s or s[-1][1] != niveau:
            s.append((f"{jour:%Y-%m-%d}", niveau))
    return s


def lire_fed(page: str) -> list:
    """La fourchette et son jour d'entrée en vigueur. Comme la BRI, on retient le milieu de la fourchette."""
    m, s = list(re.finditer(r"(\d{4}) Date Increase Decrease Level \(%\)", t := _brut(page))), []
    for a, b in zip(m, m[1:] + [None]):
        for mois, jour, bas, haut in re.findall(r"([A-Z][a-z]+) (\d{1,2})(?: \S+){2,3} (\d{1,2}(?:\.\d+)?)-(\d{1,2}\.\d+)", t[a.end():(b.start() if b else len(t))]):
            s.append((f"{jour} {mois} {a.group(1)}", (float(bas) + float(haut)) / 2))
    return _suite(s)


def lire_bce(page: str) -> list:
    return _suite((x["TIME_PERIOD"], x["OBS_VALUE"]) for x in csv.DictReader(io.StringIO(page)) if x.get("OBS_VALUE"))


def lire_boe(page: str) -> list:
    return _suite((pd.to_datetime(j, format="%d %b %y"), v) for j, v in re.findall(r"\b(\d\d [A-Z][a-z]{2} \d\d) (\d{1,2}\.\d+)", _brut(page)))


def lire_boj(page: str) -> list:
    """La page donne le taux des prêts de base, 0,25 point au-dessus du taux directeur depuis août 2024.

    L'écran vérifie que le résultat retombe sur le niveau de la BRI avant de s'en servir.
    """
    return _suite((j.replace(".", ""), float(v) - 0.25) for j, v in re.findall(r"\b([A-Z][a-z]{2}\. \d{1,2}, \d{4}) (\d\.\d\d)\b", _brut(page))
                  if pd.Timestamp(j.replace(".", "")) >= pd.Timestamp("2024-08-01"))


def lire_bns(page: str) -> list:
    return _suite(re.findall(r'"(\d{4}-\d\d-\d\d)";"LZ";"(-?[\d.]+)"', page))


def lire_bdc(page: str) -> list:
    return _suite((x["d"], x["V39079"]["v"]) for x in json.loads(page)["observations"] if x.get("V39079", {}).get("v"))


def lire_rba(page: str) -> list:
    return _suite(re.findall(r"(\d{1,2} [A-Z][a-z]{2} \d{4}) [+\-−]?\d\.\d\d (\d{1,2}\.\d\d)\b", _brut(page)))


def _depuis() -> str:
    return f"{dt.date.today().year - 1}-01-01"


# devise, banque, page à montrer au lecteur, adresse lue si elle est différente, lecteur
BANQUES = [
    ("USD", "Réserve fédérale", "https://www.federalreserve.gov/monetarypolicy/openmarket.htm", None, lire_fed),
    ("EUR", "Banque centrale européenne", "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/key_ecb_interest_rates/html/index.en.html",
     lambda: "https://data-api.ecb.europa.eu/service/data/FM/B.U2.EUR.4F.KR.DFR.LEV?format=csvdata&detail=dataonly", lire_bce),
    ("GBP", "Banque d'Angleterre", "https://www.bankofengland.co.uk/boeapps/database/Bank-Rate.asp", None, lire_boe),
    ("JPY", "Banque du Japon", "https://www.boj.or.jp/en/statistics/boj/other/discount/discount.htm", None, lire_boj),
    ("CHF", "Banque nationale suisse", "https://data.snb.ch/en/topics/snb/cube/snbgwdzid",
     lambda: f"https://data.snb.ch/api/cube/snbgwdzid/data/csv/en?fromDate={_depuis()}", lire_bns),
    ("CAD", "Banque du Canada", "https://www.bankofcanada.ca/core-functions/monetary-policy/key-interest-rate/",
     lambda: f"https://www.bankofcanada.ca/valet/observations/V39079/json?start_date={_depuis()}", lire_bdc),
    ("AUD", "Reserve Bank of Australia", "https://www.rba.gov.au/statistics/cash-rate/", None, lire_rba),
]


def relever(anciens: dict, validite: int, dire=print, maintenant: pd.Timestamp | None = None) -> dict:
    """Une banque muette garde son dernier relevé, avec sa date : rien n'est inventé."""
    heure = f"{maintenant or pd.Timestamp.now(tz='UTC'):%Y-%m-%dT%H:%M:%SZ}"

    def une(banque):
        devise, nom, lien, adresse, lecteur = banque
        try:
            s = lecteur(http.texte(adresse() if adresse else lien, validite=validite, delai=30, essais=2))
            if not s:
                raise ValueError("page illisible")
            return devise, {"banque": nom, "lien": lien, "releve": heure, "changements": [list(x) for x in s[-GARDES:]]}
        except Exception as e:  # une source muette ne doit pas empêcher les autres
            dire(f"  Taux directeur, {nom} : indisponible ({type(e).__name__})")
            return devise, anciens.get(devise)

    with ThreadPoolExecutor(6) as ex:
        return {d: x for d, x in ex.map(une, BANQUES) if x}
