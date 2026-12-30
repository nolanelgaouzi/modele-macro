/* Préparer une idée : l'écrire, regarder les données, fixer son risque, puis vérifier plus tard. Argent fictif. */
(function () {
  "use strict";
  var R = DONNEES.reglages, P = DONNEES.prix, S = DONNEES.scores, X = P.jours, installee = !O.demo && /^http/.test(location.protocol), CLE = "remanence-idee";
  var SENS = { "1": "hausse", "-1": "baisse" }, AVIS = { "1": ["pour", "dans votre sens"], "0": ["neutre", "neutre"], "-1": ["contre", "contre vous"] };
  var essai = DONNEES.essai.mesures.macro.verification, publie = O.demo && O.demo.publies.lignes[0][2];
  var brouillon = { paire: "EURUSD", sens: -1, horizon: 20, pourquoi: "", tort: "", capital: "10 000", perte: "1", marge: null };
  if (installee) try { Object.assign(brouillon, JSON.parse(sessionStorage.getItem(CLE) || "{}")); } catch (e) { /* le navigateur refuse le stockage : on continue sans */ }
  function garder() { if (installee) try { sessionStorage.setItem(CLE, JSON.stringify(brouillon)); } catch (e) { /* idem */ } }

  function euro(x, d) { return O.n(x, d || 0) + "\u00a0€"; }
  function euroSigne(x) { return O.signe(x, 2) + "\u00a0€"; }
  function lireNombre(t) { var x = String(t).replace(/[\s\u00a0\u202f€%]/g, "").replace(",", "."); return /^\d*\.?\d+$|^\d+\.$/.test(x) ? parseFloat(x) : NaN; }
  function devises(p) { return [p.slice(0, 3), p.slice(3)]; }
  var LE = { USD: "le dollar", EUR: "l'euro", GBP: "la livre", JPY: "le yen", CHF: "le franc suisse", CAD: "le dollar canadien", AUD: "le dollar australien", NZD: "le dollar néo-zélandais" };
  var AU = { USD: "au dollar", EUR: "à l'euro", GBP: "à la livre", JPY: "au yen", CHF: "au franc suisse", CAD: "au dollar canadien", AUD: "au dollar australien", NZD: "au dollar néo-zélandais" };
  var paris = new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  function quand(iso) { var t = {}; paris.formatToParts(new Date(iso)).forEach(function (x) { t[x.type] = x.value; }); return t.weekday + " " + t.day + " " + t.month + ", " + t.hour.replace(/^0/, "") + " h" + (t.minute === "00" ? "" : " " + t.minute); }
  var parisJour = new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  function horodate(iso) { return parisJour.format(new Date(iso)).replace(/ à |, /, " à ").replace(":", " h ").replace(" à 0", " à "); }

  /* Un taux, et depuis quand il est en vigueur. */
  function tauxDit(d, t) { return !t ? d + " inconnu" : d + " " + O.n(t.niveau, 2) + " % depuis le " + O.jour(t.depuis) + (t.suivant ? " (puis " + O.n(t.suivant.niveau, 2) + " % le " + O.jour(t.suivant.jour) + ")" : ""); }
  /* D'où il vient : la banque centrale, ou la BRI complétée par la décision connue. */
  function origineTaux(d, i) {
    var s = I.suite(d), x = s.decision, n = x && x.effet - x.jour;
    if (s.banque) return [i ? " " : "", d + " : ", O.h("a", { href: s.banque.lien, target: "_blank", rel: "noreferrer" }, s.banque.banque), ", lu le " + O.jour(O.iso(s.banque.releve)) + "."];
    return (i ? " " : "") + d + " : BRI" + (s.fin === null ? "" : " jusqu'au " + O.jour(s.fin)) + (!x ? ", une décision plus récente peut manquer." : ", puis décision du " + O.jour(x.jour) + (!x.change ? ", sans changement." : n ? ", en vigueur " + n + (n > 1 ? " jours" : " jour") + " plus tard, le délai habituel." : ", en vigueur le jour même, comme d'habitude."));
  }

  /* Le rappel vient des calculs (ou, dans la démo, des résultats publiés de la version complète). Il n'est écrit nulle part. */
  function rappel() {
    var perd = O.demo ? /^\u2212/.test(publie) : essai.rendement < 0, v = O.demo ? publie.replace(/^\u2212/, "") : O.n(100 * Math.abs(essai.rendement), 1) + "\u00a0%";
    return O.h("p", { class: "rappel" }, O.h("b", {}, "Suivi seul, le modèle " + (perd ? "perd " : "gagne ") + v + " par an depuis " + (+R.finDev.slice(0, 4) + 1) + "."),
      " Frais compris" + (O.demo ? ", dans la version complète au " + O.demo.publies.date : "") + ". Ces indications décrivent la situation, elles ne disent pas ce qui va se passer. ", O.h("a", { href: "#essai" }, "Voir le test"));
  }

  /* --- le graphique : le cours, puis les séances à venir --- */
  function seancesJusqua(j) { var n = 0; for (var k = X[I.dernier] + 1; k <= j; k++) { var w = (k + 4) % 7; if (w !== 0 && w !== 6) n++; } return n; }
  function dessiner(o, r, evenements) {
    var recul = Math.max(21, Math.round(o.horizon * 3.15)), i0 = I.dernier - recul, vol = I.volatilite(o.paire), d = I.decimales(o.paire), total = recul + o.horizon;
    return G.dessiner(312, function (boite, w, h) {
      var s = O.s, m = { g: 50, d: w < 560 ? 58 : 74, h: 26, b: 26 }, y = [], lo = Infinity, hi = -Infinity;
      for (var k = 0; k <= recul; k++) y.push(I.cours(o.paire, i0 + k));
      var ref = y[recul], bord = vol * Math.sqrt(o.horizon), hautes = y.concat(ref * (1 + bord), ref * (1 - bord), r ? r.sortie : ref);
      lo = Math.min.apply(null, hautes); hi = Math.max.apply(null, hautes);
      var marge = (hi - lo) * .07; lo -= marge; hi += marge;
      function px(k) { return m.g + k / total * (w - m.g - m.d); }
      function py(v) { return m.h + (hi - v) / (hi - lo) * (h - m.h - m.b); }
      var svg = s("svg", { width: w, height: h, viewBox: "0 0 " + w + " " + h }), x0 = px(recul), x1 = px(total);
      svg.appendChild(s("rect", { x: x0, y: m.h, width: x1 - x0, height: h - m.h - m.b, fill: "#0f1f26" }));
      G.graduations(lo, hi, 5).forEach(function (v) {
        svg.appendChild(s("line", { x1: m.g, x2: x1, y1: py(v), y2: py(v), class: "axe", opacity: .55 }));
        svg.appendChild(s("text", { x: m.g - 7, y: py(v) + 4, "text-anchor": "end" }, O.n(v, d === 2 ? (hi - lo > 5 ? 0 : 1) : (hi - lo > .05 ? 2 : 3))));
      });
      function demi(signe) {
        var c = "M" + x0 + " " + py(ref);
        for (var k = 0; k <= 40; k++) c += "L" + px(recul + o.horizon * k / 40).toFixed(1) + " " + py(ref * (1 + signe * vol * Math.sqrt(o.horizon * k / 40))).toFixed(1);
        return c;
      }
      [1, -1].forEach(function (signe) {
        var pour = signe === o.sens;
        svg.appendChild(s("path", { d: demi(signe) + "L" + x1 + " " + py(ref) + "Z", fill: pour ? "#e0a526" : "#6d8cf2", opacity: pour ? .26 : .22 }));
        svg.appendChild(s("path", { d: demi(signe), fill: "none", stroke: pour ? "#e0a526" : "#6d8cf2", "stroke-width": 1.2, opacity: .8 }));
      });
      svg.appendChild(s("line", { x1: x0, x2: x1, y1: py(ref), y2: py(ref), stroke: "#83a0a5", "stroke-dasharray": "2 4" }));
      if (r) svg.appendChild(s("line", { x1: x0, x2: x1 + 4, y1: py(r.sortie), y2: py(r.sortie), stroke: "#d06a4a", "stroke-width": 2 }));
      evenements.forEach(function (e) { if (e.n > 0 && e.n <= o.horizon) svg.appendChild(s("line", { x1: px(recul + e.n), x2: px(recul + e.n), y1: h - m.b, y2: h - m.b - 9, stroke: "#e4eeec", "stroke-width": 2, "stroke-linecap": "round", opacity: .8 })); });
      svg.appendChild(s("path", { d: y.map(function (v, k) { return (k ? "L" : "M") + px(k).toFixed(1) + " " + py(v).toFixed(1); }).join(""), fill: "none", stroke: "#e4eeec", "stroke-width": 1.8, "stroke-linejoin": "round" }));
      svg.appendChild(s("circle", { cx: x0, cy: py(ref), r: 4.5, fill: "#e4eeec", stroke: "#12232a", "stroke-width": 2 }));
      /* étiquettes à droite, écartées si elles se touchent */
      var e = [{ y: py(ref), t: O.n(ref, d), c: "" }];
      if (r) e.push({ y: py(r.sortie), t: "sortie", u: O.n(r.sortie, d), c: "etiquette" });
      if (r && Math.abs(e[1].y - e[0].y) < 34) e[1].y = e[0].y + (e[1].y < e[0].y ? -34 : 26);
      e.forEach(function (q) { svg.appendChild(s("text", { x: x1 + 9, y: q.y + 4, class: q.c }, q.t)); if (q.u) svg.appendChild(s("text", { x: x1 + 9, y: q.y + 19, class: q.c }, q.u)); });
      svg.appendChild(s("text", { x: x1, y: 16, "text-anchor": "end" }, (w < 560 ? "" : "Les ") + o.horizon + " séances à venir"));
      svg.appendChild(s("text", { x: m.g, y: h - 7 }, O.jourCourt(X[i0])));
      svg.appendChild(s("text", { x: x0, y: h - 7, "text-anchor": "middle" }, O.jourCourt(X[I.dernier])));
      var fil = s("line", { y1: m.h, y2: h - m.b, stroke: "#a9bfc1", visibility: "hidden" }), couche = s("rect", { x: m.g, y: 0, width: x1 - m.g, height: h, fill: "transparent" });
      svg.appendChild(fil); svg.appendChild(couche);
      couche.addEventListener("pointermove", function (ev) {
        var k = Math.max(0, Math.min(total, Math.round((ev.clientX - svg.getBoundingClientRect().left - m.g) / (x1 - m.g) * total))), n = k - recul;
        fil.setAttribute("x1", px(k)); fil.setAttribute("x2", px(k)); fil.setAttribute("visibility", "visible");
        if (n <= 0) O.bulle(ev, O.jour(X[i0 + k]), [{ v: O.n(y[k], d), t: "cours de " + o.paire, c: "#e4eeec" }]);
        else {
          var b = vol * Math.sqrt(n), prevues = evenements.filter(function (q) { return q.n === n; });
          O.bulle(ev, "Dans " + n + (n > 1 ? " séances" : " séance"), [{ v: O.n(ref * (1 - b), d) + " à " + O.n(ref * (1 + b), d), t: "mouvement habituel" }].concat(prevues.map(function (q) { return { v: q.devise, t: q.nom + ", " + quand(q.quand), c: "#e4eeec" }; })));
        }
      });
      couche.addEventListener("pointerleave", function () { O.sansBulle(); fil.setAttribute("visibility", "hidden"); });
      boite.appendChild(svg);
    }, "Cours de " + o.paire + " depuis le " + O.jour(X[i0]) + ", puis mouvement habituel sur " + o.horizon + " séances et cours de sortie");
  }

  /* Position de la valeur par rapport à la zone neutre, lue dans le sens de l'idée : à droite, dans votre sens. */
  function jauge(x, seuil, sens) {
    var p = 50 + Math.max(-48, Math.min(48, x * sens / seuil * 14));
    return O.h("div", { class: "jauge", "aria-hidden": "true" }, O.h("i"), O.h("b", { class: Math.abs(x) < seuil ? "neutre" : x * sens > 0 ? "pour" : "contre", style: { left: p + "%" } }));
  }

  /* --- agenda --- */
  function prochaines(agenda, d) {
    var maintenant = Date.now();
    return R.indicateurs.filter(function (i) { return i.devise === d; }).map(function (i) {
      var a = agenda.dates[i.code], x = a && a.dates.filter(function (q) { return Date.parse(q.quand) > maintenant; }) || [];
      return { devise: d, nom: i.nom, source: a && a.source, lien: a && a.lien, dates: x };
    });
  }

  /* --- exemples de la démo : calculés avec les cours de la démo, à deux dates passées. L'un perd, l'autre est en cours. --- */
  function exemples() {
    function un(n, date, o) {
      var j = I.jourApres(date), i = I.dernier;
      while (i > 0 && X[i] >= j) i--;
      o.i = i; o.capital = 10000; o.perte = .01; o.marge = I.margeProposee(o.paire, o.horizon, i);
      return { n: n, genre: "idee", date: date, exemple: true, contenu: I.figer(o) };
    }
    return [un(1, "2026-11-02T09:30:00Z", { paire: "EURUSD", sens: 1, horizon: 20, pourquoi: "L'euro a beaucoup reculé en un mois et le score macro penche de son côté.", tort: "La BCE annonce une baisse de taux, ou le cours continue de glisser." }),
      un(2, "2026-12-08T08:15:00Z", { paire: "USDJPY", sens: 1, horizon: 20, pourquoi: "Le yen rapporte moins que le dollar et la Banque du Japon avance lentement.", tort: "La Banque du Japon relève son taux plus vite que prévu." })];
  }

  window.PAGES = window.PAGES || {};
  PAGES.idees = { nom: "Préparer une idée", rendre: function (zone, args) {
    var o = brouillon, agenda = { releve: null, dates: {} }, lignes = O.demo ? exemples() : null, panne = null;
    if (R.paires.indexOf(args[0]) >= 0) { if (o.paire !== args[0]) o.marge = null; o.paire = args[0]; }
    if (args[1] === "hausse" || args[1] === "baisse") o.sens = args[1] === "hausse" ? 1 : -1;
    if (I.HORIZONS.indexOf(+args[2]) >= 0 && o.horizon !== +args[2]) { o.horizon = +args[2]; o.marge = null; }

    function risque() {
      var proposee = I.margeProposee(o.paire, o.horizon), c = lireNombre(o.capital), p = lireNombre(o.perte) / 100, m = o.marge === null ? proposee : lireNombre(o.marge) / 100, faux = {};
      if (!(c >= 1 && c <= 1e9)) faux.capital = "Indiquez un capital d'au moins 1 €.";
      if (!(p >= .0001 && p <= 1)) faux.perte = "Indiquez une perte entre 0,01 % et 100 %.";
      if (!(m >= .0001 && m <= .9)) faux.marge = "Indiquez une marge entre 0,01 % et 90 %.";
      var bon = !Object.keys(faux).length;
      return { proposee: proposee, faux: faux, demande: bon ? { paire: o.paire, sens: o.sens, horizon: o.horizon, capital: c, perte: p, marge: m } : null, r: bon ? I.risque({ paire: o.paire, sens: o.sens, capital: c, perte: p, marge: m }) : null };
    }

    /* --- 1. Mon idée --- */
    var liste = O.liste(R.paires.slice().sort().map(function (p) { return [p, p]; }), o.paire, function (v) { o.paire = v; o.marge = null; tout(); }, "i-paire");
    var sens = O.choix([[1, "À la hausse"], [-1, "À la baisse"]], o.sens, function (v) { o.sens = v; tout(); }, "Direction");
    var horizon = O.choix(I.HORIZONS.map(function (n) { return [n, n + " séances"]; }), o.horizon, function (v) { o.horizon = v; o.marge = null; tout(); }, "Horizon");
    var phrase = O.h("p", { class: "note phrase", "aria-live": "polite" });
    function saisie(cle, nom, aide) {
      var t = O.h("textarea", { id: "i-" + cle, rows: "2", maxlength: "400", required: true, placeholder: aide, oninput: function () { o[cle] = t.value; t.removeAttribute("aria-invalid"); garder(); } });
      t.value = o[cle];
      return O.champ(nom, t);
    }
    var pourquoi = saisie("pourquoi", "Pourquoi, en une phrase", "Ce que vous attendez, et ce qui le provoquerait"), tort = saisie("tort", "Ce qui prouverait que j'ai tort", "Un fait précis, que vous pourrez vérifier");
    var graphe = O.h("div"), legende = O.h("p", { class: "petit" });

    /* --- 2. Ce que disent les données --- */
    var lectures = O.h("div", { class: "lectures" }), poids = O.h("div"), suite = O.h("div", { class: "suite" });

    /* --- 3. Mon risque --- */
    function champNombre(cle, nom, unite) {
      var c = O.h("input", { id: "i-" + cle, type: "text", inputmode: "decimal", autocomplete: "off", "aria-describedby": "i-faux", oninput: function () { o[cle] = c.value; chiffrer(); garder(); } });
      return { champ: O.champ(nom, O.h("span", { class: "saisie" }, c, O.h("i", {}, unite))), c: c };
    }
    var capital = champNombre("capital", "Capital fictif", "€"), perte = champNombre("perte", "Perte acceptée", "% du capital"), marge = champNombre("marge", "Marge avant sortie", "%");
    [capital, perte, marge].forEach(function (x) { var l = x.champ.firstChild, n = O.h("label", { for: x.c.id }, l.textContent); x.champ.replaceChild(n, l); });
    capital.c.value = o.capital; perte.c.value = o.perte;
    var origineMarge = O.h("p", { class: "petit" }), faux = O.h("p", { class: "faux", id: "i-faux", role: "status" }), comptes = O.h("div", { class: "comptes" }), couts = O.h("p", { class: "petit" }), plafond = O.h("div", { role: "status" }), franc = O.h("p", { class: "note" });

    /* --- 4. Mon journal --- */
    var resume = O.h("p", { class: "verdict" }), bouton = O.h("button", { class: "bouton principal", type: "button" }, "Enregistrer cette idée"), dit = O.h("p", { class: "dit", role: "status" }), contenu = O.h("div");

    var tenues = {};
    function tenue() { var k = o.paire + o.horizon; return tenues[k] === undefined ? tenues[k] = I.tenue(o.paire, o.horizon) : tenues[k]; }
    function evenements() {
      return devises(o.paire).reduce(function (l, d) { return l.concat(prochaines(agenda, d)); }, []).reduce(function (l, i) {
        return l.concat(i.dates.map(function (q) { return { devise: i.devise, nom: i.nom, quand: q.quand, n: seancesJusqua(Math.floor(Date.parse(q.quand) / 864e5)) }; }));
      }, []);
    }

    function lire() {
      var L = I.lecture(o.paire, o.sens), d = devises(o.paire), k = risque(), portage = k.r && I.portagePrevu(o.paire, o.sens, k.r.montant, o.horizon, L.ecart.valeur), gagne = L.ecart.valeur * o.sens;
      function ligne(nom, x, seuil, valeur, texte) {
        var a = x.avis === null ? ["neutre", "donnée absente"] : AVIS[x.avis];
        return O.h("div", { class: "lecture" }, O.h("div", { class: "quoi" }, O.h("b", {}, nom), O.h("span", { class: "petit" }, texte)), O.h("span", { class: "valeur" }, valeur),
          x.valeur === null ? O.h("span") : jauge(x.valeur, seuil, o.sens), O.h("span", { class: "avis " + a[0] }, a[1]));
      }
      lectures.textContent = "";
      O.ajouter(lectures, [
        ligne("Score macro de la paire", L.score, I.SEUILS.score, O.signe(L.score.valeur, 2), "Ce qui reste des surprises économiques récentes : " + d[0] + " " + O.signe(C.score(d[0], C.dernier), 2) + ", " + d[1] + " " + O.signe(C.score(d[1], C.dernier), 2) + ". Neutre entre −0,5 et +0,5 : les deux devises sont trop proches."),
        ligne("Tendance du cours sur un mois", L.tendance, I.SEUILS.tendance, O.pct(L.tendance.valeur, 1), "Variation en 21 séances. Neutre en dessous de 1 % dans un sens ou dans l'autre."),
        ligne("Écart de taux", L.ecart, I.SEUILS.ecart, O.signe(L.ecart.valeur, 2) + " pt", "Taux des banques centrales : " + d.map(function (q, i) { return tauxDit(q, L.taux[i]); }).join(", ") + ". À la " + SENS[o.sens] + ", cet écart est " + (gagne > 0 ? "gagné" : gagne < 0 ? "payé" : "nul") + (portage ? ", environ " + euro(Math.abs(portage), 0) + " sur " + o.horizon + " séances" : "") + ". Neutre en dessous de 0,25 point."),
        O.h("p", { class: "petit origine-taux" }, "Source des taux. ", d.map(origineTaux), d.some(function (q) { return !I.suite(q).banque; }) ? " BRI : Banque des règlements internationaux." : null)]);
      var top = C.contributions(d[0], C.dernier).map(function (k) { return { a: k.a, reste: k.reste }; }).concat(C.contributions(d[1], C.dernier).map(function (k) { return { a: k.a, reste: -k.reste }; }))
        .sort(function (u, v) { return Math.abs(v.reste) - Math.abs(u.reste); }).slice(0, 5);
      poids.textContent = "";
      O.ajouter(poids, [O.h("h3", {}, "Les annonces qui pèsent le plus dans le score"), O.h("div", { class: "defile" }, O.table([{ t: "Annonce" }, { t: "Surprise", n: 1 }, { t: "Effet sur le score", n: 1 }, { t: "Pour vous" }], top.map(function (k) {
        var a = AVIS[Math.sign(k.reste) * o.sens];
        return { c: [O.h("div", {}, O.h("span", { class: "sigle" }, k.a.devise), " " + k.a.ind.nom, O.h("div", { class: "petit" }, O.datePub(k.a))), O.signe(k.a.z, 1) + " σ", O.signe(k.reste, 2), O.h("span", { class: "avis " + a[0] }, a[1])] };
      }))), O.h("p", { class: "petit" }, "1 σ : la taille habituelle d'une surprise pour cet indicateur.")]);
      suite.textContent = "";
      O.ajouter(suite, O.h("h3", {}, "Les prochaines annonces des deux devises"));
      O.ajouter(suite, O.h("div", { class: "deux" }, d.map(function (q) {
        var l = prochaines(agenda, q), connues = l.filter(function (i) { return i.dates.length; }).sort(function (u, v) { return u.dates[0].quand < v.dates[0].quand ? -1 : 1; }), autres = l.filter(function (i) { return !i.dates.length; });
        return O.h("div", {}, O.h("div", { class: "sigle" }, q), O.h("ul", { class: "agenda" }, connues.map(function (i) { return O.h("li", {}, O.h("span", { class: "date" }, quand(i.dates[0].quand)), O.h("span", {}, i.nom + (i.dates[0].provisoire ? " (date provisoire)" : ""))); }),
          autres.length ? O.h("li", { class: "inconnue" }, O.h("span", { class: "date" }, "date non connue"), O.h("span", {}, autres.map(function (i) { return i.nom; }).join(", "))) : null));
      })));
      if (O.demo) O.ajouter(suite, O.h("p", { class: "petit" }, "La démo ne se met pas à jour toute seule : elle n'affiche donc aucune date. La version complète les lit sur les calendriers officiels."));
      else {
        var sources = {};
        devises(o.paire).forEach(function (q) { prochaines(agenda, q).forEach(function (i) { if (i.dates.length) sources[i.source] = i.lien; }); });
        var noms = Object.keys(sources), b = installee && O.h("button", { class: "lien-bouton", type: "button", onclick: function () {
          b.disabled = true; b.textContent = "Lecture en cours…";
          appeler("api/agenda", {}).then(recevoir, function (e) { b.disabled = false; b.textContent = "Réessayer"; mot.textContent = e.message; });
        } }, agenda.releve ? "Relire les dates et les taux" : "Chercher les dates et les taux officiels"), mot = O.h("span", {});
        O.ajouter(suite, O.h("p", { class: "petit" }, agenda.releve ? ["Heure de Paris. Dates lues le " + horodate(agenda.releve), noms.length ? [" chez : ", noms.map(function (n, i) { return [i ? ", " : "", O.h("a", { href: sources[n], target: "_blank", rel: "noreferrer" }, n)]; })] : "", ". Une date absente est une date qu'aucune source officielle lisible ne donne. "] : "Les dates viennent seulement des calendriers officiels, et les taux récents des banques centrales. Ils n'ont pas encore été lus. ", b, " ", mot));
      }
    }

    function chiffrer() {
      var k = risque(), r = k.r, d = devises(o.paire), dec = I.decimales(o.paire);
      if (o.marge === null) marge.c.value = O.n(100 * k.proposee, 1);
      ["capital", "perte", "marge"].forEach(function (n) { var c = { capital: capital, perte: perte, marge: marge }[n].c; k.faux[n] ? c.setAttribute("aria-invalid", "true") : c.removeAttribute("aria-invalid"); });
      faux.textContent = Object.keys(k.faux).map(function (n) { return k.faux[n]; }).join(" ");
      origineMarge.textContent = "";
      O.ajouter(origineMarge, ["Marge proposée : " + O.n(100 * k.proposee, 1) + " %, le mouvement habituel de " + o.paire + " en " + o.horizon + " séances, d'après ses 63 derniers jours.",
        o.marge === null ? null : [" ", O.h("button", { class: "lien-bouton", type: "button", onclick: function () { o.marge = null; chiffrer(); garder(); } }, "Reprendre " + O.n(100 * k.proposee, 1) + " %")]]);
      [comptes, couts, plafond, graphe].forEach(function (e) { e.textContent = ""; });
      if (r) {
        O.ajouter(comptes, [
          O.h("div", {}, O.h("b", {}, euro(r.montant)), O.h("span", {}, "montant de la position")),
          O.h("div", {}, O.h("b", {}, O.n(r.sortie, dec)), O.h("span", {}, "cours de sortie, pour un dernier cours de " + O.n(r.reference, dec))),
          O.h("div", {}, O.h("b", {}, euro(r.pertePrevue)), O.h("span", {}, "perte prévue, si la sortie se fait à ce cours")),
          O.h("div", { class: "pire" }, O.h("b", {}, euro(r.pirePerte)), O.h("span", {}, "perte si la pire journée contre vous revenait : le " + O.jour(r.pire.jour) + ", " + o.paire + " a " + (r.pire.mouvement > 0 ? "gagné " : "perdu ") + O.n(100 * Math.abs(r.pire.mouvement), 1) + " %"))]);
        if (r.plafond) O.ajouter(plafond, O.h("p", { class: "alerte" }, O.h("b", {}, "Le plafond agit."), " Votre marge permettrait " + euro(r.libre) + ", mais la position ne dépasse jamais une fois votre capital. Elle est limitée à " + euro(r.montant) + " et la perte prévue passe de " + euro(r.perteAcceptee) + " à " + euro(r.pertePrevue) + "."));
        O.ajouter(couts, "Frais d'entrée et de sortie : " + euro(2 * I.frais(o.paire, r.montant), 2) + ", comme dans le test." + (d[1] === "EUR" ? "" : " Le résultat naît en " + d[1] + ", puis il est converti en euros au cours du même jour : il peut s'écarter un peu de la perte prévue."));
      }
      var ev = evenements();
      legende.textContent = "";
      O.ajouter(legende, "Le cône montre le mouvement habituel de la paire, sans direction. Depuis 2005, le cours a fini à l'intérieur " + O.n(100 * tenue(), 0) + " fois sur 100. Ce n'est pas une prévision." + (ev.some(function (e) { return e.n > 0 && e.n <= o.horizon; }) ? " Petits traits du bas : annonces à date connue." : ""));
      O.ajouter(graphe, dessiner(o, r, ev));
      lire(); resumer(r);
    }

    function resumer(r) {
      resume.textContent = "";
      O.ajouter(resume, r ? [O.h("b", {}, o.paire + " à la " + SENS[o.sens] + ", " + o.horizon + " séances."), " " + euro(r.montant) + " fictifs, sortie à " + O.n(r.sortie, I.decimales(o.paire)) + ", perte prévue de " + euro(r.pertePrevue) + "."] : "Corrigez les nombres du bloc « Mon risque » pour continuer.");
      bouton.disabled = !r || panne !== null || !!O.demo;
    }

    function tout() {
      var d = devises(o.paire);
      phrase.textContent = "";
      O.ajouter(phrase, "Vous pensez que " + LE[d[0]] + " va " + (o.sens > 0 ? "monter" : "baisser") + " face " + AU[d[1]] + " d'ici " + o.horizon + " séances, c'est-à-dire " + o.horizon + " jours de cotation.");
      chiffrer(); garder();
    }

    /* --- journal --- */
    function appeler(adresse, corps) {
      return fetch(adresse, corps ? { method: "POST", headers: { "X-Remanence": "1", "Content-Type": "application/json" }, body: JSON.stringify(corps) } : {}).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (j) { if (r.ok) return j; var e = new Error(r.status === 404 ? "ancienne" : j.erreur || "Le serveur local a refusé la demande."); throw e; });
      }, function () { throw new Error("Le serveur local ne répond plus. Relancez « Lancer Remanence.bat »."); });
    }
    /* Dates et taux officiels. Si un taux change, le journal est refait, sans perdre un commentaire en cours d'écriture. */
    function recevoir(a) {
      var avant = JSON.stringify(agenda.taux || {});
      agenda = a; I.noterOfficiels(a.taux); tout();
      if (!lignes || JSON.stringify(a.taux || {}) === avant) return;
      var ecrits = [].map.call(contenu.querySelectorAll("details[open]"), function (f) { return [f.dataset.n, (f.querySelector("textarea") || {}).value]; });
      journal();
      ecrits.forEach(function (e) { var f = contenu.querySelector("details[data-n='" + e[0] + "']"), t = f && f.querySelector("textarea"); if (f) f.open = true; if (t) t.value = e[1]; });
    }
    function etatDe(x) {
      var s = x.suivi;
      if (s.etat === "attente") return ["neutre", "en attente du premier cours"];
      if (s.etat === "encours") return ["neutre", "en cours, encore " + s.reste + (s.reste > 1 ? " séances" : " séance")];
      if (s.etat === "annulee") return ["neutre", "non ouverte"];
      return ["neutre", { sortie: "terminée au cours de sortie", horizon: "terminée, fin de l'horizon", cloture: "terminée, clôturée" }[s.motif]];
    }
    function fiche(x) {
      var i = x.idee, s = x.suivi, dec = I.decimales(i.paire), e = etatDe(x), chiffre = s.total !== undefined;
      var corps = O.h("div", { class: "corps" },
        O.h("dl", {}, O.h("dt", {}, "Pourquoi"), O.h("dd", {}, i.pourquoi), O.h("dt", {}, "Ce qui prouverait que j'ai tort"), O.h("dd", {}, i.tort), x.cloture ? [O.h("dt", {}, "Clôturée le " + horodate(x.cloture.date)), O.h("dd", {}, x.cloture.commentaire)] : null),
        O.h("div", {},
          O.h("p", { class: "note" }, "Figé le " + horodate(x.date) + " : " + euro(i.montant) + ", sortie à " + O.n(i.coursSortie, dec) + ", perte prévue de " + euro(i.pertePrevue) + ". Score " + O.signe(i.score, 2) + ", tendance " + O.pct(i.tendance, 1) + ", écart de taux " + O.signe(i.ecartTaux, 2) + " pt" + (i.tauxBaseDepuis && i.tauxCoteeDepuis ? " (" + devises(i.paire).map(function (q, k) { return tauxDit(q, k ? { niveau: i.tauxCotee, depuis: i.tauxCoteeDepuis } : { niveau: i.tauxBase, depuis: i.tauxBaseDepuis }); }).join(", ") + ")" : "") + ". Direction du modèle : " + (i.modele ? SENS[i.modele] : "aucune") + "."),
          chiffre ? O.h("p", { class: "note" }, "Entrée le " + O.jour(s.entree) + " à " + O.n(s.coursEntree, dec) + ", " + (s.etat === "encours" ? "dernier cours le " : "sortie le ") + O.jour(s.sortie) + " à " + O.n(s.coursFin, dec) + ".") : null,
          chiffre ? O.h("div", { class: "detail-resultat" }, [["Mouvement du cours", s.change], ["Écart de taux", s.portage], ["Frais", -s.frais], [s.etat === "encours" ? "Provisoire" : "Résultat", s.total]].map(function (q) { return O.h("span", {}, q[0] + " ", O.h("b", { class: O.classe(Math.round(100 * q[1])) }, euroSigne(q[1]))); })) : null,
          s.taux ? O.h("p", { class: "petit" }, "Derniers taux comptés : " + devises(i.paire).map(function (q, k) { var t = s.taux[k]; return tauxDit(q, t && { niveau: t.niveau, depuis: t.depuis }); }).join(", ") + ".") : null,
          s.etat === "attente" ? O.h("p", { class: "note" }, "L'entrée se fera au premier relevé de midi à New York qui suit l'enregistrement. La Réserve fédérale publie ces cours une fois par semaine, en général le lundi : mettez à jour les données pour le voir arriver.") : null,
          s.etat === "annulee" ? O.h("p", { class: "note" }, s.motif === "deja" ? "Au premier cours publié après l'enregistrement, le cours de sortie était déjà dépassé. L'idée n'a pas été ouverte et ne compte pas dans le bilan." : "L'idée a été clôturée avant son premier cours. Elle n'a pas été ouverte et ne compte pas dans le bilan.") : null,
          s.motif === "sortie" ? O.h("p", { class: "note" }, "La sortie se fait au premier cours publié au-delà du cours de sortie, pas au cours de sortie lui-même.") : null,
          x.cloture || x.exemple ? null : formulaire(x)));
      return O.h("details", { class: "idee", "data-n": x.n }, O.h("summary", {}, O.h("span", { class: "quoi" }, O.h("b", {}, i.paire + " à la " + SENS[i.sens]), O.h("span", { class: "petit" }, "nº " + x.n + ", " + O.jour(O.iso(x.date)) + ", " + i.horizon + " séances")), x.exemple ? O.h("span", { class: "puce exemple" }, "exemple") : null,
        O.h("span", { class: "etat-idee" }, e[1]), O.h("b", { class: "resultat " + (chiffre ? O.classe(Math.round(100 * s.total)) : "") }, chiffre ? euroSigne(s.total) : "–")), corps);
    }
    function formulaire(x) {
      var finie = x.suivi.etat === "terminee" || x.suivi.etat === "annulee", t = O.h("textarea", { id: "c-" + x.n, rows: "2", maxlength: "600" }), m = O.h("p", { class: "dit", role: "status" });
      var b = O.h("button", { class: "bouton", type: "button", onclick: function () {
        if (!t.value.trim()) { m.textContent = "Écrivez d'abord un commentaire."; t.focus(); return; }
        b.disabled = true;
        appeler("api/journal/cloture", { idee: x.n, commentaire: t.value }).then(function (j) { lignes = j.lignes; journal(x.n); }, function (e) { b.disabled = false; m.textContent = e.message; });
      } }, finie ? "Ajouter ce commentaire" : "Clôturer cette idée");
      return O.h("div", { class: "cloture" }, O.champ(finie ? "Votre conclusion" : "Commentaire de clôture", t), O.h("p", { class: "petit" }, finie ? "Le commentaire est définitif et ne change pas le résultat." : "La clôture est définitive. La sortie se fera au premier cours publié après."), b, m);
    }
    function bilan(idees) {
      var b = I.bilan(idees), encours = idees.filter(function (x) { return x.suivi.etat === "encours" || x.suivi.etat === "attente"; }).length, non = idees.filter(function (x) { return x.suivi.etat === "annulee"; }).length;
      var suivent = (encours ? encours + (encours > 1 ? " idées en cours ou en attente" : " idée en cours ou en attente") : "") + (encours && non ? ", " : "") + (non ? non + (non > 1 ? " non ouvertes" : " non ouverte") : "");
      var part = O.h("div", { class: "bilan" }, O.h("h3", {}, O.demo ? "Bilan des exemples" : "Bilan des idées terminées"),
        O.h("p", { class: "conclusion" }, O.h("b", {}, b.assez ? b.n + " idées terminées" : "Trop peu d'idées pour conclure"), O.h("span", {}, b.assez ? "Au hasard, " + O.n(100 * b.hasard.mieux, 0) + " % des tirages font aussi bien ou mieux que vous. Pour y croire, il faudrait moins de 5 %." : (b.n ? b.n : "Aucune") + (b.n > 1 ? " idées terminées" : " idée terminée") + ", il en faut au moins " + I.MINIMUM + ". D'ici là, la chance peut tout expliquer.")));
      if (!b.assez) part.appendChild(O.h("div", { class: "avance", "aria-hidden": "true" }, O.h("i", { hidden: !b.n, style: { width: 100 * b.n / I.MINIMUM + "%" } })));
      if (b.n) {
        function cas(nom, texte, r) { return { c: [O.h("div", {}, nom, texte ? O.h("div", { class: "petit" }, texte) : null), { classe: O.classe(Math.round(100 * r.total)), t: euroSigne(r.total) }, r.gagnantes === undefined ? "–" : String(r.gagnantes), r.perdantes === undefined ? "–" : String(r.perdantes)] }; }
        O.ajouter(part, O.table([{ t: "Mêmes dates, mêmes tailles" }, { t: "Résultat", n: 1 }, { t: "Gagnantes", n: 1 }, { t: "Perdantes", n: 1 }], [
          cas(O.demo ? "Les exemples" : "Vos idées", null, b.vous), cas("Direction du modèle", "la même que " + (O.demo ? "l'exemple" : "vous") + " " + b.memeDirection + " fois sur " + b.n, b.modele),
          cas("Direction au hasard", "en moyenne ; 9 tirages sur 10 entre " + euro(b.hasard.bas) + " et " + euro(b.hasard.haut), { total: b.hasard.moyenne })]));
      }
      O.ajouter(part, O.h("p", { class: "petit" }, (suivent ? "Hors bilan : " + suivent + ". " : "") + "Frais et écart de taux compris. Des idées prises en même temps sur des paires proches se ressemblent : elles comptent alors pour moins que leur nombre."));
      return part;
    }
    function journal(ouverte) {
      contenu.textContent = "";
      if (panne !== null) {
        O.ajouter(contenu, O.h("p", { class: "alerte" }, panne === "ancienne" ? "Une ancienne version de Rémanence tourne encore. Fermez sa fenêtre noire, puis relancez « Lancer Remanence.bat »." : panne));
        bouton.disabled = true; return;
      }
      if (!lignes) { O.ajouter(contenu, O.h("p", { class: "note" }, "Lecture du journal…")); return; }
      var idees = I.lireJournal(lignes);
      O.ajouter(contenu, lignes.filter(function (l) { return l.genre === "alerte"; }).map(function (l) { return O.h("p", { class: "alerte" }, O.h("b", {}, horodate(l.date) + ". "), l.contenu.texte); }));
      if (!idees.length) { O.ajouter(contenu, O.h("p", { class: "note" }, "Votre journal est vide. Écrivez votre première idée en haut de l'écran, puis enregistrez-la : son résultat se calculera tout seul à chaque mise à jour des données.")); return; }
      var grille = O.h("div", { class: "journal" }, O.h("div", { class: "idees-liste" }, idees.map(function (x) { var f = fiche(x); if (x.n === ouverte) f.open = true; return f; })), bilan(idees));
      O.ajouter(contenu, [grille, O.h("p", { class: "petit" }, "Résultats calculés avec les cours publiés jusqu'au " + O.jour(X[I.dernier]) + (O.demo ? "." : ", et refaits à chaque mise à jour."))]);
    }
    bouton.addEventListener("click", function () {
      var vide = ["pourquoi", "tort"].filter(function (c) { return !o[c].trim(); });
      if (vide.length) {
        vide.forEach(function (c) { document.getElementById("i-" + c).setAttribute("aria-invalid", "true"); });
        dit.textContent = "Il manque « " + (vide[0] === "pourquoi" ? "Pourquoi, en une phrase" : "Ce qui prouverait que j'ai tort") + " », dans le bloc « Mon idée ».";
        document.getElementById("i-" + vide[0]).focus(); return;
      }
      var k = risque(), q = I.figer(Object.assign({ pourquoi: o.pourquoi, tort: o.tort }, k.demande));
      bouton.disabled = true; dit.textContent = "Enregistrement…";
      appeler("api/journal/idee", q).then(function (j) {
        lignes = j.lignes; o.pourquoi = o.tort = ""; ["pourquoi", "tort"].forEach(function (c) { document.getElementById("i-" + c).value = ""; });
        garder(); bouton.disabled = false; dit.textContent = "Idée nº " + lignes[lignes.length - 1].n + " enregistrée. Elle ne peut plus être modifiée."; journal(lignes[lignes.length - 1].n);
      }, function (e) { bouton.disabled = false; dit.textContent = e.message === "ancienne" ? "Fermez la fenêtre noire de Rémanence, puis relancez « Lancer Remanence.bat »." : e.message; });
    });

    var k0 = X.indexOf(O.iso("2015-01-15"));
    if (k0 > 0) O.ajouter(franc, [O.h("b", {}, "Un cours de sortie n'est pas garanti."), " Le 15 janvier 2015, la banque centrale suisse a cessé de retenir le franc : l'euro a perdu " + O.n(100 * Math.abs(I.cours("EURCHF", k0) / I.cours("EURCHF", k0 - 1) - 1), 1) + " % d'un cours publié au suivant, sans prix intermédiaire. Une sortie prévue à 2 % se serait faite bien plus loin."]);

    O.ajouter(zone, O.h("div", { class: "pavage idees" },
      O.h("div", { class: "introduction" }, O.h("h1", {}, "Préparer une idée"), O.h("p", { class: "note" }, "Écrivez ce que vous pensez d'une paire, fixez d'avance ce que vous acceptez de perdre, puis vérifiez plus tard si vous aviez raison. Tout est en argent fictif. Cet écran ne prédit rien et ne donne aucun conseil.")),
      O.pan("c5 mon-idee", "Mon idée", null, O.h("div", { class: "commande" }, O.champ("Paire", liste), O.champ("Direction", sens), O.champ("Horizon", horizon)), phrase, pourquoi, tort),
      O.pan("c7", "Le cours et les séances à venir", null, G.legende([["Cours", "#e4eeec"], ["Dans votre sens", "#e0a526", "plein"], ["Contre vous", "#6d8cf2", "plein"], ["Cours de sortie", "#d06a4a"]]), graphe, legende),
      O.pan("c12", "Ce que disent les données", O.h("span", { class: "petit" }, "Calculé au " + O.jour(S.jours[C.dernier]) + (O.demo ? ", avec les seules données de la démo" : "")), rappel(), O.h("div", { class: "donnees" }, lectures, poids), suite),
      O.pan("c12", "Mon risque", O.h("span", { class: "petit" }, "Argent fictif"), O.h("div", { class: "mon-risque" }, O.h("div", {}, O.h("div", { class: "nombres" }, capital.champ, perte.champ, marge.champ), faux, origineMarge, couts), comptes, O.h("div", {}, plafond, O.h("div", { class: "alerte garantie" }, franc)))),
      O.pan("c12", "Mon journal", null, O.h("div", { class: "enregistrer" }, O.h("div", {}, resume, O.h("p", { class: "note" }, O.demo ? "Dans cette démo, rien n'est enregistré : ce que vous écrivez disparaît quand vous fermez la page. La version complète garde vos idées dans un fichier, sur votre ordinateur." : "L'entrée se fera au premier cours publié après l'enregistrement, jamais au dernier cours affiché. Tout est figé avec la date : une idée ne se modifie pas et ne se supprime pas, elle se clôture.")),
        O.h("div", {}, bouton, dit)), contenu)));
    if (o.marge !== null) marge.c.value = o.marge;
    if (O.demo) bouton.textContent = "Enregistrement réservé à la version complète";
    if (!O.demo && !installee) panne = "Pour enregistrer vos idées, ouvrez Rémanence avec « Lancer Remanence.bat ».";
    tout(); journal();
    if (installee) {
      appeler("api/journal").then(function (j) { lignes = j.lignes; journal(); }, function (e) { panne = e.message; journal(); });
      appeler("api/agenda").then(recevoir, function () { /* les dates restent « non connues » */ });
    }
  } };
})();
