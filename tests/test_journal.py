"""Le journal des idées : rien ne se modifie, tout laisse une trace, et une coupure n'abîme rien."""
import http.client
import json
import os
import subprocess
import threading

import pytest

from remanence import agenda, fichiers, journal
from remanence.chemins import APPLICATION, JOURNAL, RACINE
from remanence.journal import Journal, Refus

IDEE = {"paire": "EURUSD", "sens": -1, "horizon": 20, "modele": 1, "pourquoi": "Les taux américains restent plus hauts.",
        "tort": "La Fed baisse son taux.", "capital": 10000, "perteAcceptee": .01, "marge": .02, "margeProposee": .017,
        "montant": 5000, "pertePrevue": 100, "pirePerte": 230.5, "coursReference": 1.1, "coursSortie": 1.122,
        "jourReference": 20000, "score": .09, "tendance": -.02, "ecartTaux": None}


@pytest.fixture
def j(tmp_path):
    return Journal(tmp_path / "journal")


@pytest.fixture
def trois(j):
    for k in range(3):
        j.enregistrer(IDEE | {"pourquoi": f"Idée {k + 1}"})
    return j


def ecartes(j):
    return sorted(j.dossier.glob("*.ecarte-*.jsonl"))


def test_tout_est_fige_avec_la_date_et_relu_a_l_identique(j):
    ligne, = j.enregistrer(IDEE)
    assert ligne["genre"] == "idee" and ligne["n"] == 1 and ligne["contenu"] == IDEE
    assert ligne["date"].endswith("Z") and len(ligne["date"]) == 20
    assert Journal(j.dossier).lire() == [ligne], "un nouveau démarrage retrouve la même chose"


def test_les_deux_taux_et_leur_date_sont_figes_avec_l_idee(j):
    taux = {"tauxBase": 2.75, "tauxBaseDepuis": 20810, "tauxCotee": 4.125, "tauxCoteeDepuis": 20797}
    assert j.enregistrer(IDEE | taux)[0]["contenu"] == IDEE | taux
    with pytest.raises(Refus, match="tauxBase"):
        j.enregistrer(IDEE | {"tauxBase": "2,75"})


def test_une_idee_se_cloture_une_seule_fois_et_avec_un_commentaire(j):
    j.enregistrer(IDEE)
    with pytest.raises(Refus, match="obligatoire"):
        j.cloturer({"idee": 1, "commentaire": "  "})
    lignes = j.cloturer({"idee": 1, "commentaire": "La Fed a baissé."})
    assert lignes[0]["contenu"] == IDEE, "la clôture s'ajoute, l'idée reste telle quelle"
    assert lignes[1]["contenu"] == {"idee": 1, "commentaire": "La Fed a baissé."}
    for demande, raison in (({"idee": 1, "commentaire": "Encore"}, "déjà"), ({"idee": 2, "commentaire": "x"}, "introuvable"), (None, "introuvable")):
        with pytest.raises(Refus, match=raison):
            j.cloturer(demande)
    assert j.lire() == lignes


def test_aucune_fonction_ne_modifie_ni_ne_supprime():
    publiques = {n for n in vars(Journal) if not n.startswith("_")}
    assert publiques == {"lire", "enregistrer", "cloturer"}


# --- modifier ou supprimer à la main se voit ----------------------------------------


def changer(f, avant, apres):
    t = f.read_text(encoding="utf-8")
    assert avant in t
    f.write_text(t.replace(avant, apres), encoding="utf-8", newline="\n")


@pytest.mark.parametrize("geste, mot", [
    (lambda j: changer(j.fichier, "Idée 2", "Idée changée"), "modifié"),
    (lambda j: j.fichier.write_text("".join(j.fichier.read_text(encoding="utf-8").splitlines(True)[:-1]), encoding="utf-8", newline="\n"), "raccourci"),
    (lambda j: j.fichier.write_text("".join(j.fichier.read_text(encoding="utf-8").splitlines(True)[1:]), encoding="utf-8", newline="\n"), "modifié"),
    (lambda j: j.fichier.write_text("", encoding="utf-8"), "raccourci"),
    (lambda j: j.fichier.write_bytes(b"\xff\x00abc"), "abîmé"),
    (lambda j: j.fichier.unlink(), "supprimé"),
    (lambda j: changer(j.copie, "Idée 2", "Idée changée"), "copie de secours"),
])
def test_un_fichier_touche_a_la_main_est_retabli_avec_une_trace(trois, geste, mot):
    avant = trois.lire()
    geste(trois)
    apres = Journal(trois.dossier).lire()
    assert apres[:3] == avant, "les trois idées d'origine sont toujours là"
    assert len(apres) == 4 and apres[3]["genre"] == "alerte" and mot in apres[3]["contenu"]["texte"]
    assert ecartes(trois), "le fichier touché est gardé à côté"
    assert Journal(trois.dossier).lire() == apres, "la trace reste, et ne s'ajoute qu'une fois"


def test_une_trace_ne_disparait_pas_non_plus(trois):
    changer(trois.fichier, "Idée 2", "Idée changée")
    trace = trois.lire()[3]
    trois.fichier.write_text("".join(trois.fichier.read_text(encoding="utf-8").splitlines(True)[:3]), encoding="utf-8", newline="\n")
    apres = trois.lire()
    assert apres[3] == trace and apres[4]["genre"] == "alerte"


def test_reculer_l_horloge_est_refuse(trois, monkeypatch):
    avant, maintenant = trois.lire(), journal._maintenant()
    monkeypatch.setattr(journal, "_maintenant", lambda: maintenant - journal.dt.timedelta(days=30))
    with pytest.raises(Refus, match="horloge"):
        trois.enregistrer(IDEE)
    assert trois.lire() == avant


# --- une coupure pendant l'écriture -------------------------------------------------


class Coupure(BaseException):
    """Comme une panne de courant : rien ne l'attrape."""


@pytest.mark.parametrize("moment", ["fsync", "replace"])
@pytest.mark.parametrize("passage", [1, 2])
def test_une_coupure_ne_perd_aucune_idee_deja_enregistree(trois, monkeypatch, moment, passage):
    """La coupure tombe avant ou pendant le remplacement, sur le journal (1) puis sur sa copie (2)."""
    avant, vrai, n = trois.lire(), getattr(os, moment), []

    def couper(*a):
        n.append(1)
        if len(n) == passage:
            raise Coupure
        return vrai(*a)
    monkeypatch.setattr(fichiers.os, moment, couper)
    with pytest.raises(Coupure):
        trois.enregistrer(IDEE | {"pourquoi": "Idée 4"})
    monkeypatch.undo()
    apres = Journal(trois.dossier).lire()
    assert apres[:3] == avant and not [x for x in apres if x["genre"] == "alerte"], "une coupure n'est pas une fraude"
    assert len(apres) == (3 if passage == 1 else 4), "l'idée est là en entier, ou pas du tout"
    assert len(trois.enregistrer(IDEE)) == len(apres) + 1, "le journal continue de fonctionner"


def test_un_fichier_a_moitie_ecrit_reste_a_cote_de_l_ancien(tmp_path, monkeypatch):
    f = tmp_path / "x.json"
    fichiers.ecrire_texte(f, "ancien")
    monkeypatch.setattr(fichiers.os, "fsync", lambda _: (_ for _ in ()).throw(Coupure()))
    with pytest.raises(Coupure):
        fichiers.ecrire_texte(f, "nouveau")
    assert f.read_text(encoding="utf-8") == "ancien"


def test_deux_fenetres_en_meme_temps_n_en_perdent_aucune(j):
    fils = [threading.Thread(target=j.enregistrer, args=(IDEE,)) for _ in range(12)]
    [f.start() for f in fils], [f.join() for f in fils]
    assert [x["n"] for x in j.lire()] == list(range(1, 13))


# --- ce qui est refusé --------------------------------------------------------------


@pytest.mark.parametrize("change", [
    {"paire": "EURXXX"}, {"sens": 0}, {"sens": True}, {"horizon": 7}, {"modele": 2}, {"pourquoi": ""}, {"pourquoi": " \n"}, {"tort": None},
    {"pourquoi": "x" * 401}, {"capital": 0}, {"capital": "10000"}, {"marge": 0}, {"montant": float("nan")}, {"coursReference": None},
    {"montant": 6000}, {"pertePrevue": 50}, {"coursSortie": 1.078}, {"montant": 20000, "marge": .005, "pertePrevue": 100, "coursSortie": 1.1055},
    {"jourReference": 90000}])
def test_une_idee_incomplete_ou_incoherente_est_refusee(j, change):
    with pytest.raises(Refus):
        j.enregistrer(IDEE | change)
    assert j.lire() == [] and not j.fichier.exists()


def test_seuls_les_champs_prevus_sont_gardes_et_le_texte_tient_sur_une_ligne(j):
    j.enregistrer(IDEE | {"resultat": 999, "pourquoi": " Deux\nlignes\u2028 et « guillemets » \x00"})
    c = j.lire()[0]["contenu"]
    assert "resultat" not in c and c["pourquoi"] == "Deux lignes et « guillemets »"
    assert len(j.fichier.read_text(encoding="utf-8").strip().split("\n")) == 1


# --- par le serveur local -----------------------------------------------------------


@pytest.fixture
def port(j):
    from remanence.serveur import creer
    s = creer(0, j)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()
    s.server_close()


def demander(port, chemin, methode="GET", corps=None, **entetes):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(methode, chemin, body=corps if corps is None or isinstance(corps, (str, bytes)) else json.dumps(corps), headers=entetes)
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"null")


NOUS = {"X-Remanence": "1"}


def test_l_ecran_enregistre_puis_cloture(port, j):
    assert demander(port, "/api/journal") == (200, {"lignes": []})
    assert demander(port, "/api/journal/idee", "POST", IDEE, **NOUS)[0] == 200
    code, r = demander(port, "/api/journal/cloture", "POST", {"idee": 1, "commentaire": "Fini."}, **NOUS)
    assert code == 200 and [x["genre"] for x in r["lignes"]] == ["idee", "cloture"] and r["lignes"] == j.lire()
    code, r = demander(port, "/api/journal/idee", "POST", IDEE | {"tort": ""}, **NOUS)
    assert code == 400 and "obligatoire" in r["erreur"]


@pytest.mark.parametrize("methode, chemin", [
    ("PUT", "/api/journal/idee"), ("PATCH", "/api/journal/idee"), ("DELETE", "/api/journal/idee"), ("DELETE", "/api/journal"),
    ("POST", "/api/journal"), ("POST", "/api/journal/idee/1"), ("POST", "/api/journal/supprimer"), ("POST", "/api/journal/modifier")])
def test_aucune_adresse_ne_modifie_ni_ne_supprime(port, j, methode, chemin):
    j.enregistrer(IDEE)
    avant = j.fichier.read_bytes()
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(methode, chemin, body=json.dumps(IDEE | {"idee": 1, "commentaire": "x"}), headers=NOUS)
    assert c.getresponse().status in (404, 501)
    assert j.fichier.read_bytes() == avant


def test_un_autre_site_ne_lit_ni_n_ecrit_le_journal(port, j):
    assert demander(port, "/api/journal/idee", "POST", IDEE)[0] == 403
    assert demander(port, "/api/journal/idee", "POST", IDEE, **NOUS, Origin="https://exemple.com")[0] == 403
    assert demander(port, "/api/journal", Host="exemple.com")[0] == 403
    assert demander(port, "/api/journal", Origin="https://exemple.com")[0] == 403
    assert j.lire() == []


@pytest.mark.parametrize("corps", [None, "pas du json", "[]", "1", b"\xff\xfe", "x" * 30_000])
def test_un_envoi_illisible_ne_casse_rien(port, j, corps):
    assert demander(port, "/api/journal/idee", "POST", corps, **NOUS)[0] == 400
    assert j.lire() == []


# --- le journal ne quitte pas l'ordinateur ------------------------------------------


def test_le_journal_est_exclu_de_git():
    if not (RACINE / ".git").exists():
        pytest.skip("pas un dépôt git")
    assert JOURNAL == RACINE / "donnees" / "journal"
    for nom in ("journal.jsonl", "journal.copie.jsonl", "journal.jsonl.nouveau", "journal.ecarte-20260101-000000.jsonl"):
        assert subprocess.run(["git", "check-ignore", "-q", f"donnees/journal/{nom}"], cwd=RACINE).returncode == 0, nom
    suivis = subprocess.run(["git", "log", "--all", "--format=", "--name-only", "--", "donnees/journal", ":(glob)**/journal*.jsonl"],
                            cwd=RACINE, capture_output=True, text=True).stdout
    assert suivis.strip() == "", "aucun commit n'a jamais contenu le journal"


def test_le_journal_est_hors_du_dossier_servi(port):
    assert not JOURNAL.is_relative_to(APPLICATION)
    for chemin in ("/donnees/journal/journal.jsonl", "/../donnees/journal/journal.jsonl", "/%2e%2e/donnees/journal/journal.jsonl"):
        assert demander(port, chemin)[0] == 404


def test_l_agenda_n_ecrit_pas_dans_le_journal(j, tmp_path, monkeypatch):
    j.enregistrer(IDEE)
    avant = {f.name: f.read_bytes() for f in j.dossier.iterdir()}
    monkeypatch.setattr(agenda, "AGENDA", tmp_path / "agenda.json")
    monkeypatch.setattr(agenda.http, "texte", lambda *a, **k: "{}")
    agenda.relever(dire=lambda *a: None)
    assert {f.name: f.read_bytes() for f in j.dossier.iterdir()} == avant
