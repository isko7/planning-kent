// Formulaire d'une adresse prédéfinie (écran Adresses).
//
// L'adresse se cherche comme ailleurs — Google Maps ou Base Adresse
// Nationale, selon le réglage « Recherche d'adresse » — et son choix pose
// aussi les coordonnées GPS. Avec une clé Google Maps, la carte montre le
// point et permet de l'ajuster d'un clic, ou en glissant le repère : l'entrée
// d'un parking ou un quai de gare, que l'adresse seule ne dit pas.
(function () {
  const form = document.getElementById("address-form");
  if (!form || !window.KentAddress || !window.KentPlaces) return;
  const addressInput = document.getElementById("address-address");
  const coordsInput = document.getElementById("address-coords");
  const checkLink = document.getElementById("address-coords-check");
  const mapEl = document.getElementById("address-map");

  const UNREADABLE = "Coordonnées GPS illisibles : il faut « latitude, longitude » en degrés "
    + "décimaux, par exemple 48.443854, 1.481780.";

  // Lecture et écriture des coordonnées : celles de places.js, pendant de
  // places.parse_coordinates() côté serveur.
  const parse = KentPlaces.parsePoint;

  let map = null;
  let marker = null;

  // Montre le point (lien de vérification, repère sur la carte), ou rien
  // s'il n'y en a pas.
  function showPoint(point, zoomIn) {
    if (checkLink) {
      checkLink.hidden = !point;
      if (point) {
        checkLink.href = "https://www.google.com/maps/search/?api=1&query="
          + encodeURIComponent(KentPlaces.formatPoint(point));
      }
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

  // Point posé depuis la carte ou par le choix d'une adresse : le champ suit.
  function setPoint(point, zoomIn) {
    coordsInput.value = KentPlaces.formatPoint(point, ", ");
    coordsInput.setCustomValidity("");
    showPoint(point, zoomIn);
  }

  function initMap() {
    if (!mapEl) return;
    if (!(window.google && google.maps && google.maps.Map)) {
      mapEl.hidden = true;  // clé présente, mais Google n'a pas pu être chargé
      return;
    }
    const point = parse(coordsInput.value);
    map = new google.maps.Map(mapEl, {
      // La France entière tant qu'aucun point n'est posé.
      center: point || { lat: 46.9, lng: 2.4 },
      zoom: point ? 17 : 5,
      streetViewControl: false,
      // Un clic sur un commerce ou un arrêt de bus de la carte pose le
      // repère, au lieu d'ouvrir la fiche Google du lieu.
      clickableIcons: false,
    });
    map.addListener("click", (e) => setPoint(e.latLng.toJSON()));
  }

  // L'adresse retenue, « Ville, adresse » : celle que rend le fournisseur,
  // avec le nom du lieu quand elle ne le dit pas — pour un aéroport, Google
  // rend « 95700 Roissy-en-France, France » sans le nommer. Sans position, le
  // texte du fournisseur est gardé tel quel, code postal compris : c'est lui
  // qui sera cherché.
  function fullAddress(item) {
    const text = providerAddress(item);
    return item.lat != null && item.lng != null ? KentPlaces.label(text) : text;
  }

  function providerAddress(item) {
    const label = (item.label || "").trim();
    const name = (item.name || "").trim();
    const fold = (text) => text.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
    if (!label) return name;
    return name && !fold(label).includes(fold(name)) ? `${name}, ${label}` : label;
  }

  initMap();
  showPoint(parse(coordsInput.value));

  // Coordonnées tapées ou collées : remises au propre et montrées dès qu'on
  // quitte le champ ; illisibles, elles bloquent l'enregistrement avec un
  // message plutôt que de partir au serveur.
  coordsInput.addEventListener("input", () => coordsInput.setCustomValidity(""));
  coordsInput.addEventListener("change", () => {
    const point = parse(coordsInput.value);
    if (point) {
      setPoint(point, true);
    } else {
      coordsInput.setCustomValidity(coordsInput.value.trim() ? UNREADABLE : "");
      showPoint(null);
    }
  });

  KentAddress.attach(addressInput, {
    provider: form.dataset.addressProvider,
    onPick: (item) => item.details().then((full) => {
      addressInput.value = fullAddress(full);
      if (full.lat != null && full.lng != null) setPoint({ lat: full.lat, lng: full.lng }, true);
    }),
  });
})();
