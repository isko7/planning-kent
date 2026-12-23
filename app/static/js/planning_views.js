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

  function withView(href, view) {
    const url = new URL(href, window.location.href);
    url.searchParams.set("vue", view);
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
  function scrollTimeline() {
    const scroller = document.getElementById("pv2-scroll");
    const track = scroller && scroller.querySelector(".pv2__track");
    if (!track || scroller.dataset.placed) return;
    scroller.dataset.placed = "1";
    const minute = Math.max(0, Number(scroller.dataset.firstMinute || 0) - 60);
    scroller.scrollLeft = track.getBoundingClientRect().width * minute / 1440;
  }

  // ------------------------------------------------- changer de date, filtrer
  let request = null;

  // `back` : retour ou avance du navigateur, la vue est celle de l'adresse.
  // Sinon c'est celle affichée à l'arrivée de la réponse — on a pu en
  // changer entre-temps.
  async function load(href, { push = false, back = false, orElse = () => { window.location.href = href; } } = {}) {
    if (request) request.abort();
    const mine = request = new AbortController();
    body.setAttribute("aria-busy", "true");
    try {
      const resp = await fetch(href, { signal: mine.signal });
      const page = new DOMParser().parseFromString(await resp.text(), "text/html");
      const fresh = page.getElementById("planning-body");
      if (!resp.ok || !fresh) throw new Error("réponse sans planning");
      // La flèche qu'on vient d'activer au clavier garde la main.
      const used = body.contains(document.activeElement) && document.activeElement.rel;
      body.replaceChildren(...fresh.childNodes);
      const view = back ? page.getElementById("planning").dataset.view : root.dataset.view;
      if (push) window.history.pushState(null, "", withView(href, view));
      grid.render();
      show(view);
      if (used) {
        const again = Array.from(body.querySelectorAll(`a[rel="${used}"]`)).find((a) => a.getClientRects().length);
        if (again) again.focus({ preventScroll: true });
      }
    } catch (e) {
      if (!mine.signal.aborted) orElse();
    } finally {
      if (request === mine) {
        request = null;
        body.removeAttribute("aria-busy");
      }
    }
  }

  root.addEventListener("click", (e) => {
    const link = e.target.closest("a[data-view-link], a[data-nav]");
    // Ctrl, Maj, Cmd + clic : nouvel onglet, comme tout lien.
    if (!link || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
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
  window.addEventListener("popstate", () => load(window.location.href, { back: true }));

  grid.render();
  show(root.dataset.view);

  window.KentPlanning = {
    // Relit les missions affichées (l'une vient d'être modifiée). Hors
    // ligne, le calendrier reste tel quel.
    refresh() { return load(window.location.href, { orElse() {} }); },
  };
})();
