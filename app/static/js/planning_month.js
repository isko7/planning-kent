// Planning mensuel : une mission s'ouvre dans une sous-fenêtre (la fiche
// entière, vue ?embed=1, dans le panneau de floating_panel.js), sans quitter
// le mois. Un clic ailleurs dans un jour en donne la liste, en grand.
(function () {
  const month = document.getElementById("month");
  const dialog = document.getElementById("month-dialog");
  if (!month || !dialog) return;

  // ------------------------------------------------------- sous-fenêtre
  let float = null;
  let frame = null;
  let pages = 0;       // pages chargées depuis le clic sur la mission
  let backKey = null;  // bouton retour d'Android, Échap

  function ensureFloat() {
    if (float) return;
    frame = document.createElement("iframe");
    frame.className = "float-panel__frame";
    frame.title = "Fiche de la mission";
    float = KentFloat.create({
      name: "mission", label: "Mission", storageKey: "kent.missionFloat", onClose: closed,
    });
    float.body.appendChild(frame);
    // Le titre suit la fiche affichée : on peut passer, dans la
    // sous-fenêtre, d'une mission à une autre qui lui est liée.
    frame.addEventListener("load", () => {
      const title = frame.contentDocument && frame.contentDocument.title;
      if (!title) return;  // about:blank
      pages += 1;
      float.open({ title: title.split(" — Transports KENT")[0], href: frame.contentWindow.location.pathname });
    });
  }

  // location.replace, pas frame.src : le bouton retour du navigateur
  // remonterait sinon les fiches ouvertes une à une avant de quitter la page.
  function show(link) {
    ensureFloat();
    refreshIfChanged();
    float.open({ title: link.textContent.trim(), href: link.href });
    frame.contentWindow.location.replace(new URL(link.dataset.embed, window.location.href));
    if ("CloseWatcher" in window && !backKey) {
      backKey = new CloseWatcher();
      backKey.onclose = () => { backKey = null; float.close(); };
    }
  }

  function closed() {
    if (backKey) { const watcher = backKey; backKey = null; watcher.destroy(); }
    frame.contentWindow.location.replace("about:blank");
    refreshIfChanged();
  }

  // Plus d'une page affichée : la fiche a pu être modifiée (chauffeur changé,
  // donc la couleur…). Le mois est relu, sans recharger la page.
  async function refreshIfChanged() {
    const changed = pages > 1;
    pages = 0;
    if (!changed) return;
    try {
      const resp = await fetch(window.location.href);
      if (!resp.ok) return;
      const page = new DOMParser().parseFromString(await resp.text(), "text/html");
      const fresh = page.getElementById("month");
      if (fresh) month.innerHTML = fresh.innerHTML;
    } catch (e) { /* hors ligne : le mois affiché reste */ }
  }

  // ---------------------------------------------------- liste d'un jour
  function showDay(day) {
    const missions = day.querySelectorAll(".month__mission");
    if (!missions.length) return;
    dialog.querySelector("h2").textContent = day.dataset.day;
    dialog.querySelector(".month-dialog__list").replaceChildren(
      ...Array.from(missions, (m) => m.cloneNode(true)));
    dialog.showModal();
  }

  function onClick(e) {
    const link = e.target.closest(".month__mission");
    if (link) {
      // Ctrl, Maj, Cmd + clic : nouvel onglet, comme tout lien.
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      if (dialog.open) dialog.close();
      show(link);
      return;
    }
    if (e.target === dialog) { dialog.close(); return; }  // fond grisé
    const day = e.target.closest(".month__day");
    if (day) showDay(day);
  }
  month.addEventListener("click", onClick);
  dialog.addEventListener("click", onClick);
})();
