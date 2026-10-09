// Autocomplétion d'adresse partagée (écrans Clients, Adresses et Plan de
// Ramassage).
//
// Deux fournisseurs, choisis par le réglage global « Recherche d'adresse »
// (écran Ordre de mission), que la page transmet en `provider` :
// - "google" : Google Places, via la clé Maps JavaScript API chargée par la
//   page. Les suggestions ne portent pas le détail de l'adresse ; celui-ci
//   n'est demandé (Place Details) que sur le choix de l'utilisateur, et
//   seulement si l'appelant en a besoin.
// - "gouv" (ou repli si Google n'est pas chargé) : Base Adresse Nationale,
//   gratuite et sans clé, qui rend d'emblée voie, code postal, commune et
//   position.
//
// Avec l'option `places`, les adresses prédéfinies (écran Adresses, voir
// places.js) passent en tête des suggestions : choisie, l'une d'elles rend
// son nom comme libellé, que le champ reçoit comme il recevrait « Dépôt
// KENT ». Les champs d'adresse postale (fiche client) s'en passent.
//
// Le formulaire d'ordre de mission garde sa propre copie (mission_form.js) :
// elle est liée à ses lignes d'arrêts et à la lecture des plans (stops_ocr.js).
window.KentAddress = (function () {
  const BAN_URL = "https://api-adresse.data.gouv.fr/search/";
  let autocompleteService = null;
  let placesService = null;

  function googleReady() {
    return !!(window.google && google.maps && google.maps.places);
  }

  function predictions(query) {
    return new Promise((resolve) => {
      if (!autocompleteService) autocompleteService = new google.maps.places.AutocompleteService();
      autocompleteService.getPlacePredictions(
        { input: query, componentRestrictions: { country: "fr" }, language: "fr" },
        (found) => resolve(found || [])
      );
    });
  }

  // Détail d'un lieu Google : voie, code postal et commune séparés, nom du
  // lieu (celui d'un aéroport, d'une gare) et position. Un appel par adresse
  // retenue, jamais par frappe au clavier.
  function placeDetails(placeId) {
    return new Promise((resolve) => {
      if (!placesService) placesService = new google.maps.places.PlacesService(document.createElement("div"));
      placesService.getDetails(
        { placeId, fields: ["address_components", "formatted_address", "geometry", "name"], language: "fr" },
        (place, status) => {
          if (status !== "OK" || !place) { resolve(null); return; }
          const part = (type) => {
            const found = (place.address_components || []).find((c) => c.types.includes(type));
            return found ? found.long_name : "";
          };
          const number = part("street_number");
          const route = part("route");
          const location = place.geometry && place.geometry.location;
          resolve({
            street: [number, route].filter(Boolean).join(" ") || part("premise") || place.name || "",
            postcode: part("postal_code"),
            city: part("locality") || part("administrative_area_level_2") || "",
            label: place.formatted_address || "",
            name: place.name || "",
            lat: location ? location.lat() : null,
            lng: location ? location.lng() : null,
          });
        }
      );
    });
  }

  // Précision d'une suggestion Google, dans les termes de la BAN.
  function googleKind(types) {
    if (types.includes("street_address") || types.includes("premise")) return "housenumber";
    if (types.includes("route")) return "street";
    if (types.includes("locality") || types.includes("postal_code")) return "municipality";
    return "place";
  }

  // Liste uniforme : { label, name, street, postcode, city, kind, lat, lng,
  // details() }. `name` : la voie (ou le lieu) sans la commune ; `kind` : la
  // précision du résultat, dans les termes de la BAN (housenumber, street,
  // municipality…) — c'est ce que lit la vérification des adresses d'un plan
  // (stops_ocr.js). `details()` complète voie / code postal / commune /
  // position quand le fournisseur ne les donne pas d'avance (Google) ; il
  // rend l'item tel quel sinon.
  async function suggest(query, provider) {
    if (provider === "google" && googleReady()) {
      return (await predictions(query)).slice(0, 5).map((p) => {
        const parts = p.structured_formatting || {};
        const kind = googleKind(p.types || []);
        const item = {
          label: p.description,
          name: parts.main_text || p.description,
          street: parts.main_text || p.description,
          postcode: "",
          // Pour une commune, son nom est le titre de la suggestion.
          city: kind === "municipality" ? (parts.main_text || "")
            : (parts.secondary_text || "").split(",")[0].trim(),
          kind,
          lat: null,
          lng: null,
          details: async () => Object.assign({}, item, await placeDetails(p.place_id) || {}),
        };
        return item;
      });
    }
    try {
      const resp = await fetch(BAN_URL + "?" + new URLSearchParams({ q: query, limit: "5" }));
      return ((await resp.json()).features || []).map((f) => {
        const props = f.properties;
        const point = (f.geometry && f.geometry.coordinates) || [];  // [longitude, latitude]
        const item = {
          label: props.label,
          name: props.name || props.label,
          street: props.name || props.label,
          postcode: props.postcode || "",
          city: props.city || "",
          kind: props.type || "",
          lat: point.length === 2 ? point[1] : null,
          lng: point.length === 2 ? point[0] : null,
          details: async () => item,
        };
        return item;
      });
    } catch (e) {
      return [];  // hors ligne : la saisie libre reste possible
    }
  }

  // Une adresse prédéfinie sous la forme d'une suggestion : son nom tient
  // lieu de libellé — c'est lui que le champ reçoit, comme « Dépôt KENT ».
  function savedItem(place) {
    const item = {
      label: place.name,
      street: place.name,
      postcode: "",
      city: place.city || "",
      lat: place.lat,
      lng: place.lng,
      saved: place,
      details: async () => item,
    };
    return item;
  }

  function closeAll() {
    document.querySelectorAll(".addr-suggestions").forEach((box) => box.remove());
  }

  // Une ligne de la boîte de suggestions. Une adresse prédéfinie montre son
  // nom, et son adresse en dessous.
  function suggestionLine(item, onPick) {
    const line = document.createElement("div");
    line.className = "addr-suggestion";
    if (item.saved) {
      line.classList.add("addr-suggestion--saved");
      const name = document.createElement("strong");
      name.textContent = item.label;
      const where = document.createElement("span");
      where.className = "addr-suggestion__detail";
      where.textContent = item.saved.address;
      line.append(name, where);
    } else {
      line.textContent = item.label;
    }
    // mousedown plutôt que click : se déclenche avant le blur du champ.
    line.addEventListener("mousedown", (e) => {
      e.preventDefault();
      closeAll();
      onPick(item);
    });
    return line;
  }

  // Pose la boîte de suggestions sous `input` (son parent doit être en
  // position relative) et appelle `onPick` avec l'adresse choisie.
  // `options.places` : proposer d'abord les adresses prédéfinies.
  // `options.skip()` : vrai quand le champ ne doit rien proposer — un point
  // GPS posé sur la carte en fait un libellé libre (page Devis).
  function attach(input, options) {
    const provider = () => (typeof options.provider === "function" ? options.provider() : options.provider);
    let timer = null;
    // Numéro de la dernière recherche : une réponse arrivée après une frappe
    // plus récente — ou après un choix — n'est plus attendue, elle est ignorée.
    let searches = 0;

    function pick(item) {
      searches++;
      options.onPick(item);
    }

    // `options.query` : la partie du champ à chercher, quand le champ en
    // contient plusieurs (le départ ou l'arrivée d'un libellé de trajet).
    async function show() {
      const query = (options.query ? options.query() : input.value).trim();
      const search = ++searches;
      closeAll();
      if (query.length < 3 || (options.skip && options.skip())) return;
      const box = document.createElement("div");
      box.className = "addr-suggestions";
      // Les adresses prédéfinies sont dans la page : elles s'affichent tout
      // de suite, la recherche du fournisseur les rejoint à son retour (une
      // adresse prédéfinie choisie entre-temps l'annule, voir pick).
      if (options.places && window.KentPlaces) {
        KentPlaces.suggest(query).forEach((place) => {
          box.appendChild(suggestionLine(savedItem(place), pick));
        });
      }
      if (box.children.length) input.parentNode.appendChild(box);
      const items = await suggest(query, provider());
      if (search !== searches || document.activeElement !== input) return;
      items.forEach((item) => box.appendChild(suggestionLine(item, pick)));
      if (box.children.length && !box.parentNode) input.parentNode.appendChild(box);
    }

    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(show, 250);
    });
    input.addEventListener("blur", () => setTimeout(closeAll, 150));
    document.addEventListener("click", (e) => {
      if (!e.target.closest(".addr-suggestions")) closeAll();
    });
  }

  return { suggest, attach, close: closeAll, googleReady };
})();
