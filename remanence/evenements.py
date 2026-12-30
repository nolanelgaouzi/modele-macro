"""Construit la liste des annonces : date, chiffre du jour, niveau connu la veille.

Deux garanties, portées par chaque ligne :
* q_date   « exacte »    : heure lue sur le site de l'institut ou de la banque centrale
           « calculee »  : règle officielle de calendrier
           « prudente »  : date plafond ; l'annonce entre en retard dans le score, jamais en avance
* q_valeur « premiere »  : chiffre tel que publié le jour même
           « non_revisee » : série que l'institut ne révise pas
           « actuelle »  : série d'aujourd'hui, qui a pu être légèrement révisée
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from .indicateurs import INDICATEURS
from .sources import calendriers as cal
from .sources import decisions as dec
from .sources import enquetes as enq
from .sources import eurostat, millesimes
from .sources.calendriers import _utc
from .sources.http import SourceIndisponible

COLONNES = ["indicateur", "periode", "publie", "valeur", "precedent", "mois", "sortant",
            "attendu", "q_date", "q_valeur"]


def _ouvre(t: pd.Timestamp) -> pd.Timestamp:
    """Premier jour ouvré à partir de t."""
    return t if t.dayofweek < 5 else t + pd.offsets.BDay(1)


def _fin_mois(p: pd.Period) -> pd.Timestamp:
    """Dernier jour ouvré du mois, 21 h UTC : rien de l'édition n'est encore inconnu à cette heure."""
    j = p.end_time.normalize()
    while j.dayofweek > 4:
        j -= pd.Timedelta(days=1)
    return j.tz_localize("UTC") + pd.Timedelta(hours=21)


def premieres(t: pd.DataFrame, transfo: str, annualise: bool = False) -> pd.DataFrame:
    """Première publication de chaque période dans un tableau période × édition.

    La transformation (variation, glissement) est calculée à l'intérieur de l'édition où
    le chiffre apparaît ; le chiffre « précédent » vient de l'édition d'avant, donc de ce
    que tout le monde connaissait la veille.
    """
    a = t.to_numpy(float)
    k = 12 if t.index.freqstr.startswith("M") else 4
    editions, lignes = t.columns, []
    vu = ~np.isnan(a)
    retard = []
    for i, p in enumerate(t.index):
        if not vu[i].any():
            continue
        j = int(np.argmax(vu[i]))
        if j == 0:
            continue
        retard.append((i, j, (editions[j] - p.asfreq("M", "end")).n))
    if not retard:
        return pd.DataFrame(columns=["edition", "valeur", "precedent", "mois", "sortant"])
    normal = np.median([r[2] for r in retard])

    def pct(i1, i0, j):
        if i0 < 0 or np.isnan(a[i1, j]) or np.isnan(a[i0, j]) or a[i0, j] == 0:
            return np.nan
        return 100 * (a[i1, j] / a[i0, j] - 1)
    for i, j, r in retard:
        if r > normal + 2 or r < 1 or i == 0:  # r < 1 : édition antérieure à la fin de la période, erreur d'archive
            continue
        mois = sortant = np.nan
        if transfo == "glissement":
            valeur = pct(i, i - k, j)
            precedent = pct(i - 1, i - 1 - k, j - 1)
            if np.isnan(precedent):
                precedent = pct(i - 1, i - 1 - k, j)
            mois = pct(i, i - 1, j)
            sortant = pct(i - k, i - k - 1, j - 1)
        elif transfo == "croissance":
            valeur, precedent = pct(i, i - 1, j), pct(i - 1, i - 2, j - 1)
            if annualise:
                valeur, precedent = (100 * ((1 + x / 100) ** 4 - 1) for x in (valeur, precedent))
        elif transfo == "difference":
            valeur = a[i, j] - a[i - 1, j]
            precedent = a[i - 1, j - 1] - a[i - 2, j - 1]
        else:
            valeur = a[i, j]
            precedent = a[i - 1, j - 1] if not np.isnan(a[i - 1, j - 1]) else a[i - 1, j]
        if np.isnan(valeur):
            continue
        lignes.append((t.index[i], editions[j], valeur, precedent, mois, sortant))
    return pd.DataFrame(lignes, columns=["periode", "edition", "valeur", "precedent", "mois", "sortant"]
                        ).set_index("periode")


def _dater(d: pd.DataFrame, exactes: pd.Series | None = None, calculees: pd.Series | None = None,
           delai_max: int | None = None, retards: tuple[int, ...] = (0, 1)) -> pd.DataFrame:
    """Date exacte si elle existe, sinon règle officielle, sinon date plafond.

    Une date n'est retenue que si le millésime la confirme : le chiffre doit apparaître dans
    l'édition du même mois, ou du mois suivant pour l'OCDE qui archive avec retard. C'est ce
    qui rattrape les fermetures de l'administration américaine et les pages republiées.

    delai_max : nombre de jours après la période au bout desquels l'institut a toujours publié.
    """
    publie, q = [], []
    for p, r in d.iterrows():
        plafond = _fin_mois(r["edition"])
        if delai_max:
            borne = _ouvre(p.end_time.normalize() + pd.Timedelta(days=delai_max)).tz_localize("UTC") + pd.Timedelta(hours=21)
            if pd.Period(borne.tz_localize(None), "M") >= r["edition"]:
                plafond = min(plafond, borne)
        choix = (plafond, "prudente")
        for serie, etiquette in ((calculees, "calculee"), (exactes, "exacte")):
            if serie is not None and p in serie.index:
                quand = serie[p]
                if (r["edition"] - pd.Period(quand.tz_localize(None), "M")).n in retards:
                    choix = (quand, etiquette)
        publie.append(choix[0])
        q.append(choix[1])
    d = d.copy()
    d["publie"], d["q_date"] = pd.to_datetime(publie, utc=True), q
    d["q_valeur"] = "premiere"
    return d.drop(columns="edition")


def _finir(code: str, d: pd.DataFrame) -> pd.DataFrame:
    d.index.name = "periode"
    d = d.reset_index()
    d["indicateur"] = code
    for c in COLONNES:
        if c not in d:
            d[c] = np.nan
    d["periode"] = d["periode"].astype(str)
    return d[COLONNES].dropna(subset=["valeur", "publie"]).sort_values("publie")


def _ocde(devise, mesure, freq, transfo, exactes=None, calculees=None, annualise=False, delai_max=None):
    return _dater(premieres(millesimes.ocde(devise, mesure, freq), transfo, annualise), exactes, calculees, delai_max)


def _completer(d: pd.DataFrame, devise: str, dates: pd.Series) -> pd.DataFrame:
    """Ajoute les tout derniers mois d'inflation, que l'OCDE archive avec retard.

    L'indice brut des prix n'est pas révisé. On vérifie d'abord que les deux sources
    disent la même chose sur les trois dernières années ; sinon on n'ajoute rien.
    """
    try:
        suite = _prix_bruts(devise, "_T", lambda p: dates.get(p, _fin_mois(p + 1)),
                            lambda p: "exacte" if p in dates.index else "prudente")
    except SourceIndisponible:
        return d
    commun = d.index.intersection(suite.index)[-36:]
    if len(commun) < 24 or (d.loc[commun, "valeur"] - suite.loc[commun, "valeur"]).abs().max() > 0.11:
        return d
    return pd.concat([d, suite[suite.index > d.index[-1]]])


# --- États-Unis -----------------------------------------------------------------
# Rapports sur l'emploi retardés par les fermetures de l'administration fédérale.
RETARDS_BLS = {"2013-09": "2013-10-22", "2013-10": "2013-11-08",
               "2025-09": "2025-11-20", "2025-10": "2025-12-16", "2025-11": "2025-12-16"}


def _usd_emploi_dates():
    regle = cal.premier_vendredi("1998-12", pd.Period(pd.Timestamp.now(), "M"))
    exactes = cal.gdpnow_dates("employment situation", 1, "08:30")
    for p, jour in RETARDS_BLS.items():
        regle[pd.Period(p, "M")] = _utc(jour, "08:30", "America/New_York")
        exactes = exactes.drop(pd.Period(p, "M"), errors="ignore")
    return exactes, regle


def usd_cpi():
    c = cal.cleveland_cpi()
    c = c[c["mesure"] == "coeur"].set_index("periode").sort_index()
    recent = pd.DataFrame({"valeur": c["valeur"], "precedent": c["valeur"].shift(1), "publie": c["publie"],
                           "attendu": c["attendu"], "q_date": "exacte", "q_valeur": "premiere"})
    ancien = _dater(premieres(millesimes.philadelphie("PCPIX"), "croissance"))
    return pd.concat([ancien[ancien.index < recent.index[0]], recent])


def usd_nfp():
    exactes, regle = _usd_emploi_dates()
    return _dater(premieres(millesimes.philadelphie("EMPLOY").loc["1990":], "difference"), exactes, regle, retards=(0,))


def usd_chomage():
    exactes, regle = _usd_emploi_dates()
    return _ocde("USD", "UNEMP", "M", "niveau", exactes, regle)


def usd_pib():
    g = cal.gdpnow_pib()
    recent = pd.DataFrame({"valeur": g["valeur"], "precedent": g["valeur"].shift(1), "publie": g["publie"],
                           "attendu": g["attendu"], "q_date": "exacte", "q_valeur": "premiere"})
    recent = recent[recent["publie"] <= pd.Timestamp.now(tz="UTC")]
    ancien = _ocde("USD", "B1GQ_Q", "Q", "croissance", annualise=True)
    return pd.concat([ancien[ancien.index < recent.index[0]], recent])


def usd_production():
    d = premieres(millesimes.philadelphie("IPT").loc["1990":], "croissance")
    dates = cal.gdpnow_dates("industrial production", 1, "09:15")
    # deux mois publiés d'un coup : calendrier perturbé, on ne sait plus lequel la date désigne
    dates = dates.drop(d.index[d["edition"].duplicated(keep=False)], errors="ignore")
    return _dater(d, dates, retards=(0,))


def usd_philly():
    s = millesimes.enquete_philadelphie().loc["1998":]
    d = pd.DataFrame({"valeur": s, "precedent": s.shift(1)}).iloc[1:]
    d["publie"] = cal.troisieme_jeudi("1998-01", s.index[-1]).reindex(d.index)
    # avant 2014, la publication avait lieu à midi puis à 10 h : on la compte après le prix de midi
    vieux = d.index < pd.Period("2014-01", "M")
    d.loc[vieux, "publie"] += pd.Timedelta(hours=6)
    d["q_date"] = np.where(vieux, "prudente", "calculee")
    d["q_valeur"] = "actuelle"
    return d


# --- Zone euro ------------------------------------------------------------------
def zone_euro(code: str, acquis: pd.DataFrame) -> pd.DataFrame:
    """L'historique gardé tel quel, complété par les annonces plus récentes. Une première publication n'est jamais remplacée."""
    d = acquis.assign(periode=pd.PeriodIndex(acquis["periode"], freq="Q" if code == "EUR.pib" else "M")).set_index("periode").sort_index()
    neuf = eurostat.nouveautes(code, d["publie"].max(), d["q_valeur"].to_dict())
    for p, quand, valeur, qualite in neuf:
        d.loc[p, ["publie", "valeur", "q_date", "q_valeur"]] = [quand, valeur, "exacte", qualite]
    d = d.sort_index()
    for p in {x for n in neuf for x in (n[0], n[0] + 1)} & set(d.index):
        d.loc[p, "precedent"] = d["valeur"].get(p - 1, np.nan)
    if code == "EUR.cpi":
        # saison et mois sortant : indice brut, qui passe de l'estimation rapide au chiffre complet après quinze jours
        mm = 100 * enq.ipch_zone_euro().pct_change()
        for p in {*d.index[-2:], *(n[0] for n in neuf)}:
            d.loc[p, ["mois", "sortant"]] = [mm.get(p, np.nan), mm.get(p - 12, np.nan)]
    return d


# --- Enquêtes à date plafond ----------------------------------------------------
def _enquete(s: pd.Series, delai: int, exactes: pd.Series | None = None):
    s = s.loc["1998":]
    d = pd.DataFrame({"valeur": s, "precedent": s.shift(1)}).iloc[1:]
    plafond = pd.Series([_ouvre(p.end_time.normalize() + pd.Timedelta(days=delai)).tz_localize("UTC")
                         + pd.Timedelta(hours=21) for p in d.index], index=d.index)
    d["publie"], d["q_date"] = plafond, "prudente"
    if exactes is not None:
        connus = d.index.intersection(exactes.index)
        d.loc[connus, "publie"], d.loc[connus, "q_date"] = exactes[connus], "exacte"
    d["q_valeur"] = "actuelle"
    return d[d["publie"] <= pd.Timestamp.now(tz="UTC")]


# --- Autres pays ----------------------------------------------------------------
def _mois_vers_trimestre(s: pd.Series, decalage: int = 0) -> pd.Series:
    """Garde les dates du dernier mois de chaque trimestre."""
    garde = {(p + decalage).asfreq("Q"): t for p, t in s.items() if (p + decalage).month % 3 == 0}
    return pd.Series(garde).sort_index()


def gbp_cpi():
    dates = cal.ons("consumer price inflation", r"^(UK )?consumer price inflation", 1)
    # les millésimes de l'OCDE portent sur le CPIH ; le marché suit le CPI, dont l'indice n'est pas révisé
    x, _ = enq.serie_ons("economy/inflationandpriceindices/timeseries/d7bt/mm23")
    return _prix_bruts("GBP", "_T", lambda p: dates.get(p, _fin_mois(p + 1)),
                       lambda p: "exacte" if p in dates.index else "prudente", x.loc["1998":])


def cad_cpi():
    dates = cal.statcan()["cpi"]
    return _completer(_ocde("CAD", "CP", "M", "glissement", dates), "CAD", dates)


def gbp_chomage():
    motif = r"^(UK )?labour market( overview)?,? ?(UK)? ?:|^labour market statistics time series"
    d = pd.concat([cal.ons("labour market overview", motif, 3), cal.ons("labour market statistics time series", motif, 3)])
    dates = d.groupby(level=0).min()
    e = _ocde("GBP", "UNEMP", "M", "niveau", dates)
    # dernier chiffre lu à l'ONS tant que l'OCDE ne l'a pas archivé
    x, sortie = enq.serie_ons("employmentandlabourmarket/peoplenotinwork/unemployment/timeseries/mgsx/lms")
    p = x.index[-1]
    if p > e.index[-1] and p in dates.index and dates[p].date() == sortie.date():
        e.loc[p, ["valeur", "precedent", "q_date", "q_valeur"]] = [x.iloc[-1], e["valeur"].iloc[-1], "exacte", "premiere"]
        e.loc[p, "publie"] = dates[p]
    return e


def gbp_pib():
    return _ocde("GBP", "B1GQ_Q", "Q", "croissance", cal.ons(
        "GDP first quarterly estimate", r"first quarterly|preliminary estimate of GDP|Gross domestic product: preliminary", 0, "Q"))


def _prix_bruts(devise, poste, publie, q_date, x=None):
    if x is None:
        x = enq.prix_non_revises(devise, poste)
    yoy, mm = 100 * x.pct_change(12, fill_method=None), 100 * x.pct_change(fill_method=None)
    d = pd.DataFrame({"valeur": yoy, "precedent": yoy.shift(1), "mois": mm, "sortant": mm.shift(12)}).dropna(subset=["valeur"])
    d["publie"] = [publie(p) for p in d.index]
    d["q_date"] = [q_date(p) for p in d.index]
    d["q_valeur"] = "non_revisee"
    return d[d["publie"] <= pd.Timestamp.now(tz="UTC")]


FERIES_JP = {(2, 23), (3, 20), (3, 21), (7, 20), (7, 21), (7, 22), (7, 23), (9, 22), (9, 23), (11, 23), (12, 23)}


def _vendredi_ipc_japon(p: pd.Period) -> tuple[pd.Timestamp, bool]:
    """Règle officielle : vendredi de la semaine du 19 du mois suivant. Fiable hors jours fériés."""
    j = (p + 1).start_time + pd.Timedelta(days=18)
    v = j - pd.Timedelta(days=(j.dayofweek + 1) % 7) + pd.Timedelta(days=5)  # semaine du dimanche au samedi
    return v, (v.month, v.day) not in FERIES_JP and p >= pd.Period("2018-02", "M")


def jpy_cpi():
    def publie(p):
        v, sur = _vendredi_ipc_japon(p)
        if sur:
            return _utc(v, "08:30", "Asia/Tokyo")
        if p >= pd.Period("2018-02", "M"):
            return _utc(_ouvre(v + pd.Timedelta(days=5)), "08:30", "Asia/Tokyo")
        return _fin_mois(p + 1)  # avant 2018, publication dans la dernière semaine du mois
    return _prix_bruts("JPY", "_TXCP01_NRG", publie,
                       lambda p: "calculee" if _vendredi_ipc_japon(p)[1] else "prudente")


def chf_cpi():
    dates = cal.ofs_ipc()
    return _completer(_ocde("CHF", "CP", "M", "glissement", dates), "CHF", dates)


def aud_cpi():
    return _ocde("AUD", "CP", "Q", "glissement", _mois_vers_trimestre(cal.abs_australie("cpi")))


# --- Décisions de taux ----------------------------------------------------------
def decisions(devise: str, taux: pd.DataFrame, taux2: pd.DataFrame | None) -> pd.DataFrame:
    """Une ligne par réunion : variation décidée, plus l'écart 2 ans - taux directeur la veille."""
    s = taux[devise].dropna()
    if devise == "GBP":
        b = dec.comite_boe()
        jours = list(b.index)
        s = b.reindex(pd.date_range(b.index[0], b.index[-1] + pd.Timedelta(days=9))).ffill()
    elif devise in ("CAD", "NZD"):
        debut = pd.Timestamp("1999-04-01")
        effet = pd.Timestamp("2022-01-01" if devise == "CAD" else "2019-01-01")  # depuis : effet le lendemain
        jours = [j - pd.offsets.BDay(1) if j >= effet else j for j in dec.changements_bri(devise, taux) if j >= debut]
        jours = [j if j.dayofweek < 5 else j - pd.offsets.BDay(1) for j in jours]
    else:
        jours = list(dec.LISTES[devise]())
        if devise == "EUR":
            s = _taux_bce_significatif(taux)
        elif devise == "AUD":
            r = dec.rba_taux()
            s = r.reindex(pd.date_range(r.index[0], r.index[-1] + pd.Timedelta(days=8))).ffill()
        elif devise == "CHF":  # décisions hors calendrier : visibles par le mouvement du taux
            connus = pd.DatetimeIndex(jours)
            for c in dec.changements_bri(devise, taux):
                if c >= connus[0] and not ((connus <= c) & (connus >= c - pd.Timedelta(days=6))).any():
                    jours.append(c)
    jours = sorted({pd.Timestamp(j).normalize() for j in jours})
    jours = [j for j in jours if j >= max(pd.Timestamp("1999-01-05"), s.index[0])]
    heure = dec.horodater(devise, jours)
    lignes, maintenant = [], pd.Timestamp.now(tz="UTC")
    for n, j in enumerate(jours):
        suivant = jours[n + 1] if n + 1 < len(jours) else pd.Timestamp.max
        avant = s.loc[:j - pd.Timedelta(days=1)]
        limite = min(suivant - pd.Timedelta(days=1), j + pd.Timedelta(days=8))
        apres = s.loc[j:limite]
        if avant.empty or apres.empty or heure[j] > maintenant:
            continue
        if s.index[-1] < min(limite, j + pd.Timedelta(days=1)):  # le taux connu s'arrête avant la décision
            continue
        niveau = float(avant.iloc[-1])
        delta = float(apres.iloc[-1]) - niveau
        if devise == "EUR" and j == pd.Timestamp("2014-06-05"):
            delta = -0.10  # changement de taux de référence ce jour-là : les deux ont baissé de 0,10
        ecart = np.nan
        if taux2 is not None:
            v = taux2["2a"].dropna().loc[:j - pd.Timedelta(days=1)]
            if len(v) and (j - v.index[-1]).days <= 7:
                ecart = float(v.iloc[-1]) - niveau
        lignes.append((str(j.date()), heure[j], round(delta, 4), niveau, ecart))
    d = pd.DataFrame(lignes, columns=["periode", "publie", "valeur", "precedent", "sortant"]).set_index("periode")
    d["q_date"], d["q_valeur"] = "exacte", "premiere"
    return d


def _taux_bce_significatif(taux: pd.DataFrame) -> pd.Series:
    """Taux de refinancement jusqu'en juin 2014, taux de dépôt ensuite (celui qui pilote le marché)."""
    depot = enq.taux_depot_bce()
    bascule = pd.Timestamp("2014-06-11")
    return pd.concat([taux["EUR_refi"].dropna().loc[:bascule - pd.Timedelta(days=1)], depot.loc[bascule:]])


FABRIQUE = {
    "USD.cpi": usd_cpi, "USD.nfp": usd_nfp, "USD.chomage": usd_chomage, "USD.pib": usd_pib,
    "USD.production": usd_production, "USD.philly": usd_philly,
    "EUR.confiance": lambda: _enquete(enq.confiance_menages("EUR"), 1),
    "GBP.cpi": gbp_cpi, "GBP.chomage": gbp_chomage, "GBP.pib": gbp_pib,
    "GBP.confiance": lambda: _enquete(enq.confiance_menages("GBP"), 1),
    "JPY.cpi": jpy_cpi, "JPY.chomage": lambda: _ocde("JPY", "UNEMP", "M", "niveau", delai_max=37),
    "JPY.pib": lambda: _ocde("JPY", "B1GQ_Q", "Q", "croissance", cal.esri_pib()),
    "JPY.tankan": lambda: _enquete(enq.climat_industrie("JPY", "Q"), 5, cal.tankan()),
    "CHF.cpi": chf_cpi, "CHF.pib": lambda: _ocde("CHF", "B1GQ_Q", "Q", "croissance", delai_max=75),
    "CHF.kof": lambda: _enquete(enq.climat_industrie("CHF", "M"), 15),
    "CAD.cpi": cad_cpi,
    "CAD.chomage": lambda: _ocde("CAD", "UNEMP", "M", "niveau", cal.statcan()["emploi"]),
    "CAD.pib": lambda: _ocde("CAD", "B1GQ_Q", "Q", "croissance", _mois_vers_trimestre(cal.statcan()["pib"])),
    "CAD.affaires": lambda: _enquete(enq.climat_industrie("CAD", "Q"), 45),
    "AUD.cpi": aud_cpi, "AUD.chomage": lambda: _ocde("AUD", "UNEMP", "M", "niveau", cal.abs_australie("emploi")),
    "AUD.pib": lambda: _ocde("AUD", "B1GQ_Q", "Q", "croissance", _mois_vers_trimestre(cal.abs_australie("pib"))),
    "AUD.confiance": lambda: _enquete(enq.confiance_menages("AUD"), 1),
    "NZD.cpi": lambda: _ocde("NZD", "CP", "Q", "glissement", cal.stats_nz("cpi")),
    "NZD.chomage": lambda: _ocde("NZD", "UNEMP", "Q", "niveau", cal.stats_nz("emploi")),
    "NZD.pib": lambda: _ocde("NZD", "B1GQ_Q", "Q", "croissance", cal.stats_nz("pib")),
    "NZD.affaires": lambda: _enquete(enq.climat_industrie("NZD", "Q"), 21),
}


def construire(code: str, taux: pd.DataFrame, taux2: dict[str, pd.DataFrame], acquis: pd.DataFrame | None = None) -> pd.DataFrame:
    """Toutes les annonces d'une série. « acquis » : celles déjà connues, seul historique des séries d'Eurostat."""
    ind = INDICATEURS[code]
    if code in eurostat.SERIES:
        return _finir(code, zone_euro(code, acquis))
    d = decisions(ind.devise, taux, taux2.get(ind.devise)) if ind.categorie == "taux" else FABRIQUE[code]()
    return _finir(code, d)
