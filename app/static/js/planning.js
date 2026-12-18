// Vue Planning : positionnement des missions dans la grille hebdomadaire
// (desktop). La vue agenda (mobile) est entièrement rendue côté serveur,
// donc fonctionne même si ce script échoue à charger.
(function () {
  var HOUR_HEIGHT = 48; // px par heure, doit rester en phase avec le CSS
  // Largeur minimale d'une mission dans la grille : les jours où des
  // missions se chevauchent s'élargissent d'autant (la grille défile alors
  // de côté) plutôt que d'écraser chaque bloc en une colonne illisible.
  var MIN_EVENT_WIDTH = 112;

  function toMinutes(hhmm) {
    var parts = hhmm.split(":");
    return parseInt(parts[0], 10) * 60 + parseInt(parts[1], 10);
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function fmtTime(hhmm) {
    return hhmm.replace(":", "h");
  }

  // L'amplitude est rendue à part de la plage horaire : dans un bloc étroit,
  // les deux collées formaient un pavé illisible.
  function timeLabel(ev) {
    if (ev.continued_from_previous_day) {
      // 2e jour d'une mission de nuit : elle a commencé la veille.
      return "veille " + fmtTime(ev.start_time) + " → " + fmtTime(ev.end_time);
    }
    if (ev.continues_next_day) {
      return fmtTime(ev.start_time) + " → " + fmtTime(ev.end_time) + " (+1j)";
    }
    return fmtTime(ev.start_time) + "–" + fmtTime(ev.end_time);
  }

  // Empile les missions qui se chevauchent en colonnes côte à côte (façon
  // Google Calendar) : composantes connexes par intervalle, puis
  // coloration gloutonne des colonnes à l'intérieur de chaque composante.
  //
  // Un bloc montre tout ce qu'il a à dire : s'il lui faut plus de hauteur
  // que sa durée, il grandit, et `_fit` (fin, en minutes, de la place qu'il
  // occupe vraiment) entre dans le calcul — un bloc agrandi pousse ses
  // voisins sur une autre colonne au lieu de les recouvrir.
  function layoutDay(dayEvents) {
    // span_start_min / span_end_min = la portion de la mission qui tombe
    // dans CE jour-là (le serveur a déjà découpé les missions de nuit).
    dayEvents.forEach(function (ev) {
      ev._start = ev.span_start_min;
      ev._end = Math.max(ev.span_end_min, ev._start + 15, ev._fit || 0);
    });
    dayEvents.sort(function (a, b) { return a._start - b._start; });

    var clusters = [];
    dayEvents.forEach(function (ev) {
      var cluster = clusters[clusters.length - 1];
      if (cluster && ev._start < cluster.end) {
        cluster.events.push(ev);
        cluster.end = Math.max(cluster.end, ev._end);
      } else {
        clusters.push({ events: [ev], end: ev._end });
      }
    });

    clusters.forEach(function (cluster) {
      var colEnds = [];
      cluster.events.forEach(function (ev) {
        var col = 0;
        while (col < colEnds.length && colEnds[col] > ev._start) col++;
        colEnds[col] = ev._end;
        ev._col = col;
      });
      cluster.events.forEach(function (ev) { ev._cols = colEnds.length; });
    });
  }

  // Les deux lignes ajoutées à chaque mission : le vol (« 🛬 AF 1234 -
  // 14h30 », l'icône du sens) et l'heure de prise en charge et de dépose
  // (« 13h00 - 18h30 », sans les mots), chacune seulement si la mission la
  // renseigne.
  function extraLines(ev, className) {
    return (ev.flight ? '<span class="' + className + '">' + escapeHtml((ev.flight_icon || "✈") + " " + ev.flight) + "</span>" : "")
      + (ev.pickup_dropoff ? '<span class="' + className + '">' + escapeHtml(ev.pickup_dropoff) + "</span>" : "");
  }

  // Infobulle d'un bloc : tout ce qu'il dit, même quand sa hauteur le coupe.
  function tooltip(ev) {
    return [ev.title, ev.driver_label, ev.vehicle, ev.flight_text, ev.pickup_dropoff_text]
      .filter(Boolean).join(" — ");
  }

  // Œil d'aperçu du PDF, posé sur chaque bloc : pdf_viewer.js l'intercepte
  // (délégation sur le document) et l'ouvre dans le panneau flottant.
  function eyeLink(ev) {
    return '<a class="planning-eye" href="' + escapeHtml(ev.pdf_url) + '" target="_blank"'
      + ' rel="noopener" data-pdf-preview data-pdf-title="Aperçu PDF — ' + escapeHtml(ev.title) + '"'
      + ' title="Aperçu du PDF" aria-label="Aperçu du PDF de ' + escapeHtml(ev.title) + '">'
      + '<svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true" fill="none"'
      + ' stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
      + '<path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/>'
      + "</svg></a>";
  }

  function renderGrid() {
    var dataEl = document.getElementById("planning-events");
    var gridEl = document.getElementById("planning-grid");
    if (!dataEl || !gridEl) return;

    var events;
    try {
      events = JSON.parse(dataEl.textContent || "[]");
    } catch (e) {
      return;
    }

    var timed = {}, allDay = [];
    events.forEach(function (ev) {
      if (ev.all_day) { allDay.push(ev); return; }
      (timed[ev.date] = timed[ev.date] || []).push(ev);
    });
    gridDays = [];
    document.querySelectorAll(".planning-grid__daycol").forEach(function (col, index) {
      var date = col.getAttribute("data-date");
      var day = { col: col, index: index, events: timed[date] || [] };
      gridDays.push(day);
      day.events.forEach(function (ev) {
        var a = document.createElement("div");
        a.className = "planning-event"
          + (ev.continues_next_day ? " planning-event--continues" : "")
          + (ev.continued_from_previous_day ? " planning-event--continued" : "");
        a.title = tooltip(ev);
        a.style.background = ev.color;
        ev._el = a;
        a.innerHTML =
          '<a class="planning-event__open" href="' + escapeHtml(ev.url) + '">' +
          '<span class="planning-event__time">' + escapeHtml(timeLabel(ev)) + "</span>" +
          (ev.amplitude
            ? '<span class="planning-event__amplitude">(' + escapeHtml(ev.amplitude) + ")</span>"
            : "") +
          '<span class="planning-event__title">' + escapeHtml(ev.title) + "</span>" +
          '<span class="planning-event__meta">' + escapeHtml(ev.driver_label) + "</span>" +
          (ev.vehicle ? '<span class="planning-event__vehicle">' + escapeHtml(ev.vehicle) + "</span>" : "") +
          extraLines(ev, "planning-event__line") +
          "</a>" + eyeLink(ev);
        col.appendChild(a);
      });
    });
    layoutGrid();

    var anyAllDay = false;
    allDay.forEach(function (ev) {
      var slot = document.querySelector('.planning-grid__allday-slot[data-date="' + ev.date + '"]');
      if (!slot) return;
      anyAllDay = true;
      var a = document.createElement("div");
      a.className = "planning-allday-chip";
      a.style.background = ev.color;
      a.title = tooltip(ev);
      a.innerHTML = '<a class="planning-event__open" href="' + escapeHtml(ev.url) + '">'
        + escapeHtml(ev.title) + "</a>" + eyeLink(ev);
      slot.appendChild(a);
    });
    if (!anyAllDay) {
      var row = document.getElementById("planning-grid-allday");
      if (row) row.style.display = "none";
    }

    // Ligne "maintenant" sur la colonne du jour courant.
    var today = gridEl.getAttribute("data-today");
    var todayCol = document.querySelector('.planning-grid__daycol[data-date="' + today + '"]');
    if (todayCol) {
      var now = new Date();
      var line = document.createElement("div");
      line.className = "planning-now-line";
      line.style.top = ((now.getHours() * 60 + now.getMinutes()) / 60 * HOUR_HEIGHT) + "px";
      todayCol.appendChild(line);
    }

    // La grille n'a plus d'ascenseur propre (c'est la page qui défile) :
    // rien à repositionner au chargement, et surtout pas la page elle-même,
    // qui escamoterait l'en-tête et les filtres.
  }

  // ------------------------------------------- placement dans la grille
  var gridDays = [];

  function gridVisible() {
    var grid = document.getElementById("planning-grid");
    return !!grid && grid.getClientRects().length > 0;
  }

  function columnsFrozen() {
    var grid = document.getElementById("planning-grid");
    return !!grid && grid.classList.contains("is-frozen");
  }

  // Largeur de chaque jour : au moins MIN_EVENT_WIDTH par mission qui se
  // chevauche (un jour calme, une seule), le reste de la place partagé
  // également. Les trois rangées
  // (jours, journée entière, heures) reçoivent la même largeur. Une
  // largeur réglée à la main (poignée) n'est pas touchée.
  function sizeDayColumns() {
    if (columnsFrozen()) return;
    gridDays.forEach(function (day) {
      var cols = day.events.reduce(function (n, ev) { return Math.max(n, ev._cols || 1); }, 1);
      columnCells(day.index).forEach(function (cell) {
        cell.style.flex = "1 0 " + (cols * MIN_EVENT_WIDTH) + "px";
      });
    });
  }

  function placeDay(day) {
    day.events.forEach(function (ev) {
      var a = ev._el;
      var widthPct = 100 / ev._cols;
      a.style.top = (ev._start / 60) * HOUR_HEIGHT + "px";
      // Au moins la durée de la mission ; plus si son contenu le demande.
      a.style.height = "auto";
      a.style.minHeight = Math.max(18, ((ev.span_end_min - ev._start) / 60) * HOUR_HEIGHT) + "px";
      a.style.left = (ev._col * widthPct) + "%";
      a.style.width = "calc(" + widthPct + "% - 3px)";
    });
  }

  // Place toutes les missions : colonnes selon les horaires, puis selon la
  // hauteur réelle des blocs, jusqu'à ce que plus rien ne bouge (deux ou
  // trois passes suffisent). Grille masquée (vue agenda) : placement selon
  // les horaires seulement, repris quand elle s'affiche.
  function layoutGrid() {
    var measurable = gridVisible();
    gridDays.forEach(function (day) { day.events.forEach(function (ev) { ev._fit = 0; }); });
    for (var pass = 0; pass < 4; pass++) {
      gridDays.forEach(function (day) { layoutDay(day.events); });
      sizeDayColumns();
      gridDays.forEach(placeDay);
      if (!measurable) break;
      var moved = false;
      gridDays.forEach(function (day) {
        day.events.forEach(function (ev) {
          var fit = ev._start + (ev._el.offsetHeight + 3) / HOUR_HEIGHT * 60;
          if (Math.abs(fit - (ev._fit || 0)) > 1) moved = true;
          ev._fit = fit;
        });
      });
      if (!moved) break;
    }
    // Un bloc agrandi en fin de journée allonge la grille plutôt que d'être
    // coupé par le bas.
    var bottom = 24 * HOUR_HEIGHT;
    if (measurable) {
      gridDays.forEach(function (day) {
        day.events.forEach(function (ev) { bottom = Math.max(bottom, ev._el.offsetTop + ev._el.offsetHeight + 4); });
      });
    }
    gridDays.forEach(function (day) { day.col.style.height = bottom + "px"; });
  }

  function copyText(text, button) {
    var done = function () {
      var old = button.textContent;
      button.textContent = "Copié ✓";
      setTimeout(function () { button.textContent = old; }, 1500);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () { fallbackCopy(text, done); });
    } else {
      fallbackCopy(text, done);
    }
  }

  function fallbackCopy(text, done) {
    var ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); done(); } catch (e) { /* rien */ }
    document.body.removeChild(ta);
  }

  function initSharePanel() {
    var select = document.getElementById("share-driver-select");
    var input = document.getElementById("share-link-input");
    var copyBtn = document.getElementById("share-copy-btn");
    if (!select || !input) return;
    var row = input.closest("[data-feed-base]");
    var base = row ? row.getAttribute("data-feed-base") : input.value;
    var googleBase = row ? row.getAttribute("data-google-base") || "" : "";
    var google = document.getElementById("share-google-link");
    var webcal = document.getElementById("share-webcal-link");
    var ics = document.getElementById("share-ics-link");

    // Un chauffeur choisi : le lien et les trois boutons portent tous le
    // même flux, filtré sur lui.
    select.addEventListener("change", function () {
      var url = base + (select.value ? "&driver_id=" + encodeURIComponent(select.value) : "");
      input.value = url;
      if (google) google.href = googleBase + encodeURIComponent(url);
      if (webcal) webcal.href = url.replace(/^https?:\/\//, "webcal://");
      if (ics) ics.href = url;
    });

    if (copyBtn) {
      copyBtn.addEventListener("click", function () {
        input.select();
        copyText(input.value, copyBtn);
      });
    }
  }

  // Téléphone : bascule entre l'agenda (liste par jour, vue par défaut) et
  // la grille hebdomadaire. Les deux vues sont déjà dans la page — seul le
  // CSS change — et le choix est mémorisé d'un écran à l'autre.
  var VIEW_KEY = "kent.planning.view";

  // Deux vues, partout : la grille hebdomadaire et l'agenda (liste par
  // jour). Sans choix mémorisé, le CSS décide selon la largeur — grille sur
  // ordinateur, agenda sur téléphone. Le bouton fixe le choix, qui vaut
  // alors pour les deux tailles d'écran.
  function initViewToggle() {
    var btn = document.getElementById("planning-view-toggle");
    if (!btn) return;
    var label = btn.querySelector("[data-view-label]") || btn;
    var wide = window.matchMedia("(min-width: 900px)");

    function current() {
      if (document.body.classList.contains("planning-view-grid")) return "grid";
      if (document.body.classList.contains("planning-view-agenda")) return "agenda";
      return wide.matches ? "grid" : "agenda";  // défaut du CSS
    }
    function apply(view) {
      document.body.classList.toggle("planning-view-grid", view === "grid");
      document.body.classList.toggle("planning-view-agenda", view === "agenda");
      btn.setAttribute("aria-pressed", view === "grid" ? "true" : "false");
      if (view === "grid") layoutGrid();
      // Le bouton annonce la vue vers laquelle il bascule.
      label.textContent = view === "grid" ? "📋 Vue agenda" : "📅 Vue calendrier";
    }
    function remember(view) {
      try {
        localStorage.setItem(VIEW_KEY, view);
      } catch (e) { /* tant pis, le choix ne survivra pas à la page */ }
    }
    var saved = null;
    try {
      saved = localStorage.getItem(VIEW_KEY);
    } catch (e) { /* rien de mémorisé */ }

    apply(saved === "grid" || saved === "agenda" ? saved : current());
    btn.addEventListener("click", function () {
      var view = current() === "grid" ? "agenda" : "grid";
      apply(view);
      remember(view);
      // Grille affichée après coup : on la cale sur le jour courant plutôt
      // que sur le lundi.
      if (view === "grid") scrollToToday();
    });
    if (current() === "grid") scrollToToday();
  }

  // ------------------------------------------- largeur des colonnes
  // Chaque en-tête de jour porte une poignée : on tire pour élargir ou
  // rétrécir sa colonne. Les trois rangées de la grille (jours, journée
  // entière, heures) ont la même structure — la colonne n° i est le
  // (i+1)ᵉ enfant de chacune, la gouttière occupant la première place.
  // Rien n'est mémorisé : un rechargement ou un changement de semaine
  // rend leurs largeurs égales. Double-clic sur une poignée : idem.
  var MIN_COL = 48, MAX_COL = 900;

  function columnCells(index) {
    return Array.prototype.map.call(
      document.querySelectorAll(".planning-grid__row"),
      function (row) { return row.children[index + 1]; }
    ).filter(Boolean);
  }

  // Au premier ajustement, toutes les colonnes passent de « flex: 1 » à
  // leur largeur du moment : sans cela, élargir l'une rétrécirait les
  // autres au lieu d'allonger la grille.
  function freezeColumns(count) {
    var grid = document.getElementById("planning-grid");
    if (grid) grid.classList.add("is-frozen");
    for (var i = 0; i < count; i++) {
      var cells = columnCells(i);
      if (!cells.length) continue;
      var width = cells[0].getBoundingClientRect().width;
      cells.forEach(function (cell) { cell.style.flex = "0 0 " + Math.round(width) + "px"; });
    }
  }

  function resetColumns() {
    var grid = document.getElementById("planning-grid");
    if (grid) grid.classList.remove("is-frozen");
    document.querySelectorAll(".planning-grid__row").forEach(function (row) {
      Array.prototype.slice.call(row.children, 1).forEach(function (cell) { cell.style.flex = ""; });
    });
    layoutGrid();
  }

  function initColumnResize() {
    var grid = document.getElementById("planning-grid");
    if (!grid) return;
    var headers = grid.querySelectorAll(".planning-grid__daycol-header");

    headers.forEach(function (header, index) {
      var handle = document.createElement("div");
      handle.className = "planning-grid__resize";
      handle.title = "Tirer pour élargir ou rétrécir ce jour (double-clic : largeurs égales)";
      handle.setAttribute("aria-hidden", "true");
      header.appendChild(handle);

      handle.addEventListener("dblclick", resetColumns);
      handle.addEventListener("pointerdown", function (e) {
        e.preventDefault();
        var cells = columnCells(index);
        if (!cells.length) return;
        freezeColumns(headers.length);
        var startX = e.clientX;
        var startWidth = cells[0].getBoundingClientRect().width;
        grid.classList.add("is-resizing");
        handle.setPointerCapture(e.pointerId);

        function onMove(move) {
          var width = Math.min(MAX_COL, Math.max(MIN_COL, startWidth + (move.clientX - startX)));
          cells.forEach(function (cell) { cell.style.flex = "0 0 " + Math.round(width) + "px"; });
        }
        function onEnd() {
          handle.removeEventListener("pointermove", onMove);
          handle.removeEventListener("pointerup", onEnd);
          handle.removeEventListener("pointercancel", onEnd);
          grid.classList.remove("is-resizing");
          layoutGrid();  // la hauteur des blocs suit leur nouvelle largeur
        }
        handle.addEventListener("pointermove", onMove);
        handle.addEventListener("pointerup", onEnd);
        handle.addEventListener("pointercancel", onEnd);
      });
    });
  }

  // Cale le défilement horizontal de la grille sur le jour courant.
  function scrollToToday() {
    var grid = document.getElementById("planning-grid");
    if (!grid) return;
    var today = grid.getAttribute("data-today");
    var col = grid.querySelector('.planning-grid__daycol[data-date="' + today + '"]');
    if (col) grid.scrollLeft = Math.max(0, col.offsetLeft - 60);
  }

  // Téléphone : « Options du planning » ouvre ou ferme le volet des boutons
  // (vue, Planning v2, partage). Fermé à chaque chargement de page.
  function initActionsToggle() {
    var btn = document.getElementById("planning-actions-toggle");
    var panel = document.getElementById("planning-actions");
    if (!btn || !panel) return;
    btn.addEventListener("click", function () {
      var open = !panel.classList.contains("is-open");
      panel.classList.toggle("is-open", open);
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  renderGrid();
  initActionsToggle();
  initColumnResize();
  // Largeur de fenêtre changée (rotation du téléphone…) : les blocs n'ont
  // plus la même hauteur.
  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(layoutGrid, 150);
  });
  initSharePanel();
  initViewToggle();
})();
