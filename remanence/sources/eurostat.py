"""Zone euro : dates du calendrier d'Eurostat, chiffres de son service de données, sinon du communiqué du jour.

L'historique livré avec le projet n'est jamais relu : seules les annonces qui n'y sont pas encore sont cherchées.
Tout ce qui est lu ici est ouvert aux programmes : https://ec.europa.eu/robots.txt

Le modèle a besoin du chiffre publié le jour même, or le service de données ne garde pas ses anciennes versions :
1. ses données datent de la minute de l'annonce : son chiffre est la première publication ;
2. sinon, le communiqué, qui reste en ligne tel quel, donne la première publication ;
3. sinon, ou si le communiqué a été corrigé après coup, le chiffre est gardé mais marqué « actuelle ».
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import pandas as pd

from . import http
from .calendriers import _brut, _utc


@dataclass(frozen=True)
class Serie:
    titre: str    # dans le calendrier
    theme: int    # premier chiffre de l'adresse du communiqué
    jeu: str      # dans le service de données
    sujet: str    # dans le titre du communiqué


SERIES = {
    "EUR.cpi": Serie("Flash estimate inflation euro area", 2, "prc_hicp_minr?unit=RCH_A&coicop18=TOTAL", r"^Euro area (?:annual )?inflation\b"),
    "EUR.chomage": Serie("Unemployment", 3, "une_rt_m?s_adj=SA&age=TOTAL&sex=T&unit=PC_ACT", r"^Euro area unemployment\b"),
    "EUR.pib": Serie("Preliminary flash estimate GDP - EU and euro area", 2, "namq_10_gdp?s_adj=SCA&na_item=B1GQ&unit=CLV_PCH_PRE", r"^GDP\b"),
    "EUR.production": Serie("Industrial production", 4, "sts_inpr_m?s_adj=SCA&nace_r2=B-D&unit=PCH_PRE&indic_bt=PRD", r"^Industrial production\b"),
    "EUR.ventes": Serie("Retail trade", 4, "sts_trtu_m?s_adj=SCA&nace_r2=G47&unit=PCH_PRE&indic_bt=VOL_SLS", r"^Volume of retail trade\b"),
}
MOIS = "January February March April May June July August September October November December".split()
TRIMESTRES = ("first", "second", "third", "fourth")
_CALENDRIER = "https://ec.europa.eu/eurostat/o/calendars/eventsJson?start={:%Y-%m-%d}T00%3A00%3A00Z&end={:%Y-%m-%d}T00%3A00%3A00Z&theme=0&category=0&keywords="
_SERVICE = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{}&sinceTimePeriod={}"
_COMMUNIQUE = "https://ec.europa.eu/eurostat/web/products-euro-indicators/w/{}-{:%d%m%Y}-{}"


def maintenant() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def _periode(texte: str) -> pd.Period:
    """« October 2026 » ou « Q3/2026 »."""
    if m := re.fullmatch(r"Q(\d)/(\d{4})", texte.strip()):
        return pd.Period(f"{m[2]}Q{m[1]}", "Q")
    mois, annee = texte.split()
    return pd.Period(year=int(annee), month=MOIS.index(mois) + 1, freq="M")


def _en_anglais(p: pd.Period) -> str:
    return f"{TRIMESTRES[p.quarter - 1]} quarter of {p.year}" if p.freqstr.startswith("Q") else f"{MOIS[p.month - 1]} {p.year}"


@lru_cache(maxsize=8)
def calendrier(depuis: pd.Timestamp) -> list[tuple[str, pd.Period, pd.Timestamp]]:
    """Annonces déjà faites : série, période, date et heure officielles."""
    fin = maintenant()
    codes = {s.titre: c for c, s in SERIES.items()}
    sortie = []
    for x in http.en_json(_CALENDRIER.format(depuis, fin + pd.Timedelta(days=1)), validite=3600):
        code = codes.get(x["title"].strip())
        quand = _utc(x["start"][:10], "11:00", "Europe/Luxembourg")
        if x.get("euroind") and code and quand <= fin:
            sortie.append((code, _periode(x["period"]), quand))
    return sortie


def lire_service(j: dict, periode: pd.Period, quand: pd.Timestamp) -> tuple[float, bool] | None:
    """Chiffre de la zone euro, et s'il date bien de l'annonce : données de la même minute, et rien de plus récent."""
    zones, temps = j["dimension"]["geo"]["category"], j["dimension"]["time"]["category"]["index"]
    if len(temps) * len(zones["index"]) != pd.Series(j["size"]).prod() or j["id"][-2:] != ["geo", "time"]:
        return None  # autre chose que la seule série demandée
    lus = {}
    for z, nom in zones.get("label", {}).items():
        # « Euro area – 21 countries (from 2026) » : la composition en vigueur pendant la période, celle du communiqué
        m = re.match(r"EA\d\d$", z) and re.search(r"\((?:from (\d{4})|(\d{4})-(\d{4}))\)", nom)
        if m and int(m[1] or m[2]) <= periode.year <= int(m[3] or 9999) and z in zones["index"]:
            lus = {pd.Period(t.replace("-Q", "Q")): j["value"].get(str(zones["index"][z] * len(temps) + i)) for t, i in temps.items()}
    if lus.get(periode) is None:
        return None
    meme_minute = abs(pd.Timestamp(j["updated"]) - quand) < pd.Timedelta(minutes=1)
    return float(lus[periode]), meme_minute and periode == max(p for p, x in lus.items() if x is not None)


def _variation(texte: str) -> float | None:
    """« up by 0.3% », « decreased by 0.2% », « stable » -> nombre signé."""
    m = re.search(r"\b(stable|unchanged)\b|\b(up|increased|grew|rose)\b[^%]*?(\d+\.\d)\s?%|\b(down|decreased|fell|declined|contracted)\b[^%]*?(\d+\.\d)\s?%", texte, re.I)
    if not m:
        return None
    return 0.0 if m[1] else float(m[3]) if m[2] else -float(m[5])


def _taux(texte: str, motif: str) -> float | None:
    m = re.search(motif + r"\s*([-−–]?)\s?(\d+\.\d)\s?%", texte)
    return m and float(m[2]) * (-1 if m[1] else 1)


def lire_communique(page: str, code: str, periode: pd.Period, quand: pd.Timestamp) -> tuple[float, bool] | None:
    """Chiffre de la zone euro, et si la page a été corrigée après coup.

    Le jour, la période et le sujet doivent être ceux de l'annonce, et le titre dire la même chose que la première phrase.
    """
    m = re.search(r"<title>(.*?)</title>", page, re.S)
    titre, texte = _brut(m[1]).split(" - Euro indicators")[0] if m else "", _brut(page)
    jour = quand.tz_convert("Europe/Luxembourg")
    debut = re.search(r"Euro indicators (\d{1,2}) ([A-Z][a-z]+) (\d{4})\b(.*?)\bOverview (?=In |Euro area )(.{1,400})", texte)
    if not debut or not re.search(SERIES[code].sujet, titre) or debut.groups()[:3] != (str(jour.day), MOIS[jour.month - 1], str(jour.year)):
        return None
    phrase = debut[5]
    if code == "EUR.cpi":
        a, b = _taux(titre, r"\b(?:to|at)"), _taux(phrase, r"\bexpected to be")
        bonne = re.search(rf"% in {_en_anglais(periode)}\b", phrase)
    else:
        bonne = re.match(rf"In (?:the )?{_en_anglais(periode)}\b", phrase)
        if code == "EUR.chomage":
            a, b = _taux(titre, r"\bat"), _taux(phrase, r"\bunemployment rate was")
        else:
            a, b = (_variation(t.split("euro area")[0]) if "euro area" in t else None for t in (titre, phrase))
    if not bonne or a is None or a != b:
        return None
    return a, bool(re.search(r"corrigendum|erratum|\bcorrected\b", debut[4], re.I))


def _communique(code: str, periode: pd.Period, quand: pd.Timestamp) -> tuple[float, bool] | None:
    for lettre in ("ap", "bp", "cp"):  # premier, deuxième, troisième communiqué du thème ce jour-là
        adresse = _COMMUNIQUE.format(SERIES[code].theme, quand.tz_convert("Europe/Luxembourg"), lettre)
        # une page absente renvoie vers la page de connexion, fermée aux robots : on n'y va pas
        lu = lire_communique(http.texte(adresse, validite=3600, accepter_404=True, suivre=False), code, periode, quand)
        if lu:
            return lu
    return None


def nouveautes(code: str, derniere: pd.Timestamp, connues: dict) -> list[tuple[pd.Period, pd.Timestamp, float, str]]:
    """Période, date, chiffre et qualité des annonces à ajouter.

    « connues » : qualité du chiffre déjà gardé pour chaque période. Une première publication est définitive ; un chiffre
    marqué « actuelle » est remplacé dès que le communiqué du jour peut être lu, et seulement alors.
    """
    depuis = (derniere - pd.Timedelta(days=200)).normalize().replace(day=1)
    annonces = [(p, q) for c, p, q in calendrier(depuis) if c == code]
    if not annonces:
        raise http.SourceIndisponible("le calendrier d'Eurostat ne donne aucune annonce")
    a_lire = [(p, q) for p, q in annonces if connues.get(p) != "premiere"]
    if not a_lire:
        return []
    premiere = min(p for p, _ in a_lire)
    try:
        j = http.en_json(_SERVICE.format(SERIES[code].jeu, str(premiere).replace("Q", "-Q")), validite=600)
    except http.SourceIndisponible:
        j = None
    sortie = []
    for p, quand in a_lire:
        s = j and lire_service(j, p, quand)
        if s and s[1]:
            sortie.append((p, quand, s[0], "premiere"))
            continue
        try:
            c = _communique(code, p, quand)
        except http.SourceIndisponible:
            c = None
        if c:
            sortie.append((p, quand, c[0], "actuelle" if c[1] else "premiere"))
        elif s:
            sortie.append((p, quand, s[0], "actuelle"))
    sortie = [x for x in sortie if x[3] == "premiere" or x[0] not in connues]
    attendues = [str(p) for p, q in a_lire if p not in connues and maintenant() - q > pd.Timedelta(days=1)]
    if attendues and not sortie:
        raise http.SourceIndisponible(f"aucun chiffre pour {', '.join(attendues)}")
    return sortie
