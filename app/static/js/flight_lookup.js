// Recherche d'un vol par son numéro (AeroDataBox, interrogé par le serveur :
// route missions.vol, la clé ne sort pas de là). Deux écrans :
//
// - formulaire d'ordre de mission : « ✈ Rechercher » à côté du numéro de
//   vol. Le vol est cherché à la date de la mission ; l'heure proposée
//   remplit « Heure du vol » — celle de l'arrivée quand les voyageurs sont
//   pris en charge à l'aéroport (premier arrêt), celle du départ quand ils y
//   sont déposés (dernier arrêt). Les autres heures trouvées restent à un
//   clic, sous le champ ;
// - fiche : « ✈ Vérifier », qui montre le vol tel qu'il est annoncé
//   (statut, heure révisée en cas de retard) sans rien enregistrer.
(function () {
  const AIRPORT = /\b(aeroport|airport|aerogare|cdg|orly)\b/;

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

  async function fetchFlight(url, number, date, role) {
    const params = new URLSearchParams({ number: number || "", date: date || "", role: role || "" });
    let resp, data;
    try {
      resp = await fetch(url + "?" + params.toString(), {
        headers: { Accept: "application/json", "X-Requested-With": "XMLHttpRequest" },
      });
      data = await resp.json();
    } catch (e) {
      throw new Error("Recherche impossible : le serveur ne répond pas.");
    }
    if (!data.ok) throw new Error(data.error || "Recherche impossible.");
    return data;
  }

  // « CDG 13h30 (T2F) », révisée à côté si elle a changé.
  function movementText(m) {
    let text = (m.airport || m.city || "?") + " " + (fmt(m.time) || "—");
    if (m.terminal) text += " (T" + String(m.terminal).replace(/^T/i, "") + ")";
    return text;
  }

  // Une ligne par tronçon : « AF 1234 · Air France · Prévu », le trajet, et
  // les deux heures. `onPick(heure)` (formulaire) les rend cliquables.
  function render(box, data, onPick, chosen) {
    box.replaceChildren();
    box.classList.remove("is-error");
    data.flights.forEach((f, index) => {
      const row = el("div", "flight-result__row" + (f.canceled ? " is-canceled" : ""));
      const head = el("div", "flight-result__head");
      head.append(el("strong", null, f.number || data.number));
      [f.airline, f.status].filter(Boolean).forEach((part) => head.append(" · " + part));
      row.append(head);
      row.append(el("div", "flight-result__route",
        movementText(f.departure) + "  →  " + movementText(f.arrival)));

      const times = el("div", "flight-result__times");
      [["departure", "Départ"], ["arrival", "Arrivée"]].forEach(([side, label]) => {
        const m = f[side];
        if (!m.time) return;
        let text = label + " " + fmt(m.time);
        if (m.revised) text += " (annoncé " + fmt(m.revised) + ")";
        const isChosen = chosen && chosen.index === index && chosen.side === side;
        let chip;
        if (onPick) {
          chip = el("button", "flight-chip" + (isChosen ? " is-chosen" : ""), text);
          chip.type = "button";
          chip.title = "Mettre " + fmt(m.time) + " dans « Heure du vol »";
          chip.addEventListener("click", () => {
            onPick(m.time);
            render(box, data, onPick, { index, side });
          });
        } else {
          chip = el("span", "flight-chip" + (isChosen ? " is-chosen" : "") + (m.revised ? " is-changed" : ""), text);
        }
        times.append(chip);
      });
      row.append(times);
      box.append(row);
    });
  }

  function showError(box, message) {
    box.replaceChildren(el("span", null, message));
    box.classList.add("is-error");
  }

  // ------------------------------------------------------ formulaire OM
  // Sens du vol d'après les arrêts du Billet Collectif : même règle que le
  // serveur (missions._flight_role) et que la pause d'attente à l'aéroport
  // (isAirportStop, mission_form.js, qui connaît les adresses prédéfinies).
  function flightRole() {
    const stops = Array.from(document.querySelectorAll("#stops-body tr")).map((tr) => ({
      address: (tr.querySelector('[name="stop_address[]"]') || {}).value || "",
      city: (tr.querySelector('[name="stop_city[]"]') || {}).value || "",
    })).filter((s) => s.address.trim() || s.city.trim());
    if (!stops.length) return "";
    const label = (s) => (s.city && s.address ? s.city + ", " + s.address : (s.city || s.address));
    const airport = (s) => (typeof window.isAirportStop === "function"
      ? window.isAirportStop(s, label(s))
      : AIRPORT.test(fold(label(s))));
    if (airport(stops[0])) return "arrival";
    if (airport(stops[stops.length - 1])) return "departure";
    return "";
  }

  function initForm() {
    const btn = document.getElementById("flight-lookup");
    const number = document.getElementById("flight-number");
    const time = document.getElementById("flight-time");
    const box = document.getElementById("flight-lookup-result");
    const date = document.querySelector('[name="mission_date"]');
    if (!btn || !number || !time || !box) return;

    function setTime(value) {
      time.value = value;
      // Même signal qu'une saisie : les écouteurs du champ d'heure suivent.
      time.dispatchEvent(new Event("input", { bubbles: true }));
      time.dispatchEvent(new Event("change", { bubbles: true }));
    }

    async function lookup() {
      if (!number.value.trim()) {
        showError(box, "Saisissez d'abord le numéro de vol (ex. AF 1234).");
        number.focus();
        return;
      }
      btn.disabled = true;
      box.classList.remove("is-error");
      box.textContent = "Recherche du vol…";
      try {
        const data = await fetchFlight(btn.dataset.url, number.value, date && date.value, flightRole());
        const s = data.suggestion;
        if (s && s.time) setTime(s.time);
        render(box, data, setTime, s);
      } catch (e) {
        showError(box, e.message);
      } finally {
        btn.disabled = false;
      }
    }

    btn.addEventListener("click", lookup);
    // Entrée dans le champ du numéro : lance la recherche plutôt que
    // d'envoyer tout le formulaire.
    number.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        lookup();
      }
    });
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
          const data = await fetchFlight(btn.dataset.url, btn.dataset.number, btn.dataset.date, btn.dataset.role);
          render(box, data, null, data.suggestion);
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
