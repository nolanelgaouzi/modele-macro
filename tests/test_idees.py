"""L'écran « Préparer une idée » : risque, sens des calculs, entrée au cours suivant, sorties, portage, frais, bilan.

Les attendus sont recalculés ici par un autre chemin (ou à la main), puis comparés à ceux du navigateur.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from remanence import essai
from remanence import parametres as P
from remanence.chemins import APPLICATION

ICI = Path(__file__).resolve().parent
JOUR0 = pd.Timestamp("1970-01-01")
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node n'est pas installé")


def calculer(appels, marche=None):
    r = subprocess.run(["node", str(ICI / "verifier_idees.js")], input=json.dumps({"marche": marche, "appels": appels}),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def n(date):
    return (pd.Timestamp(date) - JOUR0).days


def marche(eurusd, debut="2026-03-02", directeurs=None, **autres):
    """Un marché inventé, jour ouvré par jour ouvré. Les autres devises ne bougent pas."""
    jours = [n(j) for j in pd.bdate_range(debut, periods=len(eurusd))]
    fixes = {"GBP": 1.25, "AUD": 0.65, "NZD": 0.6, "JPY": 0.0065, "CHF": 1.1, "CAD": 0.72}
    return {"jours": jours, "changes": {"EUR": eurusd} | {d: autres.get(d, [v] * len(eurusd)) for d, v in fixes.items()},
            "directeurs": {d: [[0, (directeurs or {}).get(d, 0)]] for d in P.DEVISES}}


def idee(**k):
    return {"paire": "EURUSD", "sens": 1, "horizon": 5, "montant": 5000, "coursSortie": 1.078, "jourReference": n("2026-03-02"),
            "modele": 1} | k


# --- risque -------------------------------------------------------------------------


def test_le_montant_le_cours_de_sortie_et_la_perte_prevue():
    m = marche([1.1] * 70)
    hausse, baisse = calculer([["risque", {"paire": "EURUSD", "sens": s, "capital": 10000, "perte": .01, "marge": .02}] for s in (1, -1)], m)
    for r, sortie in ((hausse, 1.1 * .98), (baisse, 1.1 * 1.02)):
        assert r["montant"] == pytest.approx(5000) and r["pertePrevue"] == pytest.approx(100) and not r["plafond"]
        assert r["sortie"] == pytest.approx(sortie), "la sortie est du côté où l'idée perd"


def test_le_plafond_est_une_fois_le_capital():
    r, juste = calculer([["risque", {"paire": "EURUSD", "sens": 1, "capital": 10000, "perte": .01, "marge": x}] for x in (.005, .01)], marche([1.1] * 70))
    assert r["plafond"] and r["libre"] == pytest.approx(20000)
    assert r["montant"] == 10000 and r["pertePrevue"] == pytest.approx(50) and r["perteAcceptee"] == pytest.approx(100)
    assert juste["montant"] == pytest.approx(10000) and not juste["plafond"], "à une fois le capital tout juste, le plafond n'agit pas"


@pytest.fixture(scope="module")
def cours(donnees):
    """Les cours officiels depuis la première date reçue par l'application."""
    x = donnees.changes_h10[[d for d in P.DEVISES if d != "USD"]].dropna()
    return x[x.index >= JOUR0 + pd.Timedelta(days=premier_jour())].assign(USD=1.0)


def premier_jour():
    t = (APPLICATION / "donnees" / "prix.js").read_text(encoding="utf-8")
    return int(re.search(r'"?jours"?:\[(\d+)', t)[1])


def paire(x, p):
    return x[p[:3]] / x[p[3:]]


def test_la_marge_proposee_est_la_volatilite_des_63_derniers_jours(cours):
    cas = [(p, h) for p in P.PAIRES for h in (5, 20, 60)]
    for (p, h), js in zip(cas, calculer([["margeProposee", p, h] for p, h in cas])):
        vol = paire(cours, p).pct_change().iloc[-63:].std(ddof=0) * np.sqrt(h)
        assert js == pytest.approx(vol, abs=6e-4), (p, h)
        assert round(js * 1000) == pytest.approx(js * 1000), "arrondie à 0,1 %"


def test_la_pire_journee_est_du_mauvais_cote_pour_chaque_paire(cours):
    """Pour chaque paire et chaque direction : le plus grand mouvement d'un cours au suivant, contre l'idée."""
    cas = [(p, s) for p in P.PAIRES for s in (1, -1)]
    for (p, s), js in zip(cas, calculer([["pireJournee", p, s] for p, s in cas])):
        r = paire(cours, p).pct_change()
        jour = r.idxmin() if s == 1 else r.idxmax()
        assert js["jour"] == n(jour), (p, s)
        assert js["mouvement"] == pytest.approx(r[jour], abs=2e-4) and js["mouvement"] * s < 0
        assert js["perte"] > 0, "une journée contre l'idée est une perte"


def test_le_franc_suisse_du_15_janvier_2015():
    eurchf, usdchf, chfjpy = calculer([["pireJournee", "EURCHF", 1], ["pireJournee", "USDCHF", 1], ["pireJournee", "CHFJPY", -1]])
    assert {x["jour"] for x in (eurchf, usdchf, chfjpy)} == {n("2015-01-15")}
    assert eurchf["mouvement"] == pytest.approx(-.1376, abs=5e-4)
    r = calculer([["risque", {"paire": "EURCHF", "sens": 1, "capital": 10000, "perte": .01, "marge": .02}]])[0]
    assert r["pirePerte"] > 7 * r["pertePrevue"], "la perte réelle peut dépasser de loin la perte prévue"


# --- sens des calculs ---------------------------------------------------------------


def test_le_gain_en_euros_pour_toutes_les_paires(cours):
    """Autre chemin : le résultat naît dans la deuxième devise de la paire, puis se convertit en euros."""
    alea = np.random.default_rng(7)
    cas = [(p, s, *sorted(alea.integers(0, len(cours), 2).tolist())) for p in P.PAIRES for s in (1, -1)]
    for (p, s, e, x), js in zip(cas, calculer([["gain", *c] for c in cas])):
        a, b = p[:3], p[3:]
        unites = cours["EUR"].iloc[e] / cours[a].iloc[e]                        # 1 euro, en unités de la première devise
        en_b = s * unites * (paire(cours, p).iloc[x] - paire(cours, p).iloc[e])
        assert js == pytest.approx(en_b * cours[b].iloc[x] / cours["EUR"].iloc[x], abs=2e-4), (p, s)


def test_le_sens_des_paires_en_yen_et_de_celles_dont_le_dollar_est_en_deuxieme():
    # le dollar passe de 153,8 à 160 yens ; l'euro passe de 1,10 à 1,05 dollar
    yen = marche([1.1, 1.1], JPY=[1 / 153.8, 1 / 160])
    usdjpy, inverse, eurjpy, cours_js = calculer([["gain", "USDJPY", 1, 0, 1], ["gain", "USDJPY", -1, 0, 1], ["gain", "EURJPY", 1, 0, 1], ["cours", "USDJPY", 1]], yen)
    assert cours_js == pytest.approx(160) and usdjpy == pytest.approx(1 - 153.8 / 160) and inverse == pytest.approx(-usdjpy) and eurjpy > 0
    euro = marche([1.1, 1.05])
    baisse, hausse = calculer([["gain", "EURUSD", -1, 0, 1], ["gain", "EURUSD", 1, 0, 1]], euro)
    assert baisse == pytest.approx(1.1 / 1.05 - 1) and hausse == pytest.approx(-baisse)
    livre = marche([1.1, 1.1], GBP=[1.25, 1.2])
    assert calculer([["gain", "GBPUSD", -1, 0, 1]], livre)[0] == pytest.approx(.04), "vendre la livre gagne quand elle baisse"


def test_les_avis_suivent_la_direction():
    hausse, baisse, seuils = calculer([["lecture", "EURUSD", 1], ["lecture", "EURUSD", -1], ["SEUILS"]])
    assert seuils == {"score": .5, "tendance": .01, "ecart": .25}
    for k in ("score", "tendance", "ecart"):
        assert hausse[k]["valeur"] == baisse[k]["valeur"] and hausse[k]["avis"] == -baisse[k]["avis"]
        assert (hausse[k]["avis"] == 0) == (abs(hausse[k]["valeur"]) < seuils[k])
    # la devise au taux le plus haut rapporte à celui qui l'achète
    m = marche([1.1] * 70, directeurs={"EUR": 2, "USD": 4, "JPY": .5})
    eur, jpy = calculer([["lecture", "EURUSD", -1], ["lecture", "USDJPY", 1]], m)
    assert eur["ecart"] == {"valeur": -2, "avis": 1} and jpy["ecart"] == {"valeur": 3.5, "avis": 1}


# --- entrée, sorties ----------------------------------------------------------------


@pytest.mark.parametrize("date, jour", [
    ("2026-01-14T16:59:00Z", "2026-01-14"),   # avant midi à New York en hiver : le relevé du jour est encore à venir
    ("2026-01-14T17:00:00Z", "2026-01-15"),   # à midi pile, il est trop tard
    ("2026-07-14T15:59:00Z", "2026-07-14"),   # même règle à l'heure d'été
    ("2026-07-14T16:00:00Z", "2026-07-15"),
    ("2026-01-15T03:00:00Z", "2026-01-15"),   # il est encore le 14 à New York, après midi
])
def test_le_premier_releve_apres_un_instant(date, jour):
    assert calculer([["jourApres", date]]) == [n(jour)]


def test_l_entree_se_fait_au_cours_suivant_jamais_au_dernier_affiche():
    #              lun 2   mar 3  mer 4  jeu 5  ven 6  lun 9  mar 10 mer 11
    cours_ = [1.10, 1.11, 1.12, 1.13, 1.14, 1.15, 1.16, 1.17]
    matin, soir, vendredi, attente = calculer([
        ["suivre", idee(), "2026-03-03T09:00:00Z"],                                       # mardi matin
        ["suivre", idee(), "2026-03-03T20:00:00Z"],                                       # mardi soir
        ["suivre", idee(jourReference=n("2026-03-05")), "2026-03-06T21:00:00Z"],          # vendredi soir : lundi
        ["suivre", idee(), "2026-03-11T20:00:00Z"]], marche(cours_))                      # après le dernier cours connu
    assert (matin["entree"], matin["coursEntree"]) == (n("2026-03-03"), 1.11)
    assert (soir["entree"], soir["coursEntree"]) == (n("2026-03-04"), 1.12)
    assert (vendredi["entree"], vendredi["coursEntree"]) == (n("2026-03-09"), 1.15)
    assert attente == {"etat": "attente"}
    # une idée enregistrée avec un cours déjà affiché n'entre jamais à ce cours, même enregistrée tôt
    deja_vu = calculer([["suivre", idee(jourReference=n("2026-03-04")), "2026-03-03T09:00:00Z"]], marche(cours_))[0]
    assert deja_vu["entree"] == n("2026-03-05")


def test_la_sortie_a_la_fin_de_l_horizon():
    r = calculer([["suivre", idee(), "2026-03-02T20:00:00Z"]], marche([1.1, 1.1, 1.1, 1.1, 1.1, 1.1, 1.12, 1.3]))[0]
    assert (r["etat"], r["motif"], r["seances"]) == ("terminee", "horizon", 5)
    assert (r["entree"], r["sortie"], r["coursFin"]) == (n("2026-03-03"), n("2026-03-10"), 1.12)
    assert r["change"] == pytest.approx(5000 * (1 - 1.1 / 1.12)), "ce qui suit l'horizon ne compte pas"


@pytest.mark.parametrize("sens, sortie, cours_", [(1, 1.078, [1.1, 1.1, 1.079, 1.05, 1.2]), (-1, 1.122, [1.1, 1.1, 1.121, 1.16, 1.0])])
def test_la_sortie_anticipee_se_fait_au_cours_publie_pas_au_cours_de_sortie(sens, sortie, cours_):
    r = calculer([["suivre", idee(sens=sens, coursSortie=sortie), "2026-03-02T20:00:00Z"]], marche(cours_))[0]
    assert (r["etat"], r["motif"], r["seances"]) == ("terminee", "sortie", 2)
    assert r["coursFin"] == cours_[3], "le premier cours au-delà, même bien plus loin"
    assert r["change"] < -100, "la perte dépasse les 100 euros prévus"


def test_toucher_le_cours_de_sortie_suffit():
    r = calculer([["suivre", idee(coursSortie=1.078), "2026-03-02T20:00:00Z"]], marche([1.1, 1.1, 1.078, 1.2]))[0]
    assert (r["motif"], r["seances"]) == ("sortie", 1)


def test_la_cloture_sort_au_premier_cours_publie_apres():
    m = marche([1.1, 1.1, 1.11, 1.12, 1.13, 1.14, 1.15])
    apres, avant, en_attente = calculer([
        ["suivre", idee(), "2026-03-02T20:00:00Z", "2026-03-04T20:00:00Z"],     # clôturée mercredi soir : sortie jeudi
        ["suivre", idee(), "2026-03-02T20:00:00Z", "2026-03-03T09:00:00Z"],     # clôturée avant le premier cours : jamais ouverte
        ["suivre", idee(horizon=20), "2026-03-02T20:00:00Z", "2026-03-10T20:00:00Z"]], m)  # clôturée, cours de sortie pas encore publié
    assert (apres["etat"], apres["motif"], apres["sortie"], apres["coursFin"]) == ("terminee", "cloture", n("2026-03-05"), 1.12)
    assert avant == {"etat": "annulee", "motif": "cloture"}
    assert en_attente["etat"] == "encours"


def test_un_commentaire_apres_la_fin_ne_change_pas_le_resultat():
    m = marche([1.1, 1.1, 1.05, 1.2, 1.3, 1.3])
    sans, avec = calculer([["suivre", idee(), "2026-03-02T20:00:00Z"], ["suivre", idee(), "2026-03-02T20:00:00Z", "2026-03-05T09:00:00Z"]], m)
    assert sans == avec and sans["motif"] == "sortie"


def test_une_idee_deja_au_dela_de_sa_sortie_n_est_pas_ouverte():
    assert calculer([["suivre", idee(), "2026-03-02T20:00:00Z"]], marche([1.1, 1.05, 1.2]))[0] == {"etat": "annulee", "motif": "deja"}


def test_le_resultat_est_recalcule_quand_de_nouveaux_cours_arrivent_puis_ne_bouge_plus():
    tout = [1.1, 1.1, 1.11, 1.12, 1.13, 1.12, 1.14, 1.0, 1.5]
    etats = [calculer([["suivre", idee(), "2026-03-02T20:00:00Z"]], marche(tout[:k]))[0] for k in (1, 3, 5, 7, 9)]
    assert [x["etat"] for x in etats] == ["attente", "encours", "encours", "terminee", "terminee"]
    assert [x.get("reste") for x in etats] == [None, 4, 2, None, None]
    assert etats[1]["total"] != etats[2]["total"] and etats[3] == etats[4]


# --- frais et portage, comme dans le test sur le passé ------------------------------


def test_change_portage_et_frais_identiques_au_moteur_du_test(donnees, cours):
    m = essai.preparer(donnees.changes_h10, donnees.taux_directeurs)
    k, debut = {d: i for i, d in enumerate(P.DEVISES)}, len(m.jours) - len(cours)
    alea = np.random.default_rng(11)
    cas = [(p, s, int(e)) for p in P.PAIRES for s in (1, -1) for e in alea.integers(300, len(cours) - 61, 2)]
    longs = calculer([["resultat", {"paire": p, "sens": s, "montant": 5000}, e, e + 60] for p, s, e in cas])
    courts = calculer([["resultat", {"paire": p, "sens": s, "montant": 5000}, e, e + 1] for p, s, e in cas])
    for (p, s, e), long, court in zip(cas, longs, courts):
        a, b, i = k[p[:3]], k[p[3:]], e + debut
        assert long["entree"] == n(m.jours[i]) and long["sortie"] == n(m.jours[i + 60])
        portage = (m.portage[i + 1:i + 61, a] - m.portage[i + 1:i + 61, b]).sum()
        assert long["portage"] == pytest.approx(5000 * s * portage, abs=.02), (p, s, e)
        change = (m.change[i + 1, a] - m.change[i + 1, b]) / (1 + m.change[i + 1, k["EUR"]])  # le moteur compte en dollars
        assert court["change"] == pytest.approx(5000 * s * change, abs=.6), (p, s, e)
        assert long["frais"] == pytest.approx(2 * 5000 * (P.FRAIS_PB[p[:3]] + P.FRAIS_PB[p[3:]]) / 1e4)
        assert long["total"] == pytest.approx(long["change"] + long["portage"] - long["frais"])


def test_le_portage_se_gagne_ou_se_paie_selon_la_direction():
    m = marche([1.1] * 8, directeurs={"EUR": 2, "USD": 4})
    baisse, hausse = calculer([["resultat", {"paire": "EURUSD", "sens": s, "montant": 10000}, 0, 5] for s in (-1, 1)], m)
    assert baisse["portage"] == pytest.approx(10000 * .02 * 7 / 365) and hausse["portage"] == pytest.approx(-baisse["portage"])


# --- bilan --------------------------------------------------------------------------


def suivi(change, sens=1, modele=1, etat="terminee", frais=1.0):
    return {"idee": {"sens": sens, "modele": modele}, "suivi": {"etat": etat, "change": change, "portage": 0, "frais": frais, "total": change - frais}}


def test_le_bilan_compare_a_la_direction_du_modele_et_au_hasard():
    b = calculer([["bilan", [suivi(50, 1, 1), suivi(-30, 1, -1), suivi(20, -1, 0), suivi(999, etat="encours"), suivi(999, etat="annulee")]]])[0]
    assert b["n"] == 3 and not b["assez"], "seules les idées terminées comptent"
    assert b["vous"] == {"total": 37, "gagnantes": 2, "perdantes": 1}
    assert b["modele"] == {"total": 49 + 29 + 0, "gagnantes": 2, "perdantes": 0}, "sans avis du modèle : pas de position"
    assert b["memeDirection"] == 1 and b["hasard"]["moyenne"] == -3


def test_la_conclusion_attend_trente_idees():
    m29, m30 = calculer([["bilan", [suivi(10)] * k] for k in (29, 30)])
    assert not m29["assez"] and m30["assez"]
    assert m30["hasard"]["mieux"] < .01, "trente idées gagnantes sur trente ne viennent pas du hasard"
    moyen = calculer([["bilan", [suivi(10), suivi(-10)] * 20]])[0]["hasard"]
    assert .4 < moyen["mieux"] < .7 and moyen["bas"] < moyen["moyenne"] < moyen["haut"]


def test_les_lignes_du_journal_deviennent_des_idees_suivies():
    lignes = [{"n": 1, "genre": "idee", "date": "2026-03-02T20:00:00Z", "contenu": idee()},
              {"n": 2, "genre": "idee", "date": "2026-03-02T20:00:00Z", "contenu": idee(sens=-1, coursSortie=1.2)},
              {"n": 3, "genre": "cloture", "date": "2026-03-03T20:00:00Z", "contenu": {"idee": 1, "commentaire": "Je me suis trompé."}},
              {"n": 4, "genre": "alerte", "date": "2026-03-04T20:00:00Z", "contenu": {"texte": "x"}}]
    deux, une = calculer([["lireJournal", lignes]], marche([1.1, 1.1, 1.11, 1.12]))[0]
    assert (deux["n"], une["n"]) == (2, 1) and une["cloture"]["commentaire"] == "Je me suis trompé." and deux["cloture"] is None
    assert une["suivi"]["motif"] == "cloture" and une["suivi"]["coursFin"] == 1.11 and deux["suivi"]["etat"] == "encours"
