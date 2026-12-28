"""Le site de démonstration : l'application, calculée avec les seules données librement republiables.

« python -m remanence demo site » construit le dossier à publier, à partir de donnees/livrees et sans rien
télécharger. « python -m remanence controler site » relit ensuite les fichiers produits, un par un, et refuse
la publication si l'un d'eux contient une série que son organisme ne laisse pas republier, un chiffre qui ne
vient pas de donnees/livrees, ou un fichier imprévu.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import socket
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import droits, export, instantane
from .chemins import APPLICATION, LIVREES, RACINE

DEPOT = "https://github.com/nolanelgaouzi/modele-macro"
ADRESSE = "https://nolanelgaouzi.github.io/modele-macro/"
HABILLAGE = RACINE / "demo"  # ce qui n'existe que dans la démo : styles et image d'aperçu
TITRE = "Rémanence : comment huit devises réagissent aux surprises économiques"
DESCRIPTION = ("Démo gratuite, dans le navigateur : scores par devise, réactions passées des marchés, simulateur "
               "et test honnête sur le passé.")
# Dans la page dès l'ouverture ; l'application le retire en affichant son premier écran.
ATTENTE = '<p class="attente" role="status">Chargement des données…</p>'
RESULTATS = ["Rendement par an", "Sharpe", "Sharpe du portage simple",
             "Perte du 15 janvier 2015 (abandon du cours plancher suisse)", "Versions au hasard aussi bonnes ou meilleures"]
MOIS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()

# Tout ce que les fichiers de données ont le droit de contenir. Une clé nouvelle bloque la publication :
# elle doit d'abord être ajoutée ici, avec le contrôle qui va avec.
CLES = {
    "reglages": {"devises", "noms", "paires", "categories", "demiVies", "plafond", "fraisPb", "horizon", "volCible", "debutTest",
                 "finDev", "calculeAu", "dernierPrix", "indicateurs", "sources"},
    "scores": {"jours", "score", "amplitude"},
    "evenements": {"ind", "periode", "publie", "valeur", "precedent", "attendu", "amplitude", "z", "externe", "qDate", "qValeur",
                   "entree", "poids"},
    "reactions": {"ev", "panier", "dollar", "taux"},
    "prix": {"jours", "changes", "joursTaux", "taux2a", "directeurs"},
    "essai": {"jours", "net", "brutMacro", "mesures", "mesuresBrut", "hasard", "frais", "demiVies", "delais", "seuls", "annees",
              "annuel", "parDevise", "classement", "correlations", "poids", "position"},
    "controle": {"bce", "sources", "qualite"},
}


def autorisee(serie: str) -> bool:
    """Une série inconnue du registre des droits est refusée, comme une série interdite."""
    return serie in droits.ORIGINES and droits.republiable(serie)


def absentes() -> list[str]:
    return [s for s in droits.ORIGINES if not droits.republiable(s)]


def _en_francais(date: str) -> str:
    a, m, j = (int(x) for x in date[:10].split("-"))
    return f"{'1er' if j == 1 else j} {MOIS[m - 1]} {a}"


# --- ce que la démo ajoute à l'application -----------------------------------------


def resultats_publies(texte: str | None = None) -> dict:
    """Les résultats de la version complète, lus dans le README : aucun chiffre n'est recopié à la main."""
    t = (texte or (RACINE / "README.md").read_text(encoding="utf-8")).split("## English")[0]
    m = re.search(r"### Ce que dit le test\n\n\*\*(?P<phrase>[^*]+)\*\*.*?Au (?P<date>\d{1,2}(?:er)? \S+ \d{4}), après frais :\n\n"
                  r"(?P<table>(?:\|[^\n]*\n)+)", t, re.S)
    if not m:
        raise ValueError("README.md : les résultats de la version complète sont introuvables")
    lignes = [[c.strip() for c in x.strip().strip("|").split("|")] for x in m["table"].splitlines()]
    corps = {x[0]: x[1:] for x in lignes[2:]}
    if list(corps) != RESULTATS or any(len(x) != 3 for x in lignes) or not all(
            re.fullmatch(r"-?\d+(,\d+)?( %)?|–", v) for x in corps.values() for v in x):
        raise ValueError("README.md : le tableau des résultats a changé de forme")
    return {"phrase": m["phrase"], "date": m["date"], "periodes": lignes[0][1:],
            "lignes": [[k, *(v.replace("-", "−").replace(" %", "\u00a0%") for v in x)] for k, x in corps.items()]}


def fiche(d: instantane.Donnees) -> dict:
    return {"depot": DEPOT, "arreteAu": _en_francais(d.provenance["genere"]), "absentes": absentes(), "publies": resultats_publies()}


def page(f: dict) -> str:
    """La page de l'application, plus le bandeau, les sources, l'aperçu pour les réseaux et l'interdiction de tout appel extérieur."""
    t = (APPLICATION / "index.html").read_text(encoding="utf-8")
    e = html.escape
    tete = f"""<title>{e(TITRE)}</title>
<meta name="description" content="{e(DESCRIPTION)}">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<link rel="canonical" href="{ADRESSE}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Rémanence">
<meta property="og:locale" content="fr_FR">
<meta property="og:url" content="{ADRESSE}">
<meta property="og:title" content="{e(TITRE)}">
<meta property="og:description" content="{e(DESCRIPTION)}">
<meta property="og:image" content="{ADRESSE}apercu.jpg">
<meta property="og:image:type" content="image/jpeg">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="627">
<meta property="og:image:alt" content="Écran de Rémanence : score macro de huit devises sur six mois">
<meta name="twitter:card" content="summary_large_image">"""
    bandeau = (f'<p class="bandeau">Démo avec une partie des données, arrêtées au {e(f["arreteAu"])}. '
               f'La version complète <a href="{DEPOT}" target="_blank" rel="noopener">s\'installe depuis GitHub</a>.</p>')
    noms = ", ".join(e(s.nom) for s in droits.SOURCES.values() if s.republiable)
    pied = f"""<footer class="pied">
<p>Sources : {noms}. Données retraitées par Rémanence, qu'aucun organisme n'approuve. <a href="#methode/sources">Mentions et conditions de chaque organisme</a></p>
<p>Code sous <a href="LICENSE.txt">licence MIT</a> © 2026 Nolan El Gaouzi. Police Archivo sous <a href="polices/LICENCE-OFL.txt">licence SIL Open Font</a>. Ceci n'est pas un conseil d'investissement.</p>
</footer>"""
    for repere, neuf in (
            ('<html lang="fr">', '<html lang="fr" data-demo>'),
            ("<title>Rémanence</title>", tete),
            ('<link rel="stylesheet" href="css/style.css">', '<link rel="stylesheet" href="css/style.css">\n<link rel="stylesheet" href="css/demo.css">'),
            ('<header class="entete">', bandeau + '\n<header class="entete">'),
            ('<main id="contenu" tabindex="-1"></main>', f'<main id="contenu" tabindex="-1">{ATTENTE}</main>\n{pied}'),
            ('<script src="donnees/reglages.js"></script>', '<script src="donnees/demo.js"></script>\n<script src="donnees/reglages.js"></script>')):
        if t.count(repere) != 1:
            raise ValueError(f"application/index.html : repère introuvable, {repere}")
        t = t.replace(repere, neuf)
    return t


def fichiers_fixes() -> dict[str, Path]:
    """Chemin dans le site -> fichier du dépôt, recopié tel quel. Rien d'autre n'est copié."""
    f = {x.relative_to(APPLICATION).as_posix(): x for motif in ("icone.svg", "css/*.css", "js/*.js", "polices/*.woff2", "polices/*.txt")
         for x in sorted(APPLICATION.glob(motif))}
    return f | {"css/demo.css": HABILLAGE / "demo.css", "apercu.jpg": HABILLAGE / "apercu.jpg", "LICENSE.txt": RACINE / "LICENSE"}


def _donnee(nom: str, contenu) -> str:
    return f"window.DONNEES=window.DONNEES||{{}};DONNEES.{nom}={json.dumps(contenu, ensure_ascii=False, separators=(',', ':'))};\n"


# --- construction ------------------------------------------------------------------


@contextmanager
def sans_reseau():
    """Toute connexion échoue : la démo ne peut pas télécharger de données, même par erreur."""
    def refuser(*a, **k):
        raise RuntimeError("la démo se construit sans aucun téléchargement")
    avant = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo
    socket.socket.connect = socket.socket.connect_ex = socket.getaddrinfo = refuser
    try:
        yield
    finally:
        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = avant


def _series(d: instantane.Donnees) -> set[str]:
    return (set(d.evenements["indicateur"]) | {f"2a_{c}" for c in d.taux_2a} | set(d.provenance["annonces"]) | set(d.provenance["prix"])
            | {"changes_h10", "changes_bce", "taux_directeurs"})


def construire(site: Path, livrees: Path = LIVREES, dire=print) -> None:
    d = instantane.lire(livrees)
    interdites = sorted(s for s in _series(d) if not autorisee(s))
    if interdites:
        raise ValueError("séries non republiables dans les données de départ : " + ", ".join(interdites))
    f = fiche(d)
    if site.exists() and any(site.iterdir()):
        if not (site / "donnees" / "demo.js").exists():
            raise ValueError(f"{site} n'est pas une ancienne démo : choisissez un dossier vide")
        shutil.rmtree(site)
    for nom, source in fichiers_fixes().items():
        (site / nom).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, site / nom)
    with sans_reseau():
        export.exporter(d, dire=dire, sortie=site / "donnees")
    (site / "donnees" / "demo.js").write_text(_donnee("demo", f), encoding="utf-8", newline="\n")
    (site / "index.html").write_text(page(f), encoding="utf-8", newline="\n")


# --- contrôle avant publication ----------------------------------------------------


def _lire(site: Path, nom: str) -> dict:
    t = (site / "donnees" / f"{nom}.js").read_text(encoding="utf-8")
    debut = f"window.DONNEES=window.DONNEES||{{}};DONNEES.{nom}="
    if not (t.startswith(debut) and t.endswith(";\n")):
        raise ValueError("contenu inattendu")
    return json.loads(t[len(debut):-2])


def controler(site: Path, livrees: Path = LIVREES) -> list[str]:
    """Relit le site comme un visiteur le recevra. Renvoie la liste des problèmes : vide, on peut publier.

    Deux barrières indépendantes : chaque série trouvée dans les fichiers doit figurer parmi les séries republiables
    du registre des droits ; puis tout est recalculé depuis donnees/livrees, et doit être identique à l'octet près.
    """
    if not (site / "index.html").is_file():
        return [f"{site} ne contient pas de site"]
    d, problemes = instantane.lire(livrees), []
    refuser = problemes.append

    # 1. rien d'imprévu dans le dossier, et des fichiers identiques à ceux du dépôt
    fixes, calcules = fichiers_fixes(), {"index.html", "donnees/demo.js"} | {f"donnees/{n}.js" for n in CLES}
    vus = {x.relative_to(site).as_posix(): x for x in site.rglob("*") if x.is_symlink() or not x.is_dir()}
    for nom, x in sorted(vus.items()):
        if x.is_symlink() or nom not in fixes.keys() | calcules:
            refuser(f"fichier imprévu : {nom}")
        elif nom in fixes and x.read_bytes() != fixes[nom].read_bytes():
            refuser(f"fichier différent de celui du dépôt : {nom}")
    manquants = sorted((fixes.keys() | calcules) - vus.keys())
    if manquants:
        return problemes + [f"fichier manquant : {nom}" for nom in manquants]
    f = fiche(d)
    if (site / "index.html").read_text(encoding="utf-8") != page(f):
        refuser("index.html n'est pas la page attendue")
    if (site / "donnees" / "demo.js").read_text(encoding="utf-8") != _donnee("demo", f):
        refuser("donnees/demo.js n'est pas la fiche attendue")

    # 2. des fichiers de données lisibles, sans rubrique inconnue
    t = {}
    for nom, cles in CLES.items():
        try:
            t[nom] = _lire(site, nom)
        except ValueError as e:
            return problemes + [f"donnees/{nom}.js illisible : {e}"]
        inconnues = sorted(set(t[nom]) ^ cles)
        if inconnues:
            return problemes + [f"donnees/{nom}.js, rubriques inconnues ou manquantes : {', '.join(inconnues)}"]

    # 3. aucune série non autorisée, d'après les fichiers eux-mêmes
    ev, controle = t["evenements"], t["controle"]
    codes = [i["code"] for i in t["reglages"]["indicateurs"]]
    presentes = {codes[k] for k in ev["ind"]} | set(controle["qualite"])
    presentes |= set(controle["sources"]["annonces"]) | set(controle["sources"]["prix"]) | {f"2a_{c}" for c in t["prix"]["taux2a"]}
    presentes |= {"2a_" + codes[ev["ind"][k]].split(".")[0] for k, taux in zip(t["reactions"]["ev"], t["reactions"]["taux"]) if taux is not None}
    problemes += [f"série non autorisée : {s}" for s in sorted(presentes) if not autorisee(s)]
    if problemes:
        return problemes

    # 4. chaque fichier est exactement ce que donne donnees/livrees : rien ne vient d'une copie complète
    with tempfile.TemporaryDirectory() as dossier, sans_reseau():
        export.exporter(d, dire=lambda *a: None, sortie=Path(dossier))
        return [f"donnees/{nom}.js ne vient pas de donnees/livrees" for nom in CLES
                if (site / "donnees" / f"{nom}.js").read_bytes() != (Path(dossier) / f"{nom}.js").read_bytes()]
