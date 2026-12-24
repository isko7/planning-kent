// Section « Navettes » de l'écran Plan de Ramassage — indépendante de
// l'itinéraire du haut : ses propres adresses, sa propre destination.
//
// Le serveur (/tournees/navettes) géocode et répartit : des navettes aussi
// directes que possible vers la destination, leur nombre entre les bornes
// saisies, et au besoin une adresse de relais où une navette laisse ses
// voyageurs à une autre (app/routing.py:plan_shuttles). Le navigateur garde
// ensuite le plan : il refait chaque trajet par la route — distances,
// durées, tracé — et en déduit les heures de ramassage à rebours de l'heure
// d'arrivée.
//
// Le plan se retouche à la main : une adresse se glisse d'une navette à
// l'autre (ou à sa place dans la même), une navette s'ajoute, une autre
// finit au relais. Tout déplacement qui ferait dépasser les places est
// refusé, avec un message. Seules les navettes modifiées sont recalculées
// par la route ; les autres gardent leur itinéraire (mis en cache).
//
// Les formats d'heure, de distance et de durée viennent de tours.js, chargé
// juste avant sur la même page (parseTime, formatTime, formatKm,
// formatDuration, googleAvailable, routeProvider), comme la traduction des
// noms de lieu pour Google — « Dépôt KENT » et adresses prédéfinies
// (forGoogle, forMapsUrl).
(function () {
  const card = document.getElementById("shuttle-card");
  if (!card) return;

  const listEl = document.getElementById("shuttle-list");
  const template = document.getElementById("shuttle-stop-template");
  const resultsEl = document.getElementById("shuttle-results");
  const resultsActions = document.getElementById("shuttle-results-actions");
  const toastEl = document.getElementById("shuttle-toast");
  const statusEl = document.getElementById("shuttle-status");
  const mapEl = document.getElementById("shuttle-map");
  const noteEl = document.getElementById("shuttle-map-note");
  const destination = document.getElementById("shuttle-destination");
  const relayField = document.getElementById("shuttle-relay");
  const arrival = document.getElementById("shuttle-arrival");
  const countField = document.getElementById("shuttle-count");
  const minField = document.getElementById("shuttle-min");
  const seatsField = document.getElementById("shuttle-seats");
  const runButton = document.getElementById("shuttle-run");

  const STORAGE_KEY = "kent.shuttles.v1";
  const MAX_STOPS = 40;
  // Une couleur par navette, reprises en boucle au-delà.
  const COLORS = ["#d6293a", "#1d63d8", "#1e8f4e", "#9a5b00", "#7b3fb8", "#0f8f9e", "#c2185b"];
  const RELAY = "R";
  const DEST = "E";

  let map = null;
  let renderers = [];
  let markers = [];
  let saveTimer = null;
  let toastTimer = null;

  // Le plan affiché : un instantané des arrêts au moment du calcul (adresse,
  // voyageurs, coordonnées), la destination et le relais, et les navettes —
  // chacune {id, stops: rangs des arrêts dans l'ordre de passage, trunk: id
  // de la navette qui reprend ses voyageurs au relais, ou null}.
  let plan = null;
  let nextId = 1;
  // Itinéraires routiers déjà calculés, par parcours (fournisseur + suite des
  // adresses) : une navette qui retrouve un parcours déjà vu ne coûte rien.
  const roads = new Map();
  const pending = new Map();
  // Chaque rafraîchissement porte un numéro : seul le dernier s'affiche quand
  // les itinéraires arrivent.
  let version = 0;
  let dragging = false;
  let renderAfterDrag = false;

  // ------------------------------------------------------------ la liste
  function rows() {
    return Array.from(listEl.children);
  }

  function addressOf(row) {
    return row.querySelector(".shuttle-stop__address").value.trim();
  }

  function paxOf(row) {
    return Math.max(1, parseInt(row.querySelector(".shuttle-stop__pax").value, 10) || 1);
  }

  function filledRows() {
    return rows().filter(addressOf);
  }

  function renumber() {
    rows().forEach((row, index) => {
      row.querySelector(".shuttle-stop__rank").textContent = index + 1;
    });
  }

  function addRow(address, pax) {
    if (rows().length >= MAX_STOPS) {
      setStatus(`${MAX_STOPS} adresses au maximum.`, true);
      return null;
    }
    listEl.appendChild(template.content.cloneNode(true));
    const row = listEl.lastElementChild;
    if (address) row.querySelector(".shuttle-stop__address").value = KentPlaces.arrange(address);
    if (pax) row.querySelector(".shuttle-stop__pax").value = pax;
    KentAddress.attach(row.querySelector(".shuttle-stop__address"), {
      places: true,
      provider: () => document.getElementById("tour-page").dataset.addressProvider,
      onPick: (item) => {
        KentAddress.fill(row.querySelector(".shuttle-stop__address"), item);
        save();
      },
    });
    renumber();
    return row;
  }

  function setStatus(text, isError) {
    statusEl.textContent = text || "";
    statusEl.hidden = !text;
    statusEl.classList.toggle("tour-status--error", !!isError);
  }

  // ------------------------------------------------------------ le calcul
  async function requestPlan(stops) {
    const body = new FormData();
    stops.forEach((stop) => {
      body.append("address", stop.address);
      body.append("full", KentPlaces.fullAddress(stop.address));
      body.append("pax", stop.pax);
    });
    body.append("destination", destination.value.trim());
    body.append("destination_full", KentPlaces.fullAddress(destination.value));
    if (relayField.value.trim()) {
      body.append("relay", relayField.value.trim());
      body.append("relay_full", KentPlaces.fullAddress(relayField.value));
    }
    body.append("seats", seatsField.value || "8");
    if (countField.value) body.append("shuttles", countField.value);
    if (minField.value) body.append("min_shuttles", minField.value);
    const resp = await fetch(card.dataset.url, { method: "POST", body });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data.ok) {
      markInvalid(data.failed_index, data.failed_field);
      throw new Error(data.error || "Calcul impossible pour le moment.");
    }
    markInvalid(-1, null);
    return data;
  }

  function markInvalid(index, field) {
    filledRows().forEach((row, i) => row.classList.toggle("is-invalid", i === index));
    destination.classList.toggle("is-invalid", field === "destination");
    relayField.classList.toggle("is-invalid", field === "relay");
  }

  function planFrom(data, stops) {
    const ids = data.shuttles.map(() => nextId++);
    return {
      stops: stops.map((stop, i) => ({ address: stop.address, pax: stop.pax, point: data.points[i] })),
      destination: { address: destination.value.trim(), point: data.destination },
      relay: data.relay ? { address: relayField.value.trim(), point: data.relay } : null,
      seats: data.seats,
      weight: data.detour_weight,
      transferMinutes: data.transfer_minutes,
      shuttles: data.shuttles.map((shuttle, k) => ({
        id: ids[k],
        stops: shuttle.stops.slice(),
        trunk: shuttle.trunk == null ? null : ids[shuttle.trunk],
      })),
    };
  }

  // ------------------------------------------------------------ le plan
  function clonePlan(p) {
    return Object.assign({}, p, {
      shuttles: p.shuttles.map((s) => Object.assign({}, s, { stops: s.stops.slice() })),
    });
  }

  function byId(p, id) {
    return p.shuttles.find((s) => s.id === id) || null;
  }

  function numberOf(p, id) {
    return p.shuttles.findIndex((s) => s.id === id) + 1;
  }

  function loadOf(p, shuttle) {
    return shuttle.stops.reduce((sum, i) => sum + p.stops[i].pax, 0);
  }

  // Navettes qui finissent au relais et dont celle-ci reprend les voyageurs.
  function feedersOf(p, shuttle) {
    return p.shuttles.filter((s) => s.trunk === shuttle.id && s.stops.length);
  }

  function transferredTo(p, shuttle) {
    return feedersOf(p, shuttle).reduce((sum, f) => sum + loadOf(p, f), 0);
  }

  function pointOf(p, node) {
    if (node === RELAY) return p.relay.point;
    if (node === DEST) return p.destination.point;
    return p.stops[node].point;
  }

  function placeOf(p, node) {
    if (node === RELAY) return p.relay.address;
    if (node === DEST) return p.destination.address;
    return p.stops[node].address;
  }

  function endOf(shuttle) {
    return shuttle.trunk != null ? RELAY : DEST;
  }

  function haversine(a, b) {
    const rad = Math.PI / 180;
    const dLat = (b.lat - a.lat) * rad, dLng = (b.lng - a.lng) * rad;
    const h = Math.sin(dLat / 2) ** 2
      + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
    return 2 * 6371 * Math.asin(Math.sqrt(h));
  }

  // Même mesure que le serveur (routing._ShuttlePlanner._seq_cost) : les km,
  // plus le poids du détour par arrêt à bord — le relais compte pour les
  // arrêts dont il reprend les voyageurs.
  function seqCost(p, seq, end, boarding) {
    let aboard = 0, cost = 0;
    seq.forEach((node, i) => {
      aboard += node === RELAY ? boarding : 1;
      const next = i < seq.length - 1 ? seq[i + 1] : end;
      cost += haversine(pointOf(p, node), pointOf(p, next)) * (1 + p.weight * aboard);
    });
    return cost;
  }

  // Parcours d'une navette : ses arrêts dans l'ordre, et le relais à la place
  // qui coûte le moins si elle y reprend des voyageurs. Recalculé à chaque
  // retouche : l'ordre des arrêts est celui de la carte, le relais suit.
  function sequenceOf(p, shuttle) {
    const feeders = feedersOf(p, shuttle);
    if (shuttle.trunk != null || !feeders.length || !p.relay) return shuttle.stops.slice();
    const boarding = feeders.reduce((n, f) => n + f.stops.length, 0);
    let best = null;
    for (let pos = 0; pos <= shuttle.stops.length; pos++) {
      const seq = shuttle.stops.slice(0, pos).concat([RELAY], shuttle.stops.slice(pos));
      const cost = seqCost(p, seq, DEST, boarding);
      if (!best || cost < best.cost) best = { cost, seq };
    }
    return best.seq;
  }

  // Ce qui empêche le plan de tenir, ou null. Les places comptent les
  // voyageurs repris au relais.
  function problemOf(p) {
    for (const shuttle of p.shuttles) {
      const n = numberOf(p, shuttle.id);
      const extra = shuttle.trunk == null ? transferredTo(p, shuttle) : 0;
      const total = loadOf(p, shuttle) + extra;
      if (total > p.seats) {
        return {
          id: shuttle.id,
          message: `Navette ${n} : ${total} voyageurs pour ${p.seats} places`
            + (extra ? ` (dont ${extra} repris au relais)` : "") + ".",
        };
      }
      if (shuttle.trunk != null && shuttle.stops.length) {
        const trunk = byId(p, shuttle.trunk);
        if (!trunk || !trunk.stops.length) {
          return {
            id: shuttle.trunk,
            message: `La navette ${numberOf(p, shuttle.trunk)} reprend au relais les voyageurs `
              + `de la navette ${n} : elle ne peut pas rester vide.`,
          };
        }
        if (trunk.trunk != null) {
          return {
            id: shuttle.id,
            message: `La navette ${numberOf(p, shuttle.trunk)} finit elle-même au relais : `
              + `elle ne peut pas reprendre les voyageurs de la navette ${n}.`,
          };
        }
      }
    }
    return null;
  }

  // Applique une retouche, ou la refuse en le disant. `edit` modifie la copie.
  function change(edit) {
    const candidate = clonePlan(plan);
    edit(candidate);
    const problem = problemOf(candidate);
    if (problem) {
      showPlan();
      refuse(problem);
      return false;
    }
    plan = candidate;
    refresh(false);
    return true;
  }

  function refuse(problem) {
    toast(problem.message + " Déplacement refusé.");
    const box = resultsEl.querySelector(`.shuttle-result[data-id="${problem.id}"]`);
    if (box) {
      box.classList.remove("is-refused");
      void box.offsetWidth;  // relance l'animation si elle vient de jouer
      box.classList.add("is-refused");
    }
  }

  function toast(message) {
    toastEl.textContent = message;
    toastEl.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.hidden = true; }, 4500);
  }

  // ------------------------------------------------- itinéraires routiers
  // Un itinéraire : des étapes {km, seconds}, une par tronçon, et de quoi le
  // dessiner (la réponse Google, ou un tracé de points TomTom). `addresses`
  // va du premier arrêt à l'arrivée (destination ou relais) ; l'ordre est
  // celui du plan, le fournisseur ne le rejuge pas.
  function googleRoute(addresses) {
    return new Promise((resolve, reject) => {
      const service = new google.maps.DirectionsService();
      service.route({
        origin: forGoogle(addresses[0]),
        destination: forGoogle(addresses[addresses.length - 1]),
        waypoints: addresses.slice(1, -1).map((address) => ({ location: forGoogle(address), stopover: true })),
        optimizeWaypoints: false,
        travelMode: google.maps.TravelMode.DRIVING,
        region: "fr",
      }, (result, status) => {
        if (status !== "OK" || !result) { reject(new Error(status || "ZERO_RESULTS")); return; }
        const legs = (result.routes[0].legs || []).map((leg) => ({
          km: leg.distance.value / 1000, seconds: leg.duration.value, start: leg.start_location,
        }));
        resolve({ legs, result });
      });
    });
  }

  async function tomtomRoute(addresses) {
    const body = new FormData();
    appendAddresses(body, addresses);
    const resp = await fetch(document.getElementById("tour-page").dataset.routeUrl,
                             { method: "POST", body });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data.ok) throw new Error(data.error || "Itinéraire TomTom indisponible.");
    return { legs: data.legs, path: data.path, points: data.points };
  }

  function roadsAvailable() {
    return routeProvider() === "tomtom" || googleAvailable();
  }

  function routeAddresses(p, shuttle) {
    return sequenceOf(p, shuttle).concat([endOf(shuttle)]).map((node) => placeOf(p, node));
  }

  function routeKey(p, shuttle) {
    if (!shuttle.stops.length) return null;
    return routeProvider() + "\u0001" + routeAddresses(p, shuttle).join("\u0001");
  }

  function ensureRoad(p, shuttle) {
    const key = routeKey(p, shuttle);
    if (!key || roads.has(key)) return Promise.resolve();
    if (pending.has(key)) return pending.get(key);
    if (!roadsAvailable()) {
      roads.set(key, null);
      return Promise.resolve();
    }
    const addresses = routeAddresses(p, shuttle);
    const request = (routeProvider() === "tomtom" ? tomtomRoute(addresses) : googleRoute(addresses))
      .catch(() => null)
      .then((road) => {
        roads.set(key, road);
        pending.delete(key);
      });
    pending.set(key, request);
    return request;
  }

  // Tout ce qu'il faut pour afficher une navette : son parcours, son
  // itinéraire (ou les distances à vol d'oiseau), ses heures de passage.
  function describe(p) {
    const infos = new Map();
    p.shuttles.forEach((shuttle) => {
      const seq = sequenceOf(p, shuttle);
      const key = routeKey(p, shuttle);
      const road = key ? roads.get(key) || null : null;
      const nodes = seq.concat([endOf(shuttle)]);
      const approx = nodes.slice(1).map((node, i) => haversine(pointOf(p, nodes[i]), pointOf(p, node)));
      infos.set(shuttle.id, {
        seq, road, approx,
        waiting: !!key && !roads.has(key),
        km: road ? road.legs.reduce((sum, leg) => sum + leg.km, 0) : approx.reduce((a, b) => a + b, 0),
        seconds: road ? road.legs.reduce((sum, leg) => sum + leg.seconds, 0) : null,
        times: null,
      });
    });
    // Heures, à rebours de l'arrivée : d'abord les navettes qui vont à la
    // destination, puis celles qui finissent au relais — elles y arrivent un
    // peu avant le passage de la navette qui reprend leurs voyageurs.
    const end = parseTime(arrival.value);
    const ordered = p.shuttles.filter((s) => s.trunk == null).concat(p.shuttles.filter((s) => s.trunk != null));
    ordered.forEach((shuttle) => {
      const info = infos.get(shuttle.id);
      if (!info.road || info.road.legs.length !== info.seq.length) return;
      let finish = null;
      if (shuttle.trunk == null) {
        finish = end;
      } else {
        const trunk = infos.get(shuttle.trunk);
        const at = trunk && trunk.times ? trunk.seq.indexOf(RELAY) : -1;
        if (at >= 0) finish = trunk.times.nodes[at] - (p.transferMinutes || 0);
      }
      if (finish == null) return;
      const nodes = [];
      let minutes = finish;
      for (let i = info.road.legs.length - 1; i >= 0; i--) {
        minutes -= info.road.legs[i].seconds / 60;
        nodes.unshift(minutes);
      }
      info.times = { nodes, end: finish };
    });
    return infos;
  }

  // ---------------------------------------------------------- l'affichage
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function mapsUrl(addresses) {
    const params = new URLSearchParams({
      api: "1", travelmode: "driving",
      origin: forMapsUrl(addresses[0]), destination: forMapsUrl(addresses[addresses.length - 1]),
    });
    const waypoints = addresses.slice(1, -1).slice(0, 9).map(forMapsUrl);
    if (waypoints.length) params.set("waypoints", waypoints.join("|"));
    return "https://www.google.com/maps/dir/?" + params.toString();
  }

  function plural(count, word) {
    return `${count} ${word}${count > 1 ? "s" : ""}`;
  }

  function timeCell(minutes) {
    return el("span", "shuttle-result__time", minutes == null ? "" : formatTime(minutes));
  }

  // Où finit la navette : à la destination, ou au relais (dans une autre).
  // Une navette qui reprend des voyageurs au relais ne peut pas y finir.
  function endSelect(p, shuttle, index) {
    const select = el("select", "shuttle-result__end-select");
    select.setAttribute("aria-label", `Fin de la navette ${index + 1}`);
    select.appendChild(new Option("Va à la destination", ""));
    const feeds = feedersOf(p, shuttle).length > 0;
    p.shuttles.forEach((other, k) => {
      if (other.id === shuttle.id || other.trunk != null) return;
      select.appendChild(new Option(`Finit au relais → navette ${k + 1}`, String(other.id)));
    });
    select.value = shuttle.trunk == null ? "" : String(shuttle.trunk);
    if (feeds) {
      select.disabled = true;
      select.title = "Elle reprend des voyageurs au relais : elle va jusqu'à la destination.";
    }
    return select;
  }

  function renderShuttle(p, shuttle, index, info) {
    const color = COLORS[index % COLORS.length];
    const box = el("div", "shuttle-result");
    box.dataset.id = shuttle.id;
    box.style.setProperty("--shuttle-color", color);

    const load = loadOf(p, shuttle);
    const extra = shuttle.trunk == null ? transferredTo(p, shuttle) : 0;
    const head = el("div", "shuttle-result__head");
    head.append(el("span", "shuttle-result__name", `Navette ${index + 1}`));
    const pax = el("span", "shuttle-result__pax",
                   `${load + extra} / ${p.seats} places` + (extra ? ` · ${extra} au relais` : ""));
    pax.title = `${plural(load, "voyageur")} ramassé${load > 1 ? "s" : ""}`
      + (extra ? `, ${extra} repris au relais` : "") + ` — ${p.seats} places`;
    head.appendChild(pax);
    if (shuttle.stops.length) {
      let meta;
      if (info.road) meta = `${formatKm(info.km)} · ${formatDuration(info.seconds)} de route`;
      else if (info.waiting) meta = "itinéraire en cours…";
      else meta = `≈ ${formatKm(info.km)} à vol d'oiseau`;
      head.appendChild(el("span", "shuttle-result__meta", meta));
    }
    const tools = el("span", "shuttle-result__tools");
    if (p.relay) tools.appendChild(endSelect(p, shuttle, index));
    if (shuttle.stops.length) {
      const link = el("a", "btn btn--blue btn--sm", "Ouvrir dans Google Maps");
      link.href = mapsUrl(routeAddresses(p, shuttle));
      link.target = "_blank";
      link.rel = "noopener";
      tools.appendChild(link);
    } else {
      const remove = el("button", "row-remove shuttle-result__remove", "×");
      remove.type = "button";
      remove.title = "Retirer cette navette";
      remove.setAttribute("aria-label", `Retirer la navette ${index + 1}`);
      tools.appendChild(remove);
    }
    head.appendChild(tools);
    box.appendChild(head);

    const times = info.times;
    const list = el("ol", "shuttle-result__stops");
    info.seq.forEach((node, position) => {
      const at = times ? times.nodes[position] : null;
      if (node === RELAY) {
        const line = el("li", "shuttle-result__relay");
        line.appendChild(timeCell(at));
        line.appendChild(el("span", "shuttle-result__address", `Relais — ${p.relay.address}`));
        const from = feedersOf(p, shuttle).map((f) => numberOf(p, f.id));
        line.appendChild(el("span", "shuttle-result__count",
                            `+${extra} pax (navette${from.length > 1 ? "s" : ""} ${from.join(", ")})`));
        list.appendChild(line);
        return;
      }
      const line = el("li", "shuttle-result__stop");
      line.dataset.stop = node;
      const grip = el("button", "shuttle-result__grip", "⠿");
      grip.type = "button";
      grip.title = "Glisser vers une autre navette, ou à une autre place";
      grip.setAttribute("aria-label", `Déplacer ${p.stops[node].address}`);
      line.appendChild(grip);
      line.appendChild(timeCell(at));
      line.appendChild(el("span", "shuttle-result__address", p.stops[node].address));
      line.appendChild(el("span", "shuttle-result__count", `${p.stops[node].pax} pax`));
      list.appendChild(line);
    });
    if (!shuttle.stops.length) {
      list.appendChild(el("li", "shuttle-result__empty", "Glissez des adresses ici."));
    }
    const last = el("li", "shuttle-result__end");
    last.appendChild(timeCell(times ? times.end : null));
    if (shuttle.trunk != null) {
      last.appendChild(el("span", "shuttle-result__address", `Relais — ${p.relay.address}`));
      const trunk = numberOf(p, shuttle.trunk);
      last.appendChild(el("span", "shuttle-result__count", `→ navette ${trunk}`));
    } else {
      last.appendChild(el("span", "shuttle-result__address", p.destination.address));
    }
    list.appendChild(last);
    box.appendChild(list);
    return box;
  }

  // Les cartes et le récapitulatif, d'après le plan et les itinéraires déjà
  // connus. Renvoie le détail de chaque navette (pour la carte).
  function showPlan() {
    resultsEl.textContent = "";
    if (!plan) {
      resultsActions.hidden = true;
      return null;
    }
    const infos = describe(plan);
    plan.shuttles.forEach((shuttle, index) => {
      resultsEl.appendChild(renderShuttle(plan, shuttle, index, infos.get(shuttle.id)));
    });
    resultsActions.hidden = false;
    summarize(infos);
    return infos;
  }

  function summarize(infos) {
    const used = plan.shuttles.filter((s) => s.stops.length);
    const passengers = plan.stops.reduce((sum, stop) => sum + stop.pax, 0);
    const feeders = used.filter((s) => s.trunk != null).length;
    const allRoads = used.every((s) => infos.get(s.id).road);
    const km = used.reduce((sum, s) => sum + infos.get(s.id).km, 0);
    setStatus(`${plural(used.length, "navette")}${feeders ? ` (dont ${feeders} au relais)` : ""} `
      + `pour ${plural(passengers, "voyageur")} (${plan.seats} places) — `
      + `${allRoads ? "" : "≈ "}${formatKm(km)} en tout.`);
    const waiting = used.some((s) => infos.get(s.id).waiting);
    // Rien à dire quand tout s'est bien passé : le résultat se lit seul.
    noteEl.textContent = allRoads || waiting
      ? ""
      : "Itinéraire routier indisponible : distances à vol d'oiseau, sans heures de ramassage.";
  }

  // Repère numéroté, à la couleur de sa navette : deux navettes se croisent
  // souvent sur la même route, des pastilles identiques ne se distinguent
  // plus (et leur numérotation repart à 1 pour chacune).
  function marker(position, label, color, title) {
    return new google.maps.Marker({
      position, map, title,
      label: { text: String(label), color: "#fff", fontSize: "11px", fontWeight: "700" },
      icon: {
        path: google.maps.SymbolPath.CIRCLE, scale: 10,
        fillColor: color, fillOpacity: 1, strokeColor: "#fff", strokeWeight: 2,
      },
    });
  }

  function clearMap() {
    renderers.forEach((renderer) => renderer.setMap(null));
    markers.forEach((m) => m.setMap(null));
    renderers = [];
    markers = [];
  }

  function ensureMap() {
    if (map || !googleAvailable()) return map;
    mapEl.hidden = false;
    map = new google.maps.Map(mapEl, {
      center: { lat: 46.9, lng: 2.4 }, zoom: 5,
      mapTypeControl: false, streetViewControl: false,
    });
    return map;
  }

  // Tracés, une couleur par navette : l'itinéraire routier s'il est connu,
  // sinon des segments à vol d'oiseau. `fit` recadre la carte sur
  // l'ensemble — après un calcul, pas après chaque retouche, pour ne pas
  // faire sauter la vue sous les yeux. `preserveViewport` (côté Google) :
  // sans lui, chaque tracé recadrerait la carte sur lui-même.
  function drawMap(infos, fit) {
    if (!plan || !ensureMap()) return;
    clearMap();
    const bounds = new google.maps.LatLngBounds();
    let anyStraight = false;
    plan.shuttles.forEach((shuttle, index) => {
      if (!shuttle.stops.length) return;
      const info = infos.get(shuttle.id);
      const color = COLORS[index % COLORS.length];
      const road = info.road;
      if (road && road.result) {
        renderers.push(new google.maps.DirectionsRenderer({
          map, directions: road.result, suppressMarkers: true, preserveViewport: true,
          polylineOptions: { strokeColor: color, strokeWeight: 5, strokeOpacity: .85 },
        }));
        if (road.result.routes[0].bounds) bounds.union(road.result.routes[0].bounds);
      } else if (road && road.path) {
        renderers.push(new google.maps.Polyline({
          map, path: road.path, strokeColor: color, strokeWeight: 5, strokeOpacity: .85,
        }));
        road.path.forEach((point) => bounds.extend(point));
      } else {
        anyStraight = true;
        const path = info.seq.concat([endOf(shuttle)]).map((node) => pointOf(plan, node));
        renderers.push(new google.maps.Polyline({
          map, path, strokeColor: color, strokeOpacity: .8, strokeWeight: 3,
        }));
        path.forEach((point) => bounds.extend(point));
      }
      let rank = 0;
      info.seq.forEach((node) => {
        if (node === RELAY) return;
        rank += 1;
        markers.push(marker(plan.stops[node].point, rank, color,
                            `Navette ${index + 1} — arrêt ${rank} : ${plan.stops[node].address}`));
      });
    });
    if (plan.relay && plan.shuttles.some((s) => s.trunk != null && s.stops.length)) {
      markers.push(marker(plan.relay.point, "R", "#333", `Relais : ${plan.relay.address}`));
      bounds.extend(plan.relay.point);
    }
    if (anyStraight) {
      markers.push(new google.maps.Marker({ position: plan.destination.point, map, title: "Destination" }));
      bounds.extend(plan.destination.point);
    }
    if (fit && !bounds.isEmpty()) map.fitBounds(bounds, 48);
  }

  // Affiche le plan tout de suite (avec les itinéraires déjà connus), puis
  // demande ceux qui manquent et réaffiche quand ils sont là.
  async function refresh(fit) {
    const mine = ++version;
    let infos = showPlan();
    if (!plan) return;
    drawMap(infos, fit);
    const snapshot = plan;
    await Promise.all(snapshot.shuttles.map((shuttle) => ensureRoad(snapshot, shuttle)));
    if (mine !== version) return;
    // Un glisser-déposer en cours : redessiner les cartes le casserait. Ce
    // sera fait à la fin du geste.
    if (dragging) { renderAfterDrag = true; return; }
    infos = showPlan();
    drawMap(infos, fit);
  }

  // --------------------------------------------------------- glisser-déposer
  // Événements *pointer*, comme l'itinéraire du haut (tours.js:startDrag) :
  // l'API drag-and-drop HTML5 ne se déclenche pas au doigt. La ligne suit le
  // pointeur d'une carte à l'autre ; le plan n'est modifié qu'au lâcher,
  // après vérification des places.
  function startDrag(grip, event) {
    const line = grip.closest("li");
    const fromId = Number(line.closest(".shuttle-result").dataset.id);
    event.preventDefault();
    dragging = true;
    line.classList.add("is-dragging");
    resultsEl.classList.add("is-sorting");
    resultsEl.setPointerCapture(event.pointerId);
    let over = line.closest(".shuttle-result");
    over.classList.add("is-drop-target");

    function boxAt(x, y) {
      const hit = document.elementFromPoint(x, y);
      return hit ? hit.closest(".shuttle-result") : null;
    }

    function onMove(e) {
      // Près des bords de la fenêtre, la page défile : les cartes ne tiennent
      // pas toujours toutes à l'écran.
      if (e.clientY < 60) window.scrollBy(0, -14);
      else if (e.clientY > window.innerHeight - 60) window.scrollBy(0, 14);
      const box = boxAt(e.clientX, e.clientY) || over;
      if (box !== over) {
        over.classList.remove("is-drop-target");
        box.classList.add("is-drop-target");
        over = box;
      }
      const list = box.querySelector(".shuttle-result__stops");
      const y = e.clientY;
      const target = Array.from(list.querySelectorAll(".shuttle-result__stop")).find((other) => {
        if (other === line) return false;
        const rect = other.getBoundingClientRect();
        return y < rect.top + rect.height / 2;
      });
      const anchor = target || list.querySelector(".shuttle-result__end");
      if (anchor.previousElementSibling === line) return;
      list.insertBefore(line, anchor);
    }

    function onEnd() {
      resultsEl.removeEventListener("pointermove", onMove);
      resultsEl.removeEventListener("pointerup", onEnd);
      resultsEl.removeEventListener("pointercancel", onEnd);
      resultsEl.removeEventListener("lostpointercapture", onEnd);
      dragging = false;
      line.classList.remove("is-dragging");
      resultsEl.classList.remove("is-sorting");
      over.classList.remove("is-drop-target");

      const toBox = line.closest(".shuttle-result");
      const toId = Number(toBox.dataset.id);
      const stop = Number(line.dataset.stop);
      const order = Array.from(toBox.querySelectorAll(".shuttle-result__stop"))
        .map((other) => Number(other.dataset.stop));
      const before = byId(plan, toId).stops;
      const moved = toId !== fromId || order.join() !== before.join();
      if (moved) {
        change((p) => {
          if (toId !== fromId) byId(p, fromId).stops = byId(p, fromId).stops.filter((i) => i !== stop);
          byId(p, toId).stops = order;
        });
      } else if (renderAfterDrag) {
        drawMap(showPlan(), false);
      }
      renderAfterDrag = false;
    }

    resultsEl.addEventListener("pointermove", onMove);
    resultsEl.addEventListener("pointerup", onEnd);
    resultsEl.addEventListener("pointercancel", onEnd);
    resultsEl.addEventListener("lostpointercapture", onEnd);
  }

  // ------------------------------------------------------------ la marche
  async function run() {
    rows().forEach((row) => { if (!addressOf(row)) row.remove(); });
    if (!rows().length) addRow("", 1);
    renumber();
    const stops = filledRows().map((row) => ({ address: addressOf(row), pax: paxOf(row) }));
    if (!stops.length) { setStatus("Ajoutez au moins une adresse de ramassage.", true); return; }
    if (!destination.value.trim()) { setStatus("Renseignez la destination finale.", true); return; }

    runButton.disabled = true;
    setStatus("Répartition des voyageurs…");
    plan = null;
    version += 1;
    resultsEl.textContent = "";
    resultsActions.hidden = true;
    try {
      const data = await requestPlan(stops);
      plan = planFrom(data, stops);
      if (roadsAvailable()) {
        setStatus(`Itinéraires par la route (${routeProvider() === "tomtom" ? "TomTom" : "Google Maps"})…`);
      }
      await refresh(true);
      save();
    } catch (e) {
      plan = null;
      setStatus(e.message, true);
      resultsEl.textContent = "";
      resultsActions.hidden = true;
      clearMap();
    } finally {
      runButton.disabled = false;
    }
  }

  // --------------------------------------------------------- mémorisation
  function save() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify({
          stops: rows().map((row) => ({
            address: addressOf(row), pax: paxOf(row), known: KentPlaces.remembered(addressOf(row)),
          })),
          destination: destination.value,
          destinationKnown: KentPlaces.remembered(destination.value),
          relay: relayField.value,
          relayKnown: KentPlaces.remembered(relayField.value),
          arrival: arrival.value,
          count: countField.value,
          min: minField.value,
          seats: seatsField.value,
        }));
      } catch (e) { /* navigation privée : tant pis */ }
    }, 400);
  }

  function restore() {
    let saved = null;
    try {
      saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    } catch (e) { saved = null; }
    const stops = saved && Array.isArray(saved.stops) ? saved.stops.slice(0, MAX_STOPS) : [];
    (stops.length ? stops : [{ address: "", pax: 1 }, { address: "", pax: 1 }])
      .forEach((stop) => {
        KentPlaces.remember(stop.address, stop.known);
        addRow(stop.address, stop.pax);
      });
    if (saved) {
      KentPlaces.remember(saved.destination, saved.destinationKnown);
      KentPlaces.remember(saved.relay, saved.relayKnown);
      destination.value = KentPlaces.arrange(saved.destination);
      relayField.value = KentPlaces.arrange(saved.relay);
      arrival.value = saved.arrival || "";
      countField.value = saved.count || "";
      minField.value = saved.min || "";
      seatsField.value = saved.seats || "8";
    }
  }

  function clearAll() {
    if (!confirm("Vider les adresses de ramassage et les réglages des navettes ?")) return;
    rows().forEach((row) => row.remove());
    addRow("", 1);
    addRow("", 1);
    destination.value = "";
    relayField.value = "";
    arrival.value = "";
    countField.value = "";
    minField.value = "";
    seatsField.value = "8";
    plan = null;
    version += 1;
    resultsEl.textContent = "";
    resultsActions.hidden = true;
    clearMap();
    mapEl.hidden = true;
    map = null;
    setStatus("");
    noteEl.textContent = "";
    try { localStorage.removeItem(STORAGE_KEY); } catch (e) { /* tant pis */ }
  }

  // ------------------------------------------------------------------ init
  restore();
  [destination, relayField].forEach((field) => {
    KentAddress.attach(field, {
      places: true,
      provider: () => document.getElementById("tour-page").dataset.addressProvider,
      onPick: (item) => { KentAddress.fill(field, item); save(); },
    });
    field.addEventListener("change", () => { KentPlaces.arrangeField(field); save(); });
  });

  document.getElementById("shuttle-add").addEventListener("click", () => {
    const row = addRow("", 1);
    if (row) row.querySelector(".shuttle-stop__address").focus();
  });
  document.getElementById("shuttle-clear").addEventListener("click", clearAll);
  runButton.addEventListener("click", run);

  // Une navette de plus, vide : on y glisse ensuite des adresses.
  document.getElementById("shuttle-add-card").addEventListener("click", () => {
    if (!plan) return;
    const id = nextId++;
    plan.shuttles.push({ id, stops: [], trunk: null });
    refresh(false);
    const box = resultsEl.querySelector(`.shuttle-result[data-id="${id}"]`);
    if (box) box.scrollIntoView({ behavior: "smooth", block: "center" });
  });

  resultsEl.addEventListener("pointerdown", (e) => {
    const grip = e.target.closest(".shuttle-result__grip");
    if (grip && plan) startDrag(grip, e);
  });

  resultsEl.addEventListener("click", (e) => {
    if (!e.target.matches(".shuttle-result__remove") || !plan) return;
    const id = Number(e.target.closest(".shuttle-result").dataset.id);
    plan.shuttles = plan.shuttles.filter((s) => s.id !== id);
    // Les navettes vides qui devaient la rejoindre au relais vont désormais
    // à la destination (celles qui ont des voyageurs l'interdisent déjà).
    plan.shuttles.forEach((s) => { if (s.trunk === id) s.trunk = null; });
    refresh(false);
  });

  resultsEl.addEventListener("change", (e) => {
    if (!e.target.matches(".shuttle-result__end-select") || !plan) return;
    const id = Number(e.target.closest(".shuttle-result").dataset.id);
    const value = e.target.value ? Number(e.target.value) : null;
    change((p) => {
      byId(p, id).trunk = value;
      // Une navette vide qui devait la rejoindre ne peut pas suivre si elle
      // finit elle-même au relais : elle repart vers la destination.
      if (value != null) p.shuttles.forEach((s) => { if (s.trunk === id) s.trunk = null; });
    });
  });

  toastEl.addEventListener("click", () => { toastEl.hidden = true; });

  listEl.addEventListener("click", (e) => {
    if (!e.target.matches(".row-remove")) return;
    e.target.closest("li").remove();
    if (!rows().length) addRow("", 1);
    renumber();
    save();
  });
  listEl.addEventListener("input", save);
  [destination, relayField, countField, minField, seatsField].forEach((field) => {
    field.addEventListener("input", () => {
      field.classList.remove("is-invalid");
      save();
    });
  });

  // Heure d'arrivée : même écriture que les heures de l'itinéraire du haut
  // (« 630 » ou « 6h30 » donnent « 06h30 »). Les heures des navettes suivent
  // sans rien recalculer.
  arrival.addEventListener("input", save);
  arrival.addEventListener("blur", () => {
    const minutes = parseTime(arrival.value);
    if (minutes != null) arrival.value = formatTime(minutes);
    save();
    if (plan && !dragging) showPlan();
  });

  // Fournisseur d'itinéraires changé (sélecteur commun à toute la page) :
  // les navettes affichées sont refaites avec lui.
  document.querySelectorAll("[data-route-provider]").forEach((select) => {
    select.addEventListener("change", () => { if (plan) refresh(true); });
  });

  // Adresse tapée « adresse, ville » : remise dans l'ordre en quittant le champ.
  listEl.addEventListener("change", (e) => {
    if (!e.target.matches(".shuttle-stop__address")) return;
    KentPlaces.arrangeField(e.target);
    save();
  });

  // Entrée dans une adresse : passer à la ligne suivante, ou en créer une.
  listEl.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || !e.target.matches(".shuttle-stop__address")) return;
    e.preventDefault();
    KentAddress.close();
    const next = e.target.closest("li").nextElementSibling || addRow("", 1);
    if (next) next.querySelector(".shuttle-stop__address").focus();
  });
})();
