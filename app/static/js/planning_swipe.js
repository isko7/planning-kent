// Vue Mensuel du planning : le mois se change en glissant à gauche ou à
// droite, au doigt ou à la souris, et suit le geste ; les flèches ‹ › jouent
// la même animation. Les deux mois voisins sont lus d'avance
// (KentPlanning.read) : ils sont là quand le geste commence. Un mois pas
// encore lu glisse avec ses jours, et ses missions s'y posent à leur arrivée.
//
// Le geste vertical reste celui de la page : `touch-action: pan-y` sur
// .month-slider (style.css).
(function () {
  const planning = window.KentPlanning;
  const root = document.getElementById("planning");
  const body = document.getElementById("planning-body");
  if (!planning || !root || !body || !window.PointerEvent) return;

  const START = 8;        // px : au-delà, c'est un glissement et plus un clic
  const FAR = 0.3;        // part de la largeur qui suffit à changer de mois
  const FLICK = 0.35;     // px/ms : un geste vif suffit aussi, même court
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");
  const monthLabel = new Intl.DateTimeFormat("fr-FR", { month: "long", year: "numeric", timeZone: "UTC" });
  const DAY = 24 * 3600 * 1000;

  const slider = () => body.querySelector(".month-slider");

  // ------------------------------------------------------- mois voisins
  // Tout est en UTC : des dates sans heure, sans changement d'heure.
  function firstOf(node, step) {
    const [year, month] = node.dataset.month.split("-").map(Number);
    return new Date(Date.UTC(year, month - 1 + step, 1));
  }
  const iso = (date) => date.toISOString().slice(0, 10);

  // Comme les flèches du serveur : le mois en cours s'ouvre sur aujourd'hui
  // (les vues de la semaine y retrouvent la semaine en cours).
  function hrefOf(node, step) {
    const first = iso(firstOf(node, step));
    const today = node.dataset.today;
    const url = new URL(window.location.href);
    url.searchParams.set("vue", "mois");
    url.searchParams.set("date", first.slice(0, 7) === today.slice(0, 7) ? today : first);
    return url.href;
  }

  function weekNumber(monday) {
    const thursday = new Date(monday.getTime() + 3 * DAY);
    return Math.floor((thursday - Date.UTC(thursday.getUTCFullYear(), 0, 1)) / (7 * DAY)) + 1;
  }

  // Le mois sans ses missions : mêmes cases que _month.html.
  function emptyMonth(node, step) {
    const first = firstOf(node, step);
    const table = node.querySelector(".month").cloneNode(true);
    const rows = [];
    let day = new Date(first.getTime() - ((first.getUTCDay() + 6) % 7) * DAY);
    do {
      const row = document.createElement("tr");
      const week = document.createElement("th");
      week.className = "month__week";
      week.scope = "row";
      week.textContent = weekNumber(day);
      row.append(week);
      for (let i = 0; i < 7; i++) {
        const cell = document.createElement("td");
        cell.className = "month__day" + (day.getUTCMonth() !== first.getUTCMonth() ? " is-out" : "")
          + (iso(day) === node.dataset.today ? " is-today" : "") + (i === 6 ? " is-sunday" : "");
        const number = document.createElement("span");
        number.className = "month__num";
        number.textContent = day.getUTCDate();
        cell.append(number);
        row.append(cell);
        day = new Date(day.getTime() + DAY);
      }
      rows.push(row);
    } while (day.getUTCMonth() === first.getUTCMonth());
    table.tBodies[0].replaceChildren(...rows);
    table.setAttribute("aria-busy", "true");
    return table;
  }

  // ----------------------------------------------------------- glissement
  let slide = null;

  // Pose les deux mois voisins de part et d'autre du mois affiché.
  function begin() {
    planning.hold();
    const node = slider();
    const track = node.querySelector(".month-slider__track");
    slide = { node, track, width: node.offsetWidth, x: 0, sides: {}, motion: null, step: 0 };
    node.style.height = node.offsetHeight + "px";
    node.classList.add("is-sliding");
    [-1, 1].forEach((step) => {
      const content = planning.kept(hrefOf(node, step));
      const side = document.createElement("div");
      side.className = "month-slider__side";
      side.style.left = step * 100 + "%";
      side.inert = true;
      side.append(content ? document.importNode(content.querySelector(".month"), true) : emptyMonth(node, step));
      slide.sides[step] = side;
    });
    track.append(slide.sides[-1], slide.sides[1]);
  }

  function moveTo(x) {
    slide.x = Math.max(-slide.width, Math.min(slide.width, x));
    slide.track.style.transform = `translate3d(${slide.x}px, 0, 0)`;
  }

  // Lâché : va au mois voisin (step -1 ou 1) ou revient (0), à la vitesse
  // du geste.
  function settle(step, speed) {
    const current = slide;
    const { node, track, sides } = current;
    const target = -step * current.width;
    const left = Math.abs(target - current.x);
    const duration = still.matches || !left ? 0 : Math.max(170, Math.min(320, left / Math.max(speed, 1.1)));
    const timing = { duration, easing: "cubic-bezier(.25, .8, .35, 1)", fill: "forwards" };
    current.step = step;
    if (step) {
      const label = monthLabel.format(firstOf(node, step));
      body.querySelector(".month-head h2").textContent = label.charAt(0).toUpperCase() + label.slice(1);
      // Demandé dès le départ de l'animation, s'il n'est pas déjà là.
      planning.read(hrefOf(node, step)).catch(() => {});
      node.animate([{ height: node.style.height }, { height: sides[step].offsetHeight + "px" }], timing);
    }
    current.motion = track.animate([
      { transform: `translate3d(${current.x}px, 0, 0)` },
      { transform: `translate3d(${target}px, 0, 0)` },
    ], timing);
    current.motion.onfinish = () => { if (slide === current) finish(); };
  }

  // Le mois d'arrivée prend la place de l'autre. Appelé aussi en cours
  // d'animation, par le geste suivant : on enchaîne les mois sans attendre.
  function finish() {
    const { node, track, sides, step, motion } = slide;
    slide = null;
    if (motion) motion.onfinish = null;
    if (!step) {
      track.getAnimations().forEach((a) => a.cancel());
      track.style.transform = "";
      sides[-1].remove();
      sides[1].remove();
      node.classList.remove("is-sliding");
      node.style.height = "";
      planning.resume();
      return;
    }
    const href = hrefOf(node, step);
    if (!planning.kept(href)) {
      // Pas encore lu : le mois vide reste affiché jusqu'à la réponse.
      const next = node.cloneNode(false);
      next.classList.remove("is-sliding");
      next.style.height = "";
      next.dataset.month = iso(firstOf(node, step)).slice(0, 7);
      const nextTrack = track.cloneNode(false);
      nextTrack.style.transform = "";
      nextTrack.append(sides[step].firstElementChild);
      next.append(nextTrack);
      node.replaceWith(next);
    }
    planning.go(href);
  }

  function slideTo(step) {
    if (slide) finish();
    begin();
    settle(step, 0);
  }

  // --------------------------------------------------------------- geste
  let touch = null;      // appui en cours : { id, x, y, moves, sliding }
  let slid = false;      // le clic qui suit un glissement ne compte pas

  body.addEventListener("pointerdown", (e) => {
    slid = false;
    if (!e.isPrimary) { release(null); return; }  // deux doigts : zoom
    if (e.button || !e.target.closest(".month-slider")) return;
    touch = { id: e.pointerId, x: e.clientX, y: e.clientY, moves: [], sliding: false };
  });

  window.addEventListener("pointermove", (e) => {
    if (!touch || e.pointerId !== touch.id) return;
    let dx = e.clientX - touch.x;
    const dy = e.clientY - touch.y;
    if (!touch.sliding) {
      if (Math.abs(dx) < START && Math.abs(dy) < START) return;
      if (Math.abs(dx) <= Math.abs(dy)) { touch = null; return; }  // vertical : la page
      if (slide) finish();
      begin();
      touch.sliding = slid = true;
      // Le mois part de sous le doigt, sans saut.
      touch.x = e.clientX;
      dx = 0;
      slide.node.setPointerCapture(e.pointerId);
    }
    touch.moves.push({ x: e.clientX, t: e.timeStamp });
    while (touch.moves.length > 2 && e.timeStamp - touch.moves[0].t > 90) touch.moves.shift();
    moveTo(dx);
  });

  // Fin du geste. `e` null : interrompu, on revient au mois affiché.
  function release(e) {
    const { sliding, moves } = touch || {};
    touch = null;
    if (!sliding || !slide || slide.motion) return;
    if (!e) { settle(0, 0); return; }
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
  window.addEventListener("pointerup", (e) => { if (touch && e.pointerId === touch.id) release(e); });
  window.addEventListener("pointercancel", (e) => { if (touch && e.pointerId === touch.id) release(null); });

  // Avant les écouteurs du clic sur une mission ou un jour.
  body.addEventListener("click", (e) => {
    if (slid && e.target.closest(".month-slider")) {
      e.preventDefault();
      e.stopPropagation();
    }
    slid = false;
  }, true);
  // Souris : glisser le mois, pas le lien d'une mission.
  body.addEventListener("dragstart", (e) => { if (e.target.closest(".month-slider")) e.preventDefault(); });

  body.addEventListener("click", (e) => {
    const arrow = e.target.closest(".month-head a[rel]");
    if (!arrow || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();  // planning_views.js n'a plus à suivre le lien
    slideTo(arrow.rel === "next" ? 1 : -1);
  });

  // ------------------------------------------------------ lire d'avance
  // L'un après l'autre, une fois la page affichée : ils ne retardent rien.
  let timer = null;
  function readAhead() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const node = slider();
      if (slide || !node || root.dataset.view !== "mois" || document.hidden) return;
      try {
        await planning.read(hrefOf(node, 1));
        if (node.isConnected) await planning.read(hrefOf(node, -1));
      } catch (e) { /* hors ligne : ils seront demandés au moment voulu */ }
    }, 350);
  }
  body.addEventListener("planning:placed", readAhead);
  root.addEventListener("click", (e) => { if (e.target.closest("[data-view-link=mois]")) readAhead(); });
  if (document.readyState === "complete") readAhead();
  else window.addEventListener("load", readAhead);
})();
