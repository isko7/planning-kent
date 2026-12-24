// Lieux dont on connaît le point GPS, côté navigateur : adresses prédéfinies
// (écran Adresses) et arrêts posés sur une carte (stop_point.js).
//
// Pendant de app/places.py. Choisie dans un arrêt d'ordre de mission, une
// adresse se répartit entre Ville et Adresse (stopParts) : un nom « Ville -
// Lieu » se coupe à son « - », un autre nom va en Adresse avec la commune de
// son adresse en Ville ; les trajets générés écrivent ensuite « Ville,
// Adresse ». Un libellé de lieu désigne donc une adresse prédéfinie s'il est
// son nom (casse, accents et espaces en trop mis à part), « Ville, Lieu »
// pour un nom « Ville - Lieu », ou « VILLE, nom » avec la commune de son
// adresse. Les deux côtés doivent reconnaître exactement les mêmes libellés :
// toute règle touchée ici l'est aussi là-bas.
//
// Un arrêt dont le point a été posé sur la carte passe avant tout : son
// libellé (« Ville, Adresse », ou l'adresse seule) est libre, et c'est ce
// point que Google reçoit — comme places.MissionPlaces côté serveur. De même
// pour le départ ou l'arrivée d'un trajet posé sur la carte (leg_places.js),
// qui passe même avant les arrêts.
//
// Google reçoit alors, à la place du nom, les coordonnées GPS (le point
// exact) ou à défaut l'adresse enregistrée — comme « Dépôt KENT » cède
// celle de l'entreprise.
//
// C'est aussi ici que tout lieu s'écrit « Ville, adresse » (label) et se
// partage entre les deux (split) : d'après ce que la page en sait — arrêts,
// ville gardée avec un trajet, suggestion choisie —, sans interpréter les
// virgules, et en lisant le texte seulement à défaut (splitText, pendant de
// utils.split_line).
//
// La liste des adresses est rendue dans la page (templates/_places.html) :
// elle est courte, et l'autocomplétion la filtre ainsi sans aller-retour.
window.KentPlaces = (function () {
  // Coupure d'un nom « Ville - Lieu ». Espaces compris : un trait d'union
  // seul fait partie du nom (« Saint-Malo », « Roissy-en-France »).
  const STOP_SEPARATOR = " - ";
  const DEPOT_KEY = "depot kent";
  let list = null;
  let pageList = null;
  let words = null;
  let stopSource = null;
  // Les lieux lus dans les trajets au fil de la saisie, consultés avant les
  // arrêts.
  const legSources = [];
  // Adresses choisies dans les suggestions, par libellé affiché : leur ville,
  // leur adresse, et le texte complet du fournisseur (code postal compris),
  // que les services de cartes comprennent mieux que le libellé.
  const chosen = new Map();

  function readJson(id) {
    const data = document.getElementById(id);
    try {
      return data ? JSON.parse(data.textContent) || [] : [];
    } catch (e) {
      return [];
    }
  }

  function all() {
    if (list === null) list = readJson("kent-places");
    return list;
  }

  // Ce que la mission sait de ses lieux, par libellé : { label, city,
  // address, lat, lng }, city et address à null si on ne les connaît pas
  // séparément, lat et lng à null sans point GPS. Le formulaire les lit dans
  // ses lignes au fil de la saisie ; la fiche les reçoit tout faits
  // (#kent-stop-points, places.MissionPlaces.for_page).
  function records() {
    if (stopSource || legSources.length) {
      const legs = legSources.flatMap((source) => source() || []);
      return legs.concat(stopSource ? stopRecords(stopSource() || []) : []);
    }
    if (pageList === null) pageList = readJson("kent-stop-points");
    return pageList;
  }

  // Les arrêts, { city, address, lat, lng }, sous chacun des libellés qui
  // les citent : « Ville, adresse », « adresse, Ville », et l'adresse seule
  // — sauf, pour la ville, si deux arrêts ont la même adresse dans deux
  // villes. Même règle que places.MissionPlaces.
  function stopRecords(stops) {
    const known = stops.map((stop) => {
      const parts = stopCityAddress(stop);
      return { raw: (stop.address || "").trim(), city: parts.city, address: parts.address,
               lat: stop.lat == null ? null : stop.lat, lng: stop.lng == null ? null : stop.lng };
    });
    return known.flatMap((stop) => {
      const record = (label, withParts) => ({
        label, lat: stop.lat, lng: stop.lng,
        city: withParts ? stop.city : null, address: withParts ? stop.address : null,
      });
      const found = [record(join(stop.city, stop.address), true)];
      if (stop.city && stop.address) {
        const alone = !known.some((other) => key(other.address) === key(stop.address)
                                             && key(other.city) !== key(stop.city));
        found.push(record(`${stop.address}, ${stop.city}`, true),
                   record(stop.address, alone), record(stop.raw, alone));
      }
      return found;
    });
  }

  function setStops(source) {
    stopSource = source;
  }

  function addLegs(source) {
    legSources.push(source);
  }

  // Même clé que places.place_key() : minuscules, sans accents, un seul
  // espace entre les mots.
  function key(text) {
    return (text || "").trim().toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "")
      .replace(/\s+/g, " ");
  }

  // Le lieu posé sur la carte que cite ce libellé, sous la forme d'une
  // adresse : { name, address, city, lat, lng }. null sinon.
  function findPoint(label) {
    const wanted = key(label);
    if (!wanted) return null;
    const found = records().find((r) => r.lat != null && r.lng != null && key(r.label) === wanted);
    return found ? { name: found.label, address: found.address || found.label, city: found.city || "",
                     lat: found.lat, lng: found.lng } : null;
  }

  // L'adresse prédéfinie que désigne ce libellé, ou null.
  function findSaved(label) {
    const wanted = key(label);
    if (!wanted) return null;
    const places = all();
    const named = places.find((place) => key(place.name) === wanted);
    if (named) return named;
    const text = (label || "").trim();
    const cut = text.indexOf(",");
    if (cut < 0) return null;
    const city = key(text.slice(0, cut));
    const rest = key(text.slice(cut + 1));
    // « Ville, Lieu » : un arrêt qui a reçu un nom « Ville - Lieu » coupé en
    // deux, ou le nom entier en Adresse avec la commune de l'adresse en Ville.
    return places.find((place) => key(place.name) === city + STOP_SEPARATOR + rest)
      || places.find((place) => place.city && key(place.name) === rest && key(place.city) === city)
      || null;
  }

  // Le lieu connu que désigne ce libellé : arrêt posé sur la carte d'abord,
  // adresse prédéfinie ensuite. null si aucun.
  function find(label) {
    return findPoint(label) || findSaved(label);
  }

  // Ce qu'un arrêt d'ordre de mission reçoit au choix de cette adresse :
  // { city, address }. Un nom « Ville - Lieu » se coupe à son premier « - »,
  // un autre nom va tel quel en Adresse avec la commune de son adresse en
  // Ville. Même découpage que places.stop_parts() côté serveur (« Créer OM »
  // depuis le Plan de Ramassage).
  function stopParts(place) {
    const cut = place.name.indexOf(STOP_SEPARATOR);
    const city = cut < 0 ? "" : place.name.slice(0, cut).trim();
    const rest = cut < 0 ? "" : place.name.slice(cut + STOP_SEPARATOR.length).trim();
    return city && rest ? { city, address: rest } : { city: place.city || "", address: place.name };
  }

  // -------------------------------------------------- « Ville, adresse »
  const join = (city, address) => [city, address].map((t) => (t || "").trim()).filter(Boolean).join(", ");

  const COUNTRY_SUFFIX = /,\s*France\s*$/i;
  const POSTCODE_CITY = /^(?:(.*?)[\s-]+)?(\d{5})\s+(\D.*)$/;
  const CITY_NUMBERS = /^\d{5}\s+|\s+\d{5}$|\s*\(\d{2,5}\)$|\s+cedex(?:\s+\d{1,2})?$/gi;
  const DISTRICT = /^(?:paris|lyon|marseille)\s+\d{1,2}\s*(?:er|e|eme)?(?:\s+arrondissement)?$/;
  const bareCity = (text) => (text || "").trim().replace(/^\d{5}\s+|\s+\d{5}$/g, "");
  const cityKey = (text) => key(bareCity(text));

  // Mots de voie et de lieu, qui ne commencent pas une commune : la liste
  // est celle du serveur (utils.STREET_WORDS, VENUE_WORDS).
  function notCityWords() {
    if (words === null) words = readJson("kent-address-words");
    return words;
  }

  // Pendant de utils.looks_like_city.
  function looksLikeCity(text) {
    if (DISTRICT.test(key(text))) return true;
    const name = (text || "").trim().replace(CITY_NUMBERS, "").trim();
    if (key(name).replace(/[^a-z]/g, "").length < 2 || /\d/.test(name)) return false;
    const head = key(name.replace(/\./g, " ")) + " ";
    return !notCityWords().some((word) => head.startsWith(word + " "));
  }

  // Pendant de utils.split_line : { city, address, cityFirst }, la ville
  // vide si rien n'en désigne une.
  function splitText(text, cities) {
    const raw = (text || "").trim();
    const stripped = raw.replace(COUNTRY_SUFFIX, "");
    const foreignOrder = stripped !== raw;
    const value = stripped.replace(/^[ ,]+|[ ,]+$/g, "");
    const parts = value.split(",").map((part) => part.trim()).filter(Boolean);
    const none = { city: "", address: value, cityFirst: false };

    for (let i = 0; i < parts.length; i++) {
      const match = parts[i].match(POSTCODE_CITY);
      if (!match || !/\p{L}/u.test(match[3])) continue;
      const city = match[3].trim();
      const street = (match[1] || "").trim();
      const rest = parts.slice(0, i).concat([street], parts.slice(i + 1))
        .filter((part) => part && cityKey(part) !== cityKey(city));
      return rest.length ? { city, address: rest.join(", "), cityFirst: i === 0 && !street } : none;
    }

    if (parts.length < 2) return none;
    const end = parts.length - 1;
    let first = looksLikeCity(parts[0]);
    const last = looksLikeCity(parts[end]);
    if (first && last) {
      const knownLast = cities.has(cityKey(parts[end])) && !cities.has(cityKey(parts[0]));
      first = !(foreignOrder || knownLast);
    }
    if (first) return { city: bareCity(parts[0]), address: parts.slice(1).join(", "), cityFirst: true };
    if (last) return { city: bareCity(parts[end]), address: parts.slice(0, end).join(", "), cityFirst: false };
    return none;
  }

  const savedCities = () => all().map((place) => key(place.city)).filter(Boolean);
  const knownCities = () => new Set(savedCities()
    .concat(records().map((r) => key(r.city)).filter(Boolean)));

  // La ville et l'adresse d'un arrêt : ses deux colonnes ; Ville laissée
  // vide, elle est cherchée dans l'adresse (utils.stop_city_address).
  function stopCityAddress(stop) {
    const city = (stop.city || "").trim();
    const address = (stop.address || "").trim();
    if (city) return { city, address };
    const found = splitText(address, new Set());
    return found.city ? { city: found.city, address: found.address } : { city: "", address };
  }

  const stopLabel = (city, address) => {
    const parts = stopCityAddress({ city, address });
    return join(parts.city, parts.address);
  };

  // « Ville, adresse » dont la ville est connue : { city, address }, sans
  // interpréter les virgules. null si le texte ne commence pas par elle
  // (retouché depuis). Pendant de utils.split_known_city.
  function splitKnown(text, city) {
    const value = (text || "").trim();
    const name = (city || "").trim();
    if (!name || key(value.slice(0, name.length)) !== key(name)) return null;
    const rest = value.slice(name.length).trim();
    const address = rest.replace(/^[ ,]+|[ ,]+$/g, "");
    return rest.startsWith(",") && address ? { city: value.slice(0, name.length), address } : null;
  }

  // La ville et l'adresse d'un libellé de lieu ; ville vide si on ne la
  // connaît pas. Même ordre que places.split_place : ce que la page en sait
  // (arrêts, trajets, suggestion choisie), l'adresse prédéfinie qu'il
  // désigne, et seulement à défaut la lecture du texte.
  function split(label) {
    const text = (label || "").trim();
    const wanted = key(text);
    if (!wanted || wanted === DEPOT_KEY) return { city: "", address: text };
    const known = records().find((r) => r.address != null && key(r.label) === wanted) || chosen.get(wanted);
    if (known) return { city: known.city || "", address: known.address };
    const saved = findSaved(text);
    if (saved) return stopParts(saved);
    const read = splitText(text, knownCities());
    return read.city ? { city: read.city, address: read.address } : { city: "", address: text };
  }

  // Le libellé dans l'ordre « Ville, adresse ».
  function label(text) {
    const parts = split(text);
    return join(parts.city, parts.address);
  }

  // Le même dans l'ordre postal, « adresse, ville », qu'attendent Google, la
  // BAN et TomTom : l'adresse complète d'une suggestion choisie, sinon le
  // texte remis dans cet ordre. Pendant de la fin de routing.normalize_place.
  function natural(text) {
    const value = (text || "").trim();
    const picked = chosen.get(key(value));
    if (picked && picked.full) return picked.full;
    const known = records().find((r) => r.address != null && key(r.label) === key(value)) || picked;
    if (known) return known.city && known.address ? `${known.address}, ${known.city}` : known.city || known.address;
    return naturalText(value, knownCities());
  }

  // Pendant de utils.natural_address.
  function naturalText(text, cities) {
    const read = splitText(text, cities);
    if (!read.city || !read.address || !read.cityFirst) return (text || "").trim();
    const postcode = text.match(/^\s*(\d{5})\s/);
    return `${read.address}, ${postcode ? postcode[1] + " " : ""}${read.city}`;
  }

  // Une adresse choisie dans les suggestions, ou relue d'une saisie gardée :
  // retenue sous le libellé que le champ affiche. `info` : { city, address,
  // full }.
  function remember(text, info) {
    if (key(text) && info) {
      chosen.set(key(text), { city: info.city || "", address: info.address || "", full: info.full || "" });
    }
  }

  const remembered = (text) => chosen.get(key(text)) || null;

  // Le texte complet de cette adresse, envoyé au serveur avec son libellé
  // (routes/tours.py:_addresses) ; vide s'il n'y en a pas de plus précis.
  function fullAddress(text) {
    const known = remembered(text);
    return known ? known.full : "";
  }

  // Un texte saisi ou enregistré autrement, remis en « Ville, adresse ». S'il
  // change, le texte d'origine — code postal compris — reste ce qui sera
  // cherché.
  function arrange(text) {
    const value = (text || "").trim();
    if (key(value) === DEPOT_KEY) return value;
    const parts = split(value);
    const arranged = join(parts.city, parts.address);
    if (!arranged) return value;
    if (key(arranged) !== key(value) && !remembered(arranged)) {
      remember(arranged, Object.assign({ full: value }, parts));
    }
    return arranged;
  }

  // Champ d'une seule ligne : remis dans l'ordre quand on le quitte.
  function arrangeField(input) {
    const arranged = arrange(input.value);
    if (arranged !== input.value) input.value = arranged;
  }

  function hasPoint(place) {
    return place.lat != null && place.lng != null;
  }

  // Même écriture que places.format_coordinates() : six décimales au plus,
  // zéros inutiles retirés — le formulaire et la fiche donnent ainsi le même
  // lien Google Maps pour le même trajet. `separator` : « , » pour un lien
  // ou un champ caché, « , » suivi d'une espace pour l'affichage.
  function formatPoint(point, separator) {
    const write = (value) => Number(value).toFixed(6).replace(/0+$/, "").replace(/\.$/, "");
    return `${write(point.lat)}${separator || ","}${write(point.lng)}`;
  }

  // Même lecture que places.parse_coordinates() côté serveur : deux nombres,
  // à point ou à virgule décimale (« 48,4438 ; 1,4817 »), ou la position
  // d'une URL Google Maps (« …/@48.4438,1.4817,17z »). { lat, lng }, ou null
  // si on n'y lit pas un point du globe.
  const NUMBER = /-?\d+(?:[.,]\d+)?/g;
  const URL_POINT = /@(-?\d+\.\d+),(-?\d+\.\d+)/;

  function parsePoint(text) {
    const value = (text || "").trim();
    if (!value) return null;
    const inUrl = value.match(URL_POINT);
    const numbers = inUrl ? [inUrl[1], inUrl[2]] : (value.match(NUMBER) || []);
    if (numbers.length !== 2) return null;
    const [lat, lng] = numbers.map((number) => Number(number.replace(",", ".")));
    if (!(Math.abs(lat) <= 90 && Math.abs(lng) <= 180)) return null;
    return { lat, lng };
  }

  // Le point GPS connu pour ce libellé, { lat, lng }, ou null — lieu inconnu,
  // ou adresse prédéfinie sans coordonnées.
  function point(label) {
    const place = find(label);
    return place && hasPoint(place) ? { lat: Number(place.lat), lng: Number(place.lng) } : null;
  }

  // Pour un lien Google Maps : « lat,lng » ou l'adresse. null si le libellé
  // ne désigne aucun lieu connu.
  function forUrl(label) {
    const place = find(label);
    if (!place) return null;
    return hasPoint(place) ? formatPoint(place) : naturalText(place.address, new Set());
  }

  // Pour l'API JavaScript de Google (Directions, Distance Matrix) : un point
  // { lat, lng }, que Google prend tel quel sans rien chercher, ou l'adresse.
  function forApi(label) {
    const place = find(label);
    if (!place) return null;
    return hasPoint(place) ? { lat: Number(place.lat), lng: Number(place.lng) }
      : naturalText(place.address, new Set());
  }

  // Suggestions pour un champ d'adresse : les adresses prédéfinies dont le
  // nom ou l'adresse contiennent tous les mots tapés. Celles dont le nom
  // commence par la saisie d'abord, puis celles dont le nom la contient.
  function suggest(query, limit) {
    const words = key(query).split(" ").filter(Boolean);
    if (!words.length) return [];
    const typed = words.join(" ");
    return all()
      .map((place) => {
        const name = key(place.name);
        const text = name + " " + key(place.address);
        if (!words.every((word) => text.includes(word))) return null;
        return { place, rank: name.startsWith(typed) ? 0 : name.includes(typed) ? 1 : 2 };
      })
      .filter(Boolean)
      .sort((a, b) => a.rank - b.rank || a.place.name.localeCompare(b.place.name, "fr"))
      .slice(0, limit || 5)
      .map((found) => found.place);
  }

  return {
    all, find, forUrl, forApi, point, suggest, stopParts, setStops, addLegs, parsePoint, formatPoint, key,
    join, split, splitText, splitKnown, stopLabel, label, natural, naturalText, remember, remembered, fullAddress,
    arrange, arrangeField,
  };
})();
