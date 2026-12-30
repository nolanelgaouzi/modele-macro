// Appelé par test_ecran_idees.py et test_demo.py : affiche l'écran « Préparer une idée » dans une page réduite au
// strict nécessaire, et renvoie son texte. node verifier_ecran_idees.js <dossier de l'application> <protocole> [adresse] [réponse du serveur pour les dates et les taux]
const fs = require("fs"), path = require("path");
const [app, protocole, adresse = "", agenda] = process.argv.slice(2);
class Node {
  constructor(nom) { this.nom = nom; this.children = []; this.style = {}; this.dataset = {}; this.attributs = {}; this.ecoute = {}; this.t = null; this.value = ""; }
  get firstChild() { return this.children[0] || null; }
  get id() { return this.attributs.id || ""; }
  get clientWidth() { return 700; }
  setAttribute(k, v) { this.attributs[k] = String(v); }
  getAttribute(k) { return k in this.attributs ? this.attributs[k] : null; }
  removeAttribute(k) { delete this.attributs[k]; }
  appendChild(x) { this.children.push(x); return x; }
  insertBefore(x) { this.children.unshift(x); return x; }
  replaceChild(a, b) { this.children[this.children.indexOf(b)] = a; }
  addEventListener(n, f) { (this.ecoute[n] = this.ecoute[n] || []).push(f); }
  getBoundingClientRect() { return { left: 0, top: 0, right: 700, bottom: 300, width: 700, height: 300 }; }
  focus() {} matches() { return false; }
  set textContent(t) { this.children = []; this.t = t === "" ? null : t; }
  get textContent() { return (this.t === null ? "" : this.t) + this.children.map(c => c.textContent).join(BLOCS.has(this.nom) ? "\n" : ""); }
  tous(f) { return (f(this) ? [this] : []).concat(...this.children.map(c => c.tous(f))); }
}
const BLOCS = new Set(["section", "div", "table", "tbody", "thead", "tr", "ul", "dl", "details", "summary"]);
const racine = new Node("main"), appels = [];
global.window = global; global.Node = Node; global.innerWidth = 1280; global.innerHeight = 800;
global.addEventListener = () => {};
global.location = { protocol: protocole, hash: "" };
global.document = { createElement: n => new Node(n), createElementNS: (_, n) => new Node(n), createTextNode: t => { const x = new Node("#texte"); x.t = t; return x; },
  getElementById: id => racine.tous(x => x.id === id)[0] || new Node("div"), querySelector: () => new Node("div"), documentElement: new Node("html"), body: new Node("body") };
global.ResizeObserver = class { observe() {} disconnect() {} };
global.requestAnimationFrame = f => f();
global.sessionStorage = { getItem: () => null, setItem: (k) => appels.push("stockage " + k) };
global.fetch = (u, o) => { appels.push((o && o.method || "GET") + " " + u); return agenda && u === "api/agenda" ? Promise.resolve({ ok: true, json: () => Promise.resolve(JSON.parse(agenda)) }) : new Promise(() => {}); };
for (const f of fs.readdirSync(path.join(app, "donnees")).filter(x => /^\w+\.js$/.test(x))) (0, eval)(fs.readFileSync(path.join(app, "donnees", f), "utf8"));
for (const f of ["calculs", "calculs_idees", "outils", "graphes", "page_idees"]) (0, eval)(fs.readFileSync(path.join(app, "js", f + ".js"), "utf8"));
if (adresse === "methode") {  // seulement le texte de l'écran « Comment ça marche »
  (0, eval)(fs.readFileSync(path.join(app, "js", "page_methode.js"), "utf8"));
  PAGES.methode.rendre(racine, []);
  console.log(JSON.stringify({ texte: racine.textContent }));
  process.exit();
}
PAGES.idees.rendre(racine, adresse.split("/").filter(Boolean));
const classe = c => racine.tous(x => (x.attributs.class || "").split(" ").includes(c));
const bouton = classe("principal")[0];
(bouton.ecoute.click || []).forEach(f => { if (!bouton.disabled) f({}); });
setTimeout(() => console.log(JSON.stringify({ texte: racine.textContent, appels, rappel: classe("rappel")[0].textContent, bouton: { texte: bouton.textContent, inactif: !!bouton.disabled },
  fiches: classe("idee").map(x => x.textContent), exemples: classe("exemple").map(x => x.textContent), titres: racine.tous(x => x.nom === "h2").map(x => x.textContent),
  comptes: classe("comptes")[0].textContent })), agenda ? 30 : 0);
