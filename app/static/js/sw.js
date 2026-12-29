/*
 * Service worker de l'application installable (servi à /sw.js par
 * app/routes/pwa.py).
 *
 * Volontairement minimal : les pages passent toujours par le réseau, pour
 * ne jamais montrer un planning périmé ni garder les données d'un compte
 * sur le téléphone. Seule la page « Pas de connexion » est gardée en cache,
 * pour s'afficher quand le réseau manque au lieu de l'erreur du navigateur.
 * Le navigateur demande la page en même temps qu'il réveille ce script
 * (navigation preload) : l'ouverture de l'application ne l'attend pas.
 * Les autres requêtes (images, scripts, appels de l'application) ne sont
 * pas touchées.
 *
 * Changer VERSION remplace le cache à la prochaine visite.
 */
const VERSION = "kent-pwa-2";
const OFFLINE_URL = "/hors-ligne";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(VERSION)
      .then((cache) => cache.add(new Request(OFFLINE_URL, { cache: "reload" })))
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

// Seulement l'ouverture des pages (GET). L'envoi d'un formulaire (connexion,
// ordre de mission…) part directement au serveur : relayé par fetch(), son
// contenu peut se perdre sur certains téléphones — d'où des connexions
// refusées avec le bon mot de passe.
self.addEventListener("fetch", (event) => {
  if (event.request.mode !== "navigate" || event.request.method !== "GET") return;
  event.respondWith(
    Promise.resolve(event.preloadResponse)
      .then((preloaded) => preloaded || fetch(event.request))
      .catch(() => caches.match(OFFLINE_URL).then((page) => page || Response.error()))
  );
});
