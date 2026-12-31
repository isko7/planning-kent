// Planning : une page, quatre vues (Mensuel, Hebdo, Hebdo V2, Agenda). Elles
// sont toutes dans la page ; le sélecteur montre l'une ou l'autre, sans rien
// demander au serveur. Changer de date ou de filtre remplace le calendrier
// sur place. L'adresse suit : recharger la page, y revenir depuis une
// mission ou l'envoyer à quelqu'un redonne la même vue à la même date.
//
// Tout part de vrais liens et formulaires (data-view-link, data-nav) : si le
// serveur ne répond pas comme prévu — session expirée, hors ligne — on les
// suit simplement.
(function () {
  const root = document.getElementById("planning");
  const body = document.getElementById("planning-body");
  if (!root || !body) return;
  const grid = window.KentPlanningGrid;
  const links = root.querySelectorAll("[data-view-link]");
  // L'accueil du site (« / ») rend le planning sur place, sans redirection :
  // l'adresse redevient celle du planning.
  if (window.location.pathname === "/") window.history.replaceState(null, "", new URL(links[0].href).pathname);

  function withView(href, view) {
    const url = new URL(href, window.location.href);
    url.searchParams.set("vue", view);
    url.searchParams.delete("jour");  // ne sert qu'à l'arrivée (planning_month.js)
    return url.href;
  }

  function show(view) {
    root.dataset.view = view;
    links.forEach((link) => {
      // Même date, même filtre que l'adresse affichée.
      link.href = withView(window.location.href, link.dataset.viewLink);
      if (link.dataset.viewLink === view) link.setAttribute("aria-current", "true");
      else link.removeAttribute("aria-current");
    });
    // Les flèches et les filtres restent sur la vue choisie.
    body.querySelectorAll("a[data-nav]").forEach((a) => { a.href = withView(a.href, view); });
    body.querySelectorAll("form[data-nav] [name=vue]").forEach((input) => { input.value = view; });
    if (view === "semaine") grid.show();
    if (view === "v2") scrollTimeline();
  }

  // Hebdo V2 plus large que l'écran (téléphone) : elle s'ouvre une heure
  // avant la première mission de la semaine, pas sur minuit.
  function scrollTimeline(scroller = body.querySelector(".pv2-scroll")) {
    const track = scroller.querySelector(".pv2__track");
    if (scroller.dataset.placed) return;
    scroller.dataset.placed = "1";
    const minute = Math.max(0, Number(scroller.dataset.firstMinute || 0) - 60);
    scroller.scrollLeft = track.getBoundingClientRect().width * minute / 1440;
  }

  // -------------------------------------------------------- pages lues
  // Le calendrier d'une date et d'un filtre (le contenu de #planning-body),
  // gardé le temps de la visite : revenir à un mois déjà lu, ou lu d'avance
  // (planning_swipe.js), est immédiat. Passé FRESH, il s'affiche quand même,
  // et il est relu aussitôt.
  const FRESH = 60 * 1000;
  const KEPT = 9;
  const pages = new Map();  // clé -> { content, at, reading }

  function keyOf(href) {
    const query = new URL(href, window.location.href).searchParams;
    // Sans date : aujourd'hui, selon le serveur.
    return (query.get("date") || body.querySelector("[data-today]").dataset.today)
      + " " + (query.get("driver_id") || "");
  }

  function keep(key, page) {
    pages.delete(key);
    pages.set(key, page);
    if (pages.size > KEPT) pages.delete(pages.keys().next().value);
  }

  // Le calendrier de cette adresse, du serveur s'il n'a pas été lu à
  // l'instant (toujours du serveur si `fresh`).
  function read(href, { fresh = false } = {}) {
    const key = keyOf(href);
    const page = pages.get(key) || { content: null, at: 0, reading: null };
    if (!fresh && page.reading) return page.reading;
    if (!fresh && page.content && Date.now() - page.at < FRESH) return Promise.resolve(page.content);
    const reading = fetch(href).then(async (resp) => {
      const doc = new DOMParser().parseFromString(await resp.text(), "text/html");
      const content = doc.getElementById("planning-body");
      if (!resp.ok || !content) throw new Error("réponse sans planning");
      if (page.reading === reading) Object.assign(page, { content, at: Date.now() });
      return content;
    }).finally(() => { if (page.reading === reading) page.reading = null; });
    page.reading = reading;
    keep(key, page);
    return reading;
  }

  // -------------------------------------------- changer de date, filtrer
  // Hebdo et Hebdo V2 défilent de côté quand la place manque : la semaine
  // affichée et l'endroit où on l'a laissée.
  function sideways() {
    const box = Array.from(body.querySelectorAll(".planning-grid, .pv2-scroll")).find((el) => el.getClientRects().length);
    return box && { box, week: box.closest(".cal-slider").dataset.week, left: box.scrollLeft };
  }

  // `still` : on n'a pas demandé à bouger (relecture, semaine arrivée en
  // glissant) ; la même semaine reste au même endroit.
  function place(content, view, still = false) {
    // La flèche qu'on vient d'activer au clavier garde la main.
    const used = body.contains(document.activeElement) && document.activeElement.rel;
    const before = still && sideways();
    // Une copie : l'original resservira.
    body.replaceChildren(...document.importNode(content, true).childNodes);
    grid.render();
    show(view);
    const after = before && sideways();
    if (after && after.week === before.week && after.box.classList[0] === before.box.classList[0]) {
      after.box.scrollLeft = before.left;
    }
    if (used) {
      const again = Array.from(body.querySelectorAll(`a[rel="${used}"]`)).find((a) => a.getClientRects().length);
      if (again) again.focus({ preventScroll: true });
    }
    body.dispatchEvent(new CustomEvent("planning:placed"));
  }

  let loading = null;  // lecture dont on attend l'affichage

  // `quiet` : relecture en arrière-plan, le calendrier affiché reste net.
  // `still` : voir place().
  async function load(href, options = {}) {
    const { push = false, quiet = false, still = quiet, fresh = true, view = null,
            orElse = () => { window.location.href = href; } } = options;
    const mine = loading = { href, options };
    if (quiet) body.removeAttribute("aria-busy");
    else body.setAttribute("aria-busy", "true");
    try {
      const content = await read(href, { fresh });
      if (loading !== mine) return;
      // La vue affichée à l'arrivée de la réponse : on a pu en changer
      // entre-temps.
      const shown = view || root.dataset.view;
      if (push) window.history.pushState(null, "", withView(href, shown));
      place(content, shown, still);
    } catch (e) {
      if (loading === mine) orElse();
    } finally {
      if (loading === mine) {
        loading = null;
        body.removeAttribute("aria-busy");
      }
    }
  }

  // Affiche tout de suite un calendrier déjà lu, et le relit s'il date un
  // peu ; sinon va le chercher.
  function go(href, { view = root.dataset.view, still = false } = {}) {
    const page = pages.get(keyOf(href));
    if (!page || !page.content) return load(href, { view, still, fresh: false, quiet: true });
    loading = null;
    body.removeAttribute("aria-busy");
    place(page.content, view, still);
    if (Date.now() - page.at < FRESH) return Promise.resolve();
    return load(href, { quiet: true, orElse() {} });
  }

  root.addEventListener("click", (e) => {
    const link = e.target.closest("a[data-view-link], a[data-nav]");
    // Ctrl, Maj, Cmd + clic : nouvel onglet, comme tout lien.
    if (e.defaultPrevented || !link || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    if (link.dataset.viewLink) {
      window.history.replaceState(null, "", link.href);
      show(link.dataset.viewLink);
      return;
    }
    load(link.href, { push: true });
    // Flèches du bas (téléphone) : la nouvelle semaine se lit du début.
    if (link.closest(".week-nav-row--bottom")) window.scrollTo(0, 0);
  });

  root.addEventListener("submit", (e) => {
    const form = e.target.closest("form[data-nav]");
    if (!form) return;
    e.preventDefault();
    const url = new URL(form.action);
    new FormData(form).forEach((value, name) => { if (value) url.searchParams.set(name, value); });
    load(url.href, { push: true });
  });
  // Le filtre du mois n'a pas de bouton : le choix suffit.
  root.addEventListener("change", (e) => {
    if (e.target.matches("select[data-autosubmit]")) {
      e.target.form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    }
  });
  // Retour ou avance du navigateur : la vue est celle de l'adresse.
  const firstView = root.dataset.view;
  window.addEventListener("popstate", () => {
    go(window.location.href, { view: new URLSearchParams(window.location.search).get("vue") || firstView });
  });

  // Le calendrier d'arrivée, avant que les scripts n'y touchent.
  keep(keyOf(window.location.href), { content: body.cloneNode(true), at: Date.now(), reading: null });
  grid.render();
  show(root.dataset.view);

  let held = null;
  window.KentPlanning = {
    // Relit les missions affichées (l'une vient d'être modifiée). Hors
    // ligne, le calendrier reste tel quel.
    refresh() {
      pages.clear();
      return load(window.location.href, { still: true, orElse() {} });
    },
    read,
    // Le calendrier déjà lu pour cette adresse, ou null.
    kept(href) { const page = pages.get(keyOf(href)); return page ? page.content : null; },
    // Va à cette adresse (historique compris), au bout d'un glissement : la
    // semaine arrivée ne bouge plus.
    go(href) {
      held = null;
      window.history.pushState(null, "", href);
      return go(href, { still: true });
    },
    // Ouvre une frise Hebdo V2 sur sa première mission.
    scrollTimeline,
    // Pendant un glissement, rien ne remplace le calendrier : ce qui allait
    // s'afficher attend resume().
    hold() { held = held || loading; loading = null; },
    resume() { const wait = held; held = null; if (wait) load(wait.href, { ...wait.options, fresh: false }); },
  };
})();
