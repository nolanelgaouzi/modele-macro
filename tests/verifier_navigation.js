// Appelé par test_application.py : la vraie navigation de l'application, dans une page réduite au strict nécessaire.
const path = require("path");
const ecoute = {}, ecrans = [];
let focus = null;
function element(nom) {
  return { nom, children: [], dataset: {}, textContent: "", clics: [], setAttribute() {}, removeAttribute() {}, insertBefore() {},
    appendChild(x) { this.children.push(x); }, focus() { focus = nom; }, addEventListener(type, f) { if (type === "click") this.clics.push(f); } };
}
const page = { ".menu": element("menu"), ".evitement": element("evitement"), contenu: element("contenu"), etat: element("etat") };
page.contenu.textContent = "Chargement des données…";
global.window = global;
global.document = { title: "", querySelector: s => page[s], getElementById: s => page[s] };
global.location = { hash: "#essai", protocol: "file:" };
global.addEventListener = (type, f) => { ecoute[type] = f; };
global.scrollTo = () => {};
global.O = { demo: null, h: () => element("autre"), sansBulle() {}, jour: String, jourCourt: String, iso: String };
global.DONNEES = { reglages: { indicateurs: [], calculeAu: "", dernierPrix: "" }, controle: { sources: { annonces: {}, prix: {} } } };
global.PAGES = {};
for (const p of ["tableau", "carte", "essai"]) PAGES[p] = { nom: p, rendre: () => ecrans.push(p) };
require(path.join(__dirname, "..", "application", "js", "application.js"));
const avant = { ecrans: ecrans.slice(), contenu: page.contenu.textContent };

// comme le navigateur : sauf si l'application s'en charge, un clic sur le lien change l'adresse et donne le focus à sa cible
function cliquer(e, cible) {
  let bloque = false;
  e.clics.forEach(f => f({ preventDefault() { bloque = true; } }));
  if (!bloque) { location.hash = "#" + cible; ecoute.hashchange(); }
}
cliquer(page[".evitement"], "contenu");
const apres = { ecrans: ecrans.slice(), adresse: location.hash, focus };
cliquer(element("lien du menu"), "carte");
console.log(JSON.stringify({ avant, apres, menu: ecrans }));
