/*
 * Service worker de l'application installable (servi à /sw.js par
 * app/routes/pwa.py).
 *
 * Volontairement minimal : les pages passent toujours par le réseau, pour
 * ne jamais montrer un planning périmé ni garder les données d'un compte
 * sur le téléphone. Deux pages sans aucune donnée sont gardées en cache :
 * - l'écran d'ouverture (templates/opening.html), affiché dès l'appui sur
 *   l'icône pendant que le serveur prépare le planning ;
 * - « Pas de connexion », quand le réseau manque, au lieu de l'erreur du
 *   navigateur.
 * Le navigateur demande la page en même temps qu'il réveille ce script
 * (navigation preload) : l'ouverture de l'application ne l'attend pas.
 * La feuille de style, le logo et le script de l'écran d'ouverture sont
 * gardés avec lui : il s'affiche entier même si le téléphone a vidé son
 * cache. Les autres requêtes ne sont pas touchées.
 *
 * __VERSION__ est l'empreinte des deux pages, __FILES__ la liste de ces
 * fichiers (pwa.py) : les modifier remplace le cache à la prochaine visite.
 */
const VERSION = "kent-pwa-__VERSION__";
const FILES = "__FILES__";
const OFFLINE_URL = "/hors-ligne";
const OPENING_URL = "/ouverture";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(VERSION)
      .then((cache) => cache.addAll([OFFLINE_URL, OPENING_URL, ...FILES].map((url) => new Request(url, { cache: "reload" }))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== VERSION).map((key) => caches.delete(key))))
      .then(() => self.registration.navigationPreload && self.registration.navigationPreload.enable())
      .then(() => self.clients.claim())
  );
});

// L'accueil demandé au serveur dès l'appui sur l'icône, en attendant que
// l'écran d'ouverture le réclame (READY_URL). Servi une fois ; passé une
// minute, ou si ce script s'est rendormi entre-temps, on le redemande.
const READY_URL = "/?ouvert";
let home = null;  // { page, at }

function takeHome() {
  const taken = home;
  home = null;
  if (taken && Date.now() - taken.at < 60 * 1000) return taken.page;
  return fetch("/", { redirect: "manual", headers: { Accept: "text/html" } });
}

// Le navigateur abandonne ce qu'il lisait d'avance dès que l'ouverture est
// servie : la page est donc lue en entier avant (event.waitUntil), et non au
// moment où elle est réclamée. Une redirection se transmet telle quelle.
async function readWhole(page) {
  const response = await page;
  return response.ok ? new Response(await response.blob(), response) : response;
}

// Seulement l'ouverture des pages (GET). L'envoi d'un formulaire (connexion,
// ordre de mission…) part directement au serveur : relayé par fetch(), son
// contenu peut se perdre sur certains téléphones — d'où des connexions
// refusées avec le bon mot de passe.
self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (request.mode !== "navigate") {
    const path = url.origin === self.location.origin && url.pathname + url.search;
    if (path === READY_URL) event.respondWith(takeHome());
    else if (FILES.includes(path)) event.respondWith(caches.match(path).then((file) => file || fetch(request)));
    return;
  }
  // Bouton Flightradar24 : le serveur peut répondre par une adresse qui ouvre
  // l'appli du téléphone (app/app_links.py). Au navigateur de la suivre.
  if (url.pathname.startsWith("/suivi-vol/fr24/")) return;
  const page = Promise.resolve(event.preloadResponse).then((preloaded) => preloaded || fetch(request));
  const orOffline = (response) =>
    response.catch(() => caches.match(OFFLINE_URL).then((offline) => offline || Response.error()));

  if (url.pathname === "/" && !url.search) {
    event.respondWith(caches.match(OPENING_URL).then((opening) => {
      if (!opening) return orOffline(page);
      const whole = readWhole(page);
      home = { page: whole, at: Date.now() };
      event.waitUntil(whole.catch(() => {}));
      return opening;
    }));
    return;
  }
  event.respondWith(orOffline(page));
});
