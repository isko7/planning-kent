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
// point que Google reçoit — comme places.stop_points côté serveur. De même
// pour le départ ou l'arrivée d'un trajet posé sur la carte (leg_places.js,
// places.mission_points), qui passe même avant les arrêts.
//
// Google reçoit alors, à la place du nom, les coordonnées GPS (le point
// exact) ou à défaut l'adresse enregistrée — comme « Dépôt KENT » cède
// celle de l'entreprise.
//
// La liste des adresses est rendue dans la page (templates/_places.html) :
// elle est courte, et l'autocomplétion la filtre ainsi sans aller-retour.
window.KentPlaces = (function () {
  // Coupure d'un nom « Ville - Lieu ». Espaces compris : un trait d'union
  // seul fait partie du nom (« Saint-Malo », « Roissy-en-France »).
  const STOP_SEPARATOR = " - ";
  let list = null;
  let stopList = null;
  let stopSource = null;
  // D'autres points lus dans la page au fil de la saisie (départs et
  // arrivées des trajets), consultés avant ceux des arrêts.
  const pointSources = [];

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

  // Arrêts posés sur la carte : { label, address, lat, lng }. Le formulaire
  // les lit dans ses lignes au fil de la saisie (setStopPoints) ; la fiche
  // les reçoit tout faits (#kent-stop-points).
  function stopPoints() {
    if (stopSource || pointSources.length) {
      return pointSources.concat(stopSource ? [stopSource] : []).flatMap((source) => source() || []);
    }
    if (stopList === null) stopList = readJson("kent-stop-points");
    return stopList;
  }

  function setStopPoints(source) {
    stopSource = source;
  }

  function addPoints(source) {
    pointSources.push(source);
  }

  // Même clé que places.place_key() : minuscules, sans accents, un seul
  // espace entre les mots.
  function key(text) {
    return (text || "").trim().toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "")
      .replace(/\s+/g, " ");
  }

  // L'arrêt posé sur la carte que cite ce libellé — par « Ville, Adresse »
  // ou par l'adresse seule —, sous la forme d'un lieu : { name, address,
  // lat, lng }. null sinon.
  function findStop(label) {
    const wanted = key(label);
    if (!wanted) return null;
    const stop = stopPoints().find((s) => key(s.label) === wanted || key(s.address) === wanted);
    return stop ? { name: stop.label, address: stop.address, city: "", lat: stop.lat, lng: stop.lng } : null;
  }

  // L'adresse prédéfinie que désigne ce libellé, ou null.
  function findSaved(label) {
    const wanted = key(label);
    if (!wanted) return null;
    const places = all();
    const named = places.find((place) => key(place.name) === wanted);
    if (named) return named;
    const text = (label || "").trim();
    const cut = text.indexOf(", ");
    if (cut < 0) return null;
    const city = key(text.slice(0, cut));
    const rest = key(text.slice(cut + 2));
    // « Ville, Lieu » : un arrêt qui a reçu un nom « Ville - Lieu » coupé en
    // deux, ou le nom entier en Adresse avec la commune de l'adresse en Ville.
    return places.find((place) => key(place.name) === city + STOP_SEPARATOR + rest)
      || places.find((place) => place.city && key(place.name) === rest && key(place.city) === city)
      || null;
  }

  // Le lieu connu que désigne ce libellé : arrêt posé sur la carte d'abord,
  // adresse prédéfinie ensuite. null si aucun.
  function find(label) {
    return findStop(label) || findSaved(label);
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
    return hasPoint(place) ? formatPoint(place) : place.address;
  }

  // Pour l'API JavaScript de Google (Directions, Distance Matrix) : un point
  // { lat, lng }, que Google prend tel quel sans rien chercher, ou l'adresse.
  function forApi(label) {
    const place = find(label);
    if (!place) return null;
    return hasPoint(place) ? { lat: Number(place.lat), lng: Number(place.lng) } : place.address;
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
    all, find, forUrl, forApi, point, suggest, stopParts, setStopPoints, addPoints, parsePoint, formatPoint,
    key,
  };
})();
