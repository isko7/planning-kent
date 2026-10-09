// Point GPS posé sur une carte, avec un libellé libre.
//
// La fenêtre (missions/_stop_point_dialog.html) sert deux pages : les arrêts
// du formulaire d'ordre de mission (bouton 📍 de chaque arrêt) et la page
// Devis (points de la liste). On y pose le point d'un clic sur la carte — ou
// on colle des coordonnées — et on garde ou on écrit le libellé voulu : ce
// que la ligne portait déjà y est repris tel quel, rien ne le remplace. La
// recherche ne fait que déplacer la carte.
//
// Un point posé n'est plus cherché chez Google ni à la BAN : Google Maps,
// TomTom et Waze reçoivent ses coordonnées (places.js dans le navigateur,
// app/places.py côté serveur).
window.KentPointPicker = (function () {
  const dialog = document.getElementById("stop-point-dialog");
  if (!dialog || !window.KentPlaces) return null;

  const titleEl = document.getElementById("stop-point-title");
  const cityBox = document.getElementById("stop-point-city-field");
  const cityField = document.getElementById("stop-point-city");
  const addressLabel = document.getElementById("stop-point-address-label");
  const addressField = document.getElementById("stop-point-address");
  const coordsField = document.getElementById("stop-point-coords");
  const checkLink = document.getElementById("stop-point-check");
  const searchField = document.getElementById("stop-point-search");
  const mapEl = document.getElementById("stop-point-map");
  const errorEl = document.getElementById("stop-point-error");
  const removeButton = document.getElementById("stop-point-remove");

  const UNREADABLE = "Coordonnées GPS illisibles : il faut « latitude, longitude » en degrés "
    + "décimaux, par exemple 48.443854, 1.481780.";
  // La France entière, tant que rien ne dit où regarder.
  const FRANCE = { center: { lat: 46.6, lng: 2.4 }, zoom: 6 };

  let current = null;  // options de l'ouverture en cours
  let map = null;
  let marker = null;

  function showError(message) {
    errorEl.textContent = message;
    errorEl.hidden = false;
  }

  function hideError() {
    errorEl.hidden = true;
  }

  // ---------------------------------------------------------- la carte
  // Montre le point (lien de vérification, repère), ou rien s'il n'y en a pas.
  function showPoint(point, zoomIn) {
    checkLink.hidden = !point;
    if (point) {
      checkLink.href = "https://www.google.com/maps/search/?api=1&query="
        + encodeURIComponent(KentPlaces.formatPoint(point));
    }
    if (!map) return;
    if (!point) {
      if (marker) marker.setVisible(false);
      return;
    }
    if (!marker) {
      marker = new google.maps.Marker({ map, position: point, draggable: true, title: "Glisser pour ajuster" });
      marker.addListener("dragend", () => setPoint(marker.getPosition().toJSON()));
    }
    marker.setPosition(point);
    marker.setVisible(true);
    map.panTo(point);
    if (zoomIn && map.getZoom() < 16) map.setZoom(17);
  }

  // Point posé depuis la carte, la recherche ou les coordonnées : le champ suit.
  function setPoint(point, zoomIn) {
    coordsField.value = KentPlaces.formatPoint(point, ", ");
    hideError();
    showPoint(point, zoomIn);
  }

  // La carte n'est créée qu'à la première ouverture : dans une fenêtre
  // fermée, elle n'aurait pas de taille.
  function ensureMap() {
    if (map || !mapEl) return;
    if (!(window.google && google.maps && google.maps.Map)) {
      mapEl.hidden = true;  // clé présente, mais Google n'a pas pu être chargé
      return;
    }
    map = new google.maps.Map(mapEl, {
      center: FRANCE.center, zoom: FRANCE.zoom, streetViewControl: false,
      // Un clic sur un commerce ou un arrêt de bus de la carte pose le
      // repère, au lieu d'ouvrir la fiche Google du lieu.
      clickableIcons: false,
    });
    map.addListener("click", (e) => setPoint(e.latLng.toJSON()));
  }

  // Où ouvrir la carte sans point : sur le lieu connu que cite déjà le
  // libellé (adresse prédéfinie), sinon près d'un autre point posé, sinon la
  // France entière.
  function startView(options) {
    const label = options.withCity && options.city && options.label
      ? `${options.city.trim()}, ${options.label.trim()}` : (options.label || options.city || "");
    const known = KentPlaces.point(label);
    if (known) return { center: known, zoom: 16 };
    const other = (options.near || []).find(Boolean);
    return other ? { center: other, zoom: 12 } : FRANCE;
  }

  // ------------------------------------------------------- la fenêtre
  // `options` : label et city (repris tels quels), point ({lat, lng} déjà
  // posé, ou null), withCity (champ Ville affiché ; vrai par défaut), title,
  // labelCaption, near (autres points posés, pour cadrer la carte),
  // onSave({ city, label, point }) à la validation, onRemove() pour
  // « Retirer le point » — proposé seulement si un point est déjà posé.
  function open(options) {
    current = Object.assign({ withCity: true }, options);
    titleEl.textContent = current.title || "Point GPS de l'arrêt";
    addressLabel.textContent = current.labelCaption || "Libellé (colonne Adresse) *";
    cityBox.hidden = !current.withCity;
    cityField.value = current.city || "";
    addressField.value = current.label || "";
    if (searchField) searchField.value = "";
    hideError();
    const point = current.point || null;
    coordsField.value = point ? KentPlaces.formatPoint(point, ", ") : "";
    removeButton.hidden = !(point && current.onRemove);
    dialog.showModal();
    ensureMap();
    if (map) {
      const view = point ? { center: point, zoom: 17 } : startView(current);
      map.setCenter(view.center);
      map.setZoom(view.zoom);
    }
    showPoint(point);
    // Sans libellé, c'est la première chose à écrire ; sinon on cherche le
    // lieu (ou, sans carte, on colle ses coordonnées).
    if (!addressField.value.trim()) addressField.focus();
    else (searchField || coordsField).focus();
  }

  // Valider : le point et le libellé partent à l'appelant. Le formulaire de
  // la fenêtre (method="dialog") la referme de lui-même.
  dialog.querySelector("form").addEventListener("submit", (e) => {
    const point = KentPlaces.parsePoint(coordsField.value);
    if (!point) {
      e.preventDefault();
      showError(coordsField.value.trim() ? UNREADABLE
        : "Placez le point : un clic sur la carte, ou des coordonnées collées.");
      return;
    }
    if (!addressField.value.trim()) {
      e.preventDefault();
      showError("Donnez un libellé au point : c'est lui qui s'affiche, dans la liste et dans les trajets.");
      addressField.focus();
      return;
    }
    current.onSave({
      city: current.withCity ? cityField.value.trim() : "",
      label: addressField.value.trim(),
      point,
    });
  });

  removeButton.addEventListener("click", () => {
    if (current && current.onRemove) current.onRemove();
    dialog.close();
  });

  dialog.querySelectorAll("[data-point-cancel]").forEach((button) => {
    button.addEventListener("click", () => dialog.close());
  });
  // Clic sur le fond grisé : le formulaire remplit la fenêtre, un clic qui
  // atteint la <dialog> elle-même est donc hors du contenu.
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });

  // Coordonnées tapées ou collées : remises au propre et montrées dès qu'on
  // quitte le champ.
  coordsField.addEventListener("change", () => {
    const point = KentPlaces.parsePoint(coordsField.value);
    if (point) setPoint(point, true);
    else if (coordsField.value.trim()) showError(UNREADABLE);
    else showPoint(null);
  });

  // Recherche : elle ne fait que déplacer la carte (et y poser le repère, à
  // ajuster) — le libellé reste celui de la fenêtre.
  if (searchField && window.KentAddress) {
    KentAddress.attach(searchField, {
      // Le formulaire OM peut changer de fournisseur en cours de saisie
      // (« Recherche d'adresse ») : son réglage du moment l'emporte.
      provider: () => {
        const form = document.getElementById("mission-form");
        return (form && form.dataset.addressProvider) || dialog.dataset.addressProvider || "gouv";
      },
      onPick: (item) => item.details().then((full) => {
        if (full.lat != null && full.lng != null) setPoint({ lat: full.lat, lng: full.lng }, true);
      }),
    });
    // Entrée dans la recherche : pas de validation de la fenêtre.
    searchField.addEventListener("keydown", (e) => { if (e.key === "Enter") e.preventDefault(); });
  }

  return { open };
})();

// Formulaire OM : bouton 📍 de chaque arrêt. Le point part avec l'arrêt
// (champ caché stop_point[], « lat,lng ») ; dès lors le libellé de l'arrêt
// n'est plus cherché — ni dans les suggestions de la ligne (mission_form.js),
// ni pour les itinéraires (app/places.py:stop_points).
(function () {
  const body = document.getElementById("stops-body");
  if (!body || !window.KentPointPicker) return;

  const field = (tr, name) => tr.querySelector(`[name="${name}"]`);
  const pointOf = (tr) => KentPlaces.parsePoint(field(tr, "stop_point[]").value);

  // Libellé de l'arrêt dans les trajets : « Ville, Adresse », ou l'un des
  // deux — la règle de generateLegsFromStops et de utils.stop_place_label.
  function stopLabel(city, address) {
    const c = (city || "").trim(), a = (address || "").trim();
    return c && a ? `${c}, ${a}` : (c || a);
  }

  // Les arrêts posés sur la carte, lus dans les lignes au moment où on en a
  // besoin : liens Google Maps, estimations, récap des kilomètres.
  KentPlaces.setStopPoints(() => Array.from(body.rows).map((tr) => {
    const point = pointOf(tr);
    if (!point) return null;
    const address = field(tr, "stop_address[]").value.trim();
    return { label: stopLabel(field(tr, "stop_city[]").value, address), address, lat: point.lat, lng: point.lng };
  }).filter(Boolean));

  // Bouton 📍 d'une ligne : marqué quand l'arrêt a son point.
  function renderButton(tr) {
    const button = tr.querySelector(".stop-point-btn");
    if (!button) return;
    const point = pointOf(tr);
    button.classList.toggle("is-set", !!point);
    button.setAttribute("aria-pressed", point ? "true" : "false");
    button.title = point
      ? `Point GPS : ${KentPlaces.formatPoint(point, ", ")} — cliquer pour le modifier`
      : "Poser le point GPS de l'arrêt sur une carte";
  }

  // Liens Maps et kilomètres des trajets : à refaire, un point a changé.
  function refreshLegs() {
    if (typeof scheduleLegsSummaryUpdate === "function") scheduleLegsSummaryUpdate();
  }

  function open(tr) {
    const point = pointOf(tr);
    KentPointPicker.open({
      city: field(tr, "stop_city[]").value,
      label: field(tr, "stop_address[]").value,
      point,
      near: Array.from(body.rows).filter((other) => other !== tr).map(pointOf),
      onSave: (result) => {
        field(tr, "stop_city[]").value = result.city;
        field(tr, "stop_address[]").value = result.label;
        field(tr, "stop_point[]").value = KentPlaces.formatPoint(result.point);
        renderButton(tr);
        refreshLegs();
      },
      onRemove: point ? () => {
        field(tr, "stop_point[]").value = "";
        renderButton(tr);
        refreshLegs();
      } : null,
    });
  }

  body.addEventListener("click", (e) => {
    const button = e.target.closest(".stop-point-btn");
    if (button) open(button.closest("tr"));
  });
  // Libellé d'un arrêt posé modifié sur la ligne : les trajets qui le citent
  // changent peut-être de point.
  body.addEventListener("input", (e) => {
    if (!e.target.matches('[name="stop_city[]"], [name="stop_address[]"]')) return;
    if (pointOf(e.target.closest("tr"))) refreshLegs();
  });
  Array.from(body.rows).forEach(renderButton);
})();
