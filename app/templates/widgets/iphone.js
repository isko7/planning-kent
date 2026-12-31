// Variables used by Scriptable.
// These must be at the very top of the file. Do not edit.
// icon-color: red; icon-glyph: bus;

// KENT Planning : widgets pour iPhone et iPad, dans l'appli gratuite Scriptable. Mode d'emploi : __SITE__/appli/
// Ce script est personnel : il montre vos missions, ne le partagez pas. Il se met à jour tout seul, une fois par jour.
const VERSION = "__VERSION__";
const SITE = "__SITE__";
const TOKEN = "__TOKEN__";
const MINUTE = 60 * 1000, HOUR = 60 * MINUTE;
const DAYS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];

// Ce que montre un widget : le premier mot de son « Parameter ». Un administrateur peut ajouter le nom d'un chauffeur.
// Son titre convient aussi, comme les façons de le dire de `also`. Le dernier mot peut être « clair » ou « sombre » ; sinon, le widget suit le thème de l'iPhone.
const VIEWS = {
  mois: { title: "Calendrier du mois", draw: month, large: true, family: "large", also: ["calendrier mensuel", "calendrier", "mensuel"] },
  semaine: { title: "Semaine", draw: week, large: true, family: "large", also: ["semaine, jour par jour", "calendrier de la semaine", "hebdo"] },
  missions: { title: "Missions à venir", draw: list, family: "large" },
  prochaine: { title: "Prochaine mission", draw: next, family: "medium" },
  vols: { title: "Vols à suivre", draw: flights, family: "medium", also: ["vols de vos missions"] },
  recherche: { title: "Recherche de vol", draw: search, family: "medium", also: ["recherche d'un vol"] },
  verifier: { title: "À vérifier", draw: check, family: "large", admin: true, also: ["ce qui manque aux prochaines missions", "missions à vérifier"] },
};

// Couleur en clair, couleur en sombre.
const PALETTE = {
  card: ["#ffffff", "#1b1c21"],
  text: ["#17181c", "#e6e7eb"],
  muted: ["#6f7079", "#a0a2ab"],
  faint: ["#b4b4ba", "#62646d"],
  line: ["#e2e0da", "#33353c"],
  soft: ["#f1eee7", "#2a2b31"],
  accent: ["#d6293a", "#ff6b77"],
  warn: ["#9a5b00", "#f0b45a"],
  warnSoft: ["#fff2df", "#33260f"],
};
const COLORS = {};
/** « clair » ou « sombre » ; sinon, le thème de l'iPhone. */
function paint(theme) {
  for (const [name, [light, dark]] of Object.entries(PALETTE))
    COLORS[name] = theme === "clair" ? new Color(light) : theme === "sombre" ? new Color(dark) : Color.dynamic(new Color(light), new Color(dark));
}

// ---------------------------------------------------------------- ce qui est gardé sur le téléphone
const files = FileManager.local();
const STORE = files.joinPath(files.documentsDirectory(), "kent-planning.json");
const EMPTY = { script: TOKEN, token: "", at: 0, checked: 0, data: null };
let store = { ...EMPTY };
try {
  const kept = files.fileExists(STORE) ? JSON.parse(files.readString(STORE)) : null;
  if (kept && kept.script === TOKEN) store = { ...EMPTY, ...kept };   // un autre script est peut-être celui d'un autre compte
} catch (e) { /* fichier abîmé : on repart de zéro */ }
const save = () => files.writeString(STORE, JSON.stringify(store));

async function ask(path) {
  for (const token of store.token ? [store.token, TOKEN] : [TOKEN]) {
    const req = new Request(SITE + path);
    req.timeoutInterval = 20;                                 // le serveur et sa base peuvent être endormis
    req.headers = { Authorization: `Bearer ${token}` };
    const text = await req.loadString(), status = req.response.statusCode;
    if (status === 200) return text;
    if (status !== 401) throw new Error(`HTTP ${status}`);
  }
  store = { ...EMPTY };                                       // accès retiré ou mot de passe changé : plus aucune mission ici
  save();
  throw new Error("refusé");
}

/** Missions : celles du téléphone si elles ont moins de 25 min, sinon celles du site. Sans réseau, les dernières reçues. */
async function load(force) {
  if (!force && store.data && Date.now() - store.at < 25 * MINUTE) return;
  try {
    const data = JSON.parse(await ask("/appli/widgets.json"));
    if (!data.account || !Array.isArray(data.missions)) return;
    if (data.token) store.token = data.token;
    store.data = data;
    store.at = Date.now();
    save();
  } catch (e) { console.log(`Missions : ${e}`); }
}

/** Nouvelle version du script, une fois par jour, ou dès qu'on l'ouvre à la main. Elle sert à partir du prochain passage. */
async function update(now) {
  if (!store.data || (!now && Date.now() - store.checked < 20 * HOUR)) return;
  try {
    const code = await ask("/appli/widget-iphone.js");
    const version = /^const VERSION = "([0-9a-f]{10})";$/m.exec(code);
    if (!version || !code.trimEnd().endsWith("// fin")) return;     // réponse incomplète : on garde la version actuelle
    store.checked = Date.now();
    save();
    if (version[1] === VERSION) return;
    const fm = files.isFileStoredIniCloud(module.filename) ? FileManager.iCloud() : files;
    fm.writeString(module.filename, code);
  } catch (e) { console.log(`Mise à jour : ${e}`); }
}

// ---------------------------------------------------------------- jours et heures : ceux de Paris, écrits « 2026-01-31 »
const NOW = new Date().toLocaleString("sv-SE", { timeZone: "Europe/Paris" }).replace(" ", "T").slice(0, 16);
const TODAY = NOW.slice(0, 10);
const noon = (day) => new Date(`${day}T12:00:00Z`);
const add = (day, n) => { const d = noon(day); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const weekday = (day) => (noon(day).getUTCDay() + 6) % 7;     // 0 : lundi
const words = (day, options) => noon(day).toLocaleDateString("fr-FR", { ...options, timeZone: "UTC" });
const capital = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const plain = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
function nice(day, short) {
  const date = words(day, short ? { weekday: "short", day: "numeric", month: "short" } : { weekday: "long", day: "numeric", month: "long" });
  return day === TODAY ? "Aujourd'hui" : day === add(TODAY, 1) ? "Demain" : capital(date);
}

const label = (m) => m.name + (m.draft ? " *" : "");          // « * » pour un brouillon, comme sur le site
const from = (m) => `${m.date}T${(m.start || "00:00").padStart(5, "0")}`;
const to = (m) => (m.end ? `${m.night ? add(m.date, 1) : m.date}T${m.end.padStart(5, "0")}` : `${add(m.date, 1)}T00:00`);
const coming = (missions) => missions.filter((m) => to(m) > NOW).sort((a, b) => (from(a) < from(b) ? -1 : from(a) > from(b) ? 1 : 0));

// ---------------------------------------------------------------- éléments
// Tailles (petit, largeur du moyen, hauteur du grand) selon la hauteur de l'écran : iOS ne les donne pas aux scripts.
const SIZES = [[912, 170, 364, 382], [896, 169, 360, 379], [844, 158, 338, 354], [812, 155, 329, 345], [736, 157, 348, 357], [667, 148, 321, 324], [0, 141, 292, 311]];
function sizeOf(family) {
  const s = Device.screenSize(), tall = Math.max(s.width, s.height);
  const [small, wide, high] = Device.isPad() ? (tall >= 1366 ? [170, 379, 379] : [155, 342, 342]) : SIZES.find(([h]) => tall >= h).slice(1);
  return { small: [small, small], medium: [wide, small], large: [wide, high], extraLarge: [wide * 2, high] }[family] || [wide, small];
}

function text(parent, value, size, { bold, color = COLORS.text, scale = 1, lines = 1 } = {}) {
  const t = parent.addText(String(value));
  t.font = bold ? Font.boldSystemFont(size) : Font.systemFont(size);
  t.textColor = color;
  t.lineLimit = lines;
  t.minimumScaleFactor = scale;
  return t;
}

function box(parent, w, h, { vertical, url } = {}) {
  const s = parent.addStack();
  if (w || h) s.size = new Size(w || 0, h || 0);
  if (vertical) s.layoutVertically(); else s.centerAlignContent();
  if (url) s.url = link(url);
  return s;
}

const link = (url) => (url.startsWith("/") ? SITE + url : url);

function rule(parent, width) {
  const line = box(parent, width, 0.7);
  line.backgroundColor = COLORS.line;
  line.addSpacer();
}

/** Texte lisible sur la couleur d'un chauffeur. */
function ink(hex) {
  const [r, g, b] = hex.match(/\w\w/g).map((h) => { const v = parseInt(h, 16) / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return new Color(0.2126 * r + 0.7152 * g + 0.0722 * b > 0.42 ? "#17181c" : "#ffffff");
}

/** Largeur approchée d'un texte gras : un script ne peut pas la mesurer. */
const wide = (value, size) => [...value].reduce((sum, c) => sum + (/[ .,:;'!|ijltfI1()]/.test(c) ? 0.33 : /[mwMW…]/.test(c) ? 0.9 : /[A-Z0-9&]/.test(c) ? 0.67 : 0.57), 0) * size;

/** Découpe un texte en lignes de `room` points au plus ; la dernière finit par « … » s'il en reste. */
function fold(value, size, room, lines) {
  const rows = [];
  let rest = value.split(" ");
  while (rest.length && rows.length < lines - 1) {
    let n = 1;
    while (n < rest.length && wide(rest.slice(0, n + 1).join(" "), size) <= room) n++;
    rows.push(rest.splice(0, n).join(" "));
  }
  if (!rest.length) return rows;
  const last = [...rest.join(" ")];
  if (wide(last, size) <= room) return [...rows, last.join("")];
  while (last.length && wide([...last, "…"], size) > room) last.pop();
  return [...rows, last.join("").trimEnd() + "…"];
}

// iOS donne peu de mémoire à un widget et le laisse blanc s'il en manque. Dans les calendriers, chaque mission et chaque
// numéro est donc une petite image, au lieu d'un bloc, d'un texte et d'espaces ; la même sert à toutes les missions semblables.
const pictures = {};
function picture(parent, w, h, url, name, draw) {
  [w, h] = [w, h].map((n) => Math.floor(n * 3) / 3);          // des pixels entiers : bords nets
  const key = [w, h, ...name].join("|");
  if (!pictures[key]) {
    const ctx = new DrawContext();
    ctx.size = new Size(w, h);
    ctx.opaque = false;
    ctx.respectScreenScale = true;
    draw(ctx);
    pictures[key] = ctx.getImage();
  }
  const shown = parent.addImage(pictures[key]);
  shown.imageSize = new Size(w, h);
  if (url) shown.url = link(url);
  return shown;
}

const LINE = 1.2;                                             // hauteur d'une ligne, pour une police de 1

/** Texte court en gras, centré. Dessiné en noir puis teinté : sa couleur suit le thème, ce qu'une image ne sait pas faire. */
function stamp(parent, value, w, h, size, color, url) {
  picture(parent, w, h, url, ["texte", value, size], (ctx) => {
    ctx.setFont(Font.boldSystemFont(size));
    ctx.setTextColor(new Color("#000000"));
    ctx.setTextAlignedCenter();
    ctx.drawTextInRect(String(value), new Rect(0, (h - size * LINE) / 2, w, size * LINE + 1));
  }).tintColor = color;
}

/** Une mission, à la couleur de son chauffeur. Un appui ouvre sa fiche. */
function chip(parent, mission, value, w, h, size, lines = 1) {
  const room = w - 4, longest = lines > 1 ? Math.max(...value.split(" ").map((word) => wide(word, size))) : wide(value, size);
  size *= Math.max(lines > 1 ? 0.75 : 0.85, Math.min(1, room / longest));
  picture(parent, w, h, mission.url, ["mission", mission.color, value, lines], (ctx) => {
    const shape = new Path(), rows = fold(value, size, room + 0.1, lines), top = (h - rows.length * size * LINE) / 2;
    shape.addRoundedRect(new Rect(0, 0, ctx.size.width, ctx.size.height), 3, 3);
    ctx.addPath(shape);
    ctx.setFillColor(new Color(mission.color));
    ctx.fillPath();
    ctx.setFont(Font.boldSystemFont(size));
    ctx.setTextColor(ink(mission.color));
    // Bien plus large que l'image : un texte mal mesuré est coupé au bord, jamais renvoyé à la ligne.
    rows.forEach((row, i) => ctx.drawTextInRect(row, new Rect(2.5, top + i * size * LINE, w * 3, size * LINE + 1)));
  });
}

function header(widget, value, scene, w) {
  const row = box(widget, w, 20);
  text(row, value, 15, { bold: true });
  row.addSpacer(8);
  row.addSpacer();
  const old = Date.now() - store.at > 12 * HOUR;              // plus relues depuis longtemps : on le dit
  if (old) text(row, `Lu le ${new Date(store.at).toLocaleDateString("fr-FR", { day: "numeric", month: "short" })}`, 11, { color: COLORS.accent });
  else if (scene.admin) text(row, scene.driver ? scene.driver.name : "Tous les chauffeurs", 11, { color: COLORS.muted });
}

function empty(widget, value) {
  widget.addSpacer();
  const row = widget.addStack();
  row.addSpacer();
  const t = text(row, value, 14, { color: COLORS.muted, lines: 6, scale: 0.7 });
  t.centerAlignText();
  row.addSpacer();
  widget.addSpacer();
}

// ---------------------------------------------------------------- mois et semaine
const PAD = 9;
// Une mission ouvre sa fiche ; à côté, le site s'ouvre dans la même vue que le widget. Jamais un lien dans un autre : iOS choisirait.
const planningUrl = (view, day, scene) => `/planning/?vue=${view}&date=${day}${scene.driver ? `&driver_id=${scene.driver.id}` : ""}`;

function month(widget, scene, [w, h]) {
  const first = `${TODAY.slice(0, 8)}01`, monday = add(first, -weekday(first)), last = add(`${add(first, 32).slice(0, 8)}01`, -1);
  const weeks = Math.ceil((weekday(first) + Number(last.slice(8))) / 7);
  const inner = w - 2 * PAD, col = inner / 7, row = (h - 2 * PAD - 20 - 15 - weeks * 0.7) / weeks, size = 8.5, line = 10.2;
  widget.setPadding(PAD, PAD, PAD, PAD);
  widget.url = link(planningUrl("mois", TODAY, scene));
  header(widget, capital(words(first, { month: "long", year: "numeric" })), scene, inner);
  const names = box(widget, inner, 15);
  DAYS.forEach((name, i) => stamp(names, name, col, 15, 9.5, i === 6 ? COLORS.accent : COLORS.muted));
  for (let r = 0; r < weeks; r++) {
    rule(widget, inner);
    const week = box(widget, inner, row);
    for (let i = 0; i < 7; i++) {
      const day = add(monday, r * 7 + i), missions = scene.missions.filter((m) => m.date === day);
      const url = missions.length ? `${planningUrl("mois", day, scene)}&jour=1` : null;
      const cell = box(week, col, row, { vertical: true });
      cell.setPadding(1, 1, 0, 1);
      cell.spacing = 1;
      const number = Number(day.slice(8));
      if (day === TODAY) {
        const top = box(cell, col - 2, 13, { url });
        top.addSpacer();
        const badge = box(top, 18, 13);
        badge.backgroundColor = COLORS.text; badge.cornerRadius = 6;
        stamp(badge, number, 18, 13, 9.5, COLORS.card);
        top.addSpacer();
      } else stamp(cell, number, col - 2, 13, 9.5, day.slice(0, 7) !== TODAY.slice(0, 7) ? COLORS.faint : i === 6 ? COLORS.accent : COLORS.text, url);
      // Sur deux lignes chacune si elles tiennent toutes ainsi, sinon sur une ; puis « +2 ».
      const room = row - 15, need = (m) => (label(m).includes(" ") && wide(label(m), size) > col - 6 ? 2 : 1), tall = (lines) => lines * line + 1.5;
      const both = missions.reduce((sum, m) => sum + tall(need(m)) + 1, 0) <= room;
      let shown = missions.length;
      const used = (n) => missions.slice(0, n).reduce((sum, m) => sum + tall(both ? need(m) : 1) + 1, 0);
      while (shown > 0 && used(shown) + (shown < missions.length ? 9 : 0) > room) shown--;
      for (const m of missions.slice(0, shown)) {
        const lines = both ? need(m) : 1;
        chip(cell, m, label(m), col - 2, tall(lines), size, lines);
      }
      if (shown < missions.length) stamp(cell, `+${missions.length - shown}`, col - 2, 9, 7.5, COLORS.muted, url);
      cell.addSpacer();
    }
  }
}

function week(widget, scene, [w, h]) {
  const monday = add(TODAY, -weekday(TODAY)), sunday = add(monday, 6), short = { day: "numeric", month: "short" };
  const inner = w - 2 * PAD, row = (h - 2 * PAD - 22 - 7 * 0.7) / 7, left = 34, size = 10, tall = 16;
  widget.setPadding(PAD, PAD, PAD, PAD);
  widget.url = link(planningUrl("semaine", TODAY, scene));
  header(widget, `${monday.slice(0, 7) === sunday.slice(0, 7) ? Number(monday.slice(8)) : words(monday, short)} – ${words(sunday, short)}`, scene, inner);
  widget.addSpacer(2);
  for (let i = 0; i < 7; i++) {
    const day = add(monday, i), missions = scene.missions.filter((m) => m.date === day), today = day === TODAY;
    rule(widget, inner);
    const url = planningUrl("semaine", day, scene);
    const line = box(widget, inner, row, { url: missions.length ? null : url });
    const date = box(line, left, row, { vertical: true, url: missions.length ? url : null });
    date.addSpacer();
    text(date, DAYS[i], 9.5, { bold: true, color: today || i === 6 ? COLORS.accent : COLORS.muted });
    text(date, Number(day.slice(8)), 13, { bold: true, color: today ? COLORS.accent : COLORS.text });
    date.addSpacer();
    // Les missions l'une après l'autre, sur autant de lignes que la place le permet ; puis « +2 ».
    const width = inner - left, most = Math.max(1, Math.floor((row - 3) / (tall + 2))), lines = [[]];
    let x = 0, shown = 0;
    for (const m of missions) {
      const value = [m.start, label(m), scene.several && m.surname ? `· ${m.surname}` : ""].filter(Boolean).join(" ");
      const size1 = Math.min(width, wide(value, size) + 8);
      if (x && x + size1 > width - (lines.length === most && shown < missions.length - 1 ? 20 : 0)) {
        if (lines.length === most) break;
        lines.push([]); x = 0;
      }
      lines[lines.length - 1].push([m, value, size1]);
      x += size1 + 3;
      shown++;
    }
    const all = box(line, width, row, { vertical: true });
    all.addSpacer();
    lines.forEach((items, n) => {
      if (n) all.addSpacer(2);
      const flow = box(all, width, tall);
      items.forEach(([m, value, size1], k) => { if (k) flow.addSpacer(3); chip(flow, m, value, size1, tall, size); });
      if (n === lines.length - 1 && shown < missions.length) { flow.addSpacer(3); text(flow, `+${missions.length - shown}`, 10, { bold: true, color: COLORS.muted }); }
      flow.addSpacer();
    });
    all.addSpacer();
  }
}

// ---------------------------------------------------------------- listes
/** Lignes groupées par jour, tant qu'il y a de la place. */
function byDay(widget, missions, w, room, tall, draw) {
  let day = "", hidden = 0;
  for (const m of missions) {
    const title = m.date !== day ? 19 : 0;
    if (hidden || room < title + tall) { hidden++; continue; }
    if (title) {
      day = m.date;
      const head = box(widget, w, 19);
      text(head, day === TODAY || day === add(TODAY, 1) ? `${nice(day)} · ${words(day, { weekday: "long", day: "numeric", month: "long" })}` : nice(day), 10.5, { bold: true, color: day === TODAY ? COLORS.accent : COLORS.muted });
      head.addSpacer();
    }
    draw(m);
    room -= title + tall;
  }
  if (hidden && room > 11) text(widget, `et ${hidden} autre${hidden > 1 ? "s" : ""}`, 10, { color: COLORS.muted });
  widget.addSpacer();
}

function bar(row, color, h) {
  const s = box(row, 4, h);
  s.backgroundColor = new Color(color);
  s.cornerRadius = 2;
  s.addSpacer();
}

function mission(widget, scene, m, w, tall, warning) {
  const row = box(widget, w, tall, { url: m.url });
  bar(row, m.color, tall - 6);
  row.addSpacer(7);
  const time = box(row, 36, tall, { vertical: true });
  time.addSpacer(); text(time, m.start || "—", 12, { bold: true }); if (m.end) text(time, m.end, 10, { color: COLORS.muted }); time.addSpacer();
  const what = box(row, 0, 0, { vertical: true });
  text(what, label(m), 12.5, { bold: true });
  const detail = warning || [scene.several ? m.driver : "", m.vehicle].filter(Boolean).join(" · ");
  if (detail) text(what, detail, 10.5, { bold: !!warning, color: warning ? COLORS.warn : COLORS.muted });
  row.addSpacer();
  if (m.flight && !warning) text(row, `${m.flight.icon || ""} ${m.flight.number}`.trim(), 10.5);
}

function list(widget, scene, [w, h]) {
  const inner = w - 24, missions = coming(scene.missions);
  widget.setPadding(11, 12, 8, 12);
  header(widget, VIEWS.missions.title, scene, inner);
  if (!missions.length) return empty(widget, "Aucune mission à venir.");
  byDay(widget, missions, inner, h - 39, 31, (m) => mission(widget, scene, m, inner, 31));
}

function check(widget, scene, [w, h]) {
  const inner = w - 24, missions = coming(scene.missions).filter((m) => m.check);
  widget.setPadding(11, 12, 8, 12);
  header(widget, VIEWS.verifier.title, { ...scene, admin: false }, inner);
  if (!missions.length && !scene.data.alerts.length) return empty(widget, "Rien à vérifier pour les sept prochains jours.");
  let room = h - 39;
  for (const alert of scene.data.alerts) {
    widget.addSpacer(4);
    const row = box(widget, inner, 24, { url: alert.url });
    row.backgroundColor = COLORS.warnSoft; row.cornerRadius = 7; row.setPadding(0, 9, 0, 9);
    text(row, alert.text, 11.5, { bold: true, color: COLORS.warn }); row.addSpacer();
    room -= 28;
  }
  byDay(widget, missions, inner, room, 31, (m) => mission(widget, { ...scene, several: true }, m, inner, 31, m.check.join(" · ")));
}

function button(row, value, back, front, url) {
  const s = box(row, 44, 24, { url });
  s.backgroundColor = new Color(back); s.cornerRadius = 6;
  s.addSpacer(); text(s, value, 10.5, { bold: true, color: new Color(front) }); s.addSpacer();
}

/** Flightradar24 : vers sa carte en direct si le vol est en cours, choix fait par le site. Un autre jour, droit vers le vol : l'appli s'ouvre. */
function fr24(m) {
  const near = m.date === TODAY || m.date === add(TODAY, -1);
  return near ? m.flight.fr24 : `https://www.flightradar24.com/data/flights/${m.flight.number.replace(/\W/g, "").toLowerCase()}`;
}

function flights(widget, scene, [w, h]) {
  const inner = w - 24, missions = coming(scene.missions).filter((m) => m.flight && m.flight.fr24);
  widget.setPadding(11, 12, 8, 12);
  header(widget, VIEWS.vols.title, scene, inner);
  if (!missions.length) return empty(widget, "Aucun vol à suivre dans les prochains jours.");
  byDay(widget, missions, inner, h - 39, 32, (m) => {
    const row = box(widget, inner, 32), f = m.flight;
    bar(row, m.color, 26);
    row.addSpacer(7);
    const what = box(row, 0, 0, { vertical: true, url: f.url });
    text(what, [`${f.icon || ""} ${f.number}`.trim(), f.time].filter(Boolean).join(" · "), 12.5, { bold: true });
    text(what, [f.city, label(m), scene.several ? m.driver : ""].filter(Boolean).join(" · "), 10.5, { color: COLORS.muted });
    row.addSpacer();
    row.addSpacer(4);
    button(row, "FR24", "#f2b01e", "#3d2a00", fr24(m));
    if (f.adp) { row.addSpacer(5); button(row, "ADP", "#1d63d8", "#ffffff", f.adp); }
  });
}

// ---------------------------------------------------------------- prochaine mission
function next(widget, scene, [w, h], family) {
  // Dans une même journée, une mission sans horaire ne passe pas devant celles qui en ont un.
  const m = coming(scene.missions).sort((a, b) => (a.date === b.date ? !a.start - !b.start : 0))[0], lock = family.startsWith("accessory");
  if (!m) return lock ? text(widget, "Aucune mission", 13, { color: Color.white() }) : empty(widget, "Aucune mission à venir.");
  const running = m.start && m.end && from(m) <= NOW, small = family === "small", f = m.flight;
  widget.url = link(m.url);
  if (lock) return onLock(widget, m, running, family);
  widget.setPadding(12, 14, 12, 12);
  text(widget, running ? (small ? "En cours" : `En cours, jusqu'à ${m.end}`) : small ? nice(m.date, true) : `Prochaine mission · ${nice(m.date)}`, 11.5, { bold: true, color: COLORS.accent, scale: 0.7 });
  widget.addSpacer(3);
  const top = widget.addStack();
  top.centerAlignContent();
  text(top, m.start ? (small || !m.end ? m.start : `${m.start} – ${m.end}`) : "Sans horaire", m.start ? 28 : 18, { bold: true, scale: 0.6 });
  if (!small && m.place) {
    top.addSpacer();
    const go = box(top, 62, 28, { url: `https://maps.apple.com/?daddr=${encodeURIComponent(m.place)}` });
    go.backgroundColor = new Color("#1d63d8"); go.cornerRadius = 7;
    go.addSpacer(); text(go, "Y aller", 12, { bold: true, color: Color.white() }); go.addSpacer();
  }
  widget.addSpacer(3);
  const name = widget.addStack();
  name.centerAlignContent();
  bar(name, m.color, 16);
  name.addSpacer(6);
  text(name, label(m), 15, { bold: true, scale: 0.8 });
  const lines = [[[scene.several ? m.driver : "", m.vehicle].filter(Boolean).join(" · "), COLORS.muted], [m.place, COLORS.text],
    [f && [`${f.icon || ""} ${f.number}`.trim(), f.time, f.city].filter(Boolean).join(" · "), COLORS.text]].filter(([value]) => value);
  for (const [value, color] of lines) { widget.addSpacer(3); text(widget, value, 11.5, { color }); }
  widget.addSpacer();
}

/** Écran verrouillé : iOS impose une seule couleur. */
function onLock(widget, m, running, family) {
  const day = running ? "En cours" : nice(m.date, true), white = { color: Color.white() };
  if (family === "accessoryInline") return widget.addText([m.date === TODAY ? "" : nice(m.date, true), m.start, label(m)].filter(Boolean).join(" "));
  if (family === "accessoryCircular") {
    widget.addAccessoryWidgetBackground = true;
    for (const [value, size] of [[running ? "En cours" : m.date === TODAY ? "Auj." : capital(words(m.date, { weekday: "short", day: "numeric" })), 10], [m.start || label(m), 15]]) text(widget, value, size, { ...white, bold: true, scale: 0.5 }).centerAlignText();
    return null;
  }
  text(widget, [day, m.start && m.end ? `${m.start} – ${m.end}` : m.start].filter(Boolean).join(" · "), 13, { ...white, bold: true, scale: 0.7 });
  text(widget, label(m), 15, { ...white, bold: true, scale: 0.7 });
  return text(widget, m.place || m.vehicle || "", 12, { ...white, scale: 0.8 });
}

// ---------------------------------------------------------------- recherche de vol
const board = (airport, sense) => `/suivi-vol/?mode=aeroport&aeroport=${airport}&sens=${sense}`;

function search(widget, scene, [w], family) {
  const ask = `${URLScheme.forRunningScript()}${URLScheme.forRunningScript().includes("?") ? "&" : "?"}vol=1`;
  widget.setPadding(12, 12, 12, 12);
  widget.url = ask;
  text(widget, "Recherche de vol", 14, { bold: true });
  widget.addSpacer();
  const field = box(widget, w - 24, family === "small" ? 48 : 40, { url: ask });
  field.backgroundColor = COLORS.soft; field.cornerRadius = 11; field.setPadding(0, 11, 0, 11);
  text(field, "✈︎", 16, { color: COLORS.accent }); field.addSpacer(8);
  text(field, "Numéro de vol", 14, { color: COLORS.muted, scale: 0.7 }); field.addSpacer();
  widget.addSpacer();
  if (family === "small") return;
  const row = widget.addStack(), cell = (w - 24 - 18) / 4;
  [["Arr. CDG", "CDG", "arrivees"], ["Dép. CDG", "CDG", "departs"], ["Arr. Orly", "ORY", "arrivees"], ["Dép. Orly", "ORY", "departs"]].forEach(([value, airport, sense], i) => {
    if (i) row.addSpacer(6);
    const s = box(row, cell, 32, { url: board(airport, sense) });
    s.backgroundColor = COLORS.soft; s.cornerRadius = 9;
    s.addSpacer(); text(s, value, 11.5, { bold: true, scale: 0.8 }); s.addSpacer();
  });
}

/** Dans Scriptable, après un appui sur le widget : le numéro et le jour, puis le vol s'ouvre. */
async function askFlight() {
  const sheet = new Alert();
  sheet.title = "Recherche de vol";
  sheet.addTextField("Numéro de vol");
  ["Suivre aujourd'hui", "Suivre demain", "Suivre hier", "Ouvrir dans Flightradar24"].forEach((value) => sheet.addAction(value));
  sheet.addCancelAction("Fermer");
  const i = await sheet.presentAlert();
  if (i < 0) return;
  const number = sheet.textFieldValue(0).toUpperCase().replace(/[^A-Z0-9]/g, "");
  if (!/^[A-Z0-9]{2,3}[0-9]{1,4}[A-Z]?$/.test(number)) { await tell("Numéro de vol attendu : deux ou trois lettres, puis des chiffres."); return askFlight(); }
  Safari.open(i === 3 ? `https://www.flightradar24.com/data/flights/${number.toLowerCase()}` : `${SITE}/suivi-vol/?mode=vol&numero=${number}&date=${add(TODAY, [0, 1, -1][i])}`);
}

// ---------------------------------------------------------------- choix du widget
/** Ce que demande un « Parameter » : { key, driver, theme }, vides s'il n'en dit rien. */
function understand(parameter) {
  const simple = (s) => plain(s).replace(/’/g, "'").replace(/[«»"“”.,:;]+/g, " ").replace(/\s+/g, " ").trim();
  const words = simple(parameter).split(" "), theme = ["clair", "sombre"].includes(words[words.length - 1]) ? words.pop() : "";
  const asked = words.join(" ").replace(/^(les?|la) /, "");
  // Le mot ou le titre d'un widget, le plus long d'abord : « Calendrier du mois Exemple » se lit « mois Exemple ».
  const known = Object.entries(VIEWS).flatMap(([key, v]) => [key, v.title, ...(v.also || [])].map((s) => [simple(s), key])).sort((a, b) => b[0].length - a[0].length);
  const found = known.find(([s]) => asked === s || asked.startsWith(s + " "));
  if (found) return { key: found[1], driver: asked.slice(found[0].length).trim(), theme };
  const [first, ...rest] = asked.split(" "), near = Object.keys(VIEWS).find((k) => first && (k.startsWith(first) || first.startsWith(k)));
  return near ? { key: near, driver: rest.join(" "), theme } : { key: "", driver: asked, theme };
}

async function build(family, parameter) {
  const widget = new ListWidget(), lock = family.startsWith("accessory");
  const { key, driver, theme } = understand(parameter);
  paint(theme);
  if (!lock) widget.backgroundColor = COLORS.card;
  const view = VIEWS[lock ? "prochaine" : key || (family === "large" || family === "extraLarge" ? "mois" : "prochaine")];
  const size = sizeOf(family);
  widget.refreshAfterDate = new Date(Date.now() + 30 * MINUTE);
  const say = (value) => { if (lock) text(widget, value, 12, { color: Color.white(), lines: 3, scale: 0.7 }); else { widget.setPadding(12, 12, 12, 12); empty(widget, value); } return widget; };

  if (view !== VIEWS.recherche) {
    await load();
    const data = store.data;
    if (!data) return say(store.at || !(await reachable()) ? "Missions en attente du réseau." : "Copiez à nouveau le script depuis la page Appli du site.");
    if (!data.account.planning) return say("Votre compte n'a pas de planning à afficher.");
    if (view.admin && !data.account.admin) return say("Ce widget est réservé aux administrateurs.");
    if (view.large && !["large", "extraLarge"].includes(family)) return say(`${view.title}\u00a0: choisissez la grande taille.`);
    if (family === "small" && view !== VIEWS.prochaine) return say(`${view.title}\u00a0: choisissez la taille moyenne ou grande.`);
    const admin = data.account.admin, chosen = admin && driver ? data.drivers.find((d) => plain(d.name).replace(/’/g, "'").includes(driver)) : null;
    if (admin && driver && !chosen) return say(`Chauffeur inconnu\u00a0: ${driver}. Dans Parameter, écrivez par exemple «\u00a0mois\u00a0» ou «\u00a0mois Exemple\u00a0».`);
    const missions = chosen ? data.missions.filter((m) => m.driver_id === chosen.id) : data.missions;
    widget.url = SITE + "/planning/";
    view.draw(widget, { data, admin, driver: chosen, several: admin && !chosen, missions }, size, family);
    // Se redessine quand une mission commence ou finit, et à minuit. iOS reste libre de le faire plus tard.
    const change = missions.flatMap((m) => [from(m), to(m)]).concat(`${add(TODAY, 1)}T00:00`).filter((t) => t > NOW).sort()[0];
    const wait = (Date.parse(change + ":00Z") - Date.parse(NOW + ":00Z"));
    widget.refreshAfterDate = new Date(Date.now() + Math.min(wait + MINUTE, 30 * MINUTE));
  } else view.draw(widget, {}, size, family);
  return widget;
}

/** Le site répond, donc c'est l'accès qui est refusé. */
async function reachable() {
  try { const req = new Request(SITE + "/manifest.webmanifest"); req.timeoutInterval = 8; await req.load(); return true; } catch (e) { return false; }
}

async function tell(value) {
  const sheet = new Alert();
  sheet.title = "KENT Planning";
  sheet.message = value;
  sheet.addAction("OK");
  await sheet.presentAlert();
}

async function menu() {
  await load(true);
  const keys = Object.keys(VIEWS).filter((k) => !VIEWS[k].admin || (store.data && store.data.account.admin));
  const sheet = new Alert();
  sheet.title = "KENT Planning";
  sheet.message = store.data ? "Voir un widget. Pour le poser : écran d'accueil, widget Scriptable, puis ce script." : "Missions indisponibles : vérifiez le réseau, ou copiez à nouveau le script depuis la page Appli du site.";
  keys.forEach((k) => sheet.addAction(VIEWS[k].title));
  sheet.addCancelAction("Fermer");
  const i = await sheet.presentSheet();
  if (i < 0) return;
  if (keys[i] === "recherche") return askFlight();
  const { family } = VIEWS[keys[i]], widget = await build(family, keys[i]);
  await (family === "large" ? widget.presentLarge() : widget.presentMedium());
}

const placed = config.runsInWidget || config.runsInAccessoryWidget;
if (placed) Script.setWidget(await build(config.widgetFamily || "medium", args.widgetParameter || ""));
else if (args.queryParameters && args.queryParameters.vol) await askFlight();
else await menu();
await update(!placed);
Script.complete();
// fin
