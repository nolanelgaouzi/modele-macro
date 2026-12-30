"""La démo en ligne : seulement des données republiables, et un contrôle qui bloque tout le reste.

Ces tests n'ont pas besoin de la copie complète des données : GitHub les relance avant chaque publication.
"""
import json
import re
import shutil
import socket
from datetime import date

import pytest

from remanence import demo, droits, export, instantane, journal
from remanence.chemins import APPLICATION, LIVREES, RACINE, SORTIE_APP
from remanence.indicateurs import INDICATEURS
from test_ecran_idees import afficher

SECRET = "PHRASE-SECRETE-DU-JOURNAL"
INTERDITES = [s for s in droits.ORIGINES if not droits.republiable(s)]


@pytest.fixture(scope="module")
def modele_de_site(tmp_path_factory):
    """Le site, construit une fois. L'application locale ne doit recevoir aucun fichier."""
    racine, avant, avant_journal = tmp_path_factory.mktemp("demo"), export.SORTIE_APP, journal.JOURNAL
    export.SORTIE_APP, journal.JOURNAL = racine / "application", racine / "journal"
    journal.JOURNAL.mkdir()
    (journal.JOURNAL / "journal.jsonl").write_text(SECRET, encoding="utf-8")  # un journal rempli, qui ne doit pas partir
    try:
        demo.construire(racine / "site", dire=lambda *a: None)
        assert not export.SORTIE_APP.exists()
    finally:
        export.SORTIE_APP, journal.JOURNAL = avant, avant_journal
    return racine / "site"


@pytest.fixture
def site(modele_de_site, tmp_path):
    return shutil.copytree(modele_de_site, tmp_path / "site")


def modifier(site, nom, changer):
    t = demo._lire(site, nom)
    changer(t)
    (site / "donnees" / f"{nom}.js").write_text(demo._donnee(nom, t), encoding="utf-8", newline="\n")


def numero(code):
    return list(INDICATEURS).index(code)


def test_le_site_construit_passe_le_controle(modele_de_site):
    assert demo.controler(modele_de_site) == []


# --- le contrôle bloque les données interdites -------------------------------------


@pytest.mark.parametrize("serie", INTERDITES)
def test_une_serie_interdite_bloque_la_publication(site, serie):
    if serie in INDICATEURS:
        modifier(site, "evenements", lambda t: t["ind"].__setitem__(-1, numero(serie)))  # une seule annonce suffit
    else:
        modifier(site, "prix", lambda t: t["taux2a"].__setitem__(serie.removeprefix("2a_"), [None] * len(t["joursTaux"])))
    assert f"série non autorisée : {serie}" in demo.controler(site)


def test_une_serie_interdite_est_vue_ailleurs_que_dans_les_annonces(site):
    modifier(site, "controle", lambda t: t["qualite"].update({"USD.cpi": t["qualite"]["EUR.cpi"]}))
    assert "série non autorisée : USD.cpi" in demo.controler(site)


def test_les_reactions_d_un_taux_interdit_sont_vues(site):
    e = demo._lire(site, "evenements")
    livre = next(i for i, k in enumerate(demo._lire(site, "reactions")["ev"]) if e["ind"][k] == numero("GBP.cpi"))
    modifier(site, "reactions", lambda t: t["taux"].__setitem__(livre, "0"))
    assert "série non autorisée : 2a_GBP" in demo.controler(site)


def test_une_serie_inconnue_du_registre_des_droits_est_refusee(site):
    modifier(site, "prix", lambda t: t["taux2a"].update(SEK=[None] * len(t["joursTaux"])))
    assert "série non autorisée : 2a_SEK" in demo.controler(site)


def test_un_chiffre_interdit_sous_un_nom_autorise_est_refuse(site):
    """Le nom de la série est permis, mais son chiffre ne vient pas de donnees/livrees."""
    modifier(site, "evenements", lambda t: t["valeur"].__setitem__(-1, 9.87))
    assert demo.controler(site) == ["donnees/evenements.js ne vient pas de donnees/livrees"]


def test_les_fichiers_de_l_application_locale_sont_refuses(modele_de_site, tmp_path):
    """Le scénario à éviter : publier par erreur application/donnees, calculé avec la copie complète."""
    if not (SORTIE_APP / "evenements.js").exists() or not instantane.existe():
        pytest.skip("pas de copie complète sur cette machine")
    site = shutil.copytree(modele_de_site, tmp_path / "site")
    for nom in demo.CLES:
        shutil.copyfile(SORTIE_APP / f"{nom}.js", site / "donnees" / f"{nom}.js")
    problemes = demo.controler(site)
    assert {f"série non autorisée : {s}" for s in INTERDITES} <= set(problemes)
    # le seul fichier de résultats, qui ne nomme aucune série, est refusé lui aussi
    shutil.copytree(modele_de_site, site, dirs_exist_ok=True)
    shutil.copyfile(SORTIE_APP / "essai.js", site / "donnees" / "essai.js")
    assert demo.controler(site) == ["donnees/essai.js ne vient pas de donnees/livrees"]


@pytest.mark.parametrize("nom", ["donnees/instantane.csv", "donnees/evenements.js.bak", ".env", "js/suivi.js"])
def test_un_fichier_imprevu_bloque_la_publication(site, nom):
    (site / nom).write_text("x", encoding="utf-8")
    assert f"fichier imprévu : {nom}" in demo.controler(site)


def test_une_rubrique_ou_un_contenu_imprevu_bloque_la_publication(site):
    prix = site / "donnees" / "prix.js"
    propre = prix.read_text(encoding="utf-8")
    prix.write_text(propre + "DONNEES.autre=[1];\n", encoding="utf-8")
    assert any("prix.js illisible" in p for p in demo.controler(site))
    prix.write_text(propre, encoding="utf-8", newline="\n")
    modifier(site, "prix", lambda t: t.update(or_=[1, 2]))
    assert demo.controler(site) == ["donnees/prix.js, rubriques inconnues ou manquantes : or_"]


def test_un_script_ajoute_ou_un_fichier_manquant_bloque_la_publication(site):
    page = site / "index.html"
    page.write_text(page.read_text(encoding="utf-8").replace("</body>", '<script src="https://exemple.fr/suivi.js"></script></body>'), encoding="utf-8")
    assert "index.html n'est pas la page attendue" in demo.controler(site)
    (site / "LICENSE.txt").unlink()
    assert "fichier manquant : LICENSE.txt" in demo.controler(site)


def test_la_commande_echoue_quand_le_site_est_refuse(site, monkeypatch, capsys):
    from remanence.__main__ import main
    modifier(site, "controle", lambda t: t["qualite"].update({"USD.nfp": {}}))
    monkeypatch.setattr("sys.argv", ["remanence", "controler", str(site)])
    assert main() == 1 and "REFUSÉ : série non autorisée : USD.nfp" in capsys.readouterr().out


# --- la construction ne part que des données livrées -------------------------------


def test_une_serie_interdite_au_depart_arrete_la_construction(tmp_path):
    d = instantane.lire(LIVREES)
    d.evenements.loc[d.evenements["indicateur"] == "EUR.cpi", "indicateur"] = "USD.cpi"
    instantane.ecrire(d, tmp_path / "livrees")
    with pytest.raises(ValueError, match="USD.cpi"):
        demo.construire(tmp_path / "site", livrees=tmp_path / "livrees")
    assert not (tmp_path / "site").exists()


def test_aucun_telechargement_possible():
    with demo.sans_reseau():
        with pytest.raises(RuntimeError, match="sans aucun téléchargement"):
            socket.create_connection(("exemple.fr", 443), timeout=1)
    assert socket.socket.connect.__name__ == "connect"


def test_un_dossier_qui_n_est_pas_une_demo_n_est_jamais_efface(tmp_path):
    (tmp_path / "precieux.txt").write_text("à garder", encoding="utf-8")
    with pytest.raises(ValueError, match="dossier vide"):
        demo.construire(tmp_path)
    assert (tmp_path / "precieux.txt").exists()


# --- ce que voit le visiteur -------------------------------------------------------


def test_les_resultats_publies_sont_ceux_du_readme(site):
    p, readme = demo._lire(site, "demo")["publies"], (RACINE / "README.md").read_text(encoding="utf-8")
    assert p["date"] in readme and p["phrase"] in readme.replace("\n", " ")
    for nom, *valeurs in p["lignes"]:
        ligne = f"| {nom} | " + " | ".join(v.replace("−", "-").replace("\u00a0", " ") for v in valeurs) + " |"
        assert ligne in readme
    with pytest.raises(ValueError, match="introuvables"):
        demo.resultats_publies("# Rémanence\n")
    with pytest.raises(ValueError, match="changé de forme"):
        demo.resultats_publies(readme.replace("| Sharpe |", "| Autre |"))


def test_les_resultats_du_readme_sont_ceux_de_la_version_complete():
    """Français et anglais identiques, et égaux à l'application complète tant que ses données sont à la même date."""
    readme = (RACINE / "README.md").read_text(encoding="utf-8")
    p = demo.resultats_publies(readme)
    publies = [[v.replace("−", "-").replace("\u00a0", " ") for v in x[1:]] for x in p["lignes"]]
    anglais = re.search(r"\| Return per year.*?\n\n", readme, re.S)[0].strip().splitlines()
    assert [[v.strip().replace(".", ",").replace("%", " %") for v in x.strip("| ").split("|")[1:]] for x in anglais] == publies
    if not (SORTIE_APP / "essai.js").exists():
        pytest.skip("pas de copie complète sur cette machine")
    lire = lambda nom: demo._lire(SORTIE_APP.parent, nom)
    if demo._en_francais(lire("reglages")["calculeAu"]) != p["date"]:
        pytest.skip("la copie complète est plus récente que les résultats publiés")
    e, periodes = lire("essai"), ("developpement", "verification")
    chiffre = lambda x, n: f"{x:.{n}f}".replace(".", ",")
    sans_signe = lambda t: re.sub(r"^-(?=0,0+$)", "", t)
    choc = e["net"]["macro"][e["jours"].index((date(2015, 1, 15) - date(1970, 1, 1)).days)]
    assert choc == min(e["net"]["macro"])
    assert publies == [[chiffre(100 * e["mesures"]["macro"][z]["rendement"], 1) + " %" for z in periodes],
                       [sans_signe(chiffre(e["mesures"]["macro"][z]["sharpe"], 2)) for z in periodes],
                       [chiffre(e["mesures"]["portage"][z]["sharpe"], 2) for z in periodes],
                       [chiffre(choc / 100, 1) + " %", "–"],
                       [chiffre(100 * e["hasard"][z]["proportion"], 0) + " %" for z in periodes]]


def test_le_lien_de_la_demo_est_dans_les_deux_langues():
    francais, anglais = (RACINE / "README.md").read_text(encoding="utf-8").split("## English")
    assert demo.ADRESSE in francais.split("### ")[0] and demo.ADRESSE in anglais.split("### ")[0]


def test_le_bandeau_les_mentions_et_l_apercu(site):
    page = (site / "index.html").read_text(encoding="utf-8")
    date = demo._en_francais(instantane.lire(LIVREES).provenance["genere"])
    texte = re.sub(r"<[^>]+>", "", re.search(r'<p class="bandeau">.*?</p>', page)[0])
    assert texte == f"Démo avec une partie des données, arrêtées au {date}. La version complète s'installe depuis GitHub."
    assert f'href="{demo.DEPOT}"' in page
    for s in droits.SOURCES.values():
        assert not s.republiable or s.nom in page
    mentions = {s["mention"] for s in demo._lire(site, "reglages")["sources"] if s["livree"]}
    assert mentions == {s.mention for s in droits.SOURCES.values() if s.republiable}
    assert {"LICENSE.txt", "polices/LICENCE-OFL.txt"} <= set(re.findall(r'href="([^"]+)"', page))
    for balise in ("og:title", "og:description", "og:image", "og:url"):
        assert f'property="{balise}"' in page
    image = (site / "apercu.jpg").read_bytes()
    assert image[:3] == b"\xff\xd8\xff" and 20_000 < len(image) < 5_000_000


def test_le_message_d_attente_est_dans_la_page_de_la_demo_seulement(site):
    """Présent avant tout script, donc visible pendant que les données arrivent."""
    page = (site / "index.html").read_text(encoding="utf-8")
    assert re.search(r'<main id="contenu"[^>]*><p class="attente" role="status">Chargement des données…</p></main>', page)
    assert page.index("Chargement des données…") < page.index("<script")
    assert "font: 16px system-ui" in (site / "css" / "demo.css").read_text(encoding="utf-8")
    assert "Chargement des données" not in (APPLICATION / "index.html").read_text(encoding="utf-8")


def test_aucun_suivi_ni_appel_exterieur(site):
    page = (site / "index.html").read_text(encoding="utf-8")
    charges = re.findall(r'(?:src|<link rel="(?:stylesheet|icon)"[^>]*href)="([^"]+)"', page)
    assert charges and not [x for x in charges if x.startswith(("http", "//"))]
    assert "connect-src 'none'" in page
    assert "!O.demo && /^http/" in (site / "js" / "application.js").read_text(encoding="utf-8")


def test_l_application_installee_ne_sait_rien_de_la_demo():
    page = (APPLICATION / "index.html").read_text(encoding="utf-8")
    assert "demo" not in page.lower() and "bandeau" not in page and "og:" not in page
    assert not (SORTIE_APP / "demo.js").exists()
    assert json.dumps(sorted(demo.CLES)) == json.dumps(sorted(re.findall(r'donnees/(\w+)\.js', page)))


# --- l'écran « Préparer une idée » dans la démo ------------------------------------


@pytest.mark.skipif(not shutil.which("node"), reason="Node n'est pas installé")
@pytest.mark.parametrize("protocole", ["https:", "http:"])
def test_l_ecran_des_idees_fonctionne_sans_rien_enregistrer(modele_de_site, protocole):
    e = afficher(modele_de_site, protocole)
    assert e["appels"] == [], "ni appel au serveur local, ni stockage dans le navigateur"
    assert e["bouton"]["inactif"] and "réservé à la version complète" in e["bouton"]["texte"]
    assert "Dans cette démo, rien n'est enregistré" in e["texte"]
    assert "5 882 €" in e["comptes"], "le risque se calcule avec les données de la démo"
    assert 1 <= len(e["fiches"]) <= 2 and e["exemples"] == ["exemple"] * len(e["fiches"])
    assert "Trop peu d'idées pour conclure" in e["texte"] and "date non connue" in e["texte"]
    rendement = demo._lire(modele_de_site, "demo")["publies"]["lignes"][0][2].replace("\u00a0", " ").removeprefix("−")
    assert f"le modèle perd {rendement} par an depuis 2022" in e["rappel"], "le chiffre publié, celui de la version complète"


def test_le_journal_n_est_jamais_dans_la_demo(site):
    """Même avec un journal rempli sur l'ordinateur, rien n'en part. Et un journal glissé dans le site le bloque."""
    fichiers = [f for f in site.rglob("*") if f.is_file()]
    assert len(fichiers) > 20 and not [f for f in fichiers if "journal" in f.name or "agenda" in f.name or f.suffix == ".jsonl"]
    assert not [f for f in fichiers if SECRET.encode() in f.read_bytes()]
    code = (RACINE / "remanence" / "demo.py").read_text(encoding="utf-8")
    assert "journal" not in code.lower() and "agenda" not in code.lower(), "la construction ne connaît même pas ces fichiers"
    (site / "donnees" / "journal.jsonl").write_text(SECRET, encoding="utf-8")
    assert "fichier imprévu : donnees/journal.jsonl" in demo.controler(site)
