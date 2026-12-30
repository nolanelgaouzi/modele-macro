"""Les prochaines annonces : une date vient d'un calendrier officiel, ou elle n'est pas donnée."""
import inspect
import json

import pandas as pd
import pytest

from remanence import agenda, export, modele
from remanence.indicateurs import INDICATEURS

FED = """<h4><a id="1">2027 FOMC Meetings</a></h4>
<div class="fomc-meeting__month"><strong>January</strong></div><div class="fomc-meeting__date">26-27</div>
<div class="fomc-meeting__month"><strong>April/May</strong></div><div class="fomc-meeting__date">30-1*</div>
<div class="fomc-meeting__month"><strong>August</strong></div><div class="fomc-meeting__date">22 (notation vote)</div>
<p>Note: A two-day meeting is scheduled for January 25-26, 2028.</p>"""

# un court extrait de chaque page, dans la forme publiée fin 2026, et la première date attendue (heure universelle)
EXTRAITS = [
    (agenda.lire_fed, FED, {"USD.taux": [("2027-01-27T19:00Z", False), ("2027-05-01T18:00Z", False)]}),
    (agenda.lire_g17, "November 2026 18-December-2026 December 2026 15-January-2027",
     {"USD.production": [("2026-12-18T14:15Z", False), ("2027-01-15T14:15Z", False)]}),
    (agenda.lire_bea, "Year 2027 Release January 28 8:30 AM N ews GDP (Advance Estimate), 4th Quarter and Year 2026 February 25 8:30 AM N ews GDP (Second Estimate)",
     {"USD.pib": [("2027-01-28T13:30Z", False)]}),
    (agenda.lire_philadelphie, "8:30 a.m. Jan 21 2027 January Manufacturing Business Outlook Survey", {"USD.philly": [("2027-01-21T13:30Z", False)]}),
    (agenda.lire_bce, "03/02/2027 Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 1) 04/02/2027 Governing Council of the ECB: "
     "monetary policy meeting in Frankfurt (Day 2), followed by press conference 24/02/2027 Governing Council of the ECB: non-monetary policy meeting (virtual)",
     {"EUR.taux": [("2027-02-04T13:15Z", False)]}),
    (agenda.lire_eurostat, json.dumps([
        {"title": "Unemployment", "euroind": True, "start": "2027-01-07T11:00Z", "preliminary": False},
        {"title": "Unemployment", "euroind": False, "start": "2027-01-05T11:00Z", "preliminary": False},
        {"title": "Retail trade", "euroind": True, "start": "2027-07-07T11:00Z", "preliminary": True}]),
     {"EUR.chomage": [("2027-01-07T10:00Z", False)], "EUR.ventes": [("2027-07-07T09:00Z", True)], "EUR.cpi": [], "EUR.pib": [], "EUR.production": []}),
    (agenda.lire_boe, "2027 confirmed dates Thursday 4 February February MPC Summary and minutes 2028 provisional dates Thursday 3 February February MPC Summary",
     {"GBP.taux": [("2027-02-04T12:00Z", False), ("2028-02-03T12:00Z", True)]}),
    (agenda.lire_ons, "Add to calendar Consumer price inflation , UK: December 2026 Release date: 20 January 2027 7:00am | Confirmed "
     "Consumer price inflation , UK: June 2027 time series Release date: 21 July 2027 7:00am | Provisional "
     "UK Labour Market : July 2027 Release date: 13 July 2027 7:00am | Provisional",
     {"GBP.cpi": [("2027-01-20T07:00Z", False)], "GBP.chomage": [("2027-07-13T06:00Z", True)]}),
    (agenda.lire_bns, "18.03.2027 09:30 Monetary policy assessment of 18 March 2027 (press release) 18.03.2027 10:00 Monetary policy assessment of 18 March 2027 (news conference)",
     {"CHF.taux": [("2027-03-18T08:30Z", False)]}),
    (agenda.lire_statcan, json.dumps([{"date": "2027-01-08 00:00:01", "title": "Labour Force Survey"}, {"date": "2027-01-09 00:00:01", "title": "Autre"}]),
     {"CAD.chomage": [("2027-01-08T13:30Z", False)], "CAD.cpi": [], "CAD.pib": []}),
    (agenda.lire_rba, "<table><caption> Board meeting schedule 2027 </caption><tr><th>Month</th><th>Monetary Policy Board</th><th>Payments System Board</th></tr>"
     "<tr><th>March</th><td>15&ndash;16 March</td><td>5 March</td></tr></table>", {"AUD.taux": [("2027-03-16T03:30Z", False)]}),
]


@pytest.mark.parametrize("lecteur, page, attendu", EXTRAITS, ids=[x[0].__name__ for x in EXTRAITS])
def test_chaque_calendrier_est_lu_a_la_bonne_heure(lecteur, page, attendu):
    assert {c: [(f"{t:%Y-%m-%dT%H:%MZ}", p) for t, p in l] for c, l in lecteur(page).items()} == attendu


@pytest.mark.parametrize("lecteur", [c[3] for c in agenda.CALENDRIERS if c[3] not in (agenda.lire_eurostat, agenda.lire_statcan)], ids=lambda f: f.__name__)
def test_une_page_qui_ne_dit_rien_ne_donne_aucune_date(lecteur):
    for page in ("", "<html><body>Access Denied 2027 January 12</body></html>"):
        assert not [d for l in lecteur(page).values() for d in l]


@pytest.fixture
def ailleurs(tmp_path, monkeypatch):
    monkeypatch.setattr(agenda, "AGENDA", tmp_path / "agenda.json")
    return tmp_path / "agenda.json"


MAINTENANT = pd.Timestamp("2026-12-30T12:00Z")
MUET = lambda *a: None  # noqa: E731


def repondre(monkeypatch, pages):
    def texte(u, **k):
        for morceau, page in pages.items():
            if morceau in u:
                return page
        raise RuntimeError("refusé")
    monkeypatch.setattr(agenda.http, "texte", texte)


def test_seules_les_dates_a_venir_sont_gardees_et_les_absences_restent_absentes(ailleurs, monkeypatch):
    repondre(monkeypatch, {"g17": "November 2026 18-December-2026 December 2026 15-January-2027"})
    a = agenda.relever(MUET, MAINTENANT)
    assert list(a["dates"]) == ["USD.production"]
    assert a["dates"]["USD.production"]["dates"] == [{"quand": "2027-01-15T14:15Z", "provisoire": False}]
    assert a["dates"]["USD.production"]["lien"].startswith("https://www.federalreserve.gov/")
    assert agenda.lire() == a


def test_une_source_muette_garde_ses_dernieres_dates(ailleurs, monkeypatch):
    repondre(monkeypatch, {"fomc": FED})
    avant = agenda.relever(MUET, MAINTENANT)["dates"]["USD.taux"]
    repondre(monkeypatch, {"g17": "December 2026 15-January-2027"})
    apres = agenda.relever(MUET, MAINTENANT + pd.Timedelta(days=1))
    assert apres["dates"]["USD.taux"] == avant and "USD.production" in apres["dates"]
    repondre(monkeypatch, {})
    with pytest.raises(RuntimeError, match="aucun calendrier"):
        agenda.relever(MUET, MAINTENANT)
    assert agenda.lire() == apres, "sans réponse, le fichier ne change pas"


def test_sans_fichier_aucune_date(ailleurs):
    assert agenda.lire() == {"releve": None, "dates": {}}


def test_les_adresses_sont_officielles_et_les_indicateurs_existent():
    lus = {c for lecteur, page, _ in EXTRAITS for c in lecteur(page)} | {"JPY.taux", "GBP.pib"}
    assert lus <= set(INDICATEURS)
    officiels = ("federalreserve.gov", "bea.gov", "philadelphiafed.org", "ecb.europa.eu", "ec.europa.eu", "bankofengland.co.uk", "ons.gov.uk",
                 "boj.or.jp", "snb.ch", "statcan.gc.ca", "rba.gov.au")
    for _, lien, adresses, _ in agenda.CALENDRIERS:
        for u in [lien] + (adresses if isinstance(adresses, list) else [adresses()] if adresses else []):
            hote = u.split("/")[2]
            assert u.startswith("https://") and hote.endswith(officiels)


def test_le_modele_ne_voit_jamais_l_agenda():
    """Une date à venir ne doit pas pouvoir entrer dans un calcul."""
    for module in (modele, export):
        assert "agenda" not in inspect.getsource(module)
