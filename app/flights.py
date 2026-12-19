"""
Vols des voyageurs : recherche par numéro (« ✈ Rechercher » du formulaire
d'ordre de mission, « ✈ Vérifier » de la fiche), par ville et heure
(« 🔎 Trouver le vol »), et lien de suivi du vol sur le site de Paris
Aéroport.

Service : AirLabs (airlabs.co, API v9), appelé côté serveur seulement pour
que la clé n'apparaisse jamais dans le navigateur — comme TomTom
(routing.py). Ce que donne la formule gratuite (constaté sur des réponses
réelles, décembre 2026) :

- /flight : le vol portant ce numéro s'il est en cours, tout juste posé ou
  prévu dans les prochaines heures (rien sinon), ses aéroports et ses heures
  prévues, locales. Le statut, l'heure révisée et le retard ne sont fournis
  qu'aux formules payantes ;
- /routes : la base des vols réguliers (par aéroports, ou par compagnie et
  numéro) avec trajet, heures habituelles et jours de vol — une ligne par
  horaire quand il change selon le jour. 50 lignes au plus par appel. Elle
  ne couvre pas tous les vols (certaines compagnies, certaines lignes) ;
- /suggest : un nom de ville ou d'aéroport -> les aéroports (codes IATA).

Quota de la formule gratuite : 1 000 appels par mois ; les noms d'aéroports
et les réponses sont gardés en mémoire pour l'épargner.

Ordre des sources : AeroDataBox d'abord (app/aerodatabox.py, si sa clé est
donnée) — le vol de la date de la mission d'après le programme des
compagnies, ou les arrivées et départs de l'aéroport de Paris autour de
l'heure donnée. AirLabs ensuite, en secours, quand AeroDataBox ne trouve
rien, n'a pas l'heure ou ne répond pas (quota, panne). AirLabs sert aussi,
dans tous les cas, à reconnaître une ville (ses aéroports) et à donner les
noms de ville en français. Chaque vol porte sa source (« source »).

Une réponse arrive toujours en HTTP 200 : les données sous « response », ou
une erreur sous « error » ({"code", "message"}).

Aucune dépendance supplémentaire : urllib de la stdlib, comme le reste des
appels sortants de l'application.
"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from app import aerodatabox
from app.aerodatabox import AeroDataBoxError
from app.config import AIRLABS_API_KEY, AIRLABS_API_URL
from app.utils import (FLIGHT_ARRIVAL, FLIGHT_DEPARTURE, _fold, _of_city, fmt_time, normalize_time,
                       parse_iso_date)

TIMEOUT_SECONDS = 12

# Une même recherche revient souvent deux fois de suite (formulaire puis
# fiche, double clic) : la réponse est gardée quelques minutes par
# l'instance, ce qui ménage le quota du forfait (chaque appel est décompté).
CACHE_SECONDS = 10 * 60
AIRPORT_CACHE_SECONDS = 24 * 3600
_cache = {}

# Aéroports de Paris : le côté du vol qui intéresse la mission. Paris
# Aéroport (le site du lien de suivi) n'exploite que Roissy et Orly.
PARIS_AIRPORTS = ("CDG", "ORY", "BVA", "LBG")
PARIS_AEROPORT_AIRPORTS = ("CDG", "ORY")

# Un numéro de vol : le code de la compagnie (2 caractères IATA, « AF »,
# « U2 », « 4U », ou 3 lettres OACI, « AFR ») puis 1 à 4 chiffres, et
# parfois une lettre. Le champ du formulaire est libre (« AF1234 / TO3456 ») :
# on prend le premier qui s'y trouve.
_FLIGHT_NUMBER = re.compile(r"\b([A-Z0-9]{2}|[A-Z]{3})\s?(\d{1,4}[A-Z]?)\b")

# « 2026-12-20 13:30 », « 2026-12-20T13:30:00+01:00 » -> date, heure.
_LOCAL_TIME = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})")

STATUS_LABELS = {
    "scheduled": "Prévu",
    "active": "En vol",
    "en-route": "En vol",
    "landed": "Atterri",
    "cancelled": "Annulé",
    "canceled": "Annulé",
    "diverted": "Dérouté",
}

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAY_NAMES = {"mon": "lundi", "tue": "mardi", "wed": "mercredi", "thu": "jeudi",
                 "fri": "vendredi", "sat": "samedi", "sun": "dimanche"}

# AirLabs est derrière Cloudflare, qui refuse la signature par défaut de
# urllib (« Python-urllib/3.x » : erreur 1010, HTTP 403) : un User-Agent
# propre à l'application est indispensable — le même que routing.py.
USER_AGENT = "planning-kent/1.0"

# Recherche par ville : écart toléré avec l'heure donnée, et vols au plus
# dont on cherche les heures un à un quand la formule ne les donne pas.
SEARCH_WINDOW_MINUTES = 3 * 60
SEARCH_MAX_LOOKUPS = 6


class FlightLookupError(Exception):
    """Message à afficher tel quel, et code HTTP de la réponse JSON.
    `precise` : le message dit pourquoi le vol ne convient pas (il ne vole
    pas ce jour-là…) ; il l'emporte sur un « introuvable » général."""

    def __init__(self, message, status=502, precise=False):
        super().__init__(message)
        self.status = status
        self.precise = precise


def flight_lookup_enabled():
    return bool(AIRLABS_API_KEY) or aerodatabox.enabled()


def split_flight_number(text):
    """« af 1234 / to 3456 » -> ('AF', '1234') : le premier numéro du texte,
    compagnie et numéro. None si rien n'y ressemble."""
    match = _FLIGHT_NUMBER.search((text or "").upper())
    return (match.group(1), match.group(2)) if match else None


def parse_flight_number(text):
    """« af 1234 » -> « AF1234 » (sans espace, comme l'attend l'API)."""
    parts = split_flight_number(text)
    return parts[0] + parts[1] if parts else None


# ------------------------------------------------------------ appels API
def _call(endpoint, ttl=CACHE_SECONDS, **params):
    """Données d'un appel AirLabs (dict ou liste), None s'il n'y a rien.
    Lève FlightLookupError avec un message lisible. La clé n'apparaît dans
    aucun message."""
    key = (endpoint, tuple(sorted(params.items())))
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < ttl:
        return cached[1]
    query = urllib.parse.urlencode({**params, "api_key": AIRLABS_API_KEY})
    req = urllib.request.Request(f"{AIRLABS_API_URL}/{endpoint}?{query}",
                                 headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise FlightLookupError("Quota AirLabs atteint pour le moment : réessayez plus tard, "
                                    "ou saisissez le vol à la main.", 503) from None
        if e.code == 403:
            raise FlightLookupError("AirLabs a refusé la requête (403) : réessayez plus tard, ou saisissez "
                                    "le vol à la main.", 502) from None
        raise FlightLookupError(f"AirLabs a répondu {e.code}.", 502) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise FlightLookupError("AirLabs injoignable pour le moment : réessayez plus tard.", 502) from None
    except ValueError:
        raise FlightLookupError("Réponse d'AirLabs illisible.", 502) from None
    if not isinstance(data, dict):
        raise FlightLookupError("Réponse d'AirLabs illisible.", 502)
    error = data.get("error")
    if error:
        code = str((error or {}).get("code") or "") if isinstance(error, dict) else ""
        message = str((error or {}).get("message") or "") if isinstance(error, dict) else str(error)
        if "key" in code:
            raise FlightLookupError("Clé AirLabs refusée : vérifiez AIRLABS_API_KEY.", 502)
        if "limit" in code:
            raise FlightLookupError("Quota AirLabs atteint : réessayez plus tard, ou saisissez le vol "
                                    "à la main.", 503)
        if "not_found" in code or "no_data" in code:
            result = None
        else:
            raise FlightLookupError(f"AirLabs : {message or code or 'erreur'}.", 502)
    else:
        result = data.get("response")
    _cache[key] = (time.monotonic(), result)
    return result


def _split_local(text):
    """« 2026-12-20 13:30 » -> ('2026-12-20', '13:30') ; « 13:30 » (horaire
    régulier) -> (None, '13:30') ; (None, None) sinon."""
    text = str(text or "")
    match = _LOCAL_TIME.search(text)
    if match:
        return match.group(1), f"{match.group(2)}:{match.group(3)}"
    only = normalize_time(text.strip()[:5])
    return (None, only) if re.fullmatch(r"\d{2}:\d{2}", only or "") else (None, None)


def _airport(iata):
    """Ville (en français si AirLabs la connaît) et nom d'un aéroport :
    {"city", "name"}. La ville est toujours un nom de ville (« Marrakech »),
    jamais celui de l'aéroport : vide si AirLabs ne la donne pas. Gardé un
    jour."""
    if not iata:
        return {"city": "", "name": ""}
    city, name, city_code = "", "", ""
    try:
        data = _call("suggest", ttl=AIRPORT_CACHE_SECONDS, q=iata, lang="fr") or {}
        rows = [r for group in ("airports", "airports_by_cities") for r in (data.get(group) or [])
                if isinstance(r, dict) and r.get("iata_code") == iata]
        if rows:
            # La ville n'est pas sur la ligne de l'aéroport : son code y est
            # (city_code), son nom dans les rubriques des villes de la même
            # réponse (« RAK » -> « Marrakech »).
            name, city_code = rows[0].get("name") or "", rows[0].get("city_code") or ""
            city = rows[0].get("city") or next(
                (c.get("name") for group in ("cities_by_airports", "cities") for c in (data.get(group) or [])
                 if isinstance(c, dict) and city_code and c.get("city_code") == city_code and c.get("name")), "")
    except FlightLookupError:
        pass
    if not name and not city_code:
        try:
            rows = _call("airports", ttl=AIRPORT_CACHE_SECONDS, iata_code=iata) or []
            row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}
            name, city_code = row.get("name") or "", row.get("city_code") or ""
            city = row.get("city") or ""
        except FlightLookupError:
            pass
    if not city and city_code:
        city = _city_name(city_code)
    return {"city": city or "", "name": name or ""}


def _city_name(city_code):
    """Nom d'une ville d'après son code IATA (base des villes d'AirLabs), en
    français s'il y est. '' sinon. Gardé un jour."""
    try:
        rows = _call("cities", ttl=AIRPORT_CACHE_SECONDS, city_code=city_code) or []
    except FlightLookupError:
        return ""
    row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}
    names = row.get("names") if isinstance(row.get("names"), dict) else {}
    return names.get("fr") or row.get("name") or ""


def _side(row, prefix):
    """Départ (prefix « dep ») ou arrivée (« arr ») d'un vol AirLabs."""
    iata = row.get(f"{prefix}_iata") or ""
    day, scheduled = _split_local(row.get(f"{prefix}_time"))
    _, revised = _split_local(row.get(f"{prefix}_estimated") or row.get(f"{prefix}_actual"))
    terminals = row.get(f"{prefix}_terminals")
    place = _airport(iata)
    return {
        "airport": iata,
        # Ville en français d'après /suggest, à défaut celle de la ligne
        # (/flight la donne : « dep_city », « arr_city »).
        "city": place["city"] or row.get(f"{prefix}_city") or "",
        "name": place["name"] or row.get(f"{prefix}_name") or "",
        "date": day,
        "time": scheduled,
        "revised": revised if revised and revised != scheduled else None,
        "terminal": row.get(f"{prefix}_terminal") or (terminals[0] if isinstance(terminals, list) and terminals else ""),
    }


def _flight(row):
    status = str(row.get("status") or "")
    departure, arrival = _side(row, "dep"), _side(row, "arr")
    return {
        "number": _spaced(row.get("flight_iata") or row.get("flight_icao") or ""),
        "airline": row.get("airline_name") or "",
        "status": STATUS_LABELS.get(status, status),
        "canceled": status in ("cancelled", "canceled"),
        "departure": departure,
        "arrival": arrival,
        "route": f"{departure['airport']}-{arrival['airport']}" if departure["airport"] and arrival["airport"] else "",
        "days": [d for d in (row.get("days") or []) if d in WEEKDAYS],
        "note": "",
        "source": "AirLabs",
    }


def _spaced(code):
    """« AF1234 » -> « AF 1234 », la forme enregistrée."""
    parts = split_flight_number(code)
    return f"{parts[0]} {parts[1]}" if parts else code


def _paris_side(flight, direction):
    """Le côté du vol qui intéresse la mission : l'arrivée pour un
    atterrissage, le départ pour un décollage ; sans sens donné, celui qui
    touche Paris (l'arrivée par défaut)."""
    if direction == FLIGHT_DEPARTURE:
        return "departure"
    if direction == FLIGHT_ARRIVAL:
        return "arrival"
    if flight["departure"]["airport"] in PARIS_AIRPORTS and flight["arrival"]["airport"] not in PARIS_AIRPORTS:
        return "departure"
    return "arrival"


def _days_text(days):
    return ", ".join(WEEKDAY_NAMES[d] for d in WEEKDAYS if d in days)


def _require(date_text):
    if not flight_lookup_enabled():
        raise FlightLookupError(
            "Recherche de vol non configurée : renseignez AERODATABOX_API_KEY (première source) et "
            "AIRLABS_API_KEY (secours, clé gratuite sur airlabs.co) pour l'activer. Le vol se saisit à la "
            "main en attendant.", 503)
    day = parse_iso_date(date_text)
    if not day:
        raise FlightLookupError("Renseignez d'abord la date de la mission : le vol se cherche à cette date.", 400)
    return day


# ------------------------------------------------- numéro -> heure, ville
def lookup_flight(number_text, date_text, direction=""):
    """Le vol portant ce numéro, au plus près de la date de la mission, et
    ce que la mission en reprend : l'heure (d'atterrissage ou de décollage)
    et la ville d'en face. AeroDataBox d'abord ; AirLabs ensuite si
    AeroDataBox ne trouve pas le vol, n'en donne pas l'heure ou ne répond
    pas. Renvoie {"number", "date", "flights", "suggestion", "note"}. Lève
    FlightLookupError (message prêt à afficher, code HTTP)."""
    day = _require(date_text)
    parts = split_flight_number(number_text)
    if not parts:
        raise FlightLookupError("Numéro de vol illisible : attendu, par exemple, AF 1234.", 400)
    code = parts[0] + parts[1]
    failures = []
    partial = None
    if aerodatabox.enabled():
        try:
            result = _aerodatabox_lookup(code, day, direction)
            if _has_time(result) or not AIRLABS_API_KEY:
                return result
            partial = result  # trajet sans l'heure : AirLabs peut la donner
        except FlightLookupError as e:
            failures.append(("AeroDataBox", e))
    if AIRLABS_API_KEY:
        try:
            result = _airlabs_lookup(parts, code, day, direction)
            if _has_time(result) or not partial:
                for name, e in failures:
                    why = (f"{name} ne connaît pas ce vol" if e.status == 404
                           else f"{name} n'a pas pu répondre ({e})")
                    for f in result["flights"]:
                        f["note"] = " ".join(filter(None, [f["note"], f"{why} : trouvé par AirLabs."]))
                return result
        except FlightLookupError as e:
            failures.append(("AirLabs", e))
    if partial:
        return partial
    raise _combined_error(failures, f"Aucune source ne connaît le vol {_spaced(code)} le "
                                    f"{day.strftime('%d/%m/%Y')} : vérifiez le numéro, ou saisissez l'heure et "
                                    "la ville à la main.")


def _has_time(result):
    """Vrai si le vol proposé a l'heure qui intéresse la mission."""
    suggestion = result["suggestion"]
    return bool(result["flights"][suggestion["index"]][suggestion["side"]]["time"])


def _combined_error(failures, all_missing):
    """L'erreur à montrer quand aucune source n'a répondu : la sienne s'il
    n'y en a qu'une ; `all_missing` si toutes disent ne pas connaître le
    vol ; sinon chacune avec sa raison (clé refusée, quota…)."""
    if len(failures) == 1:
        return failures[0][1]
    if all(e.status == 404 for _, e in failures):
        precise = next((e for _, e in failures if getattr(e, "precise", False)), None)
        return precise or FlightLookupError(all_missing, 404)
    # Chaque message nomme d'ordinaire sa source ; sinon, la préfixer.
    text = " — ".join(str(e) if name in str(e) else f"{name} : {e}" for name, e in failures)
    status = next((e.status for _, e in failures if e.status != 404), 502)
    return FlightLookupError(text, status)


def _airlabs_lookup(parts, code, day, direction):
    """Recherche par numéro chez AirLabs : /flight, à défaut la base des vols
    réguliers."""
    query = {"flight_icao": code} if len(parts[0]) == 3 and parts[0].isalpha() else {"flight_iata": code}

    row = _call("flight", **query)
    if not isinstance(row, dict) or not (row.get("dep_iata") or row.get("arr_iata")):
        # AirLabs ne renvoie ici qu'un vol en cours, tout juste posé ou prévu
        # dans les prochaines heures : pour un vol d'un autre jour, la base
        # des vols réguliers.
        return _lookup_regular(query, code, day, direction)
    flight = _flight(row)
    side = _paris_side(flight, direction)
    when = flight[side]["date"]
    date_iso = day.isoformat()
    note = ""
    if when and when != date_iso:
        # Le vol que voit AirLabs n'est pas celui du jour de l'OM : seul
        # l'horaire habituel de ce jour-là (base des routes) peut servir —
        # jamais l'heure d'un autre jour.
        regular = _regular_flight(query, flight, day)
        if not regular:
            raise FlightLookupError(
                f"AirLabs ne donne le vol {_spaced(code)} que pour le {_fr_date(when)}, pas pour le "
                f"{day.strftime('%d/%m/%Y')} (date de l'OM) : saisissez l'heure à la main.", 404, precise=True)
        flight, note = regular
    flight["note"] = note
    return {"number": _spaced(code), "date": date_iso, "flights": [flight],
            "suggestion": {"index": 0, "side": side}, "note": ""}


def _aerodatabox_lookup(code, day, direction):
    """Recherche par numéro chez AeroDataBox, à la date de la mission : tous
    les tronçons du vol, celui qui touche Paris du côté voulu proposé."""
    date_iso = day.isoformat()
    try:
        flights = aerodatabox.flights_by_number(code, date_iso)
    except AeroDataBoxError as e:
        raise FlightLookupError(str(e), e.status) from None
    if not flights:
        raise FlightLookupError(f"AeroDataBox ne connaît pas le vol {_spaced(code)} le "
                                f"{day.strftime('%d/%m/%Y')}.", 404)
    # Le côté qui intéresse la mission (atterrissage ou décollage) doit tomber
    # le jour de l'OM ; un tronçon qui n'arrive que le lendemain ne convient pas.
    if not any(f[_paris_side(f, direction)]["date"] in (date_iso, None) for f in flights):
        raise FlightLookupError(f"AeroDataBox n'a pas de vol {_spaced(code)} "
                                f"{'partant' if direction == FLIGHT_DEPARTURE else 'arrivant'} le "
                                f"{day.strftime('%d/%m/%Y')}.", 404)
    for f in flights:
        _french_cities(f)

    def rank(i):
        f = flights[i]
        side = _paris_side(f, direction)
        return (f[side]["airport"] not in PARIS_AIRPORTS, f[side]["date"] != date_iso, not f[side]["time"])

    index = min(range(len(flights)), key=rank)
    return {"number": _spaced(code), "date": date_iso, "flights": flights,
            "suggestion": {"index": index, "side": _paris_side(flights[index], direction)}, "note": ""}


def _french_cities(flight):
    """Noms de ville en français d'AirLabs (gardés un jour) à la place de
    ceux d'AeroDataBox, en anglais (« Marrakesh »), quand AirLabs est là."""
    if not AIRLABS_API_KEY:
        return
    for side in ("departure", "arrival"):
        place = _airport(flight[side]["airport"])
        if place["city"]:
            flight[side]["city"] = place["city"]


def _fr_date(iso):
    d = parse_iso_date(iso)
    return d.strftime("%d/%m") if d else iso


def _routes_query(query):
    """Paramètres de la base des routes pour ce numéro : elle demande la
    compagnie en plus du numéro (« airline_iata=AF&flight_iata=AF1234 »)."""
    key, code = next(iter(query.items()))
    parts = split_flight_number(code)
    airline = parts[0] if parts else code[:2]
    return {**query, ("airline_icao" if key == "flight_icao" else "airline_iata"): airline}


def _regular_note(days, day):
    """Remarque sur un horaire habituel : le jour de l'OM et les jours de vol."""
    weekday = WEEKDAY_NAMES[WEEKDAYS[day.weekday()]]
    return (f"Horaire habituel du {weekday} {day.strftime('%d/%m')}"
            + (f" (jours de vol : {_days_text(days)})" if days else "") + ".")


def _not_flying(number, rows, day):
    """Erreur : d'après la base des routes, le vol ne vole pas le jour de
    l'OM (jours de vol rappelés)."""
    days = sorted({d for r in rows for d in (r.get("days") or []) if d in WEEKDAYS}, key=WEEKDAYS.index)
    weekday = WEEKDAY_NAMES[WEEKDAYS[day.weekday()]]
    return FlightLookupError(
        f"Le vol {number} ne vole pas le {weekday} {day.strftime('%d/%m/%Y')} (date de l'OM)"
        + (f" : jours de vol {_days_text(days)}" if days else "")
        + ". Vérifiez le numéro ou la date de l'OM.", 404, precise=True)


def _flies_on(row, day):
    """Faux si la ligne de la base des routes donne des jours de vol et que
    le jour de la mission n'en est pas."""
    days = row.get("days") or []
    return not days or WEEKDAYS[day.weekday()] in days


def _regular_flight(query, flight, day):
    """Horaire habituel du vol trouvé, d'après la base des routes : la ligne
    du même trajet, celle du jour de la mission quand l'horaire change selon
    le jour. None si la base n'en a pas."""
    try:
        rows = _call("routes", **_routes_query(query)) or []
    except FlightLookupError:
        return None
    same = [r for r in (rows if isinstance(rows, list) else [])
            if isinstance(r, dict) and r.get("dep_time") and r.get("arr_time")
            and r.get("dep_iata") == flight["departure"]["airport"]
            and r.get("arr_iata") == flight["arrival"]["airport"]]
    if not same:
        return None
    flying = [r for r in same if _flies_on(r, day)]
    if not flying:
        raise _not_flying(flight["number"], same, day)
    regular = _flight({**flying[0], "airline_name": flight["airline"]})
    return regular, _regular_note(regular["days"], day)


def _lookup_regular(query, code, day, direction):
    """Vol qu'AirLabs ne voit ni en cours, ni tout juste posé, ni prévu dans
    les prochaines heures : ce qu'en dit la base des vols réguliers (le
    trajet, l'horaire habituel et les jours de vol). Lève FlightLookupError
    avec la raison quand elle n'en dit rien d'utile."""
    number = _spaced(code)
    try:
        rows = _call("routes", **_routes_query(query)) or []
    except FlightLookupError as e:
        if e.status == 503:  # quota atteint : le dire tel quel
            raise
        rows = None
    if rows is None:
        raise FlightLookupError(
            f"AirLabs ne voit aucun vol {number} en cours, tout juste posé ou prévu dans les prochaines "
            "heures : vérifiez le numéro, ou saisissez l'heure et la ville à la main.", 404)
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    if not rows:
        raise FlightLookupError(
            f"AirLabs ne connaît pas le vol {number} : numéro erroné, ou vol absent de sa base (elle ne "
            "couvre pas toutes les compagnies). Saisissez l'heure et la ville à la main.", 404)
    legs = [r for r in rows if r.get("dep_iata") and r.get("arr_iata")]
    if not legs:
        raise FlightLookupError(
            f"AirLabs connaît le vol {number}, mais sans son trajet ni son horaire : saisissez l'heure et "
            "la ville à la main.", 404)

    # Le tronçon qui touche Paris du côté voulu ; parmi eux, celui qui a un
    # horaire et vole le jour de la mission.

    def touches_paris(r):
        if direction == FLIGHT_ARRIVAL:
            return r["arr_iata"] in PARIS_AIRPORTS
        if direction == FLIGHT_DEPARTURE:
            return r["dep_iata"] in PARIS_AIRPORTS
        return r["arr_iata"] in PARIS_AIRPORTS or r["dep_iata"] in PARIS_AIRPORTS

    def rank(r):
        return (not touches_paris(r), not (r.get("dep_time") and r.get("arr_time")), not _flies_on(r, day))

    chosen = min(legs, key=rank)
    if not _flies_on(chosen, day):
        raise _not_flying(number, [r for r in legs if touches_paris(r)] or legs, day)
    flight = _flight(chosen)
    side = _paris_side(flight, direction)
    if flight[side]["time"]:
        flight["note"] = _regular_note(flight["days"], day)
    else:
        flight["note"] = "Trajet tiré de la base des vols réguliers, sans l'heure : à saisir à la main."
    return {"number": number, "date": day.isoformat(), "flights": [flight],
            "suggestion": {"index": 0, "side": side}, "note": ""}


# ------------------------------------------------ ville, heure -> numéro
def search_flights(city_text, time_text, date_text, direction="", airports=None):
    """Les vols entre cette ville et l'aéroport de Paris de la mission
    (`airports`, à défaut Roissy et Orly), les plus proches de l'heure donnée
    en tête : l'heure d'atterrissage pour un atterrissage, de décollage pour
    un décollage. AeroDataBox d'abord (arrivées ou départs de l'aéroport de
    Paris à la date de la mission) ; la base des vols réguliers d'AirLabs
    ensuite, s'il ne trouve rien ou ne répond pas. Renvoie {"flights",
    "note"}."""
    day = _require(date_text)
    city = " ".join((city_text or "").split())
    wanted = _parse_time(time_text)
    if len(city) < 3:
        raise FlightLookupError("Saisissez la ville de provenance ou de destination (3 lettres au moins).", 400)
    if not re.fullmatch(r"\d{2}:\d{2}", wanted or ""):
        raise FlightLookupError("Saisissez l'heure du vol (ex. 14:30) pour retrouver son numéro.", 400)
    paris = [a for a in (airports or []) if a in PARIS_AIRPORTS] or ["CDG", "ORY"]
    arriving = direction != FLIGHT_DEPARTURE
    side = "arrival" if arriving else "departure"

    def gap(f):
        t = f[side]["time"]
        if not t:
            return 24 * 60
        diff = abs(_minutes(t) - _minutes(wanted))
        return min(diff, 24 * 60 - diff)

    def near(found):
        return sorted((f for f in found if gap(f) <= SEARCH_WINDOW_MINUTES), key=gap)

    failures, notes, flights = [], [], []
    # Aéroports de la ville d'après AirLabs (gardés un jour) : ils servent à
    # reconnaître les vols d'AeroDataBox, dont les villes sont en anglais
    # (« Marrakesh » pour « Marrakech »).
    remote = []
    if AIRLABS_API_KEY:
        try:
            remote = _city_airports(city)
        except FlightLookupError:
            remote = []
    if aerodatabox.enabled():
        try:
            flights = near(_aerodatabox_search(city, remote, paris, day, arriving, wanted))
        except FlightLookupError as e:
            failures.append(("AeroDataBox", e))
    if not flights and AIRLABS_API_KEY and remote:
        try:
            found, note = _airlabs_search(remote, paris, day, arriving)
            flights = near(found)
            notes.append(note)
        except FlightLookupError as e:
            failures.append(("AirLabs", e))

    if not flights:
        missing = (f"Aucun vol {_of_city('en provenance de' if arriving else 'à destination de', city)} autour "
                   f"de {fmt_time(wanted)} : vérifiez la ville et l'heure, ou cherchez par numéro de vol.")
        sources = int(bool(AIRLABS_API_KEY)) + int(aerodatabox.enabled())
        if failures and len(failures) == sources:
            # Aucune source n'a pu répondre : leur raison (clé, quota…).
            raise _combined_error(failures, missing)
        if failures:
            # L'une a répondu sans rien trouver, l'autre n'a pas pu.
            reasons = " ".join(f"({name} : {e})" for name, e in failures)
            raise FlightLookupError(f"{missing} {reasons}", 404)
        if AIRLABS_API_KEY and not remote and not aerodatabox.enabled():
            raise FlightLookupError(f"Aucun aéroport trouvé pour « {city} » : essayez le nom de la ville ou le "
                                    "code de l'aéroport.", 404)
        raise FlightLookupError(missing, 404)
    # AeroDataBox n'a pas pu répondre, AirLabs a pris le relais : le dire.
    notes += [f"{e} Vols réguliers d'AirLabs à la place." if name in str(e) else
              f"{name} n'a pas pu répondre ({e}) : vols réguliers d'AirLabs à la place." for name, e in failures]
    return {"date": day.isoformat(), "flights": flights[:8], "note": " ".join(filter(None, notes))}


def _airlabs_search(remote, paris, day, arriving):
    """Vols de la base d'AirLabs entre les aéroports de la ville (`remote`)
    et ceux de Paris, à la date de la mission. Renvoie (vols, remarque)."""
    rows = []
    for here in paris:
        for there in remote:
            pair = {"dep_iata": there, "arr_iata": here} if arriving else {"dep_iata": here, "arr_iata": there}
            found = _call("routes", **pair) or []
            rows += [r for r in found if isinstance(r, dict) and (r.get("flight_iata") or r.get("flight_icao"))]
    if not rows:
        return [], ""

    side = "arrival" if arriving else "departure"
    weekday = WEEKDAYS[day.weekday()]
    note = ""
    if any(r.get("dep_time") and r.get("arr_time") for r in rows):
        # Cas courant, formule gratuite comprise : la base donne les heures et
        # les jours de vol.
        flights = [_flight(r) for r in rows if r.get("dep_time") and r.get("arr_time")]
        flights = [f for f in flights if not f["days"] or weekday in f["days"]]
        for f in flights:
            f["note"] = "Horaire habituel" + (f" ({_days_text(f['days'])})" if f["days"] else "") + "."
    else:
        # Base sans heures : elles se cherchent vol par vol (le plus proche de
        # chacun), dans la limite de quelques appels.
        codes = []
        for r in rows:
            pair = ("flight_iata", r["flight_iata"]) if r.get("flight_iata") else ("flight_icao", r["flight_icao"])
            if pair not in codes:
                codes.append(pair)
        flights = []
        for key, code in codes[:SEARCH_MAX_LOOKUPS]:
            row = _call("flight", **{key: code})
            if isinstance(row, dict) and (row.get("dep_time") or row.get("arr_time")):
                flights.append(_flight(row))
        if len(codes) > SEARCH_MAX_LOOKUPS:
            note = (f"{len(codes)} vols réguliers sur ce trajet : seuls les {SEARCH_MAX_LOOKUPS} premiers sont "
                    "comparés à l'heure donnée.")
        # Seulement les vols du jour de l'OM : AirLabs donne le plus proche,
        # qui peut être celui d'un autre jour.
        flights = [f for f in flights if not f[side]["date"] or f[side]["date"] == day.isoformat()]
    return flights, note


def _aerodatabox_search(city, remote, paris, day, arriving, wanted):
    """Arrivées (ou départs) des aéroports de Paris chez AeroDataBox, à la
    date de la mission, à SEARCH_WINDOW_MINUTES de l'heure donnée, venant de
    (ou allant à) la ville : un de ses aéroports (`remote`, d'après AirLabs),
    son code IATA saisi tel quel, ou son nom dans celui de la ville ou de
    l'aéroport d'en face."""
    center = datetime.strptime(f"{day.isoformat()} {wanted}", "%Y-%m-%d %H:%M")
    span = timedelta(minutes=SEARCH_WINDOW_MINUTES)
    wanted_city = _fold(city)
    found = []
    for here in paris:
        try:
            flights = aerodatabox.airport_flights(here, center - span, center + span, arriving)
        except AeroDataBoxError as e:
            raise FlightLookupError(str(e), e.status) from None
        for f in flights:
            there = f["departure"] if arriving else f["arrival"]
            if (there["airport"] in remote or there["airport"] == city.upper()
                    or wanted_city in _fold(there["city"]) or wanted_city in _fold(there["name"])):
                _french_cities(f)
                found.append(f)
    return found


def _parse_time(text):
    """« 14:30 », « 14h30 », « 14h », « 14 » -> « 14:30 » / « 14:00 » ; '' sinon."""
    text = (text or "").strip()
    value = normalize_time(text)
    if re.fullmatch(r"\d{2}:\d{2}", value or ""):
        return value
    hour = re.fullmatch(r"(\d{1,2})\s*[hH:]?", text)
    return f"{int(hour.group(1)):02d}:00" if hour and int(hour.group(1)) < 24 else ""


def _minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _city_airports(city):
    """Codes IATA des aéroports d'une ville (ou de l'aéroport nommé), hors
    Paris, les plus fréquentés d'abord ; un code IATA saisi tel quel vaut
    pour lui-même. Trois au plus."""
    if re.fullmatch(r"[A-Za-z]{3}", city):
        return [city.upper()]
    data = _call("suggest", ttl=AIRPORT_CACHE_SECONDS, q=city, lang="fr") or {}
    rows = [r for group in ("airports_by_cities", "airports") for r in (data.get(group) or [])
            if isinstance(r, dict) and r.get("iata_code")]
    rows.sort(key=lambda r: -(r.get("popularity") or 0))
    codes = []
    for r in rows:
        code = r["iata_code"]
        if code not in codes and code not in PARIS_AIRPORTS:
            codes.append(code)
    return codes[:3]


# --------------------------------------- trajet d'un vol saisi à la main
# Le lien vers la fiche du vol sur Paris Aéroport a besoin des deux aéroports
# du vol (le « cKey » du site). Ils sont connus quand le vol a été repris de
# la recherche (« Utiliser ce vol ») ; pour un numéro saisi à la main, ils
# sont cherchés une fois, puis enregistrés sur la mission. Un vol introuvable
# n'est pas recherché de nouveau avant quelques heures (par instance).
ROUTE_RETRY_SECONDS = 6 * 3600
_route_misses = {}


def ensure_flight_route(mission):
    """Trajet du vol de la mission (« ZZZ-ORY »), retrouvé et enregistré s'il
    manque. None s'il n'y a pas de vol, pas de source configurée, ou si
    aucune source ne connaît ce vol à la date de l'OM."""
    if mission.get("flight_route"):
        return mission["flight_route"]
    number, day = mission.get("flight_number"), mission.get("mission_date")
    if not number or not day or not mission.get("id") or not flight_lookup_enabled():
        return None
    key = (parse_flight_number(number), str(day))
    missed = _route_misses.get(key)
    if missed and time.monotonic() - missed < ROUTE_RETRY_SECONDS:
        return None
    from app import repo  # import local : repo n'a pas à charger les API de vols
    direction = repo.mission_flight_direction(mission) or ""
    try:
        result = lookup_flight(number, str(day), direction)
        route = result["flights"][result["suggestion"]["index"]].get("route") or ""
    except FlightLookupError:
        route = ""
    if not re.fullmatch(r"[A-Z0-9]{3}-[A-Z0-9]{3}", route):
        _route_misses[key] = time.monotonic()
        return None
    mission["flight_route"] = route
    try:
        repo.set_mission_flight_route(mission["id"], route)
    except Exception:  # base injoignable : le lien vaut pour cette fois
        pass
    return route


# ------------------------------------------------- suivi : Paris Aéroport
PARIS_AEROPORT_FLIGHTS = "https://www.parisaeroport.fr/fr/passagers/vols"


def paris_aeroport_flight_url(number, date=None, direction=None, route=None, airport=None):
    """Lien de suivi du vol sur le site de Paris Aéroport ('' sans numéro,
    ou pour un aéroport que Paris Aéroport n'exploite pas, comme Beauvais).

    Avec les deux aéroports du vol (`route`, « ORIGINE-DESTINATION », repris
    de la recherche) : la fiche du vol, adressée comme le fait le site —
    « vol-arrivee/cdg?cKey=AAAAMMJJ » + compagnie sur 3 caractères + numéro
    sur 5, cadré à droite + origine + espace + destination. Sinon : la page
    de recherche des arrivées ou des départs de l'aéroport de la mission."""
    parts = split_flight_number(number)
    if not parts:
        return ""
    origin, _, destination = (route or "").upper().partition("-")
    if direction == FLIGHT_ARRIVAL:
        paris = destination if destination in PARIS_AIRPORTS else (airport or "")
    elif direction == FLIGHT_DEPARTURE:
        paris = origin if origin in PARIS_AIRPORTS else (airport or "")
    else:
        paris = next((a for a in (destination, origin, airport or "") if a in PARIS_AIRPORTS), "")
        direction = FLIGHT_DEPARTURE if paris and paris == origin else FLIGHT_ARRIVAL
    if paris and paris not in PARIS_AEROPORT_AIRPORTS:
        return ""
    slug = (paris or "CDG").lower()
    day = parse_iso_date(date)
    arriving = direction != FLIGHT_DEPARTURE
    if day and origin and destination and len(parts[0]) == 2 and paris:
        key = day.strftime("%Y%m%d") + parts[0].ljust(3) + parts[1].rjust(5) + origin + " " + destination
        page = "vol-arrivee" if arriving else "vol-depart"
        return f"{PARIS_AEROPORT_FLIGHTS}/{page}/{slug}?" + urllib.parse.urlencode({"cKey": key})
    page = "informations-vols-arrivee" if arriving else "informations-vols-depart"
    return f"{PARIS_AEROPORT_FLIGHTS}/{page}/{slug}"
