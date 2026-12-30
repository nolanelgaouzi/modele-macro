"""Statistics NZ et la BCE demandent une pause entre deux lectures : elle tient toujours, se voit à l'écran, et n'arrête pas les autres sites."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from remanence import collecte, evenements, instantane
from remanence.serveur import MiseAJour
from remanence.sources import http

NZ, BCE, AUTRE = "www.stats.govt.nz", "www.ecb.europa.eu", "www.rba.gov.au"


class Reponse:
    def __init__(self, code=200, vers=None):
        self.status_code, self.content, self.is_redirect = code, b"page", vers is not None
        self.next = type("Suite", (), {"url": vers})


class Horloge:
    """Le temps n'avance que quand on attend : les vraies pauses de 10 et 5 secondes se vérifient sans attendre."""

    def __init__(self):
        self.t, self.verrou = 1000.0, threading.Lock()

    def monotonic(self):
        return self.t

    time = monotonic

    def sleep(self, s):
        with self.verrou:
            self.t += s


@pytest.fixture
def lectures(monkeypatch, tmp_path):
    """Un faux Internet. Chaque lecture dure « duree » et laisse (site, début, fin, adresse)."""
    faites, reponses = [], {}

    class Session:
        def get(self, url, **k):
            debut = http.time.monotonic()
            http.time.sleep(lectures.duree)
            faites.append((url.split("/")[2], debut, http.time.monotonic(), url))
            r = reponses.get(url)
            return r.pop(0) if r else Reponse()
    lectures = type("Lectures", (), {"faites": faites, "reponses": reponses, "duree": 0.0})
    monkeypatch.setattr(http, "CACHE", tmp_path)
    monkeypatch.setattr(http, "_obtenir_session", Session)
    for memoire in ("_dernier", "_verrous", "_etapes"):
        monkeypatch.setattr(http, memoire, {})
    return lectures


def ecarts(faites, site):
    l = sorted(x for x in faites if x[0] == site)
    return [b[1] - a[2] for a, b in zip(l, l[1:])]


def test_les_pauses_sont_celles_que_les_sites_demandent():
    assert http.PAUSES[NZ][1] >= 10 and http.PAUSES[BCE][1] >= 5


@pytest.mark.parametrize("site,pause", [(NZ, 10), (BCE, 5)])
def test_dix_ou_cinq_secondes_entre_la_fin_d_une_lecture_et_la_suivante(lectures, monkeypatch, site, pause):
    monkeypatch.setattr(http, "time", Horloge())
    lectures.duree = 1.5
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda i: http.telecharger(f"https://{site}/{i}"), range(12)))
    assert len(lectures.faites) == 12 and min(ecarts(lectures.faites, site)) >= pause


def test_la_pause_tient_avec_de_vraies_lectures_paralleles_et_les_autres_sites_n_attendent_pas(lectures, monkeypatch):
    monkeypatch.setattr(http, "PAUSES", {NZ: ("Statistics NZ", 0.5), BCE: ("BCE", 0.25)})
    monkeypatch.setattr(http, "DELAI_DEFAUT", 0.0)
    lectures.duree = 0.02
    debut = time.monotonic()
    with ThreadPoolExecutor(30) as ex:
        list(ex.map(lambda u: http.telecharger(u), [f"https://{s}/{i}" for i in range(4) for s in (NZ, BCE, AUTRE)]))
    assert min(ecarts(lectures.faites, NZ)) >= 0.5 and min(ecarts(lectures.faites, BCE)) >= 0.25
    assert max(x[2] for x in lectures.faites if x[0] == AUTRE) - debut < 0.4, "les autres sites ne sont pas ralentis"


def test_un_echec_ou_un_renvoi_compte_comme_une_lecture(lectures, monkeypatch):
    monkeypatch.setattr(http, "time", Horloge())
    lectures.reponses |= {f"https://{NZ}/a": [Reponse(503), Reponse(301, f"https://{NZ}/b")], f"https://{NZ}/b": [Reponse(404)]}
    assert http.telecharger(f"https://{NZ}/a", accepter_404=True) == b""
    assert [x[3][-1] for x in lectures.faites] == ["a", "a", "b"] and min(ecarts(lectures.faites, NZ)) >= 10


@pytest.mark.parametrize("oubli", ["application fermée puis rouverte", "trace effacée du disque"])
def test_la_pause_tient_grace_a_la_memoire_ou_au_disque(lectures, monkeypatch, tmp_path, oubli):
    dormi = []
    monkeypatch.setattr(http, "PAUSES", {NZ: ("Statistics NZ", 0.3)})
    http.telecharger(f"https://{NZ}/a")
    if oubli.startswith("application"):
        http._dernier.clear()  # l'application repart sans aucun souvenir
    else:
        (tmp_path / NZ / "derniere_lecture.txt").unlink()
    vrai = time.sleep
    monkeypatch.setattr(http.time, "sleep", lambda s: (dormi.append(s), vrai(s)))
    http.telecharger(f"https://{NZ}/b")
    assert 0.2 < max(dormi) <= 0.3
    dormi.clear()
    http.telecharger(f"https://{NZ}/b")
    assert not dormi, "une page déjà gardée ne demande ni lecture ni pause"


def test_l_attente_se_voit_a_l_ecran_et_dans_la_fenetre(lectures, monkeypatch, capsys):
    monkeypatch.setattr(http, "PAUSES", {NZ: ("Statistics NZ", 0.6)})
    maj = MiseAJour()
    maj.en_cours, maj.message = True, "Mise à jour : Inflation (EUR)"
    http.telecharger(f"https://{NZ}/a")
    assert maj.etat()["message"] == "Mise à jour : Inflation (EUR)", "sans attente, rien ne change"
    fil = threading.Thread(target=http.telecharger, args=(f"https://{NZ}/b",))
    fil.start()
    time.sleep(0.2)
    pendant = maj.etat()["message"]
    fil.join()
    assert pendant == "Mise à jour : Statistics NZ, prochaine lecture dans 1 s (pause demandée par ce site)"
    assert maj.etat()["message"] == "Mise à jour : Inflation (EUR)"
    assert "Statistics NZ : pause" in capsys.readouterr().out


def test_les_series_en_pause_ne_prennent_la_place_de_personne(monkeypatch, tmp_path):
    """Six autres séries avancent toujours ensemble, même quand toutes celles des deux sites attendent."""
    libre, ensemble = threading.Event(), threading.Barrier(6, timeout=5)

    def construire(code, *reste):
        if code in collecte.A_PAUSES:
            assert libre.wait(10)
        elif code in premieres:
            ensemble.wait()
            if code == premieres[0]:
                libre.set()
        raise http.SourceIndisponible("essai")
    premieres = [c for c in collecte.INDICATEURS if c not in collecte.A_PAUSES][:6]
    # les séries en pause passent devant : sans places à elles, il n'en resterait que deux
    ordre = [*collecte.A_PAUSES, *premieres]
    monkeypatch.setattr(collecte, "INDICATEURS", {c: collecte.INDICATEURS[c] for c in ordre})
    monkeypatch.setattr(evenements, "construire", construire)
    monkeypatch.setattr(http, "telecharger", lambda u, **k: (_ for _ in ()).throw(http.SourceIndisponible("essai")))
    monkeypatch.setattr(instantane, "ecrire", lambda d: None)
    monkeypatch.setattr(collecte, "INSTANTANE", tmp_path)
    monkeypatch.setattr(instantane, "existe", lambda dossier=tmp_path: (dossier / "provenance.json").exists())
    with pytest.raises(RuntimeError, match="aucune source ne répond"):  # première ouverture, et tout échoue exprès
        collecte.collecter(complet=True, dire=lambda *a: None)  # complet : toutes les séries partent dans le même lot
    assert libre.is_set() and not ensemble.broken
