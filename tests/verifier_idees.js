// Appelé par test_idees.py : reçoit des appels en JSON et renvoie ce que calcule l'écran « Préparer une idée ».
// Avec un marché fictif, les cours et les taux de l'application sont remplacés avant le calcul.
const path = require("path");
const app = path.join(__dirname, "..", "application");
global.window = global;
for (const f of ["reglages", "scores", "evenements", "reactions", "prix"]) require(path.join(app, "donnees", f + ".js"));
const { marche, appels } = JSON.parse(require("fs").readFileSync(0, "utf8"));
if (marche) Object.assign(global.DONNEES.prix, marche);
global.C = require(path.join(app, "js", "calculs.js"));
const I = require(path.join(app, "js", "calculs_idees.js"));
console.log(JSON.stringify(appels.map(([nom, ...a]) => typeof I[nom] === "function" ? I[nom](...a) : I[nom])));
