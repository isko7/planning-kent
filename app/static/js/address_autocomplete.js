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
// son nom réparti en « Ville, adresse », que le champ reçoit comme il
// recevrait « Dépôt KENT ». Les champs d'adresse postale (fiche client) s'en
// passent.
//
// Les arrêts du formulaire d'ordre de mission s'en servent aussi
// (mission_form.js), avec leurs deux colonnes Ville et Adresse.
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

  // La commune et le reste de l'adresse d'une suggestion Google : le titre
  // (« 12 Rue de l'Exemple », « Hôtel de l'Exemple ») et ce qui le suit
  // (« Exempleville, France », ou « Rue de l'Exemple, Exempleville, France »
  // pour un lieu). La commune est le dernier élément, pays mis à part.
  function googleParts(prediction, kind) {
    const text = prediction.structured_formatting || {};
    const main = text.main_text || prediction.description;
    const rest = (text.secondary_text || "").split(",").map((part) => part.trim())
      .filter((part) => part && part.toLowerCase() !== "france");
    // Pour une commune, son nom est le titre de la suggestion.
    if (kind === "municipality") return { city: main, address: "" };
    const city = rest.pop() || "";
    return { city, address: [main].concat(rest).join(", ") };
  }

  // Liste uniforme : { label, name, address, street, postcode, city, kind,
  // lat, lng, details() }. `label` : le texte complet du fournisseur, dans
  // l'ordre postal ; `address` : l'adresse sans la commune (`city`), les deux
  // parties de « Ville, adresse » (placeLabel). `name` : la voie (ou le lieu)
  // sans la commune ; `kind` : la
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
        const place = googleParts(p, kind);
        const item = {
          label: p.description,
          name: parts.main_text || p.description,
          address: place.address,
          street: parts.main_text || p.description,
          postcode: "",
          city: place.city,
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
          address: props.type === "municipality" ? "" : props.name || props.label,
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

  // Ce que reçoit un champ d'une seule ligne : « Ville, adresse ».
  function placeLabel(item) {
    return KentPlaces.join(item.city, item.address) || item.label;
  }

  // Remplit un champ d'une seule ligne avec la suggestion choisie. Sa ville,
  // son adresse et le texte complet du fournisseur restent connus de la page
  // (places.js:remember).
  function fill(input, item) {
    input.value = placeLabel(item);
    if (!item.saved) {
      KentPlaces.remember(input.value, { city: item.city, address: item.address, full: item.label });
    }
  }

  // Une adresse prédéfinie sous la forme d'une suggestion : elle se répartit
  // entre ville et adresse comme dans un arrêt (places.js:stopParts), et ce
  // libellé la désigne partout, comme « Dépôt KENT » le dépôt.
  function savedItem(place) {
    const parts = KentPlaces.stopParts(place);
    const item = {
      label: place.name,
      address: parts.address,
      street: place.name,
      postcode: "",
      city: parts.city,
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

  // Une ligne de la boîte de suggestions, « Ville, adresse », avec le code
  // postal s'il est connu : deux communes peuvent porter le même nom. Une
  // adresse prédéfinie montre son nom, et son adresse en dessous.
  function suggestionLine(item, onPick) {
    const line = document.createElement("div");
    line.className = "addr-suggestion";
    if (item.saved) {
      line.classList.add("addr-suggestion--saved");
      const name = document.createElement("strong");
      name.textContent = item.label;
      const where = document.createElement("span");
      where.className = "addr-suggestion__detail";
      where.textContent = KentPlaces.label(item.saved.address);
      line.append(name, where);
    } else {
      line.textContent = [item.city, item.address].filter(Boolean).join(", ") || item.label;
      if (item.postcode) {
        const postcode = document.createElement("span");
        postcode.className = "addr-suggestion__postcode";
        postcode.textContent = item.postcode;
        line.append(" ", postcode);
      }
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

  return { suggest, attach, close: closeAll, googleReady, suggestionLine, savedItem, placeLabel, fill };
})();
