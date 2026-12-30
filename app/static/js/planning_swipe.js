// Planning : le mois ou la semaine se change en glissant à gauche ou à
// droite, au doigt ou à la souris, et suit le geste ; les flèches jouent la
// même animation. Les deux calendriers voisins sont lus d'avance
// (KentPlanning.read) : ils sont là quand le geste commence. Un voisin pas
// encore lu glisse avec ses jours, et ses missions s'y posent à leur arrivée.
//
// Chaque vue a son .cal-slider (data-month ou data-week), qui contient son
// calendrier. Le geste vertical reste celui de la page. Hebdo et Hebdo V2,
// plus larges qu'un téléphone, défilent d'abord de côté ; arrivé au bout, le
// geste suivant change de semaine.
(function () {
  const planning = window.KentPlanning;
  const grid = window.KentPlanningGrid;
  const { iso, plus, weekNumber, monthRows, monthLabel } = window.KentDays;
  const root = document.getElementById("planning");
  const body = document.getElementById("planning-body");
  if (!planning || !root || !body || !window.PointerEvent) return;

  const START = 8;        // px : au-delà, c'est un glissement et plus un clic
  const FAR = 0.3;        // part de la largeur qui suffit à changer
  const FLICK = 0.35;     // px/ms : un geste vif suffit aussi, même court
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");

  // Celui de la vue affichée, dans la page ou dans un calendrier lu d'avance.
  const sliderIn = (content) =>
    content.querySelector(`.planning-view[data-in~="${root.dataset.view}"] .cal-slider`);
  const calendarOf = (node) => node.querySelector(".cal-slider__track").firstElementChild;

  // ---------------------------------------------------------------- dates
  // Tout est en UTC : des dates sans heure, sans changement d'heure.
  const monthName = new Intl.DateTimeFormat("fr-FR", { timeZone: "UTC", month: "long" });
  const weekday = new Intl.DateTimeFormat("fr-FR", { timeZone: "UTC", weekday: "long" });
  const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);
  const dayMonth = (date) => `${date.getUTCDate()} ${monthName.format(date)}`;

  // Premier jour du mois ou de la semaine voisine (step -1 ou 1).
  function firstOf(node, step) {
    if (node.dataset.week) return plus(new Date(node.dataset.week + "T00:00:00Z"), 7 * step);
    const [year, month] = node.dataset.month.split("-").map(Number);
    return new Date(Date.UTC(year, month - 1 + step, 1));
  }

  // Comme les flèches du serveur : le mois en cours s'ouvre sur aujourd'hui
  // (les vues de la semaine y retrouvent la semaine en cours).
  function hrefOf(node, step) {
    const first = iso(firstOf(node, step));
    const today = node.dataset.today;
    const thisMonth = node.dataset.month && first.slice(0, 7) === today.slice(0, 7);
    const url = new URL(window.location.href);
    url.searchParams.set("vue", root.dataset.view);
    url.searchParams.set("date", thisMonth ? today : first);
    return url.href;
  }

  // Le titre au-dessus du calendrier, écrit comme par le serveur.
  function showTitle(node, first) {
    if (node.dataset.month) {
      body.querySelector(".month-head h2").textContent = monthLabel(first);
      return;
    }
    const last = plus(first, 6);
    const sameYear = first.getUTCFullYear() === last.getUTCFullYear();
    const sameMonth = first.getUTCMonth() === last.getUTCMonth();
    const from = !sameYear ? `${dayMonth(first)} ${first.getUTCFullYear()}`
      : !sameMonth ? dayMonth(first) : first.getUTCDate();
    body.querySelector(".week-title").textContent =
      `Semaine ${weekNumber(first)} — du ${from} – ${dayMonth(last)} ${last.getUTCFullYear()}`;
  }

  // ----------------------------------------------- calendriers sans mission
  // Les mêmes cases que les gabarits de templates/planning/, le temps que les
  // missions arrivent (calendar_days.js pour le mois).
  function emptyMonth(node, first) {
    const table = calendarOf(node).cloneNode(true);
    table.tBodies[0].replaceChildren(...monthRows(first, node.dataset.today));
    return table;
  }

  function emptyWeek(node, first) {
    const calendar = calendarOf(node).cloneNode(true);
    const all = (selector) => calendar.querySelectorAll(selector);
    all(".planning-event, .planning-allday-chip, .planning-now-line, .pv2-event, .pv2__now, .pv2__count,"
      + " .planning-chip, .planning-agenda__empty").forEach((el) => el.remove());
    const days = Array.from({ length: 7 }, (_, i) => plus(first, i));
    [".planning-grid__daycol-header", ".planning-grid__daycol", ".pv2__day", ".planning-agenda__day"].forEach((selector) => {
      all(selector).forEach((el, i) => { el.classList.toggle("is-today", iso(days[i]) === node.dataset.today); });
    });
    all(".planning-grid__daycol-header .dom").forEach((el, i) => { el.textContent = days[i].getUTCDate(); });
    all(".pv2__dom").forEach((el, i) => { el.textContent = dayMonth(days[i]); });
    all(".planning-agenda__day-head").forEach((el, i) => {
      el.textContent = `${capital(weekday.format(days[i]))} ${dayMonth(days[i])}`;
    });
    // Hebdo : colonnes égales, 24 heures. Hebdo V2 : une seule ligne par jour.
    calendar.classList.remove("is-frozen");
    all(".planning-grid__row > *").forEach((el) => { el.style.flex = ""; el.style.height = ""; });
    all(".planning-grid__allday").forEach((el) => { el.style.display = "none"; });
    all(".pv2__lanes").forEach((el) => { el.style.gridTemplateRows = ""; });
    return calendar;
  }

  // ----------------------------------------------------------- glissement
  let slide = null;

  // Le calendrier voisin, posé à gauche (-1) ou à droite (1) de celui qu'on
  // voit au moment où il apparaît. `edge` : arrivé en glissant, une grille
  // plus large que l'écran s'ouvre du côté d'où l'on vient (le dimanche en
  // reculant), sauf si aujourd'hui y est.
  function sideOf(step) {
    const { node, track, sides, edge } = slide;
    if (sides[step]) return sides[step];
    const content = planning.kept(hrefOf(node, step));
    const side = sides[step] = document.createElement("div");
    side.className = "cal-slider__side";
    side.style.left = step * 100 + "%";
    side.inert = true;
    const week = content && root.dataset.view === "semaine" ? grid.side(content) : null;
    const first = firstOf(node, step);
    const calendar = week ? week.el : content ? document.importNode(calendarOf(sliderIn(content)), true)
      : node.dataset.month ? emptyMonth(node, first) : emptyWeek(node, first);
    if (!content) calendar.setAttribute("aria-busy", "true");
    side.append(calendar);
    track.append(side);
    if (week) week.layout();
    if (calendar.matches(".planning-grid") && !grid.scrollToToday(calendar) && edge && step < 0) {
      calendar.scrollLeft = calendar.scrollWidth;
    }
    if (calendar.matches(".pv2-scroll")) {
      if (content) planning.scrollTimeline(calendar);
      else calendar.scrollLeft = calendarOf(node).scrollLeft;
    }
    return side;
  }

  function begin(edge) {
    planning.hold();
    const node = sliderIn(body);
    slide = { node, track: node.querySelector(".cal-slider__track"), width: node.offsetWidth,
              x: 0, sides: {}, edge, motion: null, step: 0 };
    node.style.height = node.offsetHeight + "px";
    node.classList.add("is-sliding");
  }

  function moveTo(x) {
    slide.x = Math.max(-slide.width, Math.min(slide.width, x));
    if (slide.x) sideOf(-Math.sign(slide.x));
    slide.track.style.transform = `translate3d(${slide.x}px, 0, 0)`;
  }

  // Lâché : va au calendrier voisin (step -1 ou 1) ou revient (0), à la
  // vitesse du geste.
  function settle(step, speed) {
    const current = slide;
    const { node, track } = current;
    const target = -step * current.width;
    const left = Math.abs(target - current.x);
    const duration = still.matches || !left ? 0 : Math.max(170, Math.min(320, left / Math.max(speed, 1.1)));
    const timing = { duration, easing: "cubic-bezier(.25, .8, .35, 1)", fill: "forwards" };
    current.step = step;
    if (step) {
      const side = sideOf(step);
      showTitle(node, firstOf(node, step));
      // Demandé dès le départ de l'animation, s'il n'est pas déjà là.
      planning.read(hrefOf(node, step)).catch(() => {});
      node.animate([{ height: node.style.height }, { height: side.offsetHeight + "px" }], timing);
    }
    current.motion = track.animate([
      { transform: `translate3d(${current.x}px, 0, 0)` },
      { transform: `translate3d(${target}px, 0, 0)` },
    ], timing);
    current.motion.onfinish = () => { if (slide === current) finish(); };
  }

  // Le calendrier d'arrivée prend la place de l'autre. Appelé aussi en cours
  // d'animation, par le geste suivant : on enchaîne sans attendre.
  function finish() {
    const { node, track, sides, step, motion } = slide;
    slide = null;
    if (motion) motion.onfinish = null;
    if (!step) {
      track.getAnimations().forEach((a) => a.cancel());
      track.style.transform = "";
      Object.values(sides).forEach((side) => side.remove());
      node.classList.remove("is-sliding");
      node.style.height = "";
      planning.resume();
      return;
    }
    const href = hrefOf(node, step);
    const calendar = sides[step].firstElementChild;
    const scrolled = calendar.scrollLeft;
    const next = node.cloneNode(false);
    next.classList.remove("is-sliding");
    next.style.height = "";
    if (node.dataset.month) next.dataset.month = iso(firstOf(node, step)).slice(0, 7);
    else next.dataset.week = iso(firstOf(node, step));
    const nextTrack = track.cloneNode(false);
    nextTrack.style.transform = "";
    nextTrack.append(calendar);
    next.append(nextTrack);
    node.replaceWith(next);
    calendar.scrollLeft = scrolled;  // perdu en changeant de place
    // Déjà lu : remplacé aussitôt par le même, complet. Sinon il reste
    // affiché, vide, jusqu'à la réponse.
    planning.go(href);
  }

  function slideTo(step) {
    if (slide) finish();
    begin(false);
    settle(step, 0);
  }

  // --------------------------------------------------------------- geste
  let touch = null;      // appui en cours : { id, target, x, y, moves, sliding }
  let slid = false;      // le clic qui suit un glissement ne compte pas

  // Au doigt, le geste part aussi du titre ou de la légende ; à la souris,
  // du calendrier seulement (ailleurs, on sélectionne du texte).
  function startsHere(e) {
    const { target } = e;
    if (target.closest(".planning-grid__resize")) return false;
    if (e.pointerType !== "mouse") return !target.closest("form, summary");
    if (e.button || !target.closest(".cal-slider")) return false;
    // Sur la barre de défilement d'une grille large : on la fait défiler.
    return !(target.matches(".planning-grid, .pv2-scroll")
      && e.clientY > target.getBoundingClientRect().top + target.clientTop + target.clientHeight);
  }

  // Au doigt : la grille sous le doigt peut encore défiler de ce côté.
  function scrollsFirst(target, dx) {
    const box = target.closest(".planning-grid, .pv2-scroll");
    const room = box ? box.scrollWidth - box.clientWidth : 0;
    if (room < 2) return false;
    return dx < 0 ? box.scrollLeft < room - 1 : box.scrollLeft > 1;
  }

  // Premiers pixels du geste : est-ce un glissement de calendrier ?
  function decide(x, y) {
    const dx = x - touch.x;
    const dy = y - touch.y;
    if (Math.abs(dx) < START && Math.abs(dy) < START) return;
    // Vertical : la page.
    if (Math.abs(dx) <= Math.abs(dy) || (!touch.mouse && scrollsFirst(touch.target, dx))) {
      touch = null;
      return;
    }
    if (slide) finish();
    begin(true);
    touch.sliding = slid = true;
    // Le calendrier part de sous le doigt, sans saut.
    touch.x = x;
    try { slide.node.setPointerCapture(touch.id); } catch (e) { /* doigt déjà levé */ }
    // L'appui a commencé sur un calendrier remplacé depuis : les touchmove
    // ne remontent plus jusqu'à `body`.
    if (!touch.target.isConnected) touch.target.addEventListener("touchmove", onTouchMove, { passive: false });
  }

  body.addEventListener("pointerdown", (e) => {
    slid = false;
    if (!e.isPrimary) { release(null); return; }  // deux doigts : zoom
    if (!startsHere(e)) return;
    touch = { id: e.pointerId, mouse: e.pointerType === "mouse", target: e.target,
              x: e.clientX, y: e.clientY, moves: [], sliding: false };
  });

  window.addEventListener("pointermove", (e) => {
    if (!touch || e.pointerId !== touch.id) return;
    if (!touch.sliding) decide(e.clientX, e.clientY);
    if (!touch || !touch.sliding) return;
    touch.moves.push({ x: e.clientX, t: e.timeStamp });
    while (touch.moves.length > 2 && e.timeStamp - touch.moves[0].t > 90) touch.moves.shift();
    moveTo(e.clientX - touch.x);
  });

  // Hebdo et Hebdo V2 laissent le navigateur défiler de côté : sans ceci, il
  // garderait la main sur le geste arrivé au bout de la grille.
  function onTouchMove(e) {
    if (!touch || e.touches.length > 1) return;
    if (!touch.sliding) decide(e.touches[0].clientX, e.touches[0].clientY);
    if (touch && touch.sliding && e.cancelable) e.preventDefault();
  }
  body.addEventListener("touchmove", onTouchMove, { passive: false });

  // Fin du geste. `e` null : interrompu, on revient au calendrier affiché.
  function release(e) {
    const { sliding, moves } = touch || {};
    touch = null;
    if (!sliding || !slide || slide.motion) return;
    if (!e || !moves.length) { settle(0, 0); return; }
    // Vitesse des derniers instants ; nulle si le doigt s'est arrêté avant
    // de se lever.
    const from = moves[0];
    const last = moves[moves.length - 1];
    const speed = last.t > from.t && e.timeStamp - last.t < 80 ? (last.x - from.x) / (last.t - from.t) : 0;
    const { x, width } = slide;
    const flick = Math.abs(speed) > FLICK;
    // Un geste vif décide seul : relancé en arrière, il annule.
    const go = flick ? Math.sign(speed) === Math.sign(x) : Math.abs(x) > width * FAR;
    settle(go ? -Math.sign(x) : 0, Math.abs(speed));
  }
  window.addEventListener("pointerup", (e) => {
    if (touch && e.pointerId === touch.id) release(e);
    // Le clic, s'il y en a un, vient tout de suite ; un autre n'y est pour rien.
    if (slid) setTimeout(() => { slid = false; }, 60);
  });
  window.addEventListener("pointercancel", (e) => { if (touch && e.pointerId === touch.id) release(null); });

  // Avant les écouteurs du clic sur une mission ou un jour.
  body.addEventListener("click", (e) => {
    if (slid) {
      e.preventDefault();
      e.stopPropagation();
    }
    slid = false;
  }, true);
  // Souris : glisser le calendrier, pas le lien d'une mission.
  body.addEventListener("dragstart", (e) => { if (e.target.closest(".cal-slider")) e.preventDefault(); });

  body.addEventListener("click", (e) => {
    const arrow = e.target.closest(".month-head a[rel], .week-nav");
    if (!arrow || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();  // planning_views.js n'a plus à suivre le lien
    // Flèches du bas (téléphone) : la nouvelle semaine se lit du début.
    if (arrow.closest(".week-nav-row--bottom")) window.scrollTo(0, 0);
    slideTo(arrow.matches("[rel=next], .week-nav--next") ? 1 : -1);
  });

  // ------------------------------------------------------ lire d'avance
  // L'un après l'autre, une fois la page affichée : ils ne retardent rien.
  let timer = null;
  function readAhead() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const node = sliderIn(body);
      if (slide || document.hidden) return;
      try {
        await planning.read(hrefOf(node, 1));
        if (node.isConnected) await planning.read(hrefOf(node, -1));
      } catch (e) { /* hors ligne : ils seront demandés au moment voulu */ }
    }, 350);
  }
  body.addEventListener("planning:placed", readAhead);
  root.addEventListener("click", (e) => { if (e.target.closest("[data-view-link]")) readAhead(); });
  if (document.readyState === "complete") readAhead();
  else window.addEventListener("load", readAhead);
})();
