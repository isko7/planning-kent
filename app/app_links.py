"""
Boutons « Paris Aéroport » et « Flightradar24 » : ouvrir l'appli du téléphone
quand elle est installée, le site sinon.

- Android, dans un navigateur : l'adresse « intent: » nomme l'appli et donne
  le site en repli. Le navigateur choisit : l'appli si elle est installée et
  sait ouvrir cette page, le site dans tous les autres cas.
- Appli KENT pour Android : elle reçoit l'adresse du site et regarde
  elle-même quelles applis sont installées (dépôt planning-kent-android, FlightApps.kt).
- iPhone : c'est le système qui ouvre l'appli, et seulement si le lien touché
  mène directement au site de l'appli, sans passer par une adresse à nous
  (voir direct_link).
"""
from urllib.parse import quote, urlsplit

from flask import request

APPS = {
    "www.flightradar24.com": "com.flightradar24free",
    "www.parisaeroport.fr": "fr.aeroportsdeparis.myairport",
}
# Ajouté à l'agent utilisateur par l'appli KENT (dépôt planning-kent-android, StartActivity.kt).
KENT_APP = "KentApp/"


def _agent():
    return request.headers.get("User-Agent") or ""


def in_kent_app():
    return KENT_APP in _agent()


def on_iphone():
    return any(name in _agent() for name in ("iPhone", "iPad", "iPod"))


def _understands_intents():
    """Chrome et ses proches (Samsung Internet, Edge…). Pas une page web
    affichée dans une autre appli (« ; wv) »), qui montrerait une erreur, ni
    Firefox, qui propose lui-même l'appli."""
    agent = _agent()
    return "Android" in agent and "Chrome/" in agent and "; wv)" not in agent and KENT_APP not in agent


def app_url(url):
    """L'adresse à donner à un bouton pour qu'il ouvre l'appli du site visé."""
    parts = urlsplit(url or "")
    package = APPS.get(parts.netloc)
    if not package or parts.scheme != "https" or not _understands_intents():
        return url
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    return (f"intent://{parts.netloc}{path}#Intent;scheme=https;package={package};"
            f"S.browser_fallback_url={quote(url, safe='')};end")


def direct_link(through_us, direct):
    """Bouton Flightradar24 : l'adresse signée qui choisit au clic, ou sur
    iPhone l'adresse de Flightradar24 elle-même, la seule qui ouvre à coup sûr
    son appli."""
    return direct if direct and on_iphone() else through_us
