/*
 * Service worker de l'application installable (servi à /sw.js par
 * app/routes/pwa.py).
 *
 * Volontairement minimal : les pages passent toujours par le réseau, pour
 * ne jamais montrer un planning périmé ni garder les données d'un compte
 * sur le téléphone. Seule la page « Pas de connexion » est gardée en cache,
 * pour s'afficher quand le réseau manque au lieu de l'erreur du navigateur.
 * Les autres requêtes (images, scripts, appels de l'application) ne sont
 * pas touchées.
 *
 * Changer VERSION remplace le cache à la prochaine visite.
 */
const VERSION = "kent-pwa-1";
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
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  if (event.request.mode !== "navigate") return;
  event.respondWith(
    fetch(event.request).catch(() =>
      caches.match(OFFLINE_URL).then((page) => page || Response.error()))
  );
});
