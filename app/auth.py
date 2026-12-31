"""
Authentification : jeton JWT (HS256) transporté par un cookie HttpOnly.

Modèle volontairement minimal — les seuls comptes sont des fiches
chauffeur. Un chauffeur peut se connecter si sa fiche a « Accès à
l'application » coché, un identifiant et un mot de passe (écran
Chauffeurs).

Trois niveaux de droits, portés par la même fiche :

* **chauffeur** : ne voit que le Planning et les Ordres de mission, et
  uniquement *les siens* (voir DRIVER_ENDPOINTS). Les écrans Chauffeurs /
  Véhicules / Clients / Templates lui sont fermés et masqués du menu.
* **plan de ramassage** (`pickup_plan_only`) : ne voit que l'écran Plan de
  Ramassage (voir PICKUP_PLAN_ENDPOINTS) — ni planning, ni ordres de
  mission. Ce compte n'a pas besoin d'être chauffeur (voir `can_sign_in`).
* **administrateur** (`is_admin`) : accès complet, y compris la gestion
  des accès et la réinitialisation des mots de passe. Il l'emporte sur
  `pickup_plan_only` si les deux sont posés.

Un mot de passe réinitialisé par un administrateur vaut l'identifiant et
lève `must_change_password` : le chauffeur est alors bloqué sur l'écran
« changer mon mot de passe » tant qu'il n'en a pas choisi un autre.

Le jeton est *vérifié en base à chaque requête* (`load_current_user`) :
retirer l'accès à un chauffeur, le désactiver ou changer son mot de passe
le déconnecte immédiatement, sans attendre l'expiration du JWT. Le claim
`stamp` (empreinte du hash du mot de passe) assure ce dernier point.

La session est *glissante* (`refresh_auth_cookie`) : un jeton de plus d'un
jour est réémis, pour JWT_TTL_HOURS de plus, à la première requête de
l'utilisateur. Qui se sert de l'application (le site, ou l'application
installée sur son téléphone) ne se reconnecte donc jamais ; seule une
absence plus longue que JWT_TTL_HOURS le renvoie à la page de connexion.
"""
import hashlib
import unicodedata
from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
from flask import abort, g, redirect, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app import repo
from app.config import AUTH_COOKIE_NAME, JWT_SECRET, JWT_TTL_HOURS

JWT_ALGORITHM = "HS256"

# Âge à partir duquel le jeton est réémis (session glissante) : une fois par
# jour d'utilisation au plus, pas à chaque requête.
REFRESH_AFTER = timedelta(days=1)

# pbkdf2:sha256 plutôt que le scrypt par défaut de Werkzeug : disponible
# partout (scrypt dépend de l'OpenSSL du runtime), et ~400 ms par
# vérification, ce qui reste confortable pour une page de connexion.
PASSWORD_HASH_METHOD = "pbkdf2:sha256"

# Points d'entrée accessibles sans être connecté. `admin.*` et
# `planning.calendar_feed` sont exclus parce qu'ils portent déjà leur
# propre secret (SEED_SECRET / CALENDAR_FEED_TOKEN) et sont appelés par
# des clients qui ne peuvent pas passer par le formulaire de connexion
# (navigateur sans session, application Calendrier du téléphone).
PUBLIC_ENDPOINTS = {
    "auth.login",
    "auth.logout",
    "static",
    "healthz",
    "planning.calendar_feed",
    # Bouton Flightradar24 des emails : s'ouvre sans session, adresse signée
    # (app/flight_tracking.py).
    "tracking.flightradar24",
    # Missions des widgets : lues avec leur propre jeton (widget_account).
    "widgets.data",
    "widgets.iphone_script",
}
# « pwa » : fichiers de l'application installable (manifeste, service
# worker, page hors ligne), lus par le téléphone sans session.
PUBLIC_BLUEPRINTS = {"admin", "pwa"}

# Points d'entrée accessibles à un chauffeur SANS droits d'administration.
# C'est une liste blanche : tout écran ajouté plus tard est donc réservé
# aux administrateurs par défaut, plutôt qu'exposé par oubli.
# Les vues qui portent sur une mission précise vérifient en plus que
# celle-ci lui appartient (missions._require_mission_access).
DRIVER_ENDPOINTS = {
    "index",
    "planning.calendar_view",
    "planning.calendar_v2",
    "planning.month_view",
    "missions.list_missions_view",
    "missions.detail_mission",
    "missions.mission_pdf",
    "missions.mission_bc_pdf",
    # Suivi de vol : les chauffeurs suivent les vols de leurs voyageurs.
    "tracking.index",
    # Page « Appli et widgets », et ce qu'il faut pour les mettre en route.
    "widgets.page",
    "widgets.token",
    "auth.change_password",
    "auth.save_personal_notes",
    "auth.logout",
}

# Points d'entrée d'un compte « plan de ramassage » : l'écran et les trois
# calculs qu'il appelle en fetch. Pas « Créer OM » (missions.*) : créer un
# ordre de mission reste l'affaire d'un administrateur, le bouton est masqué.
# Même principe de liste blanche que DRIVER_ENDPOINTS.
PICKUP_PLAN_ENDPOINTS = {
    "index",
    "tours.planner_view",
    "tours.optimize_tour",
    "tours.plan_shuttles_view",
    "tours.route_view",
    "widgets.page",
    "auth.change_password",
    "auth.save_personal_notes",
    "auth.logout",
}

# Seuls écrans atteignables tant qu'un mot de passe doit être renouvelé.
PASSWORD_CHANGE_ENDPOINTS = {"auth.change_password", "auth.logout", "static", "healthz"}

# Écritures qu'un chauffeur peut faire malgré la lecture seule : elles ne
# portent que sur son propre compte, pas sur les données de l'application.
SELF_SERVICE_ENDPOINTS = {"auth.change_password", "auth.save_personal_notes", "auth.logout"}


# ------------------------------------------------------------- mots de passe
def hash_password(password):
    return generate_password_hash(password, method=PASSWORD_HASH_METHOD)


def verify_password(driver, password):
    stored = (driver or {}).get("password_hash")
    if not stored or not password:
        return False
    if check_password_hash(stored, password):
        return True
    # Même mot de passe, écrit autrement : un accent saisi sur un téléphone
    # et sur un ordinateur peut arriver décomposé d'un côté (« e » + accent)
    # et composé de l'autre (« é »).
    for form in ("NFC", "NFD"):
        variant = unicodedata.normalize(form, password)
        if variant != password and check_password_hash(stored, variant):
            return True
    return False


def _password_stamp(password_hash):
    """Empreinte courte du hash, embarquée dans le jeton. Un changement de
    mot de passe change l'empreinte, donc invalide les jetons émis avant."""
    digest = hashlib.sha256((password_hash or "").encode("utf-8")).hexdigest()
    return digest[:16]


# --------------------------------------------------------------------- JWT
def issue_token(driver):
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(driver["id"]),
        "usr": driver.get("username") or "",
        "name": f"{driver['first_name']} {driver['last_name']}",
        "stamp": _password_stamp(driver.get("password_hash")),
        "iat": now,
        "exp": now + timedelta(hours=JWT_TTL_HOURS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_token(token):
    """Renvoie le payload, ou None si le jeton est absent, expiré ou
    signé avec un autre secret."""
    if not token:
        return None
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        return None


# ------------------------------------------------------- jeton des widgets
# Un widget (appli Android, Scriptable sur iPhone) relit les missions sans que
# le site soit ouvert : il n'a pas le cookie de session. Il porte ce jeton, qui
# ne sert qu'à cela : son audience le fait refuser par decode_token(), il
# n'ouvre donc pas de session. Comme elle, il tombe dès que le mot de passe
# change ou que l'accès est retiré.
WIDGET_AUDIENCE = "widgets"
WIDGET_TOKEN_TTL = timedelta(days=180)
# Redonné par la lecture des missions quand il a plus que cet âge : un widget
# qui sert ne s'arrête jamais.
WIDGET_TOKEN_REFRESH_AFTER = timedelta(days=30)


def issue_widget_token(driver):
    now = datetime.now(timezone.utc)
    return jwt.encode({
        "aud": WIDGET_AUDIENCE,
        "sub": str(driver["id"]),
        "stamp": _password_stamp(driver.get("password_hash")),
        "iat": now,
        "exp": now + WIDGET_TOKEN_TTL,
    }, JWT_SECRET, algorithm=JWT_ALGORITHM)


def widget_account(token):
    """(fiche du compte, faut-il lui redonner un jeton ?) pour un jeton de
    widget ; (None, False) s'il ne vaut plus rien. Les droits sont relus en
    base, comme pour une session."""
    try:
        payload = jwt.decode(token or "", JWT_SECRET, algorithms=[JWT_ALGORITHM], audience=WIDGET_AUDIENCE)
        driver_id = int(payload.get("sub"))
    except (jwt.PyJWTError, TypeError, ValueError):
        return None, False
    driver = repo.get_driver(driver_id)
    if (not can_sign_in(driver) or driver.get("must_change_password")
            or payload.get("stamp") != _password_stamp(driver["password_hash"])):
        return None, False
    age = datetime.now(timezone.utc) - datetime.fromtimestamp(payload["iat"], timezone.utc)
    return driver, age > WIDGET_TOKEN_REFRESH_AFTER


LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]", "::1")


def _cookie_is_secure():
    """Secure partout, sauf sur un serveur de développement local.

    Le critère est l'hôte, pas FLASK_DEBUG : en http:// un cookie Secure
    n'est jamais renvoyé par le navigateur (la connexion boucle sur la page
    de login), et à l'inverse un FLASK_DEBUG oublié à 1 en production ne
    doit pas désactiver le drapeau."""
    host = (request.host or "").split(":")[0]
    return host not in LOCAL_HOSTS


def set_auth_cookie(response, token):
    response.set_cookie(
        AUTH_COOKIE_NAME, token,
        max_age=JWT_TTL_HOURS * 3600,
        httponly=True,
        secure=_cookie_is_secure(),
        samesite="Lax",
        path="/",
    )
    return response


def clear_auth_cookie(response):
    response.delete_cookie(AUTH_COOKIE_NAME, path="/")
    return response


# ----------------------------------------------------- utilisateur courant
def load_current_user():
    """Chauffeur connecté, ou None. Le jeton ne fait qu'identifier la fiche :
    le droit d'accès est relu en base à chaque requête."""
    g.auth_payload = None
    payload = decode_token(request.cookies.get(AUTH_COOKIE_NAME))
    if not payload:
        return None
    try:
        driver_id = int(payload.get("sub"))
    except (TypeError, ValueError):
        return None

    driver = repo.get_driver(driver_id)
    if not can_sign_in(driver):
        return None
    if payload.get("stamp") != _password_stamp(driver["password_hash"]):
        return None
    g.auth_payload = payload
    return driver


def refresh_auth_cookie(response):
    """Session glissante : réémet le jeton de l'utilisateur connecté quand
    il a plus de REFRESH_AFTER, pour JWT_TTL_HOURS de plus. Rien sur les
    requêtes publiques (fichiers statiques, manifeste… qu'un cache pourrait
    garder : un cookie de session n'y a pas sa place), ni quand la réponse
    pose ou retire déjà le cookie (connexion, déconnexion, changement de mot
    de passe)."""
    driver = g.get("current_user")
    payload = g.get("auth_payload")
    if not driver or not payload or is_public_request():
        return response
    if any(header.startswith(f"{AUTH_COOKIE_NAME}=") for header in response.headers.getlist("Set-Cookie")):
        return response
    issued = payload.get("iat")
    if not isinstance(issued, (int, float)):
        return response
    age = datetime.now(timezone.utc) - datetime.fromtimestamp(issued, timezone.utc)
    if age < REFRESH_AFTER:
        return response
    return set_auth_cookie(response, issue_token(driver))


def is_pickup_plan_account(driver):
    """Compte limité au Plan de Ramassage. Un administrateur ne l'est
    jamais, même si la case est restée posée sur sa fiche."""
    return bool(driver and driver.get("pickup_plan_only") and not driver.get("is_admin"))


def can_sign_in(driver):
    """Vrai si la fiche peut ouvrir une session : accès donné et mot de passe
    défini. La case « Chauffeur » n'y est pour rien : qui se connecte ne
    conduit pas forcément, et la cocher ferait apparaître la personne dans
    le choix du chauffeur des missions et sur le planning. Pour retirer
    l'accès, décocher « Autoriser… » sur la fiche."""
    return bool(driver and driver.get("can_login") and driver.get("password_hash"))


def sign_in_refusal(driver):
    """Pourquoi une fiche ne peut pas ouvrir de session (journal du serveur,
    écran Personnel), '' si elle le peut."""
    if not driver:
        return "identifiant inconnu"
    if not driver.get("can_login"):
        return "accès à l'application non autorisé"
    if not driver.get("password_hash"):
        return "aucun mot de passe défini"
    return ""


def current_user():
    return getattr(g, "current_user", None)


def is_admin():
    user = current_user()
    return bool(user and user.get("is_admin"))


def is_pickup_plan_only():
    return is_pickup_plan_account(current_user())


def home_url(driver=None):
    """Écran d'arrivée d'un compte (après connexion, depuis « / », ou quand
    une page lui est refusée) : le Plan de Ramassage pour un compte limité à
    celui-ci, le Planning pour tous les autres."""
    driver = driver if driver is not None else current_user()
    if is_pickup_plan_account(driver):
        return url_for("tours.planner_view")
    return url_for("planning.calendar_view")


def endpoint_allowed():
    """Vrai si l'utilisateur connecté peut atteindre le point d'entrée
    courant. Un administrateur atteint tout ; les autres, leur liste
    blanche."""
    if is_admin():
        return True
    allowed = PICKUP_PLAN_ENDPOINTS if is_pickup_plan_only() else DRIVER_ENDPOINTS
    return request.endpoint in allowed


def must_change_password():
    user = current_user()
    return bool(user and user.get("must_change_password"))


def is_file_request():
    """Fichiers statiques, manifeste, service worker… : ce que le téléphone
    demande sans que la réponse dépende de qui est connecté."""
    return request.endpoint in ("static", "healthz") or request.blueprint == "pwa"


def is_public_request():
    endpoint = request.endpoint
    if endpoint is None:  # 404 : laissé au gestionnaire d'erreurs de Flask
        return True
    return endpoint in PUBLIC_ENDPOINTS or request.blueprint in PUBLIC_BLUEPRINTS


def wants_json():
    """Vrai si la requête vient d'un fetch/XHR plutôt que d'une navigation.
    Ces appels-là doivent recevoir un 401 JSON : suivre une redirection vers
    la page de connexion leur renverrait du HTML, et le `resp.json()` côté
    navigateur échouerait sur un message incompréhensible."""
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    # Une page qui s'ouvre accepte du HTML. Le test vient avant Sec-Fetch-Dest :
    # relayée par le service worker de l'application installée (fetch() dans
    # sw.js), une ouverture de page perd sa destination et arrive marquée
    # « empty » — elle recevait alors ce JSON au lieu de la page de connexion.
    accept = request.headers.get("Accept", "")
    if "text/html" in accept:
        return False
    # En-tête envoyé par tous les navigateurs modernes : "document" pour une
    # navigation, "empty" pour un fetch().
    if request.headers.get("Sec-Fetch-Dest") == "empty":
        return True
    return "application/json" in accept


def admin_required(view):
    """Garde-fou explicite, en complément du contrôle central de
    app/factory.py (qui refuse déjà tout ce qui n'est pas dans
    DRIVER_ENDPOINTS à un chauffeur non administrateur)."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_admin():
            abort(403)
        return view(*args, **kwargs)
    return wrapper


def login_required(view):
    """Garde-fou explicite. L'application protège déjà toutes les routes
    via `before_request` (voir app/factory.py) ; ce décorateur reste utile
    pour une route ajoutée hors de ce circuit."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_user() is None:
            return redirect(url_for("auth.login", next=request.full_path))
        return view(*args, **kwargs)
    return wrapper
