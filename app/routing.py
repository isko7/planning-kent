"""
Estimation de durée de trajet, pour le bouton « Estimer » des lignes de
trajet du formulaire de mission.

Deux services, chacun choisi pour ce qu'il fait de mieux :

- **Géocodage** : Base Adresse Nationale (api-adresse.data.gouv.fr).
  Gratuite, sans clé, spécialisée sur les adresses françaises. C'est
  aussi elle qui alimente l'autocomplétion des arrêts côté navigateur.
- **Itinéraire** : TomTom Routing API, avec `departAt` et le modèle de
  trafic, donc une durée qui tient compte de l'heure de départ. Appelée
  côté serveur uniquement, pour que la clé n'apparaisse jamais dans le
  navigateur.

Aucune dépendance supplémentaire : urllib de la stdlib, comme le reste
des appels sortants de l'application.
"""
import json
import random
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime
from math import asin, cos, radians, sin, sqrt

from app.config import COMPANY, TOMTOM_API_KEY
from app.places import find_place, format_coordinates, place_key, place_point, saved_cities
from app.utils import (_fold, bare_city, is_depot, looks_like_city, natural_address,
                       split_line)

BAN_URL = "https://api-adresse.data.gouv.fr/search/"
TOMTOM_ROUTE_URL = "https://api.tomtom.com/routing/1/calculateRoute/{coords}/json"
# Recherche « fuzzy » (produit Search API) plutôt que /geocode (produit
# Geocoding API) : elle trouve aussi les lieux non postaux — aéroports,
# gares — qui sont précisément le cas d'usage de ce repli.
TOMTOM_SEARCH_URL = "https://api.tomtom.com/search/2/search/{query}.json"
TIMEOUT_SECONDS = 12


class RoutingError(Exception):
    pass


def _get_json(url, timeout=TIMEOUT_SECONDS):
    req = urllib.request.Request(url, headers={"User-Agent": "planning-kent/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")[:200]
        raise RoutingError(f"{e.code} — {detail}") from e
    except Exception as e:
        raise RoutingError(str(e)) from e


def normalize_place(text, known=None):
    """Prépare un libellé de trajet pour un service de cartes.

    - le nom d'une adresse prédéfinie (écran Adresses, voir app/places.py)
      n'est pas une adresse : on lui substitue celle qui a été enregistrée ;
    - « Dépôt KENT » non plus : il cède celle de l'entreprise (COMPANY) —
      sauf si une adresse prédéfinie porte ce nom, qui passe alors devant ;
    - les libellés s'écrivent « Ville, adresse » (l'ordre de l'application)
      alors que ces services attendent l'ordre postal « adresse, ville » ;
      sans ce ré-ordonnancement la BAN se trompe de commune. La ville est
      celle que la mission connaît (`known`, une places.MissionPlaces), lue
      dans le texte à défaut (places.split_place).
    """
    place = (text or "").strip()
    saved = find_place(place)
    if saved:
        return natural_address(saved["address"])
    if is_depot(place):
        return f"{COMPANY['address']}, {COMPANY['postal_code']} {COMPANY['city']}"
    if known and place_key(place) in known.parts:
        city, address = known.parts[place_key(place)]
        return f"{address}, {city}" if city and address else city or address
    return natural_address(place, known.cities if known else saved_cities())


def _geocode_tomtom(query):
    """Repli quand la BAN ne trouve rien : la recherche TomTom connaît les
    lieux (aéroports, gares, points d'intérêt) et pas seulement les
    adresses postales."""
    if not TOMTOM_API_KEY:
        return None
    url = TOMTOM_SEARCH_URL.format(query=urllib.parse.quote(query)) + "?" + urllib.parse.urlencode(
        {"key": TOMTOM_API_KEY, "limit": 1, "countrySet": "FR"}
    )
    results = _get_json(url).get("results") or []
    if not results:
        return None
    pos = results[0]["position"]
    return pos["lat"], pos["lon"]


# En dessous de ce score, la BAN n'a pas vraiment reconnu l'adresse — elle
# renvoie quand même son moins mauvais résultat, parfois à l'autre bout du
# pays.
BAN_SCORE_MIN = 0.6


def _ban_search(query, **extra):
    """Résultats de la BAN, du meilleur au moins bon : point, score, commune
    et nature du lieu (housenumber, street, municipality…)."""
    params = {"q": query, "limit": 5}
    params.update(extra)
    found = []
    for feature in _get_json(BAN_URL + "?" + urllib.parse.urlencode(params)).get("features") or []:
        lon, lat = feature["geometry"]["coordinates"]
        props = feature["properties"]
        found.append({
            "point": (lat, lon),
            "score": props.get("score") or 0.0,
            "city": props.get("city") or props.get("name") or "",
            "kind": props.get("type") or "",
        })
    return found


def _tomtom_place(query):
    """Recherche TomTom, sans faire échouer l'appelant si elle est
    indisponible (pas de clé, service injoignable) : None dans ce cas."""
    try:
        return _geocode_tomtom(query)
    except RoutingError:
        return None


def geocode(query, known=None):
    """Libellé de trajet d'un OM (« Ville, adresse ») -> (lat, lon). Lève
    RoutingError si ni la BAN ni TomTom ne reconnaissent le lieu.

    Un lieu dont on connaît le point GPS n'est pas cherché : arrêt posé sur
    la carte (`known`, voir places.MissionPlaces), adresse prédéfinie qui a
    ses coordonnées. C'est ce point qui sert, tel qu'il a été posé."""
    point = place_point(query, known)
    if point:
        return point
    place = normalize_place(query, known)
    if not place:
        raise RoutingError("adresse vide")
    found = _ban_search(place, limit=1)
    if found:
        return found[0]["point"]
    fallback = _geocode_tomtom(place)
    if fallback:
        return fallback
    raise RoutingError(f"lieu introuvable : « {place} »")


# --------------------- adresse saisie à la main (écran Plan de Ramassage)
# La BAN répond toujours quelque chose, même quand elle n'a pas compris, et
# son classement peut surprendre : un nom de commune seul peut lui valoir
# une rue du même nom à l'autre bout du pays avant la commune elle-même, et
# une commune écrite sans ses accents une commune au nom voisin. Sur une
# tournée, un arrêt géocodé à 400 km fausse tout l'ordre de passage — d'où
# les garde-fous ci-dessous.
MINOR_WORDS = {"de", "du", "des", "la", "le", "les", "l", "d", "et", "a", "au", "aux"}
ABBREVIATIONS = {"st": "saint", "ste": "sainte", "sts": "saints", "stes": "saintes"}


def _name_key(text):
    """Les mots qui comptent pour comparer deux noms de lieu : sans accents
    ni ponctuation, sans code postal ni petits mots, « ST » valant
    « SAINT ». Même principe que la vérification des adresses lues sur un
    plan de ramassage (static/js/stops_ocr.js)."""
    words = re.split(r"[\s'’,-]+", _fold(re.sub(r"\d+", " ", text or "")))
    keys = [ABBREVIATIONS.get(w, w) for w in (re.sub(r"[^a-z]", "", word) for word in words)]
    return " ".join(k for k in keys if k and k not in MINOR_WORDS)


def _requested_cities(address):
    """Communes que peut viser une adresse saisie, dans un ordre ou dans
    l'autre (« Exempleville, 3 rue de l'Exemple », « 1 place de l'Exemple
    00000 Exempleville ») : celle que lit utils.split_line, puis l'autre bout
    du texte s'il peut en être une aussi. Liste vide si l'adresse n'en nomme
    aucune — il n'y a alors rien à vérifier."""
    city = split_line(address, saved_cities())[0]
    if not city:
        return []
    parts = address.split(",")
    others = [bare_city(part) for part in (parts[-1], parts[0]) if looks_like_city(part)]
    return [city] + [other for other in others if _name_key(other) != _name_key(city)]


def geocode_address(query):
    """Adresse du Plan de Ramassage ou d'un devis -> (lat, lon), écrite
    « Ville, adresse » ou dans l'ordre postal (celui des suggestions, code
    postal compris) : normalize_place() la remet dans ce dernier. Une adresse
    prédéfinie donne ses coordonnées GPS (il n'y a alors rien à chercher) ou
    à défaut son adresse, « Dépôt KENT » celle de l'entreprise. On retient,
    dans l'ordre :

    1. la commune exactement nommée, si c'est tout ce que l'adresse dit ;
    2. le meilleur résultat situé dans la commune demandée — ou, si
       l'adresse n'en nomme aucune, le meilleur résultat s'il est sûr ;
    3. l'avis de la recherche TomTom, qui connaît les lieux que la BAN
       ignore (gares, mairies, aéroports) ;
    4. à défaut, la commune demandée : le bon village vaut mieux qu'une rue
       homonyme à l'autre bout du pays ;
    5. faute de mieux, le premier résultat de la BAN.
    """
    place = (query or "").strip()
    point = place_point(place)
    if point:
        return point
    place = normalize_place(place)
    if not place:
        raise RoutingError("adresse vide")

    found = _ban_search(place)
    wanted = _name_key(place)
    for match in found:
        if match["kind"] == "municipality" and _name_key(match["city"]) == wanted:
            return match["point"]

    cities = _requested_cities(place)
    for city in cities:
        for match in found:
            if _name_key(match["city"]) == _name_key(city):
                return match["point"]
    if not cities and found and found[0]["score"] >= BAN_SCORE_MIN:
        return found[0]["point"]

    fallback = _tomtom_place(place)
    if fallback:
        return fallback
    if cities:
        towns = _ban_search(cities[0], type="municipality", limit=1)
        if towns:
            return towns[0]["point"]
    if found:
        return found[0]["point"]
    raise RoutingError(f"lieu introuvable : « {place} »")


def _datetime_param(mission_date, time):
    """« 2026-09-20 » + « 08:00 » -> « 2026-09-20T08:00:00 ». Renvoie None
    si la date est incomplète ou déjà passée : TomTom refuse une heure
    dans le passé, on retombe alors sur le trafic courant."""
    if not mission_date or not time:
        return None
    try:
        dt = datetime.fromisoformat(f"{mission_date}T{time.replace('h', ':')}")
    except ValueError:
        return None
    return None if dt <= datetime.now() else dt.strftime("%Y-%m-%dT%H:%M:%S")


def estimate_route(origin, destination, mission_date=None, start_time=None, end_time=None,
                   known=None):
    """Renvoie {duration_s, distance_m, traffic_delay_s, departure}.

    Trafic calculé pour un départ à `start_time` en priorité, sinon pour
    une arrivée à `end_time` (`departure` vaut alors cette heure d'arrivée).
    `known` : ce qu'on sait déjà des deux lieux (voir geocode)."""
    if not TOMTOM_API_KEY:
        raise RoutingError(
            "Clé TomTom absente : renseignez TOMTOM_API_KEY pour activer l'estimation."
        )
    (lat1, lon1), (lat2, lon2) = geocode(origin, known), geocode(destination, known)

    params = {"key": TOMTOM_API_KEY, "travelMode": "car", "traffic": "true"}
    if start_time:
        departure = _datetime_param(mission_date, start_time)
        if departure:
            params["departAt"] = departure
    else:
        departure = _datetime_param(mission_date, end_time)
        if departure:
            params["arriveAt"] = departure

    url = TOMTOM_ROUTE_URL.format(coords=f"{lat1},{lon1}:{lat2},{lon2}")
    data = _get_json(url + "?" + urllib.parse.urlencode(params))
    routes = data.get("routes") or []
    if not routes:
        raise RoutingError("aucun itinéraire trouvé entre ces deux points")
    summary = routes[0]["summary"]
    return {
        "duration_s": summary.get("travelTimeInSeconds", 0),
        "distance_m": summary.get("lengthInMeters", 0),
        "traffic_delay_s": summary.get("trafficDelayInSeconds", 0),
        "departure": departure,
    }


def format_duration(seconds):
    """3900 -> « 1 h 05 », 900 -> « 15 min »."""
    minutes = int(round(seconds / 60))
    h, m = divmod(minutes, 60)
    return f"{h} h {m:02d}" if h else f"{m} min"


def add_minutes(start_time, seconds):
    """« 08:00 » + 3900 s -> « 09:05 » (secondes négatives : on recule).
    None si l'heure est vide ou illisible."""
    try:
        base = datetime.strptime((start_time or "").replace("h", ":"), "%H:%M")
    except ValueError:
        return None
    total = base.hour * 60 + base.minute + int(round(seconds / 60))
    return f"{(total // 60) % 24:02d}:{total % 60:02d}"


# ---------------------------------------------------------- itinéraires
# Liens Google Maps (navigation turn-by-turn) construits depuis les
# libellés « A → B » des trajets, pour deux lecteurs :
# - le chauffeur, qui reçoit l'itinéraire complet par email (s'il a coché
#   « Envoyer l'itinéraire » sur sa fiche) ;
# - l'administrateur, qui ouvre depuis la fiche un trajet seul ou
#   l'itinéraire entier.
ARROW = " → "


def leg_places(leg):
    """(départ, arrivée) d'une ligne de trajet dont le libellé est « A → B ».

    None quand ce n'en est pas un — point de contrôle (un lieu, pas un
    trajet) ou libellé libre : il n'y a alors ni itinéraire à ouvrir ni
    durée à estimer."""
    if (leg or {}).get("is_checkpoint"):
        return None
    origin, arrow, destination = ((leg or {}).get("label") or "").partition(ARROW)
    if not arrow:
        return None
    origin, destination = origin.strip(), destination.strip()
    return (origin, destination) if origin and destination else None


def _driving_places(legs):
    """Lieux traversés par les trajets de conduite réels d'une mission
    (véhicule affecté, hors points de contrôle et relais — donc hors
    pauses, qui n'ont pas de véhicule), dans l'ordre des lignes. Un trajet
    « A → B » ajoute A (si différent du dernier lieu déjà ajouté) puis B."""
    places = []
    for leg in legs or []:
        if leg.get("is_relay") or not leg.get("vehicle_id"):
            continue
        pair = leg_places(leg)
        if not pair:
            continue
        origin, destination = pair
        if not places or places[-1].lower() != origin.lower():
            places.append(origin)
        places.append(destination)
    return places


def maps_place(text, known=None):
    """Un lieu tel que Google Maps le reçoit dans un lien : son point GPS
    quand il est connu — arrêt posé sur la carte (`known`), adresse
    prédéfinie qui a ses coordonnées : le point exact, plutôt que ce que
    Google comprendra de l'adresse —, sinon le libellé préparé par
    normalize_place (dépôt et adresses prédéfinies traduits, « Ville,
    adresse » remis dans l'ordre postal). Pendant de
    maps_links.js:normalizePlace, côté navigateur."""
    point = place_point(text, known)
    return format_coordinates(*point) if point else normalize_place(text, known)


def build_maps_url(places, from_current_position=False, known=None):
    """Lien https://www.google.com/maps/dir/... passant par `places` dans
    l'ordre, les lieux intermédiaires en waypoints. Les noms de lieu y sont
    traduits (maps_place) : un dépôt devient l'adresse réelle de
    l'entreprise, un arrêt posé sur la carte ou une adresse prédéfinie son
    point GPS (à défaut, l'adresse prédéfinie). `known` : ce que la mission
    sait de ses lieux (places.MissionPlaces).

    `from_current_position` omet un dépôt de départ, pour que Google Maps
    prenne la position du téléphone comme origine : c'est ce qu'attend un
    chauffeur qui part du dépôt, pas un administrateur qui relit
    l'itinéraire depuis son bureau.

    None s'il n'y a pas au moins deux lieux exploitables."""
    places = list(places or [])
    if len(places) < 2:
        return None

    origin = (None if (from_current_position and is_depot(places[0]))
              else maps_place(places[0], known))
    rest = [maps_place(p, known) for p in places[1:]]

    params = {"api": "1", "travelmode": "driving", "destination": rest[-1]}
    if origin:
        params["origin"] = origin
    waypoints = rest[:-1]
    if waypoints:
        params["waypoints"] = "|".join(waypoints)
    return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode(params, safe="|")


def build_leg_maps_url(leg, known=None):
    """Lien Google Maps d'une seule ligne de trajet — le bouton « Ouvrir »
    de la colonne Trajet de la fiche. None si le libellé n'est pas
    « départ → arrivée ». `known` : voir build_maps_url."""
    return build_maps_url(leg_places(leg) or (), known=known)


def build_driver_itinerary_url(legs, known=None):
    """Itinéraire complet d'une mission pour le chauffeur : joint à l'email
    d'envoi de l'OM, donc ouvert depuis un téléphone — le dépôt de départ
    cède la place à la position courante. None si la mission n'a pas au
    moins 2 lieux de conduite exploitables."""
    return build_maps_url(_driving_places(legs), from_current_position=True, known=known)


def build_mission_itinerary_url(legs, known=None):
    """Itinéraire complet d'une mission tel qu'on le relit sur la fiche
    (bouton sous le tableau des trajets) : le dépôt de départ y figure —
    personne n'est à géolocaliser derrière l'écran."""
    return build_maps_url(_driving_places(legs), known=known)


# Waze ne sait pas enchaîner plusieurs arrêts dans une URL : son lien
# profond ne porte qu'une destination (pas d'équivalent de `waypoints`).
# On donne donc un lien par arrêt de conduite, à ouvrir au fur et à mesure,
# plutôt qu'un seul lien qui ne couvrirait qu'une partie du trajet.
WAZE_MAX_STOPS = 10


def build_driver_waze_urls(legs, known=None):
    """[(libellé du lieu, lien Waze)] pour chaque arrêt de conduite après le
    point de départ — celui-ci est la position du chauffeur, il n'y a pas à
    y naviguer. Liste vide si la mission n'a pas d'arrêt exploitable.

    `navigate=yes` lance la navigation directement vers le premier résultat
    de la recherche, sans écran intermédiaire — ou, quand le point GPS du
    lieu est connu (arrêt posé sur la carte, dans `known` ; adresse
    prédéfinie qui a ses coordonnées), vers ce point-là (`ll`) : Waze n'a
    alors rien à chercher."""
    places = _driving_places(legs)
    if len(places) < 2:
        return []
    liens = []
    for place in places[1:][:WAZE_MAX_STOPS]:
        point = place_point(place, known)
        if point:
            params = {"ll": format_coordinates(*point), "navigate": "yes"}
        else:
            adresse = normalize_place(place, known)
            if not adresse:
                continue
            params = {"q": adresse, "navigate": "yes"}
        liens.append((place, "https://www.waze.com/ul?" + urllib.parse.urlencode(params)))
    return liens


# ------------------------------------------- tournée : ordre le plus court
# Écran Plan de Ramassage : remettre une liste d'adresses dans l'ordre qui raccourcit
# le trajet. Rien n'est imposé — ni le premier arrêt, ni le dernier : le seul
# critère est la longueur totale. C'est le repli de l'optimisation Google Maps
# du navigateur : il ne coûte aucun appel de plus que le géocodage (donc
# aucune clé) et raisonne à vol d'oiseau, ce qui suffit à trouver le bon
# enchaînement d'une tournée de ramassage. Les kilomètres réels, eux, viennent
# de Google quand son itinéraire routier est disponible.
EARTH_RADIUS_KM = 6371.0

# Nombre d'ordres de départ affinés par la recherche locale. Celle-ci ne sort
# pas d'un minimum local : repartir de plusieurs ordres différents (les
# meilleurs du plus proche voisin) et garder le meilleur résultat vaut bien
# mieux qu'un seul essai, pour un temps de calcul qui reste négligeable.
IMPROVED_STARTS = 5


def haversine_km(a, b):
    """Distance à vol d'oiseau entre deux points (lat, lon), en km."""
    lat1, lon1, lat2, lon2 = radians(a[0]), radians(a[1]), radians(b[0]), radians(b[1])
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(h))


def tour_legs_km(points):
    """Longueur de chaque étape, pour des points déjà dans l'ordre de passage."""
    return [haversine_km(points[i], points[i + 1]) for i in range(len(points) - 1)]


def _nearest_neighbour(dist, n, start):
    """Un premier ordre : depuis `start`, on saute chaque fois au point non
    encore visité le plus proche."""
    free = [i for i in range(n) if i != start]
    order = [start]
    while free:
        nearest = min(free, key=lambda i: dist[order[-1]][i])
        free.remove(nearest)
        order.append(nearest)
    return order


def _variants(order):
    """Tous les remaniements d'un ordre de passage, un par un. Deux familles,
    complémentaires : renverser un tronçon (2-opt, qui défait les croisements)
    et déplacer un groupe de 1 à 3 arrêts ailleurs, dans un sens ou dans
    l'autre (Or-opt, qui déplace une grappe d'arrêts voisins)."""
    last = len(order) - 1
    for i in range(0, last + 1):
        for j in range(i + 1, last + 1):
            yield order[:i] + order[i:j + 1][::-1] + order[j + 1:]
    for size in (1, 2, 3):
        for i in range(0, last - size + 2):
            segment, rest = order[i:i + size], order[:i] + order[i + size:]
            for pos in range(0, len(rest) + 1):
                yield rest[:pos] + segment + rest[pos:]
                if size > 1:
                    yield rest[:pos] + segment[::-1] + rest[pos:]


def _improve(order, length):
    """Recherche locale : on garde tout remaniement qui raccourcit le trajet,
    et on recommence tant qu'il y a à gagner. Renvoie (ordre, longueur)."""
    best = length(order)
    improved = True
    while improved:
        improved = False
        # Les remaniements d'une passe sont ceux de l'ordre du début de passe
        # (le générateur en garde une copie) : chacun reste une permutation
        # complète, et n'est retenu que s'il bat le meilleur en cours.
        for candidate in _variants(order):
            value = length(candidate)
            if value < best - 1e-9:
                order, best, improved = candidate, value, True
    return order, best


def shortest_tour_order(points):
    """Indices de `points` réordonnés pour que le trajet soit le plus court.

    Aucun arrêt n'est imposé à un bout ou à l'autre : le calcul choisit aussi
    par où commencer et par où finir. Deux temps — un premier ordre grossier
    (plus proche voisin, essayé depuis chaque arrêt possible, plus l'ordre de
    saisie), puis une recherche locale qui le raccourcit (voir _improve). Sur
    une tournée (quelques dizaines d'arrêts) le résultat est l'optimum ou tout
    près, pour un temps de calcul négligeable — là où une résolution exacte
    exploserait.
    """
    n = len(points)
    if n < 3:
        return list(range(n))

    dist = [[haversine_km(a, b) for b in points] for a in points]

    def length(seq):
        return sum(dist[seq[i]][seq[i + 1]] for i in range(len(seq) - 1))

    candidates = [_nearest_neighbour(dist, n, start) for start in range(n)]
    candidates.append(list(range(n)))
    candidates.sort(key=length)
    results = [_improve(c, length) for c in candidates[:IMPROVED_STARTS]]
    return min(results, key=lambda r: r[1])[0]


# ------------------------------------------------- navettes (ramassage)
# Répartir des points de ramassage entre plusieurs navettes qui convergent
# toutes vers un même lieu (gare, aéroport, site). Écran Plan de Ramassage,
# section « Navettes ».
#
# Ce qu'on cherche : des navettes aussi directes que possible vers la
# destination. Le nombre de
# navettes n'est pas minimisé pour lui-même : il est encadré par les bornes
# saisies (minimum, maximum), et au-delà c'est le coût qui tranche.
#
# Le coût d'une répartition est la somme, sur chaque tronçon parcouru, de
# « km × (1 + DETOUR_WEIGHT × arrêts déjà desservis) » : les kilomètres des
# navettes, plus les kilomètres que chaque arrêt passe à bord avant la
# destination. Le second terme est ce qui rend les navettes directes — une
# navette qui fait le tour de la région avant de filer vers la destination
# promène ses premiers voyageurs, et chaque kilomètre de trop leur est
# compté. Il est compté par arrêt et non par voyageur : c'est la forme du
# trajet qu'on juge, et un grand véhicule ne doit pas exploser en navettes.
#
# Relais (facultatif) : une navette peut finir à l'adresse de relais et y
# laisser ses voyageurs à une autre, qui passe par là avant de rejoindre la
# destination. Celle qui reprend passe par le relais à la place la moins
# coûteuse ; ses places doivent suffire pour tout le monde. Le calcul ne
# s'en sert que si c'est moins coûteux, changement de navette compris.
MAX_SHUTTLE_STOPS = 40
DETOUR_WEIGHT = 1.0
# Changer de navette n'est pas gratuit (attente, bagages) : chaque arrêt dont
# les voyageurs le font compte comme s'il avait fait ce détour en plus.
TRANSFER_DETOUR_KM = 20.0
# Avance de la navette qui arrive au relais sur celle qui reprend ses
# voyageurs (heures de ramassage, calculées dans le navigateur).
RELAY_TRANSFER_MINUTES = 10
# Ordre de passage exact (programmation dynamique) jusqu'à ce nombre de
# points dans une navette ; au-delà, recherche locale.
EXACT_ORDER_MAX = 8
# Recherche locale : améliorations successives, plafonnées. La construction
# est rejouée en quelques variantes tirées au sort (graine fixe : mêmes
# adresses, même résultat), dans la limite d'un temps de calcul.
MAX_PASSES = 400
RESTARTS = 6
SOLVE_SECONDS = 0.8


class _ShuttlePlanner:
    """Les nœuds sont numérotés : 0..n-1 les arrêts, n le relais, n+1 la
    destination. Une solution est une liste de navettes [ordre, tronc] :
    `ordre` est le tuple des arrêts dans l'ordre de passage (sans le relais),
    `tronc` l'indice de la navette qui reprend les voyageurs au relais, ou
    None pour une navette qui va jusqu'à la destination."""

    def __init__(self, points, demands, destination, seats, relay=None):
        self.n = n = len(points)
        self.R, self.E = n, n + 1
        nodes = list(points) + [relay or destination, destination]
        self.D = [[haversine_km(a, b) for b in nodes] for a in nodes]
        self.q = list(demands)
        self.seats = seats
        self.has_relay = relay is not None
        self._quick = {}
        self._exact = {}
        # Voisins de chaque arrêt, du plus proche au plus loin : déplacements
        # et échanges ne sont tentés qu'avec les navettes des plus proches.
        self.near = [sorted((j for j in range(n) if j != i), key=lambda j: self.D[i][j])
                     for i in range(n)]

    # ------------------------------------------------------------ coûts
    def load(self, order):
        q = self.q
        return sum(q[i] for i in order)

    def boardings(self, sol):
        """Arrêts dont les voyageurs sont repris au relais, par navette."""
        board = [0] * len(sol)
        for order, trunk in sol:
            if trunk is not None:
                board[trunk] += len(order)
        return board

    def transferred(self, sol):
        """Voyageurs repris au relais, par navette."""
        out = [0] * len(sol)
        for order, trunk in sol:
            if trunk is not None:
                out[trunk] += self.load(order)
        return out

    def _seq_cost(self, seq, end, boarding):
        """Coût d'un parcours, dans cet ordre, jusqu'à `end` (voir plus haut).
        Le relais compte pour les arrêts dont il reprend les voyageurs."""
        D, R = self.D, self.R
        aboard = 0
        cost = 0.0
        last = len(seq) - 1
        for i, v in enumerate(seq):
            aboard += boarding if v == R else 1
            cost += D[v][seq[i + 1] if i < last else end] * (1 + DETOUR_WEIGHT * aboard)
        return cost

    def quick(self, order, feeder, boarding):
        """(coût, parcours) d'une navette dont l'ordre des arrêts est donné ;
        le relais, s'il faut y passer, va là où il coûte le moins."""
        key = (order, feeder, boarding)
        hit = self._quick.get(key)
        if hit:
            return hit
        end = self.R if feeder else self.E
        if boarding:
            cost, seq = min(
                ((self._seq_cost(s, end, boarding), s) for s in
                 (order[:p] + (self.R,) + order[p:] for p in range(len(order) + 1))),
                key=lambda pair: pair[0])
        else:
            seq = order
            cost = self._seq_cost(seq, end, 0) if order else 0.0
        if feeder:
            cost += DETOUR_WEIGHT * TRANSFER_DETOUR_KM * len(order)
        self._quick[key] = (cost, seq)
        return cost, seq

    def exact(self, stops, feeder, boarding):
        """(coût, parcours) d'une navette, dans son meilleur ordre de passage."""
        key = (frozenset(stops), feeder, boarding)
        hit = self._exact.get(key)
        if hit:
            return hit
        nodes = list(stops) + ([self.R] if boarding else [])
        end = self.R if feeder else self.E
        if not nodes:
            cost, seq = 0.0, ()
        elif len(nodes) <= EXACT_ORDER_MAX:
            cost, seq = self._dp_order(nodes, end, boarding)
        else:
            cost, seq = self._local_order(nodes, end, boarding)
        if feeder:
            cost += DETOUR_WEIGHT * TRANSFER_DETOUR_KM * len(stops)
        self._exact[key] = (cost, seq)
        return cost, seq

    def _dp_order(self, nodes, end, boarding):
        """Ordre optimal, construit à rebours depuis l'arrivée : quand on place
        un point devant ceux déjà choisis, on sait combien d'arrêts sont à bord
        sur le tronçon qui en part — tous, moins ceux desservis après lui."""
        D, R = self.D, self.R
        k = len(nodes)
        weights = [boarding if v == R else 1 for v in nodes]
        total = sum(weights)
        size = 1 << k
        after = [0] * size
        for mask in range(1, size):
            low = mask & -mask
            after[mask] = after[mask ^ low] + weights[low.bit_length() - 1]
        inf = float("inf")
        dp = [[inf] * k for _ in range(size)]
        nxt = [[-1] * k for _ in range(size)]
        for i, v in enumerate(nodes):
            dp[1 << i][i] = D[v][end] * (1 + DETOUR_WEIGHT * total)
        for mask in range(1, size):
            row = dp[mask]
            factor = 1 + DETOUR_WEIGHT * (total - after[mask])
            for i in range(k):
                base = row[i]
                if base == inf:
                    continue
                vi = nodes[i]
                for u in range(k):
                    bit = 1 << u
                    if mask & bit:
                        continue
                    value = base + D[nodes[u]][vi] * factor
                    if value < dp[mask | bit][u]:
                        dp[mask | bit][u] = value
                        nxt[mask | bit][u] = i
        full = size - 1
        first = min(range(k), key=lambda i: dp[full][i])
        seq, mask, i = [], full, first
        while i != -1:
            seq.append(nodes[i])
            mask, i = mask ^ (1 << i), nxt[mask][i]
        return dp[full][first], tuple(seq)

    def _local_order(self, nodes, end, boarding):
        """Grande navette : plus proche voisin, puis recherche locale."""
        local = [[self.D[a][b] for b in nodes] for a in nodes]

        def length(seq):
            return self._seq_cost([nodes[i] for i in seq], end, boarding)

        starts = sorted((_nearest_neighbour(local, len(nodes), s) for s in range(len(nodes))),
                        key=length)
        order, cost = min((_improve(s, length) for s in starts[:3]), key=lambda r: r[1])
        return cost, tuple(nodes[i] for i in order)

    # -------------------------------------------------------- solutions
    def total(self, sol):
        board = self.boardings(sol)
        return sum(self.quick(order, trunk is not None, board[k])[0]
                   for k, (order, trunk) in enumerate(sol))

    def valid(self, sol):
        extra = self.transferred(sol)
        for index, (order, trunk) in enumerate(sol):
            if not order or self.load(order) + extra[index] > self.seats:
                return False
            if trunk is not None and (trunk == index or sol[trunk][1] is not None):
                return False
        return True

    def polish(self, sol):
        """Chaque navette remise dans son meilleur ordre de passage."""
        board = self.boardings(sol)
        return [[tuple(v for v in self.exact(order, trunk is not None, board[k])[1]
                       if v != self.R), trunk]
                for k, (order, trunk) in enumerate(sol)]

    @staticmethod
    def without(sol, index):
        """La solution sans la navette `index` (que plus personne ne rejoint) :
        les indices de tronc qui la suivent sont décalés."""
        out = []
        for k, (order, trunk) in enumerate(sol):
            if k != index:
                out.append([order, trunk - 1 if trunk is not None and trunk > index else trunk])
        return out

    def insert_best(self, order, stop, feeder, boarding):
        return min((order[:p] + (stop,) + order[p:] for p in range(len(order) + 1)),
                   key=lambda cand: self.quick(cand, feeder, boarding)[0])

    # ------------------------------------------------------ construction
    def savings(self, rng=None):
        """Économies (Clarke & Wright) : chaque arrêt part seul, puis une
        navette en rejoint une autre au lieu d'aller à la destination — la
        fusion qui fait le plus baisser le coût d'abord, tant qu'il baisse.
        Avec `rng`, une des trois meilleures est tirée au sort."""
        sol = [[(i,), None] for i in range(self.n)]
        while True:
            options = []
            for a in range(len(sol)):
                for b in range(len(sol)):
                    if a == b or self.load(sol[a][0]) + self.load(sol[b][0]) > self.seats:
                        continue
                    merged = sol[a][0] + sol[b][0]
                    gain = (self.quick(sol[a][0], False, 0)[0] + self.quick(sol[b][0], False, 0)[0]
                            - self.quick(merged, False, 0)[0])
                    if gain > 1e-9:
                        options.append((gain, a, b, merged))
            if not options:
                return sol
            options.sort(key=lambda option: -option[0])
            _, a, b, merged = options[rng.randrange(min(3, len(options)))] if rng else options[0]
            sol[b] = [merged, None]
            sol = self.without(sol, a)

    def fit_count(self, sol, kmin, kmax):
        """Ramène le nombre de navettes dans les bornes : les fusions les moins
        coûteuses au-dessus du maximum, les coupures en dessous du minimum."""
        while kmax and len(sol) > kmax:
            best = None
            for a in range(len(sol)):
                for b in range(len(sol)):
                    if a == b or self.load(sol[a][0]) + self.load(sol[b][0]) > self.seats:
                        continue
                    new = [list(x) for x in sol]
                    new[b][0] = tuple(self.exact(sol[a][0] + sol[b][0], False, 0)[1])
                    new = self.without(new, a)
                    value = self.total(new)
                    if best is None or value < best[0]:
                        best = (value, new)
            if best is None:
                raise RoutingError(f"Impossible de tout répartir en {kmax} navette"
                                   f"{'s' if kmax > 1 else ''} : les places ne suffisent pas.")
            sol = best[1]
        while len(sol) < kmin:
            best = None
            for a in range(len(sol)):
                order = sol[a][0]
                for i in range(1, len(order)):
                    new = [list(x) for x in sol]
                    new[a][0] = order[i:]
                    new.append([order[:i], None])
                    new = self.polish(new)
                    value = self.total(new)
                    if best is None or value < best[0]:
                        best = (value, new)
            sol = best[1]
        return sol

    # ---------------------------------------------------------- voisinage
    def neighbours(self, sol, kmin, kmax):
        """Solutions voisines (pas forcément valides : voir `valid`)."""
        count = len(sol)
        where = {stop: k for k, (order, _) in enumerate(sol) for stop in order}
        board = self.boardings(sol)

        def copy():
            return [list(x) for x in sol]

        # 1. Déplacer un arrêt vers la navette d'un de ses voisins, ou seul.
        for stop in range(self.n):
            a = where[stop]
            rest = tuple(s for s in sol[a][0] if s != stop)
            targets = []
            for other in self.near[stop][:8]:
                if where[other] != a and where[other] not in targets:
                    targets.append(where[other])
            for b in targets:
                new = copy()
                new[b][0] = self.insert_best(sol[b][0], stop, sol[b][1] is not None, board[b])
                if rest:
                    new[a][0] = rest
                    yield new
                elif count > kmin and not board[a]:
                    yield self.without(new, a)
            if rest and count < kmax:
                new = copy()
                new[a][0] = rest
                new.append([(stop,), None])
                yield new

        # 2. Échanger deux arrêts voisins de navettes différentes.
        for stop in range(self.n):
            a = where[stop]
            for other in self.near[stop][:6]:
                b = where[other]
                if b == a:
                    continue
                new = copy()
                new[a][0] = self.insert_best(tuple(s for s in sol[a][0] if s != stop), other,
                                             sol[a][1] is not None, board[a])
                new[b][0] = self.insert_best(tuple(s for s in sol[b][0] if s != other), stop,
                                             sol[b][1] is not None, board[b])
                yield new

        # 3. Échanger les fins de parcours de deux navettes (2-opt*) : la fin
        #    d'un parcours est ce qui mène à la destination.
        for a in range(count):
            for b in range(a + 1, count):
                oa, ob = sol[a][0], sol[b][0]
                for i in range(len(oa) + 1):
                    for j in range(len(ob) + 1):
                        na, nb = oa[:i] + ob[j:], ob[:j] + oa[i:]
                        if na and nb and (na, nb) != (oa, ob):
                            new = copy()
                            new[a][0], new[b][0] = na, nb
                            yield new

        # 4. Fusionner deux navettes : `a` monte dans `b`, qui reprend aussi
        #    ceux que `a` reprenait au relais.
        if count > kmin:
            for a in range(count):
                for b in range(count):
                    if a == b or (sol[b][1] is not None and board[a]):
                        continue
                    for merged in (sol[a][0] + sol[b][0], sol[b][0] + sol[a][0]):
                        new = copy()
                        new[b][0] = merged
                        for x in new:
                            if x[1] == a:
                                x[1] = b
                        if new[b][1] == b:
                            new[b][1] = None
                        yield self.without(new, a)

        # 5. Couper une navette en deux — la tête va à la destination, ou au
        #    relais où la queue la reprend.
        if count < kmax:
            for a in range(count):
                order = sol[a][0]
                for i in range(1, len(order)):
                    for trunk in ((None, a) if self.has_relay and sol[a][1] is None else (None,)):
                        new = copy()
                        new[a][0] = order[i:]
                        new.append([order[:i], trunk])
                        yield new

        # 6. Relais : une navette finit au relais, change de navette qui la
        #    reprend, ou repart jusqu'à la destination.
        if self.has_relay:
            for a in range(count):
                if board[a]:
                    continue
                for trunk in [None] + [b for b in range(count) if b != a and sol[b][1] is None]:
                    if trunk != sol[a][1]:
                        new = copy()
                        new[a][1] = trunk
                        yield new

    def improve(self, sol, kmin, kmax):
        """Recherche locale : la meilleure solution voisine, tant qu'elle fait
        mieux que la solution en cours."""
        current = self.total(sol)
        for _ in range(MAX_PASSES):
            best = None
            for cand in self.neighbours(sol, kmin, kmax):
                if self.valid(cand):
                    value = self.total(cand)
                    if value < current - 1e-6 and (best is None or value < best[0]):
                        best = (value, cand)
            if best is None:
                break
            sol = self.polish(best[1])
            current = self.total(sol)
        return sol


def plan_shuttles(points, demands, destination, seats, max_shuttles=None, min_shuttles=None,
                  relay=None):
    """Répartit des points de ramassage entre des navettes de `seats` places
    qui rejoignent toutes `destination` — directement, ou par le `relay` où
    une autre les reprend (voir plus haut).

    `min_shuttles` / `max_shuttles` : bornes du nombre de navettes, relais
    compris (vide = aucune ; le maximum ne peut pas descendre sous ce que les
    places imposent). Trois temps : construction par économies, ajustement
    aux bornes, recherche locale — rejoués sur quelques variantes, la
    meilleure gagne.

    Renvoie une liste de navettes, chacune un dict : `stops` (indices des
    arrêts, dans l'ordre de passage), `trunk` (indice de la navette qui
    reprend ses voyageurs au relais, ou None) et `relay_at` (pour une navette
    qui en reprend : rang du relais parmi ses arrêts). Les navettes qui vont
    à la destination d'abord, les plus longues en tête, chacune suivie de
    celles qu'elle reprend au relais.
    """
    if not points:
        return []
    if seats < 1:
        raise RoutingError("Il faut au moins un siège par navette.")
    if any(demand > seats for demand in demands):
        raise RoutingError(
            f"Un arrêt demande plus de {seats} places : aucune navette ne peut le prendre seul.")
    needed = -(-sum(demands) // seats)  # division entière, arrondie vers le haut
    kmax = max_shuttles or None
    kmin = max(min_shuttles or 0, 1)
    if kmax and kmax < needed:
        raise RoutingError(
            f"{sum(demands)} voyageurs à {seats} places par navette : il en faut au moins {needed}.")
    if kmax and kmin > kmax:
        raise RoutingError("Le nombre minimum de navettes dépasse le maximum.")
    if kmin > len(points):
        raise RoutingError(f"{kmin} navettes au minimum pour {len(points)} adresse"
                           f"{'s' if len(points) > 1 else ''} : il faut au moins une adresse "
                           f"par navette.")

    planner = _ShuttlePlanner(points, demands, destination, seats, relay)
    rng = random.Random(len(points) * 7919 + sum(demands))
    deadline = time.monotonic() + SOLVE_SECONDS
    best = None
    for attempt in range(RESTARTS + 1):
        sol = planner.polish(planner.savings(rng if attempt else None))
        sol = planner.fit_count(sol, kmin, kmax)
        sol = planner.improve(sol, kmin, kmax or len(points))
        value = planner.total(sol)
        if best is None or value < best[0] - 1e-6:
            best = (value, sol)
        if time.monotonic() > deadline:
            break
    return _shuttle_result(planner, best[1])


def _shuttle_result(planner, sol):
    """Mise en forme de `plan_shuttles` : ordre d'affichage, relais placé."""
    board = planner.boardings(sol)
    seqs = [planner.exact(order, trunk is not None, board[k])[1]
            for k, (order, trunk) in enumerate(sol)]

    def km(k):
        seq = seqs[k]
        end = planner.R if sol[k][1] is not None else planner.E
        return sum(planner.D[a][b] for a, b in zip(seq, seq[1:] + (end,)))

    shown = []
    for k in sorted((k for k in range(len(sol)) if sol[k][1] is None), key=lambda k: -km(k)):
        shown.append(k)
        shown.extend(sorted((f for f in range(len(sol)) if sol[f][1] == k), key=lambda f: -km(f)))
    rank = {k: position for position, k in enumerate(shown)}

    result = []
    for k in shown:
        seq = seqs[k]
        stops = [v for v in seq if v != planner.R]
        trunk = sol[k][1]
        result.append({
            "stops": stops,
            "trunk": rank[trunk] if trunk is not None else None,
            "relay_at": seq.index(planner.R) if planner.R in seq else None,
        })
    return result


# ------------------------------------------------- itinéraire TomTom
# Le navigateur sait tracer un itinéraire avec Google Maps ; l'écran Plan de
# Ramassage laisse choisir TomTom à la place. Le calcul se fait alors côté
# serveur — la clé TomTom n'a rien à faire dans le navigateur — et rend les
# mêmes informations : une étape par tronçon (distance, durée) et le tracé à
# dessiner sur la carte.
TOMTOM_ROUTE_POINTS = 150


def route_via_tomtom(points, arrive_at=None):
    """Itinéraire routier passant par `points` (liste de (lat, lon)), dans
    cet ordre. Renvoie {legs: [{km, seconds}], path: [(lat, lon), …]}.

    `arrive_at` (ISO « 2026-10-03T10:30:00 ») fait calculer le trafic pour
    une arrivée à cette heure-là plutôt que pour maintenant."""
    if not TOMTOM_API_KEY:
        raise RoutingError("Clé TomTom absente : renseignez TOMTOM_API_KEY pour cet itinéraire.")
    if len(points) < 2:
        raise RoutingError("Il faut au moins deux points.")
    coords = ":".join(f"{lat},{lon}" for lat, lon in points)
    params = {"key": TOMTOM_API_KEY, "travelMode": "car", "traffic": "true",
              "routeRepresentation": "polyline"}
    if arrive_at:
        params["arriveAt"] = arrive_at
    data = _get_json(TOMTOM_ROUTE_URL.format(coords=coords) + "?" + urllib.parse.urlencode(params))
    routes = data.get("routes") or []
    if not routes:
        raise RoutingError("TomTom ne trouve pas d'itinéraire entre ces points.")

    legs, path = [], []
    for leg in routes[0].get("legs") or []:
        summary = leg.get("summary") or {}
        legs.append({
            "km": round(summary.get("lengthInMeters", 0) / 1000, 2),
            "seconds": summary.get("travelTimeInSeconds", 0),
        })
        path.extend((p["latitude"], p["longitude"]) for p in leg.get("points") or [])
    # Le tracé peut compter des milliers de points : un sur n suffit à
    # dessiner la même ligne sur une carte de cette taille.
    step = max(1, len(path) // TOMTOM_ROUTE_POINTS)
    thinned = path[::step]
    if path and thinned[-1] != path[-1]:
        thinned.append(path[-1])
    return {"legs": legs, "path": thinned}
