// Vue Hebdo du planning : positionnement des missions dans la grille
// horaire. Les autres vues sont entièrement rendues côté serveur.
// planning_views.js s'en sert par window.KentPlanningGrid : render() après
// chaque changement de date, show() quand la grille s'affiche ;
// planning_swipe.js, par side(), pour la semaine voisine qui glisse à côté.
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

  // Pose les missions (`events`) dans une grille encore vide (`gridEl`), et
  // renvoie { el, days } : un élément de `days` par jour, sa colonne et ses
  // missions. layoutGrid() les place ensuite.
  function renderGrid(gridEl, events) {
    var timed = {}, allDay = [];
    events.forEach(function (ev) {
      if (ev.all_day) { allDay.push(ev); return; }
      (timed[ev.date] = timed[ev.date] || []).push(ev);
    });
    var grid = { el: gridEl, days: [] };
    gridEl.querySelectorAll(".planning-grid__daycol").forEach(function (col, index) {
      var date = col.getAttribute("data-date");
      var day = { col: col, index: index, events: timed[date] || [] };
      grid.days.push(day);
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

    var anyAllDay = false;
    allDay.forEach(function (ev) {
      var slot = gridEl.querySelector('.planning-grid__allday-slot[data-date="' + ev.date + '"]');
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
    if (!anyAllDay) gridEl.querySelector(".planning-grid__allday").style.display = "none";

    // Ligne "maintenant" sur la colonne du jour courant.
    var todayCol = gridEl.querySelector(".planning-grid__daycol.is-today");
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
    return grid;
  }

  // ------------------------------------------- placement dans la grille
  // Largeur de chaque jour : au moins MIN_EVENT_WIDTH par mission qui se
  // chevauche (un jour calme, une seule), le reste de la place partagé
  // également. Les trois rangées
  // (jours, journée entière, heures) reçoivent la même largeur. Une
  // largeur réglée à la main (poignée) n'est pas touchée.
  function sizeDayColumns(grid) {
    if (grid.el.classList.contains("is-frozen")) return;
    grid.days.forEach(function (day) {
      var cols = day.events.reduce(function (n, ev) { return Math.max(n, ev._cols || 1); }, 1);
      columnCells(grid, day.index).forEach(function (cell) {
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
  // trois passes suffisent). Grille masquée (autre vue) : placement selon
  // les horaires seulement, repris quand elle s'affiche.
  function layoutGrid(grid) {
    var measurable = grid.el.getClientRects().length > 0;
    grid.days.forEach(function (day) { day.events.forEach(function (ev) { ev._fit = 0; }); });
    for (var pass = 0; pass < 4; pass++) {
      grid.days.forEach(function (day) { layoutDay(day.events); });
      sizeDayColumns(grid);
      grid.days.forEach(placeDay);
      if (!measurable) break;
      var moved = false;
      grid.days.forEach(function (day) {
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
      grid.days.forEach(function (day) {
        day.events.forEach(function (ev) { bottom = Math.max(bottom, ev._el.offsetTop + ev._el.offsetHeight + 4); });
      });
    }
    grid.days.forEach(function (day) { day.col.style.height = bottom + "px"; });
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

  // ------------------------------------------- largeur des colonnes
  // Chaque en-tête de jour porte une poignée : on tire pour élargir ou
  // rétrécir sa colonne. Les trois rangées de la grille (jours, journée
  // entière, heures) ont la même structure — la colonne n° i est le
  // (i+1)ᵉ enfant de chacune, la gouttière occupant la première place.
  // Rien n'est mémorisé : un rechargement ou un changement de semaine
  // rend leurs largeurs égales. Double-clic sur une poignée : idem.
  var MIN_COL = 48, MAX_COL = 900;

  function columnCells(grid, index) {
    return Array.prototype.map.call(
      grid.el.querySelectorAll(".planning-grid__row"),
      function (row) { return row.children[index + 1]; }
    ).filter(Boolean);
  }

  // Au premier ajustement, toutes les colonnes passent de « flex: 1 » à
  // leur largeur du moment : sans cela, élargir l'une rétrécirait les
  // autres au lieu d'allonger la grille.
  function freezeColumns(grid, count) {
    grid.el.classList.add("is-frozen");
    for (var i = 0; i < count; i++) {
      var cells = columnCells(grid, i);
      if (!cells.length) continue;
      var width = cells[0].getBoundingClientRect().width;
      cells.forEach(function (cell) { cell.style.flex = "0 0 " + Math.round(width) + "px"; });
    }
  }

  function resetColumns(grid) {
    grid.el.classList.remove("is-frozen");
    grid.el.querySelectorAll(".planning-grid__row").forEach(function (row) {
      Array.prototype.slice.call(row.children, 1).forEach(function (cell) { cell.style.flex = ""; });
    });
    layoutGrid(grid);
  }

  function initColumnResize(grid) {
    var headers = grid.el.querySelectorAll(".planning-grid__daycol-header");

    headers.forEach(function (header, index) {
      var handle = document.createElement("div");
      handle.className = "planning-grid__resize";
      handle.title = "Tirer pour élargir ou rétrécir ce jour (double-clic : largeurs égales)";
      handle.setAttribute("aria-hidden", "true");
      header.appendChild(handle);

      handle.addEventListener("dblclick", function () { resetColumns(grid); });
      handle.addEventListener("pointerdown", function (e) {
        e.preventDefault();
        var cells = columnCells(grid, index);
        if (!cells.length) return;
        freezeColumns(grid, headers.length);
        var startX = e.clientX;
        var startWidth = cells[0].getBoundingClientRect().width;
        grid.el.classList.add("is-resizing");
        handle.setPointerCapture(e.pointerId);

        function onMove(move) {
          var width = Math.min(MAX_COL, Math.max(MIN_COL, startWidth + (move.clientX - startX)));
          cells.forEach(function (cell) { cell.style.flex = "0 0 " + Math.round(width) + "px"; });
        }
        function onEnd() {
          handle.removeEventListener("pointermove", onMove);
          handle.removeEventListener("pointerup", onEnd);
          handle.removeEventListener("pointercancel", onEnd);
          grid.el.classList.remove("is-resizing");
          layoutGrid(grid);  // la hauteur des blocs suit leur nouvelle largeur
        }
        handle.addEventListener("pointermove", onMove);
        handle.addEventListener("pointerup", onEnd);
        handle.addEventListener("pointercancel", onEnd);
      });
    });
  }

  // Cale le défilement horizontal de la grille sur le jour courant. Faux si
  // la semaine ne le contient pas.
  function scrollToToday(gridEl) {
    var col = gridEl.querySelector(".planning-grid__daycol.is-today");
    if (col) gridEl.scrollLeft = Math.max(0, col.offsetLeft - 60);
    return !!col;
  }

  // Les missions de la semaine que porte `root` (#planning-body, affiché ou
  // lu d'avance).
  function eventsOf(root) {
    try {
      return JSON.parse(root.querySelector("#planning-events").textContent || "[]");
    } catch (e) {
      return [];
    }
  }

  var shown = null;  // la grille de la page

  // Largeur de fenêtre changée (rotation du téléphone…) : les blocs n'ont
  // plus la même hauteur.
  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () { if (shown) layoutGrid(shown); }, 150);
  });
  initSharePanel();

  window.KentPlanningGrid = {
    render: function () {
      var body = document.getElementById("planning-body");
      shown = renderGrid(body.querySelector(".planning-grid"), eventsOf(body));
      layoutGrid(shown);
      initColumnResize(shown);
    },
    show: function () { layoutGrid(shown); scrollToToday(shown.el); },
    // La grille d'un calendrier lu d'avance, hors de la page. Une fois posée
    // dans celle-ci, layout() place ses missions.
    side: function (content) {
      var grid = renderGrid(document.importNode(content.querySelector(".planning-grid"), true), eventsOf(content));
      return { el: grid.el, layout: function () { layoutGrid(grid); } };
    },
    scrollToToday: scrollToToday,
  };
})();
