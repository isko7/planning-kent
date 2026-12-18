/*
 * Application installable : enregistre le service worker (/sw.js, voir
 * app/routes/pwa.py), sans lequel le téléphone ne propose pas toujours
 * l'installation ni la page « Pas de connexion ».
 *
 * iPhone / iPad, application ouverte depuis l'écran d'accueil
 * (navigator.standalone) : un lien « target=_blank » du site (« Voir le
 * PDF », œil du planning…) s'ouvrirait dans une vue Safari qui n'a pas la
 * session de l'application, d'où un retour à la page de connexion. Ces
 * liens-là s'ouvrent donc dans l'application ; le geste de retour (glisser
 * depuis le bord gauche) ramène à la page d'avant. Les liens vers d'autres
 * sites gardent leur comportement.
 */
(function () {
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
    });
  }

  if (window.navigator.standalone === true) {
    document.addEventListener("click", function (event) {
      var link = event.target.closest && event.target.closest('a[target="_blank"]');
      if (!link || link.origin !== window.location.origin || event.defaultPrevented) return;
      event.preventDefault();
      window.location.href = link.href;
    });
  }
})();
