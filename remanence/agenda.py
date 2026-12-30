"""Dates des prochaines annonces, lues sur les calendriers officiels.

Ces dates ne servent qu'à l'écran « Préparer une idée » : le modèle ne les voit pas. Une date n'est
retenue que si l'organisme l'écrit lui-même. Rien n'est déduit d'une règle ou des mois passés : sans
source officielle lisible, l'indicateur n'a pas de date et l'application affiche « date non connue ».
"""
from __future__ import annotations

import datetime as dt
import json
import re
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from . import taux_officiels
from .chemins import AGENDA
from .fichiers import ecrire_texte
from .sources import http
from .sources.calendriers import MOIS_EN, _brut, _utc
from .sources.decisions import HEURES

NY, LUX, LONDRES = "America/New_York", "Europe/Luxembourg", "Europe/London"
FRAIS = 12 * 3600
FRAIS_TAUX = 3600  # un jour de décision, douze heures seraient trop longues


def _mois(nom: str) -> int:
    return MOIS_EN[nom[:3].lower()]


def _decision(devise: str, annee: int, mois: str, jour: str) -> pd.Timestamp:
    return _utc(pd.Timestamp(int(annee), _mois(mois), int(jour)), *HEURES[devise])


def _tranches(texte: str, motif: str) -> list[tuple[int, str]]:
    """Découpe une page en morceaux, un par année annoncée par un titre."""
    m = list(re.finditer(motif, texte))
    return [(int(a.group(1)), texte[a.end():(b.start() if b else len(texte))]) for a, b in zip(m, m[1:] + [None])]


# Chaque lecteur reçoit la page brute et renvoie {indicateur: [(date, provisoire)]}.
def lire_fed(page: str) -> dict:
    """Le dernier jour de chaque réunion. La page se lit case par case : une note en bas cite aussi l'année d'après."""
    s = []
    for annee, t in _tranches(page, r"(\d{4}) FOMC Meetings"):
        for bloc in re.split(r"fomc-meeting__month", t)[1:]:
            mois = re.search(r"<strong>([A-Z][a-z]+)(?:/([A-Z][a-z]+))?</strong>", bloc)
            jour = re.search(r"fomc-meeting__date[^>]*>\s*\d{1,2}-(\d{1,2})\*?\s*<", bloc)
            if mois and jour and "Strategy Meeting" not in bloc:
                s.append((_decision("USD", annee, mois.group(2) or mois.group(1), jour.group(1)), False))
    return {"USD.taux": s}


def lire_g17(page: str) -> dict:
    j = re.findall(r"[A-Z][a-z]+ \d{4} (\d{1,2}-[A-Z][a-z]+-\d{4})", _brut(page))
    return {"USD.production": [(_utc(pd.to_datetime(x, format="%d-%B-%Y"), "09:15", NY), False) for x in j]}


def lire_bea(page: str) -> dict:
    s = []
    for annee, t in _tranches(_brut(page), r"\bYear (\d{4}) Release"):
        for mois, jour, heure in re.findall(r"([A-Z][a-z]+) (\d{1,2}) (\d{1,2}:\d\d) AM (?:N ews|News) GDP \(Advance Estimate\)", t):
            s.append((_utc(pd.Timestamp(annee, _mois(mois), int(jour)), heure, NY), False))
    return {"USD.pib": s}


def lire_philadelphie(page: str) -> dict:
    j = re.findall(r"([A-Z][a-z]{2}) (\d{1,2}) (\d{4}) [A-Z][a-z]+ Manufacturing Business Outlook Survey", _brut(page))
    return {"USD.philly": [(_utc(pd.Timestamp(int(a), _mois(m), int(d)), "08:30", NY), False) for m, d, a in j]}


def lire_bce(page: str) -> dict:
    j = re.findall(r"(\d\d/\d\d/\d{4}) Governing Council of the ECB: monetary policy meeting[^/]{0,60}\(Day 2\)", _brut(page))
    return {"EUR.taux": [(_utc(pd.to_datetime(x, format="%d/%m/%Y"), *HEURES["EUR"]), False) for x in j]}


TITRES_EUROSTAT = {"EUR.cpi": "Flash estimate inflation euro area", "EUR.chomage": "Unemployment",
                   "EUR.pib": "Preliminary flash estimate GDP - EU and euro area",
                   "EUR.production": "Industrial production", "EUR.ventes": "Retail trade"}


def lire_eurostat(page: str) -> dict:
    evenements = [x for x in json.loads(page) if x.get("euroind")]
    return {code: [(_utc(x["start"][:10], "11:00", LUX), bool(x.get("preliminary"))) for x in evenements if x["title"].strip() == titre]
            for code, titre in TITRES_EUROSTAT.items()}


def lire_boe(page: str) -> dict:
    s = []
    t = _brut(page)
    m = list(re.finditer(r"(\d{4}) (confirmed|provisional) dates", t))
    for a, b in zip(m, m[1:] + [None]):
        for jour, mois in re.findall(r"[A-Z][a-z]+day (\d{1,2}) ([A-Z][a-z]+) [A-Z][a-z]+ MPC Summary", t[a.end():(b.start() if b else len(t))]):
            s.append((_decision("GBP", int(a.group(1)), mois, jour), a.group(2) == "provisional"))
    return {"GBP.taux": s}


TITRES_ONS = {"GBP.cpi": r"Consumer price inflation ?, UK: [A-Z][a-z]+ \d{4}$",
              "GBP.chomage": r"(?:UK )?Labour Market(?: overview, UK)? ?:? [A-Z][a-z]+ \d{4}$",
              "GBP.pib": r"GDP first quarterly estimate ?, UK: [A-Z][a-z]+ to [A-Z][a-z]+ \d{4}$"}


def lire_ons(page: str) -> dict:
    t = _brut(page)
    i = t.find("Add to calendar")
    s = {}
    for titre, quand, etat in re.findall(r"(.{5,160}?) Release date: (\d{1,2} \w+ \d{4} \d{1,2}:\d\d\s?[ap]m) \| (Confirmed|Provisional)", t[i + 15:] if i >= 0 else t):
        for code, motif in TITRES_ONS.items():
            if re.match(motif, titre.strip()):
                jour = pd.to_datetime(quand.replace(" am", "am").replace(" pm", "pm"), format="%d %B %Y %I:%M%p")
                s.setdefault(code, []).append((jour.tz_localize(LONDRES).tz_convert("UTC"), etat == "Provisional"))
    return s


def lire_boj(page: str) -> dict:
    s = []
    for annee, t in _tranches(_brut(page), r"Table : (\d{4})"):
        for m1, m2, j in re.findall(r"([A-Z][a-z]{2,8})\.? \d{1,2} \([A-Za-z.]+\), (?:([A-Z][a-z]{2,8})\.? )?(\d{1,2}) \([A-Za-z.]+\)", t):
            s.append((_decision("JPY", annee, m2 or m1, j), False))
    return {"JPY.taux": s}


def lire_bns(page: str) -> dict:
    j = re.findall(r"(\d\d\.\d\d\.\d{4}) (\d\d:\d\d) Monetary policy assessment of [^(]{5,30}\(press release\)", _brut(page))
    return {"CHF.taux": [(_utc(pd.to_datetime(x, format="%d.%m.%Y"), h, "Europe/Zurich"), False) for x, h in j]}


TITRES_STATCAN = {"CAD.cpi": "Consumer Price Index", "CAD.chomage": "Labour Force Survey",
                  "CAD.pib": "Gross domestic product, income and expenditure"}


def lire_statcan(page: str) -> dict:
    lignes = json.loads(page)
    return {code: [(_utc(x["date"][:10], "08:30", "America/Toronto"), False) for x in lignes if x.get("title") == titre]
            for code, titre in TITRES_STATCAN.items()}


def lire_rba(page: str) -> dict:
    s = []
    for bloc in re.findall(r"(?s)<table.*?</table>", page):
        titre = re.search(r"Board meeting schedule\s+(\d{4})", bloc)
        if not titre or bloc.find("Monetary Policy Board") > bloc.find("Payments System Board"):
            continue
        for ligne in re.findall(r"(?s)<tr>(.*?)</tr>", bloc):
            cases = [_brut(x) for x in re.findall(r"(?s)<td[^>]*>(.*?)</td>", ligne)]
            m = re.match(r"\d{1,2}(?: [A-Z][a-z]+)? ?[–-] ?(\d{1,2}) ([A-Z][a-z]+)", cases[0]) if cases else None
            if m:
                s.append((_decision("AUD", int(titre.group(1)), m.group(2), m.group(1)), False))
    return {"AUD.taux": s}


def _ons(mots: str) -> str:
    return ("https://www.ons.gov.uk/releasecalendar?release-type=type-upcoming&limit=100&page=1&sort=date-oldest&keywords="
            + mots.replace(" ", "%20"))


def _eurostat() -> str:
    j = dt.date.today()
    return (f"https://ec.europa.eu/eurostat/o/calendars/eventsJson?start={j}T00%3A00%3A00Z"
            f"&end={j + dt.timedelta(days=200)}T00%3A00%3A00Z&theme=0&category=0&keywords=")


# organisme, page à montrer au lecteur, adresses lues, lecteur
CALENDRIERS = [
    ("Réserve fédérale", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", None, lire_fed),
    ("Réserve fédérale", "https://www.federalreserve.gov/releases/g17/release_dates.htm", None, lire_g17),
    ("Bureau of Economic Analysis", "https://www.bea.gov/news/schedule",
     ["https://www.bea.gov/news/schedule/full", "https://www.bea.gov/news/schedule/next-year"], lire_bea),
    ("Fed de Philadelphie", "https://www.philadelphiafed.org/surveys-and-data/regional-economic-analysis/manufacturing-business-outlook-survey",
     None, lire_philadelphie),
    ("Banque centrale européenne", "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html", None, lire_bce),
    ("Eurostat", "https://ec.europa.eu/eurostat/news/release-calendar", _eurostat, lire_eurostat),
    ("Banque d'Angleterre", "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates", None, lire_boe),
    ("Office for National Statistics", "https://www.ons.gov.uk/releasecalendar",
     [_ons("consumer price inflation"), _ons("labour market overview"), _ons("GDP first quarterly estimate")], lire_ons),
    ("Banque du Japon", "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm", None, lire_boj),
    ("Banque nationale suisse", "https://www.snb.ch/en/services-events/digital-services/event-schedule", None, lire_bns),
    ("Statistique Canada", "https://www150.statcan.gc.ca/n1/dai-quo/cal1-eng.htm",
     ["https://www150.statcan.gc.ca/n1/dai-quo/ssi/homepage/schedule-key_indicators-eng.json"], lire_statcan),
    ("Reserve Bank of Australia", "https://www.rba.gov.au/schedules-events/board-meeting-schedules.html", None, lire_rba),
]


def lire(fichier=None) -> dict:
    try:
        return json.loads((fichier or AGENDA).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"releve": None, "dates": {}}


def relever(dire=print, maintenant: pd.Timestamp | None = None) -> dict:
    """Lit tous les calendriers. Une source muette garde ses dernières dates, elle n'en invente pas."""
    maintenant = maintenant or pd.Timestamp.now(tz="UTC")
    limite = maintenant + pd.Timedelta(days=400)
    dates = dict(lire()["dates"])

    def un(calendrier):
        nom, lien, adresses, lecteur = calendrier
        adresses = adresses() if callable(adresses) else adresses
        trouve, reponses = {}, 0
        for u in [adresses] if isinstance(adresses, str) else adresses or [lien]:
            try:
                for code, l in lecteur(http.texte(u, validite=FRAIS, delai=30, essais=2)).items():
                    trouve.setdefault(code, []).extend(l)
                reponses += 1
            except Exception as e:  # une source muette ne doit pas empêcher les autres
                dire(f"  Calendrier {nom} : indisponible ({type(e).__name__})")
        for code, l in trouve.items():
            futures = sorted({(t, p) for t, p in l if maintenant < t < limite})
            if futures:
                dates[code] = {"source": nom, "lien": lien, "dates": [
                    {"quand": f"{t:%Y-%m-%dT%H:%MZ}", "provisoire": p} for t, p in futures[:6]]}
        return reponses

    with ThreadPoolExecutor(6) as ex:
        if not sum(ex.map(un, CALENDRIERS)):
            raise RuntimeError("aucun calendrier officiel ne répond, vérifiez la connexion Internet")
    taux = taux_officiels.relever(lire().get("taux", {}), FRAIS_TAUX, dire, maintenant)
    a = {"releve": f"{maintenant:%Y-%m-%dT%H:%M:%SZ}", "dates": dict(sorted(dates.items())), "taux": taux}
    ecrire_texte(AGENDA, json.dumps(a, ensure_ascii=False, indent=1))
    dire(f"  Prochaines annonces : {len(dates)} indicateurs ont une date officielle")
    dire(f"  Taux directeurs : {len(taux)} banques centrales lues")
    return a
