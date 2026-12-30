"""Ce que montre l'écran « Préparer une idée » dans l'application installée."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from remanence.chemins import APPLICATION

ICI = Path(__file__).resolve().parent
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node n'est pas installé")


def afficher(app, protocole="http:", adresse="EURUSD/baisse/20"):
    r = subprocess.run(["node", str(ICI / "verifier_ecran_idees.js"), str(app), protocole, adresse], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return {k: v.replace("\u00a0", " ").replace("\u202f", " ") if isinstance(v, str) else v for k, v in json.loads(r.stdout).items()}


@pytest.fixture(scope="module")
def ecran():
    return afficher(APPLICATION)


def rendement_publie():
    t = (APPLICATION / "donnees" / "essai.js").read_text(encoding="utf-8")
    return json.loads(t[t.index("{", t.index("essai")):].rstrip().rstrip(";"))["mesures"]["macro"]["verification"]["rendement"]


def test_les_quatre_blocs_sont_la(ecran):
    assert [t for t in ecran["titres"] if t.startswith("M") or t.startswith("Ce que")] == ["Mon idée", "Ce que disent les données", "Mon risque", "Mon journal"]
    assert "Vous pensez que l'euro va baisser face au dollar" in ecran["texte"]


def test_le_rappel_vient_des_calculs(ecran, tmp_path):
    r = rendement_publie()
    attendu = f"Suivi seul, le modèle {'perd' if r < 0 else 'gagne'} {abs(100 * r):.1f}".replace(".", ",") + " % par an depuis 2022."
    assert ecran["rappel"].startswith(attendu)
    code = (APPLICATION / "js" / "page_idees.js").read_text(encoding="utf-8")
    assert not re.search(r"2,4|0,024|2022", code), "aucun de ces chiffres n'est écrit dans l'écran"
    # si le résultat changeait, le rappel changerait avec lui
    app = shutil.copytree(APPLICATION, tmp_path / "app")
    f = app / "donnees" / "essai.js"
    f.write_text(f.read_text(encoding="utf-8") + "\nDONNEES.essai.mesures.macro.verification.rendement=0.031;", encoding="utf-8")
    assert "le modèle gagne 3,1 % par an" in afficher(app)["rappel"]


def test_sans_calendrier_les_dates_sont_dites_inconnues(ecran):
    assert "date non connue" in ecran["texte"]


def test_aucun_conseil_ni_recommandation(ecran):
    for nom in ("page_idees.js", "calculs_idees.js"):
        t = (APPLICATION / "js" / nom).read_text(encoding="utf-8").lower()
        assert "recommand" not in t and "conseillons" not in t and "vous devriez" not in t
    assert "ne prédit rien et ne donne aucun conseil" in ecran["texte"]


def test_l_enregistrement_demande_les_deux_phrases(ecran):
    assert not ecran["bouton"]["inactif"] and "Il manque « Pourquoi, en une phrase »" in ecran["texte"]
    assert not [a for a in ecran["appels"] if a.startswith("POST")], "rien n'est envoyé tant qu'elles manquent"


def test_ouvert_sans_le_serveur_l_ecran_le_dit():
    e = afficher(APPLICATION, "file:")
    assert e["appels"] == [] and e["bouton"]["inactif"] and "Lancer Remanence.bat" in e["texte"]


@pytest.mark.parametrize("adresse, phrase", [("USDJPY/hausse/60", "le dollar va monter face au yen d'ici 60 séances"), ("CHFJPY/baisse/5", "le franc suisse va baisser face au yen"),
                                             ("GBPUSD/hausse/20", "la livre va monter face au dollar"), ("EURXXX/nulle/7", "l'euro va baisser face au dollar d'ici 20 séances")])
def test_l_adresse_choisit_la_paire_et_la_direction(adresse, phrase):
    assert phrase in afficher(APPLICATION, adresse=adresse)["texte"]
