"""
Appli Android et widgets (écran d'accueil du téléphone).

- /appli/ : la page qui explique comment les installer ;
- /appli/jeton.json : le jeton personnel des widgets, demandé par l'appli
  Android une fois la personne connectée ;
- /appli/widgets.json : les missions à afficher, lues avec ce jeton ;
- /appli/widget-iphone.js : le script à coller dans Scriptable (iPhone), avec
  le jeton de la personne. Il se remet à jour à la même adresse.
"""
import hashlib
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, Response, json, jsonify, render_template, request

from app.auth import current_user, is_pickup_plan_account, issue_widget_token, must_change_password, widget_account
from app.config import ANDROID_APK_URL, ANDROID_CERT_SHA256
from app.widgets import widget_data

bp = Blueprint("widgets", __name__, url_prefix="/appli")

IPHONE_SCRIPT = Path(__file__).resolve().parent.parent / "templates" / "widgets" / "iphone.js"


def _private(response):
    """Personnel : jamais gardé par un cache."""
    response.headers["Cache-Control"] = "no-store"
    return response


def _bearer():
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def _refused():
    response = jsonify(ok=False, error="Reconnectez-vous dans l'appli KENT.")
    response.status_code = 401
    return _private(response)


@bp.route("/")
def page():
    # Sans l'empreinte de sa clé de signature, l'appli Android n'est pas publiée.
    return render_template("widgets/index.html", apk_url=ANDROID_APK_URL if ANDROID_CERT_SHA256 else None,
                           has_planning=not is_pickup_plan_account(current_user()))


@bp.route("/jeton.json")
def token():
    user = current_user()
    return _private(jsonify(ok=True, token=issue_widget_token(user), account=user["id"]))


@bp.route("/widgets.json")
def data():
    account, renew = widget_account(_bearer())
    if account is None:
        return _refused()
    content = widget_data(account)
    if renew:
        content["token"] = issue_widget_token(account)
    return _private(Response(json.dumps(content, ensure_ascii=False, separators=(",", ":")),
                             mimetype="application/json"))


@bp.route("/widget-iphone.js")
def iphone_script():
    """Demandé par la page « Appli et widgets » (session), puis chaque jour
    par le script lui-même (jeton)."""
    account = widget_account(_bearer())[0] or (None if must_change_password() else current_user())
    if account is None:
        return _refused()
    source, version = _iphone_source(IPHONE_SCRIPT.stat().st_mtime_ns)
    source = (source.replace("__VERSION__", version)
              .replace("__SITE__", request.url_root.rstrip("/").replace("http://", "https://", 1))
              .replace("__TOKEN__", issue_widget_token(account)))
    return _private(Response(source, mimetype="text/javascript"))


@lru_cache(maxsize=1)
def _iphone_source(_modified):
    source = IPHONE_SCRIPT.read_text(encoding="utf-8")
    return source, hashlib.sha256(source.encode("utf-8")).hexdigest()[:10]
