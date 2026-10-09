// Formulaire OM : le départ et l'arrivée des trajets « départ → arrivée ».
//
// - En tapant dans le libellé, la recherche d'adresse — adresses
//   prédéfinies d'abord, puis Google ou la BAN selon le réglage — porte sur
//   la partie où se trouve le curseur : le départ, ou l'arrivée après la
//   flèche. Une suggestion choisie remplace cette partie seulement ; choisie
//   pour le départ d'un libellé sans flèche, elle ajoute « → » pour
//   enchaîner sur l'arrivée.
// - 📍 Départ / 📍 Arrivée : un point GPS posé sur une carte (même fenêtre
//   que les arrêts, stop_point.js), avec le libellé voulu — typiquement un
//   point intermédiaire de l'itinéraire qui n'est pas un arrêt. Le point
//   part avec la ligne (champs cachés leg_from_point[] / leg_to_point[],
//   « lat,lng ») ; le même lieu cité ailleurs dans les trajets — l'arrivée
//   d'une ligne est souvent le départ de la suivante — reçoit le même point.
//   Comme pour un arrêt, le libellé n'est alors plus cherché : liens Google
//   Maps, estimations et kilomètres passent par le point (KentPlaces,
//   places.mission_points côté serveur).
//
// Ni recherche ni 📍 sur une pause, un relais ou une prise / fin de service :
// leur libellé n'est pas un trajet.
(function () {
  const body = document.getElementById("legs-body");
  const form = document.getElementById("mission-form");
  if (!body || !form || !window.KentPlaces) return;

  const LEG_ARROW = " → ";
  const NOT_DRIVING = ["pause", "relais"];
  const SIDES = ["from", "to"];
  const POINT_FIELDS = { from: "leg_from_point[]", to: "leg_to_point[]" };
  const SIDE_NAMES = { from: "du départ", to: "de l'arrivée" };

  const labelInput = (tr) => tr.querySelector('[name="leg_label[]"]');
  const pointInput = (tr, side) => tr.querySelector(`[name="${POINT_FIELDS[side]}"]`);
  const pointOf = (tr, side) => {
    const input = pointInput(tr, side);
    return input ? KentPlaces.parsePoint(input.value) : null;
  };
  const legRows = () => Array.from(body.rows);

  // Les deux parties d'un libellé : { from, to } — `to` vide sans flèche.
  function parts(value) {
    const at = value.indexOf("→");
    return at < 0 ? { from: value.trim(), to: "" }
      : { from: value.slice(0, at).trim(), to: value.slice(at + 1).trim() };
  }

  const sideText = (tr, side) => parts(labelInput(tr).value)[side];

  // La partie où se trouve le curseur.
  function caretSide(input) {
    const at = input.value.indexOf("→");
    if (at < 0) return "from";
    const caret = input.selectionStart == null ? input.value.length : input.selectionStart;
    return caret <= at ? "from" : "to";
  }

  // Remplace une partie du libellé ; le curseur se pose là où la saisie
  // continue — sur l'arrivée encore vide, ou à la fin de ce qu'on a choisi.
  function setSide(tr, side, text) {
    const input = labelInput(tr);
    const current = parts(input.value);
    current[side] = text.trim();
    input.value = current.from + LEG_ARROW + current.to;
    const caret = side === "from" && current.to ? current.from.length : input.value.length;
    if (document.activeElement === input) input.setSelectionRange(caret, caret);
  }

  // Une pause, un relais, une prise ou une fin de service : pas un trajet.
  function notATrip(tr) {
    const vehicle = tr.querySelector('[name="leg_vehicle_id[]"]');
    if (vehicle && NOT_DRIVING.includes(vehicle.value)) return true;
    const text = labelInput(tr).value.trim().toLowerCase();
    return text.startsWith("prise de service") || text.startsWith("fin de service");
  }

  // Liens, estimations et kilomètres des trajets : à refaire.
  function refreshLegs() {
    if (typeof scheduleLegsSummaryUpdate === "function") scheduleLegsSummaryUpdate();
  }

  // ------------------------------------------------------- points GPS
  // Les départs et arrivées posés sur la carte, pour KentPlaces : avant
  // ceux des arrêts, comme places.mission_points.
  KentPlaces.addPoints(() => {
    const list = [];
    legRows().forEach((tr) => SIDES.forEach((side) => {
      const point = pointOf(tr, side);
      const label = sideText(tr, side);
      if (point && label) list.push({ label, address: label, lat: point.lat, lng: point.lng });
    }));
    return list;
  });

  function render(tr) {
    const hide = notATrip(tr);
    SIDES.forEach((side) => {
      const button = tr.querySelector(`.leg-point-btn[data-side="${side}"]`);
      if (!button) return;
      const point = pointOf(tr, side);
      button.hidden = hide;
      button.classList.toggle("is-set", !!point);
      button.setAttribute("aria-pressed", point ? "true" : "false");
      button.title = point
        ? `Point GPS ${SIDE_NAMES[side]} : ${KentPlaces.formatPoint(point, ", ")} — cliquer pour le modifier`
        : `Poser le point GPS ${SIDE_NAMES[side]} sur une carte, avec le libellé voulu`;
    });
  }

  const renderAll = () => legRows().forEach(render);

  // Chaque côté de trajet qui cite ce lieu : [tr, side].
  function endsCiting(label) {
    const wanted = KentPlaces.key(label);
    const ends = [];
    if (!wanted) return ends;
    legRows().forEach((tr) => SIDES.forEach((side) => {
      if (pointInput(tr, side) && KentPlaces.key(sideText(tr, side)) === wanted) ends.push([tr, side]);
    }));
    return ends;
  }

  function openPoint(tr, side) {
    if (!window.KentPointPicker) return;
    const label = sideText(tr, side);
    const own = pointOf(tr, side);
    KentPointPicker.open({
      title: `Point GPS ${SIDE_NAMES[side]}`,
      labelCaption: "Libellé *",
      withCity: false,
      label,
      // Sans point à lui, le lieu connu (arrêt posé, adresse prédéfinie)
      // sert de départ à la carte.
      point: own || KentPlaces.point(label),
      near: legRows().flatMap((other) => SIDES.map((s) => (other === tr && s === side ? null : pointOf(other, s)))),
      onSave: (result) => {
        setSide(tr, side, result.label);
        const value = KentPlaces.formatPoint(result.point);
        pointInput(tr, side).value = value;
        endsCiting(result.label).forEach(([other, s]) => { pointInput(other, s).value = value; });
        renderAll();
        refreshLegs();
      },
      onRemove: own ? () => {
        // Retiré partout où le même lieu portait ce même point.
        const value = pointInput(tr, side).value;
        pointInput(tr, side).value = "";
        endsCiting(label).forEach(([other, s]) => {
          if (pointInput(other, s).value === value) pointInput(other, s).value = "";
        });
        renderAll();
        refreshLegs();
      } : null,
    });
  }

  // ---------------------------------------------------- recherche d'adresse
  // Branchée au premier passage dans le champ : les lignes ajoutées en
  // cours de saisie (bouton, génération depuis les arrêts) en profitent.
  function attachSearch(input) {
    if (input.dataset.legSearch || !window.KentAddress) return;
    input.dataset.legSearch = "1";
    const tr = input.closest("tr");
    let side = "from";
    KentAddress.attach(input, {
      places: true,
      provider: () => form.dataset.addressProvider,
      query: () => {
        side = caretSide(input);
        return parts(input.value)[side];
      },
      // Un côté posé sur la carte : son libellé est libre, rien à chercher.
      skip: () => notATrip(tr) || !!pointOf(tr, side),
      onPick: (item) => {
        setSide(tr, side, item.label);
        KentAddress.close();
        render(tr);
        refreshLegs();
      },
    });
  }

  body.addEventListener("focusin", (e) => {
    if (e.target.matches('[name="leg_label[]"]')) attachSearch(e.target);
  });
  body.addEventListener("click", (e) => {
    const button = e.target.closest(".leg-point-btn");
    if (button) openPoint(button.closest("tr"), button.dataset.side);
  });
  // Véhicule ou libellé changé : les boutons suivent (pause, service…).
  body.addEventListener("input", (e) => {
    const tr = e.target.closest("tr");
    if (tr) render(tr);
  });
  body.addEventListener("change", (e) => {
    const tr = e.target.closest("tr");
    if (tr) render(tr);
  });
  new MutationObserver(renderAll).observe(body, { childList: true });
  renderAll();
})();
