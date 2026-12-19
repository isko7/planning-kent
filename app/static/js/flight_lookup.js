// Vol des voyageurs (formulaire d'ordre de mission et fiche).
//
// Formulaire :
// - l'interrupteur Décollage / Atterrissage règle les libellés (« Heure
//   d'atterrissage », « Provenance »…). Tant qu'il n'a pas été choisi à la
//   main, il suit la lettre de sens du nom de mission : « A » (aller) =
//   décollage, « R » (retour) = atterrissage ; sans lettre, les arrêts
//   (premier arrêt à l'aéroport : atterrissage, dernier : décollage) ;
// - « ✈ Rechercher » : numéro de vol -> heure et ville, à la date de la
//   mission (heure d'atterrissage et ville de provenance, ou heure de
//   décollage et ville de destination, selon l'interrupteur) ;
// - « 🔎 Trouver le vol » : ville et heure -> numéro de vol ; les vols
//   trouvés s'affichent sous les champs, un clic reprend celui qui convient.
//
// Fiche : « ✈ Vérifier » montre le vol tel qu'il est annoncé (statut, heure
// révisée), sans rien enregistrer.
//
// Les deux recherches passent par le serveur (routes missions.vol*), qui
// garde la clé de l'API.
(function () {
  const AIRPORT = /\b(aeroport|airport|aerogare|cdg|orly|roissy|beauvais)\b/;
  const PARIS_AIRPORTS = [["CDG", /\b(cdg|roissy|charles de gaulle)\b/], ["ORY", /\b(orly|ory)\b/],
                          ["BVA", /\b(beauvais|bva)\b/]];

  function fold(text) {
    return (text || "").trim().toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  }

  function fmt(time) {
    return (time || "").replace(":", "h");
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  async function getJson(url, params) {
    let resp, data;
    try {
      resp = await fetch(url + "?" + new URLSearchParams(params).toString(), {
        headers: { Accept: "application/json", "X-Requested-With": "XMLHttpRequest" },
      });
      data = await resp.json();
    } catch (e) {
      throw new Error("Recherche impossible : le serveur ne répond pas.");
    }
    if (!data.ok) throw new Error(data.error || "Recherche impossible.");
    return data;
  }

  // « YUL Ville 19h05 (T2) » : un côté du vol.
  function sideText(m) {
    let text = [m.airport, m.city].filter(Boolean).join(" ") || "?";
    if (m.time) text += " " + fmt(m.time);
    if (m.terminal) text += " (T" + String(m.terminal).replace(/^T/i, "") + ")";
    return text;
  }

  // Une ligne par vol : « AF 1234 · Compagnie · Statut », le trajet, l'heure
  // annoncée si elle a changé, une remarque sur l'horaire, et le bouton
  // « Utiliser ce vol » quand `onUse` est donné.
  // « mercredi 23/12/2026 » : le jour des vols proposés, toujours celui de
  // l'OM (le serveur ne renvoie rien d'un autre jour).
  function frDate(iso) {
    const parts = (iso || "").split("-").map(Number);
    if (parts.length !== 3 || !parts[0]) return "";
    return new Date(parts[0], parts[1] - 1, parts[2]).toLocaleDateString("fr-FR",
      { weekday: "long", day: "2-digit", month: "2-digit", year: "numeric" });
  }

  function renderFlights(box, data, onUse, usedIndex) {
    box.replaceChildren();
    box.classList.remove("is-error");
    if (data.date) box.append(el("div", "flight-result__date", "Vols du " + frDate(data.date) + " (date de l'OM)"));
    data.flights.forEach((f, index) => {
      const row = el("div", "flight-result__row" + (f.canceled ? " is-canceled" : "")
        + (index === usedIndex ? " is-used" : ""));
      const head = el("div", "flight-result__head");
      head.append(el("strong", null, f.number || data.number || ""));
      [f.airline, f.status].filter(Boolean).forEach((part) => head.append(" · " + part));
      // La source du vol (AirLabs, AeroDataBox), en discret.
      if (f.source) head.append(el("span", "flight-result__source", " · " + f.source));
      row.append(head);
      row.append(el("div", "flight-result__route", sideText(f.departure) + "  →  " + sideText(f.arrival)));
      const changed = [["departure", "Départ"], ["arrival", "Arrivée"]]
        .filter(([side]) => f[side].revised)
        .map(([side, label]) => label + " annoncé à " + fmt(f[side].revised));
      if (changed.length) row.append(el("div", "flight-result__changed", changed.join(" · ")));
      if (f.note) row.append(el("div", "flight-result__note", f.note));
      if (onUse) {
        const use = el("button", "flight-chip" + (index === usedIndex ? " is-chosen" : ""),
          index === usedIndex ? "✓ Repris" : "Utiliser ce vol");
        use.type = "button";
        use.addEventListener("click", () => {
          onUse(f, index);
          renderFlights(box, data, onUse, index);
        });
        row.append(use);
      }
      box.append(row);
    });
    if (data.note) box.append(el("div", "flight-result__note", data.note));
  }

  function showError(box, message) {
    box.replaceChildren(el("span", null, message));
    box.classList.add("is-error");
  }

  // ------------------------------------------------------ formulaire OM
  function initForm() {
    const block = document.getElementById("flight-block");
    if (!block) return;
    const radios = Array.from(block.querySelectorAll('input[name="flight_direction"]'));
    const hint = document.getElementById("flight-direction-hint");
    const number = document.getElementById("flight-number");
    const time = document.getElementById("flight-time");
    const city = document.getElementById("flight-city");
    const route = document.getElementById("flight-route");
    const box = document.getElementById("flight-lookup-result");
    const lookupBtn = document.getElementById("flight-lookup");
    const searchBtn = document.getElementById("flight-search");
    const nameInput = document.querySelector('[name="mission_name"]');
    const dateInput = document.querySelector('[name="mission_date"]');

    const current = () => (radios.find((r) => r.checked) || {}).value || "";

    function fromName() {
      const m = ((nameInput && nameInput.value) || "").trim().match(/(?:^|\s)([AR])$/i);
      return m ? { dir: m[1].toUpperCase() === "A" ? "departure" : "arrival", letter: m[1].toUpperCase() } : null;
    }

    // Arrêts du Billet Collectif, dans l'ordre, tels qu'ils sont saisis.
    function stops() {
      return Array.from(document.querySelectorAll("#stops-body tr")).map((tr) => {
        const address = (tr.querySelector('[name="stop_address[]"]') || {}).value || "";
        const town = (tr.querySelector('[name="stop_city[]"]') || {}).value || "";
        return { address, city: town, label: town && address ? town + ", " + address : (town || address) };
      }).filter((s) => s.label.trim());
    }

    function placeText(stop) {
      const known = window.KentPlaces ? (KentPlaces.find(stop.label) || KentPlaces.find(stop.address)) : null;
      return fold([stop.label, known && known.address].filter(Boolean).join(" "));
    }

    function fromStops() {
      const list = stops();
      if (!list.length) return "";
      if (AIRPORT.test(placeText(list[0]))) return "arrival";
      if (AIRPORT.test(placeText(list[list.length - 1]))) return "departure";
      return "";
    }

    // Aéroport de Paris de la mission : premier arrêt pour un atterrissage,
    // dernier pour un décollage. '' si les arrêts n'en nomment pas.
    function airport() {
      const list = stops();
      if (!list.length) return "";
      const dir = current();
      const ordered = dir === "arrival" ? [list[0]] : dir === "departure" ? [list[list.length - 1]]
        : [list[0], list[list.length - 1]];
      for (const stop of ordered) {
        const text = placeText(stop);
        const found = PARIS_AIRPORTS.find(([, pattern]) => pattern.test(text));
        if (found) return found[0];
      }
      return "";
    }

    function setLabel(label, dir) {
      if (!label) return;
      label.textContent = label.dataset["label" + (dir === "arrival" ? "Arrival" : dir === "departure" ? "Departure" : "None")];
    }

    function render() {
      const dir = current();
      setLabel(block.querySelector('label[for="flight-time"]'), dir);
      setLabel(block.querySelector('label[for="flight-city"]'), dir);
      city.placeholder = dir === "arrival" ? city.dataset.placeholderArrival
        : dir === "departure" ? city.dataset.placeholderDeparture : "Ville";
      radios.forEach((r) => r.closest(".flight-switch__opt").classList.toggle("is-on", r.checked));
    }

    function setDirection(dir, why) {
      radios.forEach((r) => { r.checked = r.value === dir; });
      if (hint) hint.textContent = why || "";
      render();
    }

    // Choisi à la main : le sens ne suit plus le nom. Une mission déjà
    // enregistrée dont le sens diffère de celui du nom l'a été.
    const named = fromName();
    let manual = Boolean(current()) && Boolean(named) && named.dir !== current();

    function follow() {
      if (manual) return;
      const byName = fromName();
      if (byName) {
        setDirection(byName.dir, "D'après le « " + byName.letter + " » du nom de la mission.");
        return;
      }
      if (!current()) {
        const byStops = fromStops();
        if (byStops) setDirection(byStops, "D'après les arrêts (aéroport en " + (byStops === "arrival" ? "premier" : "dernier") + " arrêt).");
      }
    }

    radios.forEach((r) => r.addEventListener("change", () => {
      manual = true;
      if (hint) hint.textContent = "";
      render();
    }));
    if (nameInput) nameInput.addEventListener("input", follow);
    const stopsBody = document.getElementById("stops-body");
    if (stopsBody) stopsBody.addEventListener("change", () => { if (!manual && !fromName()) follow(); });
    render();
    follow();

    function fill(f) {
      // Sans sens choisi, celui du vol trouvé : son arrivée à Paris en fait
      // un atterrissage, son départ de Paris un décollage.
      if (!current()) {
        const paris = ["CDG", "ORY", "BVA", "LBG"];
        if (paris.includes(f.arrival.airport)) setDirection("arrival", "");
        else if (paris.includes(f.departure.airport)) setDirection("departure", "");
      }
      const dir = current();
      const ours = dir === "departure" ? f.departure : f.arrival;
      const theirs = dir === "departure" ? f.arrival : f.departure;
      if (f.number) number.value = f.number;
      if (ours && ours.time) {
        time.value = ours.time;
        time.dispatchEvent(new Event("input", { bubbles: true }));
        time.dispatchEvent(new Event("change", { bubbles: true }));
      }
      // Provenance / destination : le nom de la ville seul (« Marrakech »),
      // jamais celui de l'aéroport ; sans ville connue, le champ est laissé
      // tel quel.
      if (theirs && theirs.city) city.value = theirs.city;
      if (route) route.value = f.route || "";
    }

    async function run(button, url, params, onData) {
      button.disabled = true;
      box.classList.remove("is-error");
      box.textContent = "Recherche du vol…";
      try {
        onData(await getJson(url, params));
      } catch (e) {
        showError(box, e.message);
      } finally {
        button.disabled = false;
      }
    }

    function lookup() {
      if (!number.value.trim()) {
        showError(box, "Saisissez d'abord le numéro de vol (ex. AF 1234).");
        number.focus();
        return;
      }
      run(lookupBtn, block.dataset.lookupUrl,
        { number: number.value, date: dateInput ? dateInput.value : "", direction: current() },
        (data) => {
          const index = data.suggestion ? data.suggestion.index : 0;
          if (data.flights[index]) fill(data.flights[index]);
          renderFlights(box, data, (f) => fill(f), index);
        });
    }

    function search() {
      if (!city.value.trim() || !time.value.trim()) {
        showError(box, "Saisissez la ville et l'heure du vol pour retrouver son numéro.");
        (city.value.trim() ? time : city).focus();
        return;
      }
      run(searchBtn, block.dataset.searchUrl,
        { city: city.value, time: time.value, date: dateInput ? dateInput.value : "",
          direction: current(), airport: airport() },
        (data) => renderFlights(box, data, (f) => fill(f), -1));
    }

    lookupBtn.addEventListener("click", lookup);
    searchBtn.addEventListener("click", search);
    // Entrée dans un champ du vol : lance la recherche correspondante plutôt
    // que d'envoyer tout le formulaire.
    number.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); lookup(); } });
    city.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); search(); } });
    // Numéro changé à la main : les aéroports de la recherche précédente ne
    // valent plus.
    number.addEventListener("input", () => { if (route) route.value = ""; });
    // Saisie en majuscules, comme à l'enregistrement.
    number.addEventListener("blur", () => {
      number.value = number.value.replace(/\s+/g, " ").trim().toUpperCase();
    });
  }

  // ------------------------------------------------------------- fiche
  function initCheck() {
    document.querySelectorAll("[data-flight-check]").forEach((btn) => {
      const box = document.getElementById(btn.dataset.result);
      if (!box) return;
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        box.hidden = false;
        box.classList.remove("is-error");
        box.textContent = "Vérification du vol…";
        try {
          const data = await getJson(btn.dataset.url, {
            number: btn.dataset.number, date: btn.dataset.date, direction: btn.dataset.direction || "",
          });
          renderFlights(box, data, null, -1);
        } catch (e) {
          showError(box, e.message);
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  initForm();
  initCheck();
})();
