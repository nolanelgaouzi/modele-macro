"""Zone euro : l'historique livré ne bouge pas, les nouveautés viennent des seules adresses autorisées par Eurostat."""
import inspect
import json
import re
import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from remanence import collecte, evenements, instantane
from remanence.chemins import APPLICATION, LIVREES, RACINE
from remanence.sources import enquetes, eurostat, http

CODES = tuple(eurostat.SERIES)
MAINTENANT = pd.Timestamp("2027-02-20T08:00Z")


# --- de quoi jouer le site d'Eurostat ----------------------------------------------------------------
def page(titre, phrase, jour="4 February 2027", avant=""):
    return (f"<html><head><title>{titre} - Euro indicators - Eurostat</title></head><body><script>var x = '1 May 2020';</script>"
            f"<p>News</p><p>Euro indicators</p><p>Euro indicators</p><p>{jour}</p><p>Next release: 5 March 2027</p>{avant}<h2>Overview</h2><p>{phrase}</p></body></html>")


VENTES = page("Volume of retail trade down by 0.4% in the euro area and up by 0.1% in the EU",
              "In <b>December 2026</b>, compared with November 2026, the seasonally adjusted retail trade volume decreased by <b>0.4</b>% in the "
              "<b>euro area</b> and increased by 0.1% in the EU, according to first estimates.")


def annonce(titre, jour, periode):
    return {"title": titre, "start": f"{jour}T11:00Z", "period": periode, "euroind": True, "preliminary": False}


CALENDRIER = [annonce("Retail trade", "2026-12-04", "October 2026"), annonce("Retail trade", "2027-01-08", "November 2026"),
              annonce("Retail trade", "2027-02-04", "December 2026"), annonce("Retail trade", "2027-03-05", "January 2027")]


NOMS = {"BE": "Belgium", "EA20": "Euro area – 20 countries (2023-2025)", "EA21": "Euro area – 21 countries (from 2026)"}


def service(valeurs, a_jour, zones=("EA20", "EA21"), noms=NOMS):
    """Réponse du service de données. Le chiffre de l'ancienne composition de la zone euro dépasse l'autre de 1 point."""
    t = list(valeurs)
    return {"updated": a_jour, "id": ["freq", "geo", "time"], "size": [1, len(zones) + 1, len(t)],
            "value": {str((g + 1) * len(t) + i): valeurs[p] + (z == "EA20") for g, z in enumerate(zones) for i, p in enumerate(t) if valeurs[p] is not None},
            "dimension": {"freq": {"category": {"index": {"M": 0}}}, "geo": {"category": {"index": {z: i for i, z in enumerate(("BE", *zones))}, "label": noms}},
                          "time": {"category": {"index": {p: i for i, p in enumerate(t)}}}}}


@pytest.fixture
def site(monkeypatch):
    """Un faux site : {morceau d'adresse: réponse}. Tout ce qui n'est pas prévu est un refus, et chaque appel est noté."""
    pages, appels = {"eventsJson": CALENDRIER}, []

    def telecharger(url, **k):
        appels.append(url)
        for morceau, r in pages.items():
            if morceau in url:
                return (r if isinstance(r, str) else json.dumps(r)).encode()
        if "products-euro-indicators/w/" in url:
            assert k.get("suivre") is False, "une page absente renvoie vers une page de connexion interdite aux robots"
            return b""
        raise http.SourceIndisponible("refusé")
    monkeypatch.setattr(http, "telecharger", telecharger)
    monkeypatch.setattr(eurostat, "maintenant", lambda: MAINTENANT)
    monkeypatch.setattr(enquetes, "ipch_zone_euro", lambda: pd.Series(range(100, 150), pd.period_range("2023-01", periods=50, freq="M"), dtype=float))
    eurostat.calendrier.cache_clear()
    yield type("Site", (), {"pages": pages, "appels": appels})
    eurostat.calendrier.cache_clear()


def acquis(code="EUR.ventes"):
    e = instantane.lire(LIVREES).evenements
    return e[e["indicateur"] == code].reset_index(drop=True)


def nouvelles(d, base):
    return d[~d["periode"].isin(base["periode"])].set_index("periode")


# --- 1. l'historique -----------------------------------------------------------------------------------
@pytest.mark.parametrize("code", CODES)
def test_l_historique_livre_est_rendu_tel_quel(site, code):
    """Rien de neuf au calendrier : mêmes lignes, même ordre, et aucun communiqué demandé."""
    base = acquis(code)
    site.pages["eventsJson"] = [annonce(eurostat.SERIES[code].titre, "2026-07-01", "May 2026" if code != "EUR.pib" else "Q2/2026")]
    d = evenements.construire(code, None, {}, base).reset_index(drop=True)
    fige = [c for c in evenements.COLONNES if c not in ("mois", "sortant")] if code == "EUR.cpi" else evenements.COLONNES
    pd.testing.assert_frame_equal(d[fige], base[fige], check_dtype=False)
    assert d[["mois", "sortant"]].iloc[:-2].equals(base[["mois", "sortant"]].iloc[:-2].astype(float))
    assert not [u for u in site.appels if "products-euro-indicators" in u]


def test_l_ancienne_adresse_a_disparu():
    """robots.txt : /eurostat/*?*p_p_id=estatsearchportlet_WAR_estatsearchportlet, /eurostat/search, la connexion."""
    for f in (RACINE / "remanence").rglob("*.py"):
        assert not re.search(r"estatsearchportlet|p_p_id=|eurostat/search|portal/login", f.read_text(encoding="utf-8")), f.name


def test_une_nouvelle_installation_part_des_donnees_livrees(site, monkeypatch, tmp_path):
    """Première ouverture, sans copie locale : l'historique livré suffit, et seules des adresses autorisées sont lues."""
    monkeypatch.setattr(collecte, "INSTANTANE", tmp_path)
    monkeypatch.setattr(instantane, "INSTANTANE", tmp_path)
    monkeypatch.setattr(instantane, "existe", lambda dossier=tmp_path: (dossier / "provenance.json").exists())
    monkeypatch.setattr(instantane, "ecrire", lambda d: None)
    monkeypatch.setattr(collecte, "INDICATEURS", {c: collecte.INDICATEURS[c] for c in CODES})
    site.pages["w/4-04022027-ap"] = VENTES
    d = collecte.collecter(dire=lambda *a: None)
    for c in CODES:
        g, base = d.evenements[d.evenements["indicateur"] == c], acquis(c)
        assert set(base["periode"]) <= set(g["periode"])
    assert nouvelles(d.evenements[d.evenements["indicateur"] == "EUR.ventes"], acquis()).loc["2026-12", "valeur"] == -0.4
    lus = [u for u in site.appels if "ec.europa.eu" in u]
    assert lus and all(re.match(r"https://ec\.europa\.eu/eurostat/(o/calendars/eventsJson|api/dissemination/|web/products-euro-indicators/w/)", u) for u in lus)


# --- 2. les nouveautés ---------------------------------------------------------------------------------
def test_tout_reprendre_ne_perd_pas_l_historique_si_eurostat_ne_repond_pas(site, monkeypatch, tmp_path):
    """« --complet » un jour de panne : le calendrier ne donne ici que les ventes, les quatre autres séries échouent."""
    monkeypatch.setattr(collecte, "INSTANTANE", tmp_path)
    monkeypatch.setattr(instantane, "INSTANTANE", tmp_path)
    monkeypatch.setattr(instantane, "existe", lambda dossier=tmp_path: (dossier / "provenance.json").exists())
    monkeypatch.setattr(instantane, "ecrire", lambda d: None)
    monkeypatch.setattr(collecte, "INDICATEURS", {c: collecte.INDICATEURS[c] for c in CODES})
    site.pages |= {"eventsJson": CALENDRIER[:1], "w/4-04022027-ap": VENTES, "w/4-04122026-ap": VENTES}
    e = collecte.collecter(complet=True, dire=lambda *a: None)
    assert e.provenance["annonces"]["EUR.pib"]["etat"] == "ancienne_copie" and e.provenance["annonces"]["EUR.ventes"]["etat"] == "a_jour"
    for c in CODES:
        assert set(acquis(c)["periode"]) <= set(e.evenements.loc[e.evenements["indicateur"] == c, "periode"]), c


def test_les_dates_et_les_periodes_viennent_du_calendrier(site):
    j = eurostat.calendrier(pd.Timestamp("2026-12-04", tz="UTC"))
    assert [(str(p), f"{t:%Y-%m-%dT%H:%MZ}") for c, p, t in j if c == "EUR.ventes"] == [
        ("2026-10", "2026-12-04T10:00Z"), ("2026-11", "2027-01-08T10:00Z"), ("2026-12", "2027-02-04T10:00Z")], "une annonce à venir n'est pas une donnée"
    site.pages["eventsJson"] = [annonce("Preliminary flash estimate GDP - EU and euro area", "2027-01-29", "Q4/2026")]
    eurostat.calendrier.cache_clear()
    assert str(eurostat.calendrier(pd.Timestamp("2026-12-04", tz="UTC"))[0][1]) == "2026Q4"


def test_le_service_suffit_quand_ses_donnees_datent_de_l_annonce(site):
    site.pages["sts_trtu_m"] = service({"2026-11": .3, "2026-12": -.4}, "2027-02-04T11:00:00+0100")
    site.pages["w/4-08012027-ap"] = page("Volume of retail trade up by 0.2% in both the euro area and the EU", "In November 2026, compared with October 2026, "
                                         "the seasonally adjusted retail trade volume increased by 0.2% in both the euro area and the EU", "8 January 2027")
    d = nouvelles(evenements.construire("EUR.ventes", None, {}, acquis()), acquis())
    assert d["valeur"].to_dict() == {"2026-11": .2, "2026-12": -.4}, "novembre a été révisé depuis : c'est le communiqué qui compte"
    assert set(d["q_valeur"]) == {"premiere"} and set(d["q_date"]) == {"exacte"}
    assert d["precedent"].to_dict() == {"2026-11": .4, "2026-12": .2}, "le chiffre d'avant est lui aussi une première publication"
    assert not [u for u in site.appels if "04022027" in u], "la page du communiqué ne sert que si le service ne suffit pas"


@pytest.mark.parametrize("reponse", [
    service({"2026-12": -.1}, "2027-02-05T11:00:00+0100"),  # données refaites le lendemain
    service({"2026-12": -.1, "2027-01": .5}, "2027-02-04T11:00:00+0100"),  # un mois plus récent est déjà là
    service({"2026-12": -.1}, "2027-02-04T11:00:00+0100", noms={}),  # composition de la zone euro inconnue
], ids=["autre jour", "autre mois", "autre zone"])
def test_au_moindre_doute_le_communique_du_jour_tranche(site, reponse):
    site.pages |= {"sts_trtu_m": reponse, "w/4-04022027-bp": VENTES, "w/4-04022027-ap": page("Industrial producer prices up by 0.4% in the euro area", "In December 2026")}
    d = nouvelles(evenements.construire("EUR.ventes", None, {}, acquis()), acquis())
    assert d.loc["2026-12", ["valeur", "q_valeur"]].tolist() == [-.4, "premiere"]


def test_la_zone_euro_est_celle_de_la_periode():
    """La Bulgarie y est depuis 2026 : un chiffre de 2025 se lit à 20 pays, un chiffre de 2026 à 21."""
    j = service({"2025-12": 2.0, "2026-01": 1.7}, "2026-02-04T11:00:00+0100")
    quand = pd.Timestamp("2026-02-04T10:00Z")
    assert eurostat.lire_service(j, pd.Period("2025-12"), quand) == (3.0, False)
    assert eurostat.lire_service(j, pd.Period("2026-01"), quand) == (1.7, True)


# --- 3. les révisions ----------------------------------------------------------------------------------
def test_un_chiffre_revise_n_est_jamais_presente_comme_une_premiere_publication(site):
    """Mise à jour tardive et communiqué illisible : le chiffre d'aujourd'hui est gardé, avec son étiquette."""
    site.pages["sts_trtu_m"] = service({"2026-11": .3, "2026-12": -.1}, "2027-02-19T11:00:00+0100")
    d = nouvelles(evenements.construire("EUR.ventes", None, {}, acquis()), acquis())
    assert d["valeur"].to_dict() == {"2026-11": .3, "2026-12": -.1} and set(d["q_valeur"]) == {"actuelle"}


def test_un_communique_corrige_apres_coup_est_signale(site):
    site.pages["w/4-04022027-ap"] = VENTES.replace("<h2>Overview", "<h3>Corrigendum (5 February 2027)</h3><p>The numbers in the third paragraph in the Overview section have been corrected.</p><h2>Overview")
    d = nouvelles(evenements.construire("EUR.ventes", None, {}, acquis()), acquis())
    assert d.loc["2026-12", ["valeur", "q_valeur"]].tolist() == [-.4, "actuelle"]


def test_une_premiere_publication_n_est_jamais_remplacee_mais_un_chiffre_revise_peut_l_etre(site):
    base = acquis()
    base.loc[base.index[-1], ["valeur", "q_valeur"]] = [9.9, "actuelle"]
    site.pages |= {"eventsJson": CALENDRIER[:1], "sts_trtu_m": service({"2026-09": 5.0, "2026-10": 5.0}, "2027-02-19T11:00:00+0100")}
    d = evenements.construire("EUR.ventes", None, {}, base).set_index("periode")
    assert d.loc["2026-09", "valeur"] == -.7 and d.loc["2026-10", "valeur"] == 9.9, "un chiffre révisé n'en remplace pas un autre"
    site.pages["w/4-04122026-ap"] = page("Volume of retail trade up by 0.4% in the euro area", "In October 2026, compared with September 2026, the seasonally "
                                         "adjusted retail trade volume increased by 0.4% in the euro area", "4 December 2026")
    d = evenements.construire("EUR.ventes", None, {}, base).set_index("periode")
    assert d.loc["2026-10", ["valeur", "q_valeur"]].tolist() == [.4, "premiere"]


def test_un_chiffre_introuvable_laisse_un_trou_et_pas_une_invention(site):
    site.pages["w/4-04022027-ap"] = VENTES
    d = nouvelles(evenements.construire("EUR.ventes", None, {}, acquis()), acquis())
    assert list(d.index) == ["2026-12"] and pd.isna(d.loc["2026-12", "precedent"]), "novembre manque : décembre n'a pas de chiffre précédent"
    site.pages.pop("w/4-04022027-ap")
    with pytest.raises(http.SourceIndisponible, match="aucun chiffre"):
        evenements.construire("EUR.ventes", None, {}, acquis())


def test_un_calendrier_vide_est_une_panne_et_pas_une_absence_de_nouvelles(site):
    site.pages["eventsJson"] = []
    with pytest.raises(http.SourceIndisponible, match="calendrier"):
        evenements.construire("EUR.ventes", None, {}, acquis())


def test_l_inflation_garde_sa_saison_a_jour(site):
    site.pages |= {"eventsJson": [annonce("Flash estimate inflation euro area", "2027-01-06", "December 2026")],
                   "prc_hicp_minr": service({"2026-12": 3.5}, "2027-01-06T11:00:00+0100", zones=("EA21",))}
    x = evenements.construire("EUR.cpi", None, {}, acquis("EUR.cpi")).set_index("periode").loc["2026-12"]
    assert (x["valeur"], x["precedent"], x["q_valeur"]) == (3.5, 3.7, "premiere")
    assert x["mois"] == pytest.approx(100 / 146) and x["sortant"] == pytest.approx(100 / 134)


# --- lecture d'un communiqué ---------------------------------------------------------------------------
LECTURES = [
    ("EUR.cpi", "2026-11", "1 December 2026", "Euro area annual inflation down to 3.7%", "Euro area annual inflation is expected to be 3.7 % in November 2026, down from 4.0% in October", 3.7),
    ("EUR.cpi", "2026-11", "1 December 2026", "Euro area annual inflation down to -0.2%", "Euro area annual inflation is expected to be −0.2% in November 2026, down from 0.1%", -.2),
    ("EUR.chomage", "2026-10", "2 December 2026", "Euro area unemployment at 6.6%", "In October 2026, the euro area seasonally adjusted unemployment rate was 6.6%, up from 6.5% in September 2026", 6.6),
    ("EUR.pib", "2024Q4", "30 January 2025", "GDP stable in the euro area and up by 0.1% in the EU", "In the fourth quarter of 2024, seasonally adjusted GDP remained stable in the euro area and increased by 0.1% in the EU", 0),
    ("EUR.production", "2026-09", "16 November 2026", "Industrial production up by 0.2% in both the euro area and the EU", "In September 2026, compared with August 2026, seasonally adjusted industrial production increased by 0.2% in both the euro area and the EU", .2),
    ("EUR.ventes", "2026-09", "6 November 2026", "Volume of retail trade down by 0.7% in the euro area and by 0.6% in the EU", "In September 2026, compared with August 2026, the seasonally adjusted retail trade volume decreased by 0.7% in the euro area and by 0.6% in the EU", -.7),
]


@pytest.mark.parametrize("code, periode, jour, titre, phrase, attendu", LECTURES, ids=[f"{x[0]} {x[5]}" for x in LECTURES])
def test_un_communique_est_lu_deux_fois_et_verifie(code, periode, jour, titre, phrase, attendu):
    p, q = pd.Period(periode), pd.Timestamp(jour, tz="Europe/Luxembourg") + pd.Timedelta(hours=11)
    assert eurostat.lire_communique(page(titre, phrase, jour), code, p, q) == (attendu, False)
    assert eurostat.lire_communique(page(titre, phrase, jour), code, p - 1, q) is None, "une autre période"
    assert eurostat.lire_communique(page(titre, phrase, jour), code, p, q + pd.Timedelta(days=1)) is None, "un autre jour"
    faux = re.sub(r"\d\.\d(?=%)|stable", "5.5% up by 5.5" if "stable" in titre else "5.5", titre, count=1)
    assert eurostat.lire_communique(page(faux, phrase, jour), code, p, q) is None, "le titre et la première phrase ne disent pas la même chose"


@pytest.mark.skipif(not shutil.which("node"), reason="Node n'est pas installé")
def test_l_ecran_dit_combien_de_chiffres_ne_sont_pas_des_premieres_publications(tmp_path):
    def ligne(app):
        t = subprocess.run(["node", str(Path(__file__).with_name("verifier_ecran_idees.js")), str(app), "http:", "methode"], capture_output=True, encoding="utf-8", timeout=60)
        assert t.returncode == 0, t.stderr
        return re.search(r"EUR\s*Ventes au détail.*?exacte", json.loads(t.stdout)["texte"], re.S)[0]
    assert "première publication" in ligne(APPLICATION) and "sauf" not in ligne(APPLICATION)
    app = shutil.copytree(APPLICATION, tmp_path / "app")
    (app / "donnees" / "zz.js").write_text("""var V = DONNEES.evenements, i = DONNEES.reglages.indicateurs.findIndex(function (x) { return x.code === "EUR.ventes"; });
var deux = V.ind.map(function (x, k) { return x === i ? k : -1; }).filter(function (k) { return k >= 0; }).slice(-2);
V.qValeur = V.qValeur.map(function (q, k) { return deux.indexOf(k) >= 0 ? 2 : q; });""", encoding="utf-8")
    assert "première publication, sauf 2" in ligne(app)


def test_le_modele_ne_se_sert_pas_des_etiquettes():
    from remanence import essai, modele
    assert "q_valeur" not in inspect.getsource(modele) + inspect.getsource(essai)
