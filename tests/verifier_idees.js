// Appelé par test_idees.py et test_taux.py : reçoit des appels en JSON et renvoie ce que calcule l'écran « Préparer une idée ».
// Avec un marché fictif, les cours et les taux de l'application sont remplacés avant le calcul. « bri », « decisions » et
// « officiels » décrivent ce que l'on sait des taux directeurs ; « reel » garde tout ce que contient l'application.
const path = require("path");
const app = path.join(__dirname, "..", "application");
global.window = global;
for (const f of ["reglages", "scores", "evenements", "reactions", "prix", "controle"]) require(path.join(app, "donnees", f + ".js"));
const { marche, appels, bri, decisions, officiels, aujourdhui, reel } = JSON.parse(require("fs").readFileSync(0, "utf8")), D = global.DONNEES;
if (marche) Object.assign(D.prix, marche);
if (!reel) D.controle = { sources: { prix: { taux_directeurs: bri || {} } } };
global.C = require(path.join(app, "js", "calculs.js"));
if (decisions) D.evenements = { ind: decisions.map(x => D.reglages.indicateurs.findIndex(i => i.code === x[0] + ".taux")), periode: decisions.map(x => x[1]), precedent: decisions.map(x => x[2]), valeur: decisions.map(x => x[3]) };
const I = require(path.join(app, "js", "calculs_idees.js"));
if (aujourdhui) I.aujourdhui = () => aujourdhui;
if (officiels) I.noterOfficiels(officiels);
console.log(JSON.stringify(appels.map(([nom, ...a]) => typeof I[nom] === "function" ? I[nom](...a) : I[nom])));
