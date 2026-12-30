// Formulaire OM : les Billets Collectifs de la mission, un bloc chacun
// (missions/form.html:bc_block). Un seul d'ordinaire ; plusieurs quand la
// même mission en demande plusieurs — un aller le matin, le retour le soir.
//
// Ce module tient les blocs (ajouter, retirer, numéroter, voyageurs) et donne
// leurs arrêts aux autres scripts, qui n'ont donc pas à savoir combien il y a
// de BC : KentBcs.rows() pour les lignes, KentBcs.tripStops() pour les
// trajets, tirés de tous les BC à la fois.
window.KentBcs = (function () {
  const list = document.getElementById("bc-list");
  if (!list) return null;

  const DAY = 24 * 60;
  const SWAPPED = { prise_en_charge: "depose", depose: "prise_en_charge" };

  const field = (tr, name) => tr.querySelector(`[name="${name}"]`);
  const blocks = () => Array.from(list.querySelectorAll(".bc-block"));
  const rowsOf = (block) => Array.from(block.querySelector(".stops-body").rows);
  const rows = () => blocks().flatMap(rowsOf);
  // Une ligne où l'on a saisi quelque chose, et non le gabarit vide.
  const isFilled = (tr) => ["stop_time[]", "stop_city[]", "stop_address[]"]
    .some((name) => field(tr, name).value.trim());
  const filledRows = (block) => rowsOf(block).filter(isFilled);

  function missionDate() {
    const input = document.querySelector('#mission-form [name="mission_date"]');
    return input ? input.value : "";
  }

  // ------------------------------------------------------------- lignes
  // Ajoute un arrêt à un BC. `stop` : { type, date, time, city, address,
  // count, point } ; ce qui manque garde la valeur du gabarit. Celle de la
  // date est figée au chargement de la page (souvent vide sur une mission
  // neuve) : elle est reprise du champ Date de la mission.
  function addStop(block, stop = {}) {
    const tbody = block.querySelector(".stops-body");
    tbody.appendChild(document.getElementById("stop-row-template").content.cloneNode(true));
    const tr = tbody.lastElementChild;
    const values = {
      "stop_type[]": stop.type, "stop_date[]": stop.date || missionDate(), "stop_time[]": stop.time,
      "stop_city[]": stop.city, "stop_address[]": stop.address,
      "stop_passenger_count[]": stop.count, "stop_point[]": stop.point,
    };
    for (const [name, value] of Object.entries(values)) {
      if (value != null && value !== "") field(tr, name).value = value;
    }
    return tr;
  }

  // Remplace les arrêts d'un BC.
  function fill(block, stops) {
    block.querySelector(".stops-body").replaceChildren();
    stops.forEach((stop) => addStop(block, stop));
    refresh();
  }

  function read(tr) {
    return {
      type: field(tr, "stop_type[]").value,
      date: field(tr, "stop_date[]").value,
      time: field(tr, "stop_time[]").value.trim(),
      city: field(tr, "stop_city[]").value.trim(),
      address: field(tr, "stop_address[]").value.trim(),
      count: field(tr, "stop_passenger_count[]").value,
      point: field(tr, "stop_point[]").value,
    };
  }

  // -------------------------------------------------------------- blocs
  function addBlock() {
    list.appendChild(document.getElementById("bc-block-template").content.cloneNode(true));
    return list.lastElementChild;
  }

  function show(block) {
    refresh();
    block.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function addEmpty() {
    const block = addBlock();
    addStop(block, { type: "prise_en_charge" });
    addStop(block, { type: "depose" });
    show(block);
  }

  // Le BC retour : les arrêts du dernier BC saisi, dans l'ordre inverse,
  // prises en charge et déposes échangées. Les heures restent à saisir. Un BC
  // encore vide ajouté derrière lui est rempli plutôt que laissé là.
  function addReturn() {
    const all = blocks();
    const from = all.map((block) => filledRows(block).length > 0).lastIndexOf(true);
    if (from < 0) {
      alert("Saisissez d'abord les arrêts du premier BC.");
      return;
    }
    const stops = filledRows(all[from]).map(read).reverse()
      .map((stop) => ({ ...stop, type: SWAPPED[stop.type] || stop.type, time: "" }));
    const block = all[from + 1] || addBlock();
    fill(block, stops);
    show(block);
  }

  function remove(block) {
    const count = filledRows(block).length;
    const number = blocks().indexOf(block) + 1;
    if (count && !confirm(`Retirer le Billet Collectif ${number} et ses ${count} arrêt(s) ?`)) return;
    block.remove();
    refresh();
    // Points posés sur la carte partis avec leurs arrêts : liens Maps à refaire.
    if (typeof scheduleLegsSummaryUpdate === "function") scheduleLegsSummaryUpdate();
  }

  // Titre et croix dès qu'il y a deux BC ; stop_bc[], lu à l'enregistrement,
  // suit le rang du bloc. Le texte n'est réécrit que s'il change : le faire à
  // chaque fois relancerait l'observateur, sans fin.
  function renumber() {
    const all = blocks();
    all.forEach((block, index) => {
      const number = String(index + 1);
      block.querySelector(".bc-block__head").hidden = all.length < 2;
      const label = block.querySelector(".bc-number");
      if (label.textContent !== number) label.textContent = number;
      rowsOf(block).forEach((tr) => { field(tr, "stop_bc[]").value = number; });
    });
  }

  // Voyageurs d'un BC : quand tous convergent vers un seul arrêt, celui-ci
  // porte la somme des autres — y compris avec une seule prise en charge et
  // une seule dépose, où la dépose reprend simplement le compte de la prise en
  // charge. Même règle que côté serveur (app/utils.py:balance_passenger_counts),
  // pour que le champ se mette à jour sous les yeux de la personne qui saisit.
  function balance(block) {
    const cells = rowsOf(block).map((tr) => (
      { type: field(tr, "stop_type[]").value, count: field(tr, "stop_passenger_count[]") }));
    const pickups = cells.filter((c) => c.type === "prise_en_charge");
    const dropoffs = cells.filter((c) => c.type === "depose");

    // On repart d'une ardoise propre : la configuration a pu changer.
    cells.forEach(({ count }) => {
      count.readOnly = false;
      count.classList.remove("is-computed");
      count.removeAttribute("title");
    });

    let aggregated = null;
    let sources = null;
    if (dropoffs.length === 1 && pickups.length >= 1) {
      aggregated = dropoffs[0].count;
      sources = pickups;
    } else if (pickups.length === 1 && dropoffs.length >= 2) {
      aggregated = pickups[0].count;
      sources = dropoffs;
    } else {
      return; // N <-> N : rien d'évident à déduire, on laisse saisir.
    }
    aggregated.value = sources.reduce((sum, c) => sum + (parseInt(c.count.value, 10) || 0), 0);
    aggregated.readOnly = true;
    aggregated.classList.add("is-computed");
    aggregated.title = "Calculé : somme des autres arrêts.";
  }

  function refresh() {
    renumber();
    blocks().forEach(balance);
  }

  // ------------------------------------------------- ordre de passage
  const samePlace = (a, b) => KentPlaces.key(a.label) === KentPlaces.key(b.label);

  // Le moment de chaque arrêt d'un BC, en minutes, jamais avant celui de
  // l'arrêt qui le précède : l'ordre du BC est celui de la saisie. Une heure
  // qui recule de plus de 12 heures a passé minuit. Sans heure, un arrêt suit
  // le précédent, à défaut le suivant ; un BC sans aucune heure vient après
  // les autres.
  function momentsOf(stops) {
    let previous = null;
    const moments = stops.map((stop) => {
      const minutes = KentTime.parse(stop.time);
      if (minutes != null) {
        const day = Date.parse(stop.date || missionDate()) / 86400000 || 0;
        let moment = day * DAY + minutes;
        if (previous != null && moment < previous) {
          moment = previous - moment > DAY / 2 ? Math.max(previous, moment + DAY) : previous;
        }
        previous = moment;
      }
      return previous;
    });
    const first = moments.find((moment) => moment != null);
    return moments.map((moment) => moment ?? first ?? Infinity);
  }

  // Les arrêts de tous les BC, dans l'ordre de passage : celui des heures, ou
  // un BC après l'autre s'il en manque. Même règle que
  // app/utils.py:chronological_stops et _trip_places.
  //   opens : première prise en charge d'un BC ;
  //   stays : l'arrêt suivant est au même endroit (le car attend sur place).
  // Deux arrêts qui se suivent au même endroit et à la même heure (deux BC
  // pris en charge ensemble) n'en font qu'un.
  function tripStops() {
    const groups = blocks()
      .map((block) => rowsOf(block).map(read).filter((stop) => stop.address || stop.city))
      .filter((stops) => stops.length);
    const all = groups.flatMap((stops) => {
      const moments = momentsOf(stops);
      return stops.map((stop, index) => ({
        ...stop, label: KentPlaces.stopLabel(stop.city, stop.address), moment: moments[index],
        opens: index === 0 && stop.type === "prise_en_charge",
      }));
    });
    if (groups.length > 1) all.sort((a, b) => (a.moment > b.moment) - (a.moment < b.moment));

    const trip = [];
    for (const stop of all) {
      const here = trip[trip.length - 1];
      const known = here && KentTime.parse(here.time);
      const time = KentTime.parse(stop.time);
      if (here && samePlace(here, stop)
          && ((time != null && time === known) || (here.type === stop.type && (time == null || known == null)))) {
        here.time = here.time || stop.time;
        here.opens = here.opens || stop.opens;
      } else {
        trip.push(stop);
      }
    }
    trip.forEach((stop, index) => {
      stop.stays = index + 1 < trip.length && samePlace(stop, trip[index + 1]);
    });
    return trip;
  }

  // --------------------------------------------------------- événements
  // Toute modification des arrêts (saisie, changement de type, ajout ou
  // suppression de ligne) peut changer l'arrêt qui agrège.
  list.addEventListener("input", refresh);
  list.addEventListener("change", refresh);
  new MutationObserver(refresh).observe(list, { childList: true, subtree: true });
  list.addEventListener("click", (e) => {
    const block = e.target.closest(".bc-block");
    if (e.target.closest(".add-stop-row")) addStop(block);
    else if (e.target.closest(".bc-remove")) remove(block);
  });
  document.getElementById("add-bc").addEventListener("click", addEmpty);
  document.getElementById("add-return-bc").addEventListener("click", addReturn);
  refresh();

  return { list, blocks, rowsOf, rows, filledRows, fill, tripStops };
})();
