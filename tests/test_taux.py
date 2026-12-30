"""Le taux directeur affiché par « Préparer une idée » : la BRI, puis les décisions connues après sa dernière date."""
import inspect
import json
import re
import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from remanence import agenda, collecte, essai, evenements, export, modele, taux_officiels
from remanence import parametres as P
from remanence.chemins import APPLICATION

ICI = Path(__file__).resolve().parent
JOUR0 = pd.Timestamp("1970-01-01")
noeud = pytest.mark.skipif(not shutil.which("node"), reason="Node n'est pas installé")


def n(date):
    return (pd.Timestamp(date) - JOUR0).days


def calculer(appels, **k):
    r = subprocess.run(["node", str(ICI / "verifier_idees.js")], input=json.dumps({"appels": appels, **k}), capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# Le cas de décembre 2026. La BRI s'arrête au 15, la BCE décide le 17 une hausse en vigueur le 23.
BRI = {"USD": [["2005-01-03", 3.875], ["2026-12-10", 4.125]], "EUR": [["2005-01-03", 2.25], ["2026-09-16", 2.5]], "GBP": [["2005-01-03", 3.75], ["2026-11-05", 4]],
       "JPY": [["2005-01-03", 1], ["2026-09-24", 1.25]], "CHF": [["2005-01-03", 0]], "CAD": [["2005-01-03", 2.5], ["2026-12-10", 2.75]],
       "AUD": [["2005-01-03", 4.6], ["2026-11-04", 4.85]], "NZD": [["2005-01-03", 2.75], ["2026-12-10", 3]]}
DECISIONS = [["EUR", "2026-09-10", 2.25, .25], ["EUR", "2026-12-17", 2.5, .25], ["GBP", "2026-11-05", 3.75, .25], ["GBP", "2026-12-17", 4, 0],
             ["USD", "2026-12-09", 3.875, .25], ["AUD", "2026-12-08", 4.85, 0]]


def officiel(*changements, releve="2026-12-30T12:00:00Z"):
    return {"banque": "Une banque", "lien": "https://exemple.test/", "releve": releve, "changements": [list(c) for c in changements]}


def monde(bri=None, fin="2026-12-15", fins=None, decisions=None, officiels=None, eur=None):
    """Des cours immobiles jusqu'au 24 décembre 2026, et les taux ci-dessus."""
    jours = [n(j) for j in pd.bdate_range("2026-06-01", "2026-12-24")]
    prix = {"EUR": 1.08, "GBP": 1.25, "AUD": 0.65, "NZD": 0.6, "JPY": 0.0065, "CHF": 1.1, "CAD": 0.72}
    d = {**BRI, **(bri or {})}
    return {"marche": {"jours": jours, "changes": {c: [v] * len(jours) for c, v in prix.items()},
                       "directeurs": {c: [[n(j), v] for j, v in l] for c, l in d.items()}},
            "bri": {"derniere": fin} | ({"fins": fins} if fins else {}), "decisions": DECISIONS if decisions is None else decisions,
            "officiels": officiels or {}, "aujourdhui": n("2026-12-30")}


@noeud
def test_la_hausse_de_la_bce_du_17_decembre_2026_est_comptee():
    """Le cas signalé : l'écran affichait 2,50 % et −1,63 point."""
    l, avant, apres = calculer([["lecture", "EURUSD", -1], ["taux", "EUR", n("2026-12-23")], ["taux", "EUR", n("2026-12-24")]], **monde())
    assert l["taux"][0]["niveau"] == 2.75 and l["taux"][0]["depuis"] == n("2026-12-23")
    assert l["taux"][1]["niveau"] == 4.125 and l["taux"][1]["depuis"] == n("2026-12-10")
    assert l["ecart"]["valeur"] == pytest.approx(-1.375) and l["ecart"]["avis"] == 1
    assert (avant, apres) == (2.5, 2.75), "comme dans le test sur le passé, un taux compte à partir du lendemain de son entrée en vigueur"


@noeud
def test_avant_son_entree_en_vigueur_la_hausse_est_annoncee_mais_pas_comptee():
    m = monde() | {"aujourdhui": n("2026-12-18")}
    m["marche"]["jours"] = [j - 7 for j in m["marche"]["jours"]]
    t = calculer([["lecture", "EURUSD", -1]], **m)[0]["taux"][0]
    assert t["niveau"] == 2.5 and t["suivant"] == {"jour": n("2026-12-23"), "niveau": 2.75}


@noeud
@pytest.mark.parametrize("off", [None, {"EUR": officiel(["2026-09-16", 2.5], ["2026-12-23", 2.75])}], ids=["annonces", "banque centrale"])
def test_quand_la_bri_publie_ces_dates_la_hausse_ne_compte_pas_deux_fois(off):
    avec = {"EUR": BRI["EUR"] + [["2026-12-23", 2.75]]}
    s = calculer([["suite", "EUR"]], **monde(bri=avec, fin="2026-12-28", officiels=off))[0]
    assert [(p["jour"], p["niveau"]) for p in s["points"][-2:]] == [(n("2026-09-16"), 2.5), (n("2026-12-23"), 2.75)]
    assert {p["origine"] for p in s["points"]} == {"bri"}, "ses chiffres reprennent la main"


@noeud
def test_en_cas_de_desaccord_la_bri_l_emporte_sur_les_dates_qu_elle_couvre():
    s = calculer([["suite", "EUR"]], **monde(fin="2026-12-28"))[0]
    assert s["points"][-1]["niveau"] == 2.5, "la BRI couvre le 23 décembre et ne montre pas de hausse"
    # elle date l'effet du 24 : une seule hausse, à sa date
    s = calculer([["suite", "EUR"]], **monde(bri={"EUR": BRI["EUR"] + [["2026-12-24", 2.75]]}, fin="2026-12-28"))[0]
    assert [p["jour"] for p in s["points"] if p["niveau"] == 2.75] == [n("2026-12-24")]


@noeud
def test_la_banque_centrale_passe_avant_le_delai_habituel():
    """Le yen : décision absente de nos annonces, donnée par la Banque du Japon. L'euro : date d'effet officielle, une seule hausse."""
    off = {"JPY": officiel(["2026-09-24", 1.25], ["2026-12-21", 1.5]), "EUR": officiel(["2026-09-16", 2.5], ["2026-12-22", 2.75])}
    yen, euro, l = calculer([["suite", "JPY"], ["suite", "EUR"], ["lecture", "USDJPY", 1]], **monde(officiels=off))
    assert yen["points"][-1] == {"jour": n("2026-12-21"), "niveau": 1.5, "origine": "banque"} and yen["banque"]["banque"] == "Une banque"
    assert [p["jour"] for p in euro["points"] if p["niveau"] == 2.75] == [n("2026-12-22")]
    assert l["ecart"]["valeur"] == pytest.approx(2.625)


@noeud
def test_un_releve_qui_ne_retombe_pas_sur_la_bri_est_ecarte():
    """Page mal lue, ou autre taux : on ne s'en sert pas, et la décision connue par nos annonces reste."""
    s = calculer([["suite", "EUR"]], **monde(officiels={"EUR": officiel(["2026-09-16", 7.5], ["2026-12-23", 8])}))[0]
    assert s["banque"] is None and s["points"][-1]["niveau"] == 2.75 and s["points"][-1]["origine"] == "annonce"


@noeud
def test_un_releve_plus_ancien_que_la_decision_ne_la_cache_pas():
    s = calculer([["suite", "EUR"]], **monde(officiels={"EUR": officiel(["2026-09-16", 2.5], releve="2026-12-16T08:00:00Z")}))[0]
    assert s["points"][-1]["niveau"] == 2.75


@noeud
def test_chaque_devise_a_sa_propre_derniere_date():
    """La BRI s'arrête plus tôt pour certaines devises : sa dernière date générale ne doit pas cacher une décision."""
    decisions = [["AUD", "2026-12-14", 4.85, .25]]
    sans, avec = (calculer([["suite", "AUD"]], **monde(fins=f, decisions=decisions))[0] for f in (None, {"AUD": "2026-12-10"}))
    assert sans["points"][-1]["niveau"] == 4.85 and avec["points"][-1]["niveau"] == 5.1 and avec["points"][-1]["jour"] == n("2026-12-15")


@noeud
def test_sans_date_de_fin_connue_rien_n_est_ajoute():
    assert calculer([["suite", "EUR"]], **monde() | {"bri": {}})[0]["points"][-1]["niveau"] == 2.5


@noeud
def test_le_journal_paie_le_nouveau_taux_apres_son_entree_en_vigueur():
    """Vente de 5 000 € d'EURUSD le 21 décembre : jusqu'au 24, l'écart connu la veille est encore de −1,625 point."""
    idee = {"paire": "EURUSD", "sens": -1, "horizon": 20, "montant": 5000, "coursSortie": 1.2, "jourReference": n("2026-12-18"), "modele": 0}
    m = monde()
    jours = m["marche"]["jours"]
    k = {j: i for i, j in enumerate(jours)}
    r = calculer([["resultat", idee, k[n("2026-12-21")], k[n("2026-12-24")]]], **m)[0]
    assert r["portage"] == pytest.approx(5000 * 1.625 / 100 * 3 / 365)
    # le 24, la hausse entrée en vigueur la veille est connue : du 24 au 28, quatre jours à −1,375 point
    m["marche"]["jours"] = jours + [n("2026-12-28")]
    m["marche"]["changes"] = {c: v + [v[-1]] for c, v in m["marche"]["changes"].items()}
    r = calculer([["resultat", idee, k[n("2026-12-21")], len(jours)]], **m)[0]
    assert r["portage"] == pytest.approx(5000 * (1.625 * 3 + 1.375 * 4) / 100 / 365)
    assert r["taux"][0]["niveau"] == 2.75


@noeud
def test_les_huit_devises_sur_nos_donnees(donnees):
    """Avec les vraies données : hors de la BRI, seules des décisions connues changent un taux."""
    suites = calculer([["suite", d] for d in P.DEVISES], reel=True)
    fin = donnees.taux_directeurs.index[-1]
    ev = donnees.evenements
    for d, s in zip(P.DEVISES, suites):
        dedans, dehors = [p for p in s["points"] if p["origine"] == "bri"], [p for p in s["points"] if p["origine"] != "bri"]
        assert dedans[-1]["niveau"] == pytest.approx(donnees.taux_directeurs[d].iloc[-1]) and dedans[-1]["jour"] <= (fin - JOUR0).days
        g = ev[(ev["indicateur"] == f"{d}.taux") & (ev["periode"] > str(fin.date())) & (ev["valeur"].abs() > 1e-9)]
        assert [p["niveau"] for p in dehors] == pytest.approx((g["precedent"] + g["valeur"]).tolist())
        assert all(p["jour"] > (fin - JOUR0).days for p in dehors)


@noeud
@pytest.mark.parametrize("devise", P.DEVISES)
def test_le_delai_habituel_retrouve_la_bri_depuis_2020(donnees, devise):
    """Rejouer chaque changement depuis 2020 comme si la BRI s'était arrêtée la veille de la décision.

    Pour le Canada, à partir de 2022 : avant, la BRI datait l'effet du jour même.
    """
    e = donnees.evenements
    g = e[(e["indicateur"] == f"{devise}.taux") & (e["periode"] >= ("2022" if devise == "CAD" else "2020")) & (e["valeur"].abs() > 1e-9)]
    bri = donnees.taux_directeurs[devise].dropna()
    bouge = bri.index[bri.diff().abs() > 1e-9]
    g = g[g["periode"] <= str((bri.index[-1] - pd.Timedelta(days=9)).date())]
    effets = calculer([["effet", devise, n(p)] for p in g["periode"]])
    ecarts = {}
    for p, avant, delta, x in zip(g["periode"], g["precedent"], g["valeur"], effets):
        vrai = next(b for b in bouge if b >= pd.Timestamp(p))
        assert bri[vrai] == pytest.approx(avant + delta)
        if x != (vrai - JOUR0).days:
            ecarts[p] = x - (vrai - JOUR0).days
    # Seules exceptions : deux fois, un jour férié japonais. Le relevé de la Banque du Japon, lui, donne la vraie date.
    assert len(g) and ecarts == ({"2024-03-19": -1, "2026-09-18": -3} if devise == "JPY" else {})


# --- les pages des banques centrales --------------------------------------------------
EXTRAITS = [
    ("USD", "<h4>2026</h4><table><tr><th>Date</th><th>Increase</th><th>Decrease</th><th>Level (%)</th></tr><tr><td>December 10</td><td>25</td><td>0</td><td>4.00-4.25</td></tr>"
            "<tr><td>September 17</td><td>25</td><td>0</td><td>3.75-4.00</td></tr></table><h4>2020</h4><table><tr><th>Date</th><th>Increase</th><th>Decrease</th><th>Level (%)</th></tr>"
            "<tr><td>March 16</td><td>0</td><td>100</td><td>0-0.25</td></tr></table>", [("2020-03-16", .125), ("2026-09-17", 3.875), ("2026-12-10", 4.125)]),
    ("EUR", "KEY,TIME_PERIOD,OBS_VALUE\nFM,2026-09-16,2.5\nFM,2026-12-23,2.75\n", [("2026-09-16", 2.5), ("2026-12-23", 2.75)]),
    ("GBP", "<table><tr><th>Date Changed</th><th>Rate</th></tr><tr><td>05 Nov 26</td><td> 4.00</td></tr><tr><td>18 Dec 25</td><td>3.75</td></tr></table>",
     [("2025-12-18", 3.75), ("2026-11-05", 4)]),
    ("JPY", "<tr><td>Dec. 19, 2008</td><td>0.30</td></tr><tr><td>Sep. 24, 2026</td><td>1.50</td></tr><tr><td>Dec. 21, 2026</td><td>1.75</td></tr>",
     [("2026-09-24", 1.25), ("2026-12-21", 1.5)]),
    ("CHF", '"Date";"D0";"Value"\n"2025-06-19";"LZ";"0.25"\n"2025-06-19";"SARON";"0.2"\n"2025-06-20";"LZ";"0"\n"2025-06-23";"LZ";"0"\n', [("2025-06-19", .25), ("2025-06-20", 0)]),
    ("CAD", json.dumps({"observations": [{"d": "2026-12-09", "V39079": {"v": "2.50"}}, {"d": "2026-12-10", "V39079": {"v": "2.75"}}, {"d": "2026-12-11"}]}),
     [("2026-12-09", 2.5), ("2026-12-10", 2.75)]),
    ("AUD", "<tr><td>9 Dec 2026</td><td>0.00</td><td>4.85</td></tr><tr><td>4 Nov 2026</td><td>+0.25</td><td>4.85</td></tr><tr><td>30 Sep 2026</td><td>+0.25</td><td>4.60</td></tr>",
     [("2026-09-30", 4.6), ("2026-11-04", 4.85)]),
]
LECTEURS = {b[0]: b[4] for b in taux_officiels.BANQUES}


@pytest.mark.parametrize("devise, page, attendu", EXTRAITS, ids=[x[0] for x in EXTRAITS])
def test_chaque_page_donne_le_niveau_et_son_entree_en_vigueur(devise, page, attendu):
    assert LECTEURS[devise](page) == attendu


def test_une_banque_muette_garde_son_dernier_releve(monkeypatch):
    pages = {"federalreserve": EXTRAITS[0][1], "boj.or.jp": "<html>Access denied</html>"}

    def texte(u, **k):
        for morceau, page in pages.items():
            if morceau in u:
                return page
        raise RuntimeError("refusé")
    monkeypatch.setattr(taux_officiels.http, "texte", texte)
    yen = officiel(["2026-12-21", 1.5])
    t = taux_officiels.relever({"JPY": yen}, 0, lambda *a: None, pd.Timestamp("2026-12-31T08:00Z"))
    assert set(t) == {"USD", "JPY"} and t["JPY"] == yen, "ni page vide ni taux inventé"
    assert t["USD"]["releve"] == "2026-12-31T08:00:00Z" and t["USD"]["changements"][-1] == ["2026-12-10", 4.125]


def test_les_adresses_des_taux_sont_officielles():
    officiels = ("federalreserve.gov", "ecb.europa.eu", "bankofengland.co.uk", "boj.or.jp", "snb.ch", "bankofcanada.ca", "rba.gov.au")
    for _, _, lien, adresse, _ in taux_officiels.BANQUES:
        for u in [lien] + ([adresse()] if adresse else []):
            assert u.startswith("https://") and u.split("/")[2].endswith(officiels)


def test_le_modele_et_le_test_sur_le_passe_ne_lisent_jamais_ces_taux():
    for module in (modele, essai, export, collecte, evenements):
        assert "taux_officiels" not in inspect.getsource(module)
    assert "taux_officiels" in inspect.getsource(agenda)


def test_la_collecte_note_la_derniere_date_de_chaque_devise(monkeypatch):
    brut = "REF_AREA,TIME_PERIOD,OBS_VALUE\nUS,2026-12-14,4.125\nUS,2026-12-15,4.125\nAU,2026-12-09,4.85\nAU,2026-12-10,4.85\nXM,2026-12-14,2.65\n"
    monkeypatch.setattr(collecte.prix.http, "texte", lambda u, **k: brut)
    monkeypatch.setattr(collecte.enquetes, "taux_depot_bce", lambda: pd.Series(2.5, pd.date_range("2026-09-16", "2026-12-23")))
    t = collecte._taux_directeurs()
    assert t.attrs["fins"] == {"AUD": "2026-12-10", "EUR": "2026-12-15", "USD": "2026-12-15"}
    assert t["AUD"].iloc[-1] == 4.85 and t["EUR"].iloc[-1] == 2.5, "les valeurs, elles, ne changent pas"
