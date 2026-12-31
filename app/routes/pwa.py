"""
Application installable (PWA) : ce qu'un téléphone lit pour proposer
« Installer l'application » (Android) ou « Sur l'écran d'accueil »
(iPhone), puis l'ouvrir en plein écran avec l'icône KENT.

- /manifest.webmanifest : nom, icônes, couleurs, page de départ ;
- /sw.js : le service worker, servi à la racine pour couvrir tout le site
  (un service worker ne contrôle que les adresses sous la sienne) ;
- /ouverture : l'écran affiché dès l'appui sur l'icône, un calendrier sans
  mission, pendant que le serveur se réveille ;
- /hors-ligne : la page affichée quand le téléphone n'a pas de réseau.

Publiques (app.auth.PUBLIC_BLUEPRINTS) : le téléphone les lit sans session.
Aucune donnée n'y figure, et aucune page de l'application n'est gardée en
cache : hors ligne, on voit la page « Pas de connexion », jamais un planning
périmé.
"""
import hashlib
import re
from pathlib import Path

from flask import Blueprint, Response, json, jsonify, render_template, url_for

from app.config import ANDROID_CERT_SHA256

bp = Blueprint("pwa", __name__)

SERVICE_WORKER = Path(__file__).resolve().parent.parent / "static" / "js" / "sw.js"
THEME_COLOR = "#17181c"


@bp.route("/manifest.webmanifest")
def manifest():
    def icon(filename, size, purpose="any"):
        # v=None : adresse fixe, pour que le téléphone ne croie pas à une
        # nouvelle icône.
        return {"src": url_for("static", filename=f"img/{filename}", v=None), "sizes": f"{size}x{size}",
                "type": "image/png", "purpose": purpose}

    data = {
        "name": "Planning KENT",
        "short_name": "KENT",
        "description": "Planning et ordres de mission — Transports KENT",
        "lang": "fr",
        "id": "/",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": THEME_COLOR,
        "icons": [
            icon("icon-192.png", 192),
            icon("icon-512.png", 512),
            # Variante avec marge : Android la découpe en rond ou en carré
            # arrondi sans rogner la flèche du logo.
            icon("icon-maskable-192.png", 192, "maskable"),
            icon("icon-maskable-512.png", 512, "maskable"),
        ],
    }
    response = Response(json.dumps(data, ensure_ascii=False), mimetype="application/manifest+json")
    response.headers["Cache-Control"] = "public, max-age=3600"
    return response


@bp.route("/sw.js")
def service_worker():
    # Les pages que le téléphone garde changent (texte, ou feuille de style :
    # son adresse porte son empreinte) : le script change avec elles, et le
    # téléphone les relit.
    pages = opening() + offline()
    files = sorted(set(re.findall(r'(?:href|src)="(/static/[^"]+)"', pages)))
    source = (SERVICE_WORKER.read_text(encoding="utf-8")
              .replace('"kent-pwa-__VERSION__"', f'"kent-pwa-{hashlib.sha256(pages.encode("utf-8")).hexdigest()[:10]}"')
              .replace('"__FILES__"', json.dumps(files)))
    response = Response(source, mimetype="text/javascript")
    # Toujours revalidé : une nouvelle version du site doit remplacer
    # l'ancien service worker dès la visite suivante.
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Service-Worker-Allowed"] = "/"
    return response


@bp.route("/ouverture")
def opening():
    from app.routes.planning import VIEWS
    return render_template("opening.html", theme_color=THEME_COLOR, views=VIEWS)


@bp.route("/.well-known/assetlinks.json")
def android_links():
    """Lu par Android : l'appli signée avec cette clé ouvre les liens du
    site. Liste vide tant que la clé n'est pas renseignée."""
    if not ANDROID_CERT_SHA256:
        return jsonify([])
    return jsonify([{
        "relation": ["delegate_permission/common.handle_all_urls"],
        "target": {"namespace": "android_app", "package_name": "com.kenttransports.planning",
                   "sha256_cert_fingerprints": [ANDROID_CERT_SHA256]},
    }])


@bp.route("/hors-ligne")
def offline():
    return render_template("offline.html", theme_color=THEME_COLOR)
