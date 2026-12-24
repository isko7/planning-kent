// Page Devis : le prix d'une prestation d'après ses adresses.
//
// Le trajet passe par les adresses dans l'ordre de la liste, en partant du
// dépôt et en y revenant si les cases « Départ du dépôt » et « Retour au
// dépôt » sont cochées. Google Maps le calcule dans le navigateur — à défaut
// (pas de clé, adresse refusée), TomTom côté serveur, par le point d'entrée
// du Plan de Ramassage. Ses étapes se partagent en trois distances, comme le
// récap kilométrique d'un ordre de mission :
// - à vide : du dépôt à la première adresse, et de la dernière au dépôt —
//   personne à bord ; chaque moitié seulement si sa case est cochée ;
// - à charge : de la première à la dernière adresse ;
// - total : les deux.
// Le prix (hors taxes, TTC à côté) : km total × prix au km total s'il est
// renseigné, sinon km à charge × leur prix + km à vide × le leur.
//
// La route tracée par Google se glisse sur la carte : chaque point de
// passage ainsi ajouté entre dans la liste comme détour (« Détour 1 »…) —
// un point que la route traverse sans s'y arrêter, qui ne change donc ni
// les arrêts ni le partage à vide / à charge, et qui reste au calcul
// suivant comme au rechargement. Sur la carte, un rond bleu marque chaque
// détour : un clic le retire, un glisser le déplace — comme le × de sa
// ligne ou « Retirer les détours », la route se refait aussitôt.
//
// Les adresses acceptent les adresses prédéfinies (écran Adresses), que
// Google reçoit traduites comme partout ailleurs (places.js), et se lisent
// aussi sur un plan de ramassage (KentStopsReader, stops_ocr.js) —
// chaque ligne lue garde ce que le plan disait de l'arrêt (sens, heure,
// voyageurs), pour l'ordre de mission.
//
// « Sauvegarder » enregistre le devis sur le serveur : nom et date de la
// mission, la saisie, le dernier calcul et le plan chargé. Un devis neuf
// garde sa saisie sur l'appareil tant qu'il n'est pas enregistré ; un devis
// enregistré se recharge du serveur, recalculé à l'ouverture, et signale
// ses modifications non enregistrées. « Transformer en OM » l'enregistre
// puis ouvre le formulaire d'ordre de mission pré-rempli.
(function () {
  const page = document.getElementById("quote-page");
  if (!page) return;

  const listEl = document.getElementById("quote-list");
  const template = document.getElementById("quote-stop-template");
  const statusEl = document.getElementById("quote-status");
  const resultEl = document.getElementById("quote-result");
  const mapsLink = document.getElementById("quote-maps-link");
  const dropDetoursButton = document.getElementById("quote-drop-detours");
  const mapEl = document.getElementById("quote-map");
  const mapNote = document.getElementById("quote-map-note");
  const dragHint = document.getElementById("quote-drag-hint");
  const priceLoaded = document.getElementById("quote-price-loaded");
  const priceEmpty = document.getElementById("quote-price-empty");
  const priceTotal = document.getElementById("quote-price-total");
  const runButton = document.getElementById("quote-run");
  const departBox = document.getElementById("quote-depart");
  const returnBox = document.getElementById("quote-return");
  const nameInput = document.getElementById("quote-name");
  const dateInput = document.getElementById("quote-date");
  const shuttleInput = document.getElementById("quote-shuttle");
  // L'état d'enregistrement : sous le nom de la mission et sous la carte.
  const saveStateEls = document.querySelectorAll("[data-save-state]");
  const titleEl = document.getElementById("quote-title");
  const savedEl = document.getElementById("quote-saved");

  const DEPOT = "Dépôt KENT";
  const DEPOT_FOLD = "depot kent";
  const MAX_STOPS = parseInt(page.dataset.maxStops, 10) || 23;
  // Un lien Google Maps (api=1) ne porte que 9 étapes intermédiaires.
  const MAPS_URL_WAYPOINTS = 9;
  const STORAGE_KEY = "kent.quote.v1";
  // Le prix calculé est hors taxes ; TTC = HT × 1,1 (TVA à 10 %, le taux du
  // transport de voyageurs).
  const VAT_FACTOR = 1.1;

  // Distances du résultat affiché, en km — de quoi refaire le prix quand un
  // tarif change, sans relancer l'itinéraire. null : rien de calculé.
  let figures = null;
  // Le résultat affiché, tel que calculé : ses arrêts, ses étapes et ses
  // détours — la route glissée sur la carte s'y compare.
  let currentRoute = null;
  let map = null;
  let overlays = [];
  // Les ronds des détours, à part : ils se replacent sans retracer la route.
  let detourMarkers = [];
  let saveTimer = null;
  // Prix HT affiché (null : pas de prix), enregistré avec le devis.
  let currentPrice = null;

  // Le devis enregistré (null : devis neuf), l'OM qui en a été tiré, et de
  // quoi savoir si la saisie a changé depuis le dernier enregistrement : son
  // instantané, les pages choisies du plan (null : pas encore connues) et un
  // plan remplacé depuis.
  const saved = savedEl ? JSON.parse(savedEl.textContent) : null;
  let quoteId = saved ? saved.id : null;
  const mission = saved ? saved.mission : null;
  let savedLabel = saved && saved.updated ? `Enregistré le ${saved.updated}.` : "";
  let savedSnapshot = null;
  let savedPages = null;
  let fileChanged = false;

  // ----------------------------------------------------------- la liste
  // Une ligne : une adresse (texte cherché par Google ou TomTom), un point
  // GPS posé sur la carte (champ caché « lat,lng ») dont le texte n'est plus
  // qu'un libellé libre, ou un détour : un point de passage glissé sur la
  // carte, que la route traverse sans s'y arrêter (data-pass).
  const rows = () => Array.from(listEl.children);
  const addressOf = (row) => row.querySelector(".quote-stop__address").value.trim();
  const pointField = (row) => row.querySelector(".quote-stop__point");
  const pointOf = (row) => KentPlaces.parsePoint(pointField(row).value);
  const isPass = (row) => row.dataset.pass === "1";
  const filledRows = () => rows().filter(addressOf);
  const addresses = () => filledRows().map(addressOf);
  // Ce que le plan de ramassage disait de l'arrêt d'une ligne lue — sens,
  // date, heure, ville, adresse, voyageurs —, ou null.
  function stopOf(row) {
    try {
      return JSON.parse(row.dataset.stop || "null");
    } catch (e) {
      return null;
    }
  }
  // Les lieux de la liste, dans l'ordre : { label, point, pass, row }.
  const items = () => filledRows().map((row) => ({
    label: addressOf(row), point: pointOf(row), pass: isPass(row) && !!pointOf(row), row,
  }));

  // Une ligne neuve, pas encore placée dans la liste.
  function buildRow(value, point, pass, stop) {
    const row = template.content.cloneNode(true).firstElementChild;
    const input = row.querySelector(".quote-stop__address");
    // Un détour n'a qu'un libellé libre : rien à y remettre en ordre.
    if (value) input.value = pass ? value : KentPlaces.arrange(value);
    if (point) pointField(row).value = point;
    if (pass) row.dataset.pass = "1";
    if (stop) row.dataset.stop = JSON.stringify(stop);
    KentAddress.attach(input, {
      places: true,
      provider: () => page.dataset.addressProvider,
      // Point GPS posé : le texte est un libellé, rien à chercher.
      skip: () => !!pointOf(row),
      onPick: (item) => {
        KentAddress.fill(input, item);
        changed();
      },
    });
    renderRow(row);
    return row;
  }

  function addRow(value, point, pass, stop) {
    if (rows().length >= MAX_STOPS) {
      setStatus(`${MAX_STOPS} adresses au maximum : Google Maps n'en calcule pas plus.`, true);
      return null;
    }
    const row = buildRow(value, point, pass, stop);
    listEl.appendChild(row);
    renumber();
    return row;
  }

  function renderRow(row) {
    renderPointButton(row);
    row.classList.toggle("is-pass", isPass(row));
  }

  // Bouton 📍 d'une ligne : marqué quand elle a son point.
  function renderPointButton(row) {
    const button = row.querySelector(".stop-point-btn");
    const point = pointOf(row);
    button.classList.toggle("is-set", !!point);
    button.setAttribute("aria-pressed", point ? "true" : "false");
    button.title = point
      ? `Point GPS : ${KentPlaces.formatPoint(point, ", ")} — cliquer pour le modifier`
      : "Poser un point GPS sur une carte, avec le libellé voulu";
  }

  // Fenêtre du point GPS (stop_point.js) : libellé et point de la ligne.
  function openPoint(row) {
    if (!window.KentPointPicker) return;
    const point = pointOf(row);
    // Un détour n'a qu'un libellé ; une adresse a sa ville à part.
    const parts = isPass(row) ? { city: "", address: addressOf(row) } : KentPlaces.split(addressOf(row));
    KentPointPicker.open({
      title: "Point GPS",
      labelCaption: "Libellé *",
      withCity: !isPass(row),
      city: parts.city,
      label: parts.address,
      point,
      near: rows().filter((other) => other !== row).map(pointOf),
      onSave: (result) => {
        const label = KentPlaces.join(result.city, result.label);
        row.querySelector(".quote-stop__address").value = label;
        if (result.city) KentPlaces.remember(label, { city: result.city, address: result.label });
        pointField(row).value = KentPlaces.formatPoint(result.point);
        renderPointButton(row);
        if (isPass(row)) detourChanged();
        else changed();
      },
      onRemove: point ? () => {
        // Un détour n'est qu'un point : sans lui, la ligne n'a plus de sens.
        if (isPass(row)) {
          removeDetours([row]);
          return;
        }
        pointField(row).value = "";
        renderRow(row);
        changed();
      } : null,
    });
  }

  // Les arrêts sont numérotés comme leurs repères sur la carte ; un détour
  // porte « ↝ ».
  function renumber() {
    const all = rows();
    let rank = 0;
    all.forEach((row, index) => {
      const badge = row.querySelector(".tour-stop__rank");
      if (isPass(row)) {
        badge.textContent = "↝";
        badge.title = "Détour : la route passe par ce point sans s'y arrêter";
      } else {
        rank += 1;
        badge.textContent = rank;
        badge.title = "";
      }
      row.querySelector(".row-up").disabled = index === 0;
      row.querySelector(".row-down").disabled = index === all.length - 1;
    });
  }

  function moveRow(row, direction) {
    if (direction < 0 && row.previousElementSibling) listEl.insertBefore(row, row.previousElementSibling);
    else if (direction > 0 && row.nextElementSibling) listEl.insertBefore(row.nextElementSibling, row);
    else return;
    changed();
  }

  // Adresse que l'itinéraire n'a pas trouvée : on la montre (null efface la
  // marque).
  function markInvalid(row) {
    rows().forEach((other) => other.classList.remove("is-invalid"));
    if (row) row.classList.add("is-invalid");
  }

  // La liste a changé : le résultat affiché ne lui correspond plus.
  function changed() {
    renumber();
    save();
    if (figures) {
      clearResult();
      setStatus("Adresses modifiées : relancez le calcul du devis.");
    }
  }

  // Un détour retiré ou déplacé ne change pas les arrêts : la route
  // affichée se refait aussitôt, sans attendre « Calculer le devis ».
  function detourChanged() {
    if (!figures) {
      changed();
      return;
    }
    renumber();
    save();
    calculate();
  }

  function removeDetours(list) {
    list.forEach((row) => row.remove());
    if (!rows().length) addRow("");
    detourChanged();
  }

  function moveDetour(row, point) {
    pointField(row).value = KentPlaces.formatPoint(point);
    renderPointButton(row);
    detourChanged();
  }

  function setStatus(text, isError) {
    statusEl.textContent = text || "";
    statusEl.hidden = !text;
    statusEl.classList.toggle("tour-status--error", !!isError);
  }

  // ------------------------------------------------ lieux → Google
  // Un lieu du trajet : { label, point }. Un point posé sur la carte part
  // tel quel. « Dépôt KENT » et les adresses prédéfinies ne sont pas des
  // adresses : Google reçoit leur point GPS ou leur adresse, comme dans le
  // Plan de Ramassage (tours.js:forGoogle).
  function depotOr(label) {
    const folded = label.trim().toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
    return folded === DEPOT_FOLD ? (page.dataset.depotAddress || label) : KentPlaces.natural(label);
  }

  function forGoogle(item) {
    if (item.point) return { lat: item.point.lat, lng: item.point.lng };
    const known = window.KentPlaces && KentPlaces.forApi(item.label);
    return known || depotOr(item.label);
  }

  function forMapsUrl(item) {
    if (item.point) return KentPlaces.formatPoint(item.point);
    const known = window.KentPlaces && KentPlaces.forUrl(item.label);
    return known || depotOr(item.label);
  }

  // Pour TomTom (serveur) : un point voyage en « lat,lng », que le serveur
  // reconnaît (places.coordinates_in) ; le reste en libellé, qu'il traduit
  // lui-même (dépôt, adresses prédéfinies).
  const forServer = (item) => (item.point ? KentPlaces.formatPoint(item.point) : item.label);

  function googleAvailable() {
    return !!(window.google && google.maps && google.maps.DirectionsService);
  }

  // --------------------------------------------------------- l'itinéraire
  // Le trajet : les lieux de la liste, encadrés par le dépôt selon les deux
  // cases. Chaque point est un arrêt (`stop`) ou un détour que la route
  // traverse ; Google part et arrive toujours à un arrêt, un détour en tête
  // ou en fin de trajet en devient donc un. `segments` : une entrée par étape
  // d'un arrêt au suivant, avec ses détours et l'arrêt qui la termine — de
  // quoi replacer dans la liste ceux qu'on glisse sur la carte.
  function trip(list) {
    const depart = departBox.checked;
    const back = returnBox.checked;
    const depot = () => ({ label: DEPOT, point: null, pass: false, row: null });
    const points = (depart ? [depot()] : [])
      .concat(list.map((item) => Object.assign({}, item)), back ? [depot()] : []);
    points.forEach((point, index) => {
      point.stop = !point.pass || index === 0 || index === points.length - 1;
    });
    const segments = [];
    let passes = [];
    points.slice(1).forEach((point) => {
      if (!point.stop) {
        passes.push(point);
        return;
      }
      segments.push({ passes, end: point });
      passes = [];
    });
    return { points, segments, depart, back };
  }

  const toPoint = (latLng) => ({
    lat: typeof latLng.lat === "function" ? latLng.lat() : latLng.lat,
    lng: typeof latLng.lng === "function" ? latLng.lng() : latLng.lng,
  });

  // Chaque fournisseur rend { legsKm, positions, draw } : la longueur de
  // chaque étape (d'un arrêt au suivant — un détour n'en crée pas), la
  // position de chaque arrêt, et de quoi tracer la carte. Google rend aussi,
  // étape par étape, ses points de passage (`vias`), et sa route se glisse.
  function fromGoogle(result) {
    const legs = result.routes[0].legs || [];
    return {
      legsKm: legs.map((leg) => leg.distance.value / 1000),
      // Un arrêt au départ de chaque étape, plus l'arrivée de la dernière.
      positions: legs.map((leg) => leg.start_location).concat([legs[legs.length - 1].end_location]),
      vias: viasOf(result),
      draggable: true,
      draw: (route) => drawGoogle(result, route),
    };
  }

  // Les points de passage de chaque étape d'une route de Google : ceux que
  // portent ses étapes (via_waypoints), à défaut ceux de la requête qui l'a
  // donnée — celle que la carte refait à chaque glisser.
  function viasOf(result) {
    const legs = result.routes[0].legs || [];
    const fromLegs = legs.map((leg) => (leg.via_waypoints || []).map(toPoint));
    const request = result.request;
    if (fromLegs.some((list) => list.length) || !request || !Array.isArray(request.waypoints)) return fromLegs;
    const vias = legs.map(() => []);
    let index = 0;
    request.waypoints.forEach((waypoint) => {
      if (waypoint.stopover !== false) {
        index += 1;
        return;
      }
      const point = locationPoint(waypoint.location);
      if (point && vias[index]) vias[index].push(point);
    });
    return vias;
  }

  // Le lieu d'un point de passage de requête : LatLng, { lat, lng }, ou un
  // lieu qui porte sa position. null pour un texte (une adresse).
  function locationPoint(location) {
    if (!location || typeof location !== "object") return null;
    if (location.location) return locationPoint(location.location);
    return location.lat !== undefined ? toPoint(location) : null;
  }

  function viaGoogle(plan) {
    const points = plan.points;
    return new Promise((resolve, reject) => {
      new google.maps.DirectionsService().route({
        origin: forGoogle(points[0]),
        destination: forGoogle(points[points.length - 1]),
        waypoints: points.slice(1, -1).map((point) => ({ location: forGoogle(point), stopover: point.stop })),
        optimizeWaypoints: false,
        travelMode: google.maps.TravelMode.DRIVING,
        region: "fr",
      }, (result, status) => {
        if (status !== "OK" || !result) {
          reject(new Error(status || "ZERO_RESULTS"));
          return;
        }
        resolve(fromGoogle(result));
      });
    });
  }

  async function viaTomTom(plan) {
    const body = new FormData();
    plan.points.forEach((point) => {
      body.append("address", forServer(point));
      body.append("full", point.point ? "" : KentPlaces.fullAddress(point.label));
    });
    const resp = await fetch(page.dataset.routeUrl, { method: "POST", body });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data.ok) {
      const failed = data.failed_index != null ? plan.points[data.failed_index] : null;
      if (failed) markInvalid(failed.row);
      throw new Error(data.error || "Itinéraire TomTom indisponible.");
    }
    // TomTom s'arrête à chaque point envoyé : l'étape qui mène à un détour
    // s'ajoute à la suivante, pour retrouver une étape par arrêt.
    const legsKm = [];
    let pending = 0;
    data.legs.forEach((leg, index) => {
      pending += leg.km;
      if (plan.points[index + 1].stop) {
        legsKm.push(pending);
        pending = 0;
      }
    });
    return {
      legsKm,
      positions: data.points.filter((_, index) => plan.points[index].stop),
      draggable: false,
      draw: (route) => drawTomTom(data, route),
    };
  }

  // Google n'a pas répondu : pourquoi, en une phrase.
  function googleFailure(error) {
    if (["REQUEST_DENIED", "OVER_QUERY_LIMIT", "OVER_DAILY_LIMIT"].includes(error.message)) {
      return "Itinéraire Google indisponible (API Directions non activée, ou quota atteint)";
    }
    if (error.message === "NOT_FOUND") return "Google Maps ne trouve pas l'une des adresses";
    if (error.message === "ZERO_RESULTS") return "Google Maps ne trouve pas de route entre ces adresses";
    return `Itinéraire Google indisponible (${error.message})`;
  }

  async function calculate() {
    rows().forEach((row) => { if (!addressOf(row)) row.remove(); });
    if (!rows().length) addRow("");
    renumber();
    const stops = items();
    if (stops.length < 2) {
      setStatus("Saisissez au moins deux adresses : la première prise en charge et la dernière dépose.", true);
      return;
    }
    runButton.disabled = true;
    markInvalid(null);
    setStatus("Calcul de l'itinéraire…");
    const plan = trip(stops);
    try {
      let route = null;
      let note = "";
      if (googleAvailable()) {
        try {
          route = await viaGoogle(plan);
        } catch (e) {
          note = googleFailure(e);
        }
      }
      if (!route) {
        if (!page.dataset.hasTomtom) {
          throw new Error((note ? note + ". " : "") + "Calcul impossible : ni Google Maps ni TomTom ne sont disponibles.");
        }
        if (note) setStatus(note + " : calcul par TomTom…");
        route = await viaTomTom(plan);
        if (note) note += " : distances calculées par TomTom.";
      }
      showResult(Object.assign(route, plan), note);
      setStatus("");
    } catch (e) {
      clearResult();
      setStatus(e.message, true);
    } finally {
      runButton.disabled = false;
    }
  }

  // ------------------------------------------------------------ le résultat
  const round1 = (km) => Math.round(km * 10) / 10;
  const formatKm = (km) => km.toLocaleString("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + " km";
  const formatEuro = (value) => value.toLocaleString("fr-FR", { style: "currency", currency: "EUR" });

  // Les trois distances, arrondies au dixième de kilomètre. À vide : la
  // première étape (depuis le dépôt) et la dernière (vers le dépôt), chacune
  // seulement si le trajet passe par le dépôt de ce côté. Le total est la
  // somme des deux autres telles qu'affichées : le devis se relit sans écart.
  function split(route) {
    const legs = route.legsKm;
    const sum = (list) => list.reduce((total, km) => total + km, 0);
    const empty = round1((route.depart ? legs[0] : 0) + (route.back ? legs[legs.length - 1] : 0));
    const loaded = round1(sum(legs.slice(route.depart ? 1 : 0, legs.length - (route.back ? 1 : 0))));
    return { empty, loaded, total: round1(empty + loaded) };
  }

  // Ce que couvre le transport à vide, selon les deux cases.
  function emptyHint(route) {
    if (route.depart && route.back) return "dépôt → 1re adresse, dernière → dépôt";
    if (route.depart) return "dépôt → 1re adresse";
    if (route.back) return "dernière adresse → dépôt";
    return "sans passage au dépôt";
  }

  // `redraw` faux : la carte montre déjà cette route (glissée à la main).
  function showResult(route, note, redraw = true) {
    currentRoute = route;
    figures = split(route);
    resultEl.hidden = false;
    document.getElementById("quote-km-empty").textContent = formatKm(figures.empty);
    document.getElementById("quote-km-loaded").textContent = formatKm(figures.loaded);
    document.getElementById("quote-km-total").textContent = formatKm(figures.total);
    document.getElementById("quote-empty-hint").textContent = emptyHint(route);
    // Sous chaque arrêt, l'étape qui en part ; la dernière rentre au dépôt
    // si la case est cochée, sinon le trajet s'arrête là. Un détour n'a pas
    // d'étape à lui : sa route compte dans celle qu'il jalonne.
    rows().forEach((row) => { row.querySelector(".tour-stop__leg").textContent = ""; });
    const stopsInList = route.points.filter((point) => point.stop && point.row);
    stopsInList.forEach((point, index) => {
      const km = route.legsKm[index + (route.depart ? 1 : 0)];
      const last = index === stopsInList.length - 1;
      point.row.querySelector(".tour-stop__leg").textContent = km == null || (last && !route.back) ? ""
        : `↓ ${formatKm(km)}${last ? " jusqu'au dépôt" : ""}`;
    });
    renderPrice();
    mapNote.textContent = note || "";
    if (redraw && ensureMap()) route.draw(route);
    placeDetourMarkers(route);
    dragHint.hidden = !(route.draggable && map);
    dropDetoursButton.hidden = !rows().some(isPass);
    updateMapsLink(route.points);
  }

  // Deux listes de points de passage identiques, à une dizaine de mètres
  // près (Google peut rendre un point un rien déplacé).
  const near = (a, b) => Math.abs(a.lat - b.lat) < 1e-4 && Math.abs(a.lng - b.lng) < 1e-4;
  const samePoints = (a, b) => a.length === b.length
    && a.every((list, index) => list.length === b[index].length && list.every((p, i) => near(p, b[index][i])));
  const sameKm = (a, b) => a.length === b.length && a.every((km, index) => Math.abs(km - b[index]) < 0.001);

  // La route a été glissée sur la carte : Google y a ajouté (ou déplacé) des
  // points de passage. Ils entrent dans la liste comme détours, à leur place
  // — avant l'arrêt qui termine leur étape —, et les distances suivent dès
  // que le glisser se termine, sans nouveau calcul : la réponse de Google
  // les donne déjà. Les kilomètres suivent même si aucun point de passage
  // ne se lit dans la réponse.
  function routeDragged(result) {
    const route = currentRoute;
    if (!route || !result || !result.routes) return;
    const dragged = fromGoogle(result);
    const known = route.segments.map((segment) => segment.passes.map((pass) => pass.point));
    const moved = dragged.vias.length === known.length && !samePoints(dragged.vias, known);
    if (!moved && sameKm(dragged.legsKm, route.legsKm)) return;  // la route affichée, rien de neuf
    if (moved) replaceDetours(route, dragged.vias);
    showResult(Object.assign(dragged, trip(items())), mapNote.textContent, false);
    setStatus("Route modifiée sur la carte : distances et prix recalculés.");
  }

  // Les détours de la liste, remplacés par ceux de la route glissée. Un
  // détour resté à sa place garde son libellé.
  function replaceDetours(route, vias) {
    const previous = route.segments.flatMap((segment) => segment.passes);
    previous.forEach((pass) => pass.row.remove());
    const reused = new Set();
    const fresh = [];
    vias.forEach((points, index) => {
      const end = route.segments[index] ? route.segments[index].end.row : null;  // null : retour au dépôt
      points.forEach((point) => {
        const same = previous.find((pass) => !reused.has(pass) && near(pass.point, point));
        if (same) reused.add(same);
        const row = buildRow(same ? same.label : "", KentPlaces.formatPoint(point), true);
        listEl.insertBefore(row, end && end.isConnected ? end : null);
        if (!same) fresh.push(row);
      });
    });
    // Les nouveaux détours prennent les premiers numéros libres.
    const taken = new Set(rows().map(addressOf));
    let number = 0;
    fresh.forEach((row) => {
      do { number += 1; } while (taken.has(`Détour ${number}`));
      row.querySelector(".quote-stop__address").value = `Détour ${number}`;
    });
    renumber();
    save();
  }

  function clearResult() {
    currentRoute = null;
    figures = null;
    resultEl.hidden = true;
    mapsLink.hidden = true;
    rows().forEach((row) => { row.querySelector(".tour-stop__leg").textContent = ""; });
    clearMap();
  }

  // Prix au km lu dans un champ : la virgule décimale est acceptée. null
  // pour un champ vide, NaN pour une saisie illisible.
  function readPrice(input) {
    const text = input.value.replace(/\s/g, "").replace(",", ".");
    if (!text) return null;
    const value = Number(text);
    return Number.isFinite(value) && value >= 0 ? value : NaN;
  }

  // Les trois tarifs au km, dans l'ordre des champs : leur champ, et ce
  // qu'ils facturent.
  const TARIFFS = [
    { key: "loaded", field: priceLoaded, name: "à charge" },
    { key: "empty", field: priceEmpty, name: "à vide" },
    { key: "total", field: priceTotal, name: "total" },
  ];

  // Quels tarifs s'appliquent, et le prix qui en découle. Le prix km total,
  // s'il est renseigné, l'emporte sur les deux autres ; sinon le prix
  // additionne la part à charge et la part à vide, chacune si son tarif est
  // renseigné. Les pastilles « pris en compte » suivent la saisie, résultat
  // calculé ou non.
  function renderPrice() {
    TARIFFS.forEach((tariff) => {
      tariff.price = readPrice(tariff.field);
      tariff.field.classList.toggle("is-invalid", Number.isNaN(tariff.price));
    });
    const given = TARIFFS.filter((tariff) => tariff.price != null && !Number.isNaN(tariff.price));
    const total = given.find((tariff) => tariff.key === "total");
    const applied = total ? [total] : given;
    TARIFFS.forEach((tariff) => {
      page.querySelector(`[data-applied="${tariff.key}"]`).hidden = !applied.includes(tariff);
    });

    const amount = document.getElementById("quote-price-amount");
    const ttcBox = document.getElementById("quote-price-ttc-box");
    const basis = document.getElementById("quote-price-basis");
    currentPrice = null;
    if (!figures) return;
    if (!applied.length) {
      amount.textContent = "—";
      ttcBox.hidden = true;
      basis.textContent = TARIFFS.some((tariff) => Number.isNaN(tariff.price))
        ? "Prix au km illisible : un nombre, par exemple 2,10."
        : "Renseignez un prix au km pour obtenir le prix.";
      return;
    }
    const value = applied.reduce((sum, tariff) => sum + figures[tariff.key] * tariff.price, 0);
    // Prix HT arrondi au centime, puis le TTC calculé sur ce HT arrondi :
    // les deux montants affichés se recoupent (HT × 1,1).
    const ht = Math.round(value * 100) / 100;
    currentPrice = ht;
    amount.textContent = formatEuro(ht);
    document.getElementById("quote-price-ttc").textContent = formatEuro(Math.round(ht * VAT_FACTOR * 100) / 100);
    ttcBox.hidden = false;
    const parts = applied.map((tariff) =>
      `${formatKm(figures[tariff.key])} ${tariff.name} × ${formatEuro(tariff.price)}/km`);
    const ignored = total ? given.filter((tariff) => tariff !== total) : [];
    basis.textContent = (total ? "Prix au km total pris en compte : " : "Pris en compte : ")
      + parts.join(" + ")
      + (ignored.length === 1 ? ` — le prix au km ${ignored[0].name}, renseigné aussi, n'est pas appliqué.`
        : ignored.length > 1 ? " — les prix au km à charge et à vide, renseignés aussi, ne sont pas appliqués."
          : ".");
  }

  // ------------------------------------------------------------- la carte
  function ensureMap() {
    if (map) return map;
    if (!(window.google && google.maps && google.maps.Map)) {
      mapEl.hidden = true;
      return null;
    }
    mapEl.hidden = false;
    map = new google.maps.Map(mapEl, {
      center: { lat: 46.9, lng: 2.4 }, zoom: 6, mapTypeControl: false, streetViewControl: false,
    });
    return map;
  }

  function clearMap() {
    overlays.concat(detourMarkers).forEach((overlay) => overlay.setMap(null));
    overlays = [];
    detourMarkers = [];
  }

  // Un rond bleu par détour, posé au-dessus de la poignée que Google trace
  // sur la route glissée : un clic le retire, un glisser le déplace.
  function placeDetourMarkers(route) {
    detourMarkers.forEach((marker) => marker.setMap(null));
    detourMarkers = [];
    if (!map) return;
    route.points.filter((point) => !point.stop && point.row && point.point).forEach((point) => {
      // Au-dessus de tout, et plus large que la poignée blanche de Google
      // qu'il recouvre : c'est lui qui reçoit le clic.
      const marker = new google.maps.Marker({
        position: point.point, map, draggable: true, cursor: "pointer",
        zIndex: (google.maps.Marker.MAX_ZINDEX || 1000000) + 1,
        title: `${point.label} : cliquer pour le retirer, glisser pour le déplacer`,
        label: { text: "×", color: "#ffffff", fontSize: "15px", fontWeight: "700" },
        icon: { path: google.maps.SymbolPath.CIRCLE, scale: 10, fillColor: "#1d63d8", fillOpacity: 1,
                strokeColor: "#ffffff", strokeWeight: 2 },
      });
      marker.addListener("click", () => removeDetours([point.row]));
      marker.addListener("dragend", (e) => moveDetour(point.row, toPoint(e.latLng)));
      detourMarkers.push(marker);
    });
  }

  // Repères : « D » pour le dépôt (un seul, départ et retour se confondent),
  // puis les adresses numérotées comme la liste.
  function placeMarkers(route) {
    const positions = route.positions;
    const end = positions.length - (route.back ? 1 : 0);
    if (route.depart || route.back) {
      const depot = route.depart ? positions[0] : positions[positions.length - 1];
      overlays.push(new google.maps.Marker({ position: depot, map, label: "D", title: DEPOT }));
    }
    positions.slice(route.depart ? 1 : 0, end).forEach((position, index) => {
      overlays.push(new google.maps.Marker({ position, map, label: String(index + 1), title: `${index + 1}` }));
    });
  }

  // Route de Google : elle se glisse à la souris (ou au doigt) pour passer
  // par une autre route ; routeDragged en tire les détours.
  function drawGoogle(result, route) {
    clearMap();
    const renderer = new google.maps.DirectionsRenderer({
      map, directions: result, suppressMarkers: true, draggable: true,
    });
    renderer.addListener("directions_changed", () => routeDragged(renderer.getDirections()));
    overlays.push(renderer);
    placeMarkers(route);
  }

  function drawTomTom(data, route) {
    clearMap();
    overlays.push(new google.maps.Polyline({
      path: data.path, map, strokeColor: "#1d63d8", strokeOpacity: .85, strokeWeight: 5,
    }));
    placeMarkers(route);
    const bounds = new google.maps.LatLngBounds();
    data.path.concat(data.points).forEach((point) => bounds.extend(point));
    map.fitBounds(bounds, 48);
  }

  // « Ouvrir dans Google Maps » : le même trajet, dépôt compris selon les
  // cases, pour la navigation.
  function updateMapsLink(points) {
    const places = points.map(forMapsUrl);
    const between = places.slice(1, -1);
    const params = new URLSearchParams({
      api: "1", travelmode: "driving", origin: places[0], destination: places[places.length - 1],
    });
    if (between.length) params.set("waypoints", between.slice(0, MAPS_URL_WAYPOINTS).join("|"));
    mapsLink.href = "https://www.google.com/maps/dir/?" + params.toString();
    mapsLink.hidden = false;
    const dropped = between.length - MAPS_URL_WAYPOINTS;
    mapsLink.title = dropped > 0
      ? `Un lien Google Maps ne porte que ${MAPS_URL_WAYPOINTS} étapes : les ${dropped} dernières n'y seront pas.`
      : "Ouvrir cet itinéraire dans Google Maps";
  }

  // ------------------------------------------------- plan de ramassage
  // Même lecture que le formulaire OM : texte du PDF, sinon OCR, puis
  // adresses confirmées auprès du fournisseur de recherche d'adresse.
  const fileInput = document.getElementById("attach-file");
  const pagesInput = document.getElementById("attach-pages");
  const readBox = document.getElementById("quote-read");
  const readButton = document.getElementById("quote-read-run");
  const readStatus = document.getElementById("quote-read-status");

  function sayRead(text, isError) {
    readStatus.textContent = text;
    readStatus.classList.toggle("is-error", !!isError);
  }

  function providerName() {
    return page.dataset.addressProvider === "google" && KentAddress.googleReady()
      ? "Google" : "la Base Adresse Nationale";
  }

  // Un arrêt du plan sur une ligne : « Ville, adresse ». Google et TomTom le
  // reçoivent dans l'ordre postal (places.js:natural) ; la ville et l'adresse
  // lues restent connues séparément.
  function stopLine(stop) {
    const line = KentPlaces.join(stop.city, stop.address);
    if (stop.city && stop.address) KentPlaces.remember(line, { city: stop.city, address: stop.address });
    return line;
  }
  // Ce que la ligne garde de l'arrêt lu, pour l'ordre de mission : sa ville
  // et son adresse ne servent que tant que la ligne n'est pas retouchée
  // (missions._quote_stops).
  const stopDetails = (stop) => ({
    type: stop.type, date: stop.date || "", time: stop.time || "",
    city: stop.city || "", address: stop.address || "", count: stop.count == null ? null : stop.count,
  });

  async function readPlan() {
    const file = fileInput.files[0];
    if (!file) {
      sayRead("Choisissez d'abord un fichier.", true);
      return;
    }
    readButton.disabled = true;
    try {
      const { stops, date, name, shuttle } = await KentStopsReader.read(file, { pages: pagesInput.value, say: sayRead });
      if (!stops.length) {
        sayRead("Aucun arrêt reconnu sur cette page.", true);
        return;
      }
      const typed = addresses().length;
      if (typed && !confirm(`Remplacer les ${typed} adresse(s) de la liste par les ${stops.length} arrêts lus sur la page ?`)) {
        sayRead("");
        return;
      }
      sayRead(`Vérification des adresses auprès de ${providerName()}…`);
      const confirmed = await KentStopsReader.verify(
        stops, (query) => KentAddress.suggest(query, page.dataset.addressProvider));
      rows().forEach((row) => row.remove());
      const kept = stops.slice(0, MAX_STOPS);
      kept.forEach((stop) => addRow(stopLine(stop), "", false, stopDetails(stop)));
      // Le nom, la date et la navette du plan, si la mission ne les a pas encore.
      if (date && !dateInput.value) dateInput.value = date;
      if (name && !nameInput.value.trim()) nameInput.value = name;
      if (shuttle && !shuttleInput.value.trim()) shuttleInput.value = shuttle;
      renderTitle();
      changed();
      const s = confirmed > 1 ? "s" : "";
      sayRead(`${kept.length} adresses ajoutées, ${confirmed} confirmée${s} par ${providerName()} — `
        + "vérifiez-les avant de calculer."
        + (stops.length > kept.length ? ` ${MAX_STOPS} au maximum : les suivantes sont laissées de côté.` : ""));
    } catch (e) {
      sayRead("Lecture impossible : " + e.message, true);
    } finally {
      readButton.disabled = false;
    }
  }

  // ---------------------------------------------------------- mémorisation
  // La saisie de la page : les lignes (libellé, point, détour, arrêt lu),
  // les cases du dépôt et les tarifs. C'est ce que le serveur enregistre
  // (colonne quotes.data) et ce qu'un devis neuf garde sur l'appareil.
  function state() {
    return {
      rows: rows().map((row) => {
        const entry = { label: addressOf(row) };
        // Ville et texte complet d'une adresse choisie dans les suggestions.
        const known = KentPlaces.remembered(entry.label);
        if (known) {
          entry.city = known.city;
          entry.full = known.full;
        }
        if (pointField(row).value) entry.point = pointField(row).value;
        if (isPass(row)) entry.pass = true;
        const stop = stopOf(row);
        if (stop) entry.stop = stop;
        return entry;
      }),
      depart: departBox.checked,
      back: returnBox.checked,
      priceLoaded: priceLoaded.value,
      priceEmpty: priceEmpty.value,
      priceTotal: priceTotal.value,
      shuttle: shuttleInput.value.trim(),
    };
  }

  function applyState(data, name, date) {
    let list = Array.isArray(data.rows) ? data.rows : null;
    // Saisie gardée sur l'appareil avant les devis enregistrés : trois listes.
    if (!list && Array.isArray(data.addresses)) {
      const points = Array.isArray(data.points) ? data.points : [];
      const passes = Array.isArray(data.passes) ? data.passes : [];
      list = data.addresses.map((label, index) => ({ label, point: points[index], pass: passes[index] }));
    }
    list = (list || []).filter((entry) => entry && typeof entry === "object").slice(0, MAX_STOPS);
    (list.length ? list : [{}, {}]).forEach((entry) => {
      const stop = entry.stop && typeof entry.stop === "object" ? entry.stop : null;
      let label = String(entry.label || "");
      // Devis enregistré quand un arrêt lu s'écrivait « adresse, ville ».
      if (stop && stop.city && label === KentPlaces.join(stop.address, stop.city)) label = stopLine(stop);
      const parts = KentPlaces.splitKnown(label, entry.city);
      if (parts) KentPlaces.remember(label, Object.assign({ full: entry.full }, parts));
      addRow(label, entry.point || "", !!entry.pass && !!entry.point, stop);
    });
    // Cases cochées par défaut : absentes d'une saisie plus ancienne.
    departBox.checked = data.depart !== false;
    returnBox.checked = data.back !== false;
    priceLoaded.value = data.priceLoaded || "";
    priceEmpty.value = data.priceEmpty || "";
    priceTotal.value = data.priceTotal || "";
    shuttleInput.value = data.shuttle || "";
    nameInput.value = name || "";
    dateInput.value = date || "";
    renderTitle();
  }

  // Un devis neuf : enregistrement sur l'appareil différé de 400 ms (une
  // frappe n'écrit pas à chaque touche) ; une écriture encore en attente
  // part quand la page se ferme ou se recharge (« pagehide »), pour ne rien
  // perdre d'un dernier changement. Un devis enregistré n'écrit rien sur
  // l'appareil : il signale seulement ses modifications.
  function save() {
    renderSaveState();
    if (quoteId) return;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(writeStorage, 400);
  }

  function flushSave() {
    if (saveTimer === null) return;
    clearTimeout(saveTimer);
    writeStorage();
  }

  function writeStorage() {
    saveTimer = null;
    if (quoteId) return;
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(Object.assign(
        { name: nameInput.value, date: dateInput.value }, state())));
    } catch (e) { /* navigation privée, stockage bloqué : tant pis */ }
  }

  function restore() {
    if (saved) {
      applyState(saved.data || {}, saved.name, saved.mission_date);
      return;
    }
    let draft = null;
    try {
      draft = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    } catch (e) { draft = null; }
    draft = draft && typeof draft === "object" ? draft : {};
    applyState(draft, draft.name, draft.date);
  }

  // ------------------------------------------------------- enregistrement
  const snapshot = () => JSON.stringify([nameInput.value.trim(), dateInput.value, state()]);

  function isDirty() {
    return fileChanged || snapshot() !== savedSnapshot
      || (savedPages !== null && pagesInput.value !== savedPages);
  }

  function renderTitle() {
    const name = nameInput.value.trim() || (quoteId ? "Devis sans nom" : "Nouveau devis");
    titleEl.textContent = name;
    document.title = `${name} — Transports KENT`;
  }

  // Enregistré ou non, et l'OM tiré du devis — ou l'erreur d'un envoi.
  function renderSaveState(error) {
    const dirty = !!quoteId && isDirty();
    saveStateEls.forEach((el) => {
      el.replaceChildren(error
        || (!quoteId ? "Pas encore enregistré : la saisie reste sur cet appareil en attendant."
          : dirty ? "Modifications non enregistrées." : savedLabel));
      el.classList.toggle("is-dirty", dirty && !error);
      el.classList.toggle("is-error", !!error);
      if (mission) {
        const link = document.createElement("a");
        link.href = mission.url;
        link.textContent = mission.reference;
        el.append(" Ordre de mission créé depuis ce devis : ", link, ".");
      }
    });
  }

  const actionButtons = () => document.querySelectorAll("[data-quote-save], [data-quote-om]");
  let saving = null;

  // « Sauvegarder » : le devis part au serveur, plan compris s'il a changé
  // depuis le dernier enregistrement. Un devis neuf prend alors son adresse
  // (/devis/<id>) et quitte l'appareil. Renvoie la réponse du serveur, ou
  // null en cas d'échec (message affiché).
  function saveQuote() {
    if (saving) return saving;
    saving = (async () => {
      actionButtons().forEach((button) => { button.disabled = true; });
      try {
        const body = new FormData();
        body.append("name", nameInput.value.trim());
        body.append("mission_date", dateInput.value);
        body.append("data", JSON.stringify(state()));
        if (figures) {
          body.append("km_empty", figures.empty);
          body.append("km_loaded", figures.loaded);
          body.append("km_total", figures.total);
        }
        if (currentPrice != null) body.append("price", currentPrice);
        const file = fileInput.files[0];
        if (file && fileChanged) body.append("file", file);
        body.append("pages", file ? pagesInput.value : "");
        const resp = await fetch(page.dataset.saveUrl, { method: "POST", body });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || !data.ok) {
          throw new Error(data.error || (resp.status === 413
            ? "Plan de ramassage trop volumineux pour être enregistré."
            : `Enregistrement impossible (erreur ${resp.status}).`));
        }
        if (!quoteId) {
          clearTimeout(saveTimer);
          saveTimer = null;
          try { localStorage.removeItem(STORAGE_KEY); } catch (e) { /* rien à effacer */ }
          history.replaceState(null, "", data.url);
        }
        quoteId = data.id;
        page.dataset.saveUrl = data.save_url;
        fileChanged = false;
        savedPages = file ? pagesInput.value : null;
        savedSnapshot = snapshot();
        savedLabel = `Enregistré à ${new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}.`;
        renderTitle();
        renderSaveState();
        return data;
      } catch (e) {
        renderSaveState(e.message);
        return null;
      } finally {
        actionButtons().forEach((button) => { button.disabled = false; });
        saving = null;
      }
    })();
    return saving;
  }

  // « Transformer en OM » : enregistrer, puis ouvrir le formulaire d'ordre
  // de mission pré-rempli (missions.new_mission_from_quote).
  async function toMission() {
    if (!filledRows().some((row) => !isPass(row))) {
      renderSaveState("Ajoutez au moins une adresse : ce seront les arrêts de l'ordre de mission.");
      return;
    }
    if (mission && !confirm(`Un ordre de mission a déjà été créé depuis ce devis (${mission.reference}). En créer un autre ?`)) {
      return;
    }
    const done = await saveQuote();
    if (done) window.location.href = done.om_url;
  }

  // « Tout vider » : un devis vide. Celui d'un devis neuf est remis à zéro
  // sur place, brouillon de l'appareil compris ; un devis enregistré n'est
  // pas touché : la page passe à un devis neuf.
  function resetAll() {
    if (quoteId) {
      if (!confirm("Repartir d'un devis vide ? Le devis enregistré n'est pas modifié.")) return;
      try { localStorage.removeItem(STORAGE_KEY); } catch (e) { /* rien à effacer */ }
      window.location.href = page.dataset.newUrl;
      return;
    }
    if (!confirm("Tout vider : nom, date, plan de ramassage, adresses et tarifs ?")) return;
    rows().forEach((row) => row.remove());
    applyState({}, "", "");
    if (window.KentAttachment) KentAttachment.clear();
    readBox.hidden = true;
    sayRead("");
    fileChanged = false;
    savedPages = null;
    markInvalid(null);
    clearResult();
    setStatus("");
    renderPrice();
    clearTimeout(saveTimer);
    saveTimer = null;
    try { localStorage.removeItem(STORAGE_KEY); } catch (e) { /* rien à effacer */ }
    renderSaveState();
  }

  function clearAll() {
    if (!confirm("Vider la liste des adresses ?")) return;
    rows().forEach((row) => row.remove());
    addRow("");
    addRow("");
    clearResult();
    setStatus("");
    save();
  }

  // ------------------------------------------------------------------ init
  restore();
  renderPrice();
  // Un devis enregistré se montre calculé, carte comprise.
  if (saved && items().length >= 2) calculate();
  savedSnapshot = snapshot();
  renderSaveState();
  window.addEventListener("pagehide", flushSave);
  // Quitter un devis enregistré modifié : le navigateur demande confirmation.
  window.addEventListener("beforeunload", (e) => {
    if (quoteId && isDirty()) {
      e.preventDefault();
      e.returnValue = "";
    }
  });
  document.querySelectorAll("[data-quote-save]").forEach((button) => button.addEventListener("click", saveQuote));
  document.querySelectorAll("[data-quote-om]").forEach((button) => button.addEventListener("click", toMission));
  [nameInput, dateInput, shuttleInput].forEach((field) => field.addEventListener("input", () => {
    renderTitle();
    save();
  }));

  document.getElementById("quote-add").addEventListener("click", () => {
    const row = addRow("");
    if (row) row.querySelector(".quote-stop__address").focus();
  });
  // Point intermédiaire : une ligne neuve, posée aussitôt sur la carte.
  document.getElementById("quote-add-point").addEventListener("click", () => {
    const row = addRow("");
    if (row) openPoint(row);
  });
  document.getElementById("quote-clear").addEventListener("click", clearAll);
  document.querySelectorAll("[data-quote-reset]").forEach((button) => button.addEventListener("click", resetAll));
  dropDetoursButton.addEventListener("click", () => removeDetours(rows().filter(isPass)));
  runButton.addEventListener("click", calculate);
  [priceLoaded, priceEmpty, priceTotal].forEach((field) => field.addEventListener("input", () => {
    renderPrice();
    save();
  }));
  // Départ / retour au dépôt : le trajet change, le résultat ne vaut plus.
  [departBox, returnBox].forEach((box) => box.addEventListener("change", changed));
  // Un plan choisi ou déposé remplace celui du devis ; celui que la page
  // recharge (« preloaded ») est déjà enregistré, avec ses pages, que l'on
  // ne compare qu'une fois les miniatures en place.
  fileInput.addEventListener("attachment-file", (e) => {
    readBox.hidden = false;
    sayRead("");
    if (!(e.detail && e.detail.preloaded)) {
      fileChanged = true;
      savedPages = null;
    }
    renderSaveState();
  });
  fileInput.addEventListener("attachment-ready", (e) => {
    if (e.detail && e.detail.preloaded) savedPages = pagesInput.value;
    renderSaveState();
  });
  fileInput.addEventListener("attachment-pages", () => renderSaveState());
  readButton.addEventListener("click", readPlan);

  listEl.addEventListener("click", (e) => {
    const row = e.target.closest("li");
    if (!row) return;
    if (e.target.matches(".row-remove")) {
      if (isPass(row)) {
        removeDetours([row]);
        return;
      }
      row.remove();
      if (!rows().length) addRow("");
      changed();
    } else if (e.target.matches(".row-up")) moveRow(row, -1);
    else if (e.target.matches(".row-down")) moveRow(row, 1);
    else if (e.target.closest(".stop-point-btn")) openPoint(row);
  });
  listEl.addEventListener("input", (e) => {
    if (e.target.matches(".quote-stop__address")) changed();
  });
  // Adresse tapée « adresse, ville » : remise dans l'ordre en quittant le
  // champ — le trajet, lui, n'a pas changé.
  listEl.addEventListener("change", (e) => {
    if (!e.target.matches(".quote-stop__address") || isPass(e.target.closest("li"))) return;
    KentPlaces.arrangeField(e.target);
    save();
  });
  // Entrée dans une adresse : passer à la suivante (et la créer au besoin).
  listEl.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || !e.target.matches(".quote-stop__address")) return;
    e.preventDefault();
    KentAddress.close();
    const next = e.target.closest("li").nextElementSibling || addRow("");
    if (next) next.querySelector(".quote-stop__address").focus();
  });
})();
