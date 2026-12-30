/* Calculs de l'écran « Préparer une idée » : risque, entrée, sortie, portage, frais, bilan.
   Mêmes conventions que le test sur le passé (remanence/essai.py) ; tests/test_idees.py compare les deux. */
(function (racine) {
  "use strict";
  var D = racine.DONNEES, C = racine.C, R = D.reglages, P = D.prix, I = {}, X = P.jours;

  /* Seuils de « neutre » : fixes, choisis pour être simples, jamais ajustés d'après les résultats. */
  I.SEUILS = { score: 0.5, tendance: 0.01, ecart: 0.25 };
  I.SEANCES_MOIS = 21;
  I.FENETRE = 63;
  I.HORIZONS = [5, 20, 60];
  I.MINIMUM = 30;                /* idées terminées avant de parler de conclusion */
  I.TIRAGES = 4000;

  I.dernier = X.length - 1;
  function dollars(d, i) { return d === "USD" ? 1 : P.changes[d][i]; }
  function euros(d, i) { return dollars(d, i) / dollars("EUR", i); }
  function base(p) { return p.slice(0, 3); }
  function cotee(p) { return p.slice(3); }
  I.cours = function (p, i) { return dollars(base(p), i) / dollars(cotee(p), i); };
  I.decimales = function (p) { return cotee(p) === "JPY" ? 2 : 4; };

  /* --- taux directeurs ---
     La BRI publie les siens avec une à deux semaines de retard. Sur les jours qu'elle couvre, elle seule compte. Après sa
     dernière date, on ajoute les décisions déjà connues : le niveau et la date d'effet lus chez la banque centrale, sinon la
     décision présente dans nos annonces. On ajoute un niveau, jamais une variation : une hausse ne peut pas compter deux fois. */
  var bri = D.controle ? D.controle.sources.prix.taux_directeurs || {} : {}, officiels = {}, suites = {};
  /* Jours entre la décision et son effet quand la banque centrale ne l'a pas donné : le délai constaté dans la BRI depuis 2020. */
  I.DELAIS = { EUR: 6, GBP: 0, USD: 1, JPY: 1, CHF: 1, CAD: 1, AUD: 1, NZD: 1 };
  I.aujourdhui = function () { return Math.floor(Date.now() / 864e5); };
  function jourDe(iso) { return Date.parse(iso.slice(0, 10)) / 864e5; }
  I.effet = function (d, jour) { var j = jour + I.DELAIS[d]; while ((j + 4) % 7 === 0 || (j + 4) % 7 === 6) j++; return j; };
  I.noterOfficiels = function (o) { officiels = o || {}; suites = {}; };
  function decisions(d) {
    var E = D.evenements, l = [];
    for (var k = 0; k < E.ind.length; k++) if (R.indicateurs[E.ind[k]].code === d + ".taux" && E.valeur[k] !== null && E.precedent[k] !== null)
      l.push({ decision: jourDe(E.periode[k]), effet: I.effet(d, jourDe(E.periode[k])), niveau: Math.round(1e4 * (E.precedent[k] + E.valeur[k])) / 1e4 });
    return l.sort(function (a, b) { return a.decision - b.decision; });
  }
  /* Tous les niveaux d'une devise, dans l'ordre, avec leur origine : bri, banque (centrale) ou annonce. */
  I.suite = function (d) {
    if (suites[d]) return suites[d];
    var points = P.directeurs[d].map(function (x) { return { jour: x[0], niveau: x[1], origine: "bri" }; });
    var fin = bri.fins && bri.fins[d] || bri.derniere, s = suites[d] = { points: points, fin: fin ? jourDe(fin) : null, banque: null, decision: null };
    if (s.fin === null) return s;
    function dernier() { return points[points.length - 1]; }
    function ajouter(jour, niveau, origine) { if (jour > s.fin && jour > dernier().jour && Math.abs(niveau - dernier().niveau) > 1e-6) { points.push({ jour: jour, niveau: niveau, origine: origine }); return true; } return false; }
    var o = officiels[d], l = o ? o.changements.map(function (c) { return { jour: jourDe(c[0]), niveau: c[1] }; }) : [], avant = l.filter(function (c) { return c.jour <= s.fin; }).pop();
    /* Le relevé officiel doit retomber sur la BRI à sa dernière date, sinon il est mal lu ou mesure autre chose. */
    if (avant && Math.abs(avant.niveau - dernier().niveau) < .005) { s.banque = o; l.forEach(function (c) { ajouter(c.jour, c.niveau, "banque"); }); }
    decisions(d).forEach(function (x) {
      if (x.effet <= s.fin || s.banque && l.some(function (c) { return c.jour >= x.decision; })) return;
      s.decision = { jour: x.decision, effet: x.effet, change: ajouter(x.effet, x.niveau, "annonce") };
    });
    return s;
  };
  /* Le taux en vigueur le jour j, depuis quand, et le prochain s'il est déjà décidé. */
  I.tauxAu = function (d, j) {
    var p = I.suite(d).points, i = -1;
    while (i + 1 < p.length && p[i + 1].jour <= j) i++;
    return i < 0 ? null : { niveau: p[i].niveau, depuis: p[i].jour, suivant: p[i + 1] ? { jour: p[i + 1].jour, niveau: p[i + 1].niveau } : null };
  };
  /* Taux directeur connu la veille du jour j, en %, comme dans le test sur le passé. */
  I.taux = function (d, j) { var t = I.tauxAu(d, j - 1); return t && t.niveau; };

  /* --- ce que disent les données --- */
  I.classer = function (x, seuil) { return x === null || !isFinite(x) ? null : Math.abs(x) < seuil ? 0 : x > 0 ? 1 : -1; };
  /* Lecture au cours i, avec le score connu ce jour-là ; par défaut le dernier cours, et les taux en vigueur aujourd'hui. avis : 1 dans le sens de l'idée, -1 contre, 0 neutre. */
  I.lecture = function (p, sens, i) {
    var s = C.dernier, j = i === undefined ? Math.max(X[I.dernier], I.aujourdhui()) : X[i];
    if (i === undefined) i = I.dernier; else while (s > 0 && D.scores.jours[s] > X[i]) s--;
    var tA = I.tauxAu(base(p), j), tB = I.tauxAu(cotee(p), j), score = C.scorePaire(p, s), ecart = tA === null || tB === null ? null : tA.niveau - tB.niveau;
    var tendance = i < I.SEANCES_MOIS ? null : I.cours(p, i) / I.cours(p, i - I.SEANCES_MOIS) - 1;
    function ligne(x, seuil) { var c = I.classer(x, seuil); return { valeur: x, avis: c === null ? null : c * sens + 0 }; }
    return { score: ligne(score, I.SEUILS.score), tendance: ligne(tendance, I.SEUILS.tendance), ecart: ligne(ecart, I.SEUILS.ecart), taux: [tA, tB], modele: score === null ? 0 : Math.sign(score) };
  };

  /* --- risque --- */
  /* Mouvement habituel sur l'horizon : volatilité des 63 derniers jours x racine de l'horizon, arrondie à 0,1 %. */
  I.volatilite = function (p, i) {
    i = i === undefined ? I.dernier : i;
    var r = [];
    for (var k = i - I.FENETRE + 1; k <= i; k++) r.push(I.cours(p, k) / I.cours(p, k - 1) - 1);
    var m = C.moyenne(r);
    return Math.sqrt(C.moyenne(r.map(function (v) { return (v - m) * (v - m); })));
  };
  I.margeProposee = function (p, horizon, i) { return Math.max(1, Math.round(1000 * I.volatilite(p, i) * Math.sqrt(horizon))) / 1000; };
  /* Gain en euros, hors frais et portage, d'une position de 1 euro prise au cours e et vue au cours x. */
  function gain(p, sens, e, x) { return sens * (euros(base(p), x) / euros(base(p), e) - euros(cotee(p), x) / euros(cotee(p), e)); }
  I.gain = gain;
  I.pireJournee = function (p, sens) {
    var pire = null;
    for (var k = 1; k < X.length; k++) {
      var m = I.cours(p, k) / I.cours(p, k - 1) - 1;
      if (!pire || sens * m < sens * pire.mouvement) pire = { i: k, jour: X[k], mouvement: m };
    }
    pire.perte = -gain(p, sens, pire.i - 1, pire.i);
    return pire;
  };
  I.risque = function (o) {
    var i = o.i === undefined ? I.dernier : o.i, reference = I.cours(o.paire, i), libre = o.capital * o.perte / o.marge, montant = Math.min(o.capital, libre), pire = I.pireJournee(o.paire, o.sens);
    return { montant: montant, libre: libre, plafond: libre > o.capital, reference: reference, jourReference: X[i], sortie: reference * (1 - o.sens * o.marge),
      perteAcceptee: o.capital * o.perte, pertePrevue: montant * o.marge, pire: pire, pirePerte: Math.max(0, montant * pire.perte) };
  };
  I.frais = function (p, montant) { return montant * (R.fraisPb[base(p)] + R.fraisPb[cotee(p)]) / 1e4; };

  /* Portage attendu sur l'horizon, si les taux ne bougent pas : 5 séances font 7 jours. */
  I.portagePrevu = function (p, sens, montant, horizon, ecart) { return ecart === null ? null : montant * sens * ecart / 100 * horizon * 1.4 / 365; };
  /* Part des cas passés où le cours, au bout de l'horizon, n'avait pas dépassé son mouvement habituel. */
  I.tenue = function (p, horizon) {
    var dedans = 0, n = 0;
    for (var i = I.FENETRE; i + horizon < X.length; i += 5) { n++; if (Math.abs(I.cours(p, i + horizon) / I.cours(p, i) - 1) <= I.volatilite(p, i) * Math.sqrt(horizon)) dedans++; }
    return dedans / n;
  };
  /* Ce qui est figé à l'enregistrement. */
  I.figer = function (o) {
    var r = I.risque(o), l = I.lecture(o.paire, o.sens, o.i), a = l.taux[0] || {}, b = l.taux[1] || {};
    return { paire: o.paire, sens: o.sens, horizon: o.horizon, pourquoi: o.pourquoi, tort: o.tort, modele: l.modele, capital: o.capital, perteAcceptee: o.perte, marge: o.marge,
      margeProposee: I.margeProposee(o.paire, o.horizon, o.i), montant: r.montant, pertePrevue: r.pertePrevue, pirePerte: r.pirePerte, coursReference: r.reference, coursSortie: r.sortie,
      jourReference: r.jourReference, score: l.score.valeur, tendance: l.tendance.valeur, ecartTaux: l.ecart.valeur,
      tauxBase: a.niveau, tauxBaseDepuis: a.depuis, tauxCotee: b.niveau, tauxCoteeDepuis: b.depuis };
  };

  /* --- entrée, sortie --- */
  /* Le cours publié est relevé à midi à New York. Premier jour dont le relevé vient strictement après l'instant donné. */
  var fuseau = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", hourCycle: "h23" });
  I.jourApres = function (date) {
    var t = {};
    fuseau.formatToParts(new Date(date)).forEach(function (x) { t[x.type] = +x.value; });
    return Date.UTC(t.year, t.month - 1, t.day) / 864e5 + (t.hour >= 12 ? 1 : 0);
  };
  function premier(jour) { for (var i = X.length - 1, r = -1; i >= 0 && X[i] >= jour; i--) r = i; return r; }

  /* idee : la ligne figée du journal. Renvoie son état et, si elle a été ouverte, son résultat. */
  I.suivre = function (idee, date, dateCloture) {
    var d1 = Math.max(I.jourApres(date), idee.jourReference + 1), d2 = dateCloture ? I.jourApres(dateCloture) : null, e = premier(d1), f = d2 === null ? -1 : premier(d2);
    if (d2 !== null && (d2 <= d1 || (e >= 0 && f === e))) return { etat: "annulee", motif: "cloture" };
    if (e < 0) return { etat: "attente" };
    function depasse(k) { return idee.sens * (I.cours(idee.paire, k) - idee.coursSortie) <= 0; }
    if (depasse(e)) return { etat: "annulee", motif: "deja" };
    for (var k = e + 1; k < X.length; k++) {
      var motif = depasse(k) ? "sortie" : k === f ? "cloture" : k - e === idee.horizon ? "horizon" : null;
      if (motif) return Object.assign({ etat: "terminee", motif: motif }, I.resultat(idee, e, k));
    }
    return Object.assign({ etat: "encours", reste: idee.horizon - (X.length - 1 - e) }, I.resultat(idee, e, X.length - 1));
  };
  I.resultat = function (idee, e, x) {
    var p = idee.paire, portage = 0;
    for (var k = e + 1; k <= x; k++) portage += ((I.taux(base(p), X[k - 1]) || 0) - (I.taux(cotee(p), X[k - 1]) || 0)) / 100 * (X[k] - X[k - 1]) / 365;
    var change = idee.montant * gain(p, idee.sens, e, x), porte = idee.montant * idee.sens * portage, frais = 2 * I.frais(p, idee.montant);
    return { entree: X[e], sortie: X[x], coursEntree: I.cours(p, e), coursFin: I.cours(p, x), seances: x - e, change: change, portage: porte, frais: frais, total: change + porte - frais,
      taux: x > e ? [I.tauxAu(base(p), X[x - 1] - 1), I.tauxAu(cotee(p), X[x - 1] - 1)] : null };
  };

  /* --- bilan --- */
  function hasard(graine) { return function () { graine = graine + 0x6D2B79F5 | 0; var t = Math.imul(graine ^ graine >>> 15, 1 | graine); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  function resume(r) { return { total: r.reduce(function (a, b) { return a + b; }, 0), gagnantes: r.filter(function (x) { return x > 0; }).length, perdantes: r.filter(function (x) { return x < 0; }).length }; }
  /* suivis : [{idee, suivi}] terminés. Mêmes dates, mêmes tailles : seule la direction change. */
  I.bilan = function (suivis) {
    var t = suivis.filter(function (x) { return x.suivi.etat === "terminee"; });
    var brut = t.map(function (x) { return x.suivi.change + x.suivi.portage; }), frais = t.map(function (x) { return x.suivi.frais; });
    var vous = resume(t.map(function (x) { return x.suivi.total; }));
    var modele = resume(t.map(function (x, i) { var m = x.idee.modele * x.idee.sens; return m ? m * brut[i] - frais[i] : 0; }));
    var alea = hasard(20260101), tirages = [];
    for (var k = 0; t.length && k < I.TIRAGES; k++) tirages.push(brut.reduce(function (s, b, i) { return s + (alea() < .5 ? b : -b) - frais[i]; }, 0));
    return { n: t.length, assez: t.length >= I.MINIMUM, vous: vous, modele: modele, memeDirection: t.filter(function (x) { return x.idee.modele === x.idee.sens; }).length,
      hasard: { moyenne: -frais.reduce(function (a, b) { return a + b; }, 0), bas: C.quantile(tirages, .05), haut: C.quantile(tirages, .95),
        mieux: tirages.length ? tirages.filter(function (v) { return v >= vous.total - 1e-9; }).length / tirages.length : NaN } };
  };

  /* Lignes brutes du journal -> idées avec leur clôture et leur suivi, de la plus récente à la plus ancienne. */
  I.lireJournal = function (lignes) {
    var clotures = {};
    lignes.forEach(function (l) { if (l.genre === "cloture") clotures[l.contenu.idee] = { date: l.date, commentaire: l.contenu.commentaire }; });
    return lignes.filter(function (l) { return l.genre === "idee"; }).map(function (l) {
      var c = clotures[l.n] || null;
      return { n: l.n, date: l.date, idee: l.contenu, cloture: c, exemple: !!l.exemple, suivi: I.suivre(l.contenu, l.date, c && c.date) };
    }).reverse();
  };

  racine.I = I;
  if (typeof module !== "undefined") module.exports = I;
})(typeof window !== "undefined" ? window : globalThis);
