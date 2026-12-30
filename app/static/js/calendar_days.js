// Les cases d'un mois sans ses missions, comme planning/_month.html :
// l'écran d'ouverture de l'application (opening.html) et un mois qui glisse
// avant d'être lu (planning_swipe.js). Dates en UTC, sans heure.
window.KentDays = (function () {
  const DAY = 24 * 3600 * 1000;
  const iso = (date) => date.toISOString().slice(0, 10);
  const plus = (date, days) => new Date(date.getTime() + days * DAY);

  function weekNumber(monday) {
    const thursday = plus(monday, 3);
    return Math.floor((thursday - Date.UTC(thursday.getUTCFullYear(), 0, 1)) / (7 * DAY)) + 1;
  }

  // `first` : le premier du mois ; `today` : « 2026-12-30 ». Une ligne de
  // tableau par semaine.
  function monthRows(first, today) {
    const rows = [];
    let day = plus(first, -((first.getUTCDay() + 6) % 7));
    do {
      const row = document.createElement("tr");
      const week = document.createElement("th");
      week.className = "month__week";
      week.scope = "row";
      week.textContent = weekNumber(day);
      row.append(week);
      for (let i = 0; i < 7; i++) {
        const cell = document.createElement("td");
        cell.className = "month__day" + (day.getUTCMonth() !== first.getUTCMonth() ? " is-out" : "")
          + (iso(day) === today ? " is-today" : "") + (i === 6 ? " is-sunday" : "");
        const number = document.createElement("span");
        number.className = "month__num";
        number.textContent = day.getUTCDate();
        cell.append(number);
        row.append(cell);
        day = plus(day, 1);
      }
      rows.push(row);
    } while (day.getUTCMonth() === first.getUTCMonth());
    return rows;
  }

  function monthLabel(first) {
    const label = first.toLocaleDateString("fr-FR", { month: "long", year: "numeric", timeZone: "UTC" });
    return label.charAt(0).toUpperCase() + label.slice(1);
  }

  return { iso, plus, weekNumber, monthRows, monthLabel };
})();
