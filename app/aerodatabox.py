"""
AeroDataBox : première source de vols, essayée avant AirLabs — voir
app/flights.py, qui décide de l'ordre et passe à AirLabs quand AeroDataBox
ne trouve rien ou ne répond pas.

Service loué sur une place de marché d'API, qui fournit la clé ; les
chemins sont les mêmes des deux côtés :

- RapidAPI (défaut) : https://aerodatabox.p.rapidapi.com, en-têtes
  X-RapidAPI-Key et X-RapidAPI-Host ;
- API.market : https://prod.api.market/api/v1/aedbx/aerodatabox, en-tête
  x-api-market-key.

Deux appels :

- GET {base}/flights/number/{numéro}/{date locale AAAA-MM-JJ} : les tronçons
  du vol ce jour-là — statut en direct pour un vol proche, programme de la
  compagnie pour un vol plus lointain ;
- GET {base}/flights/airports/iata/{aéroport}/{début}/{fin} (heures locales
  « AAAA-MM-JJTHH:MM », 12 h au plus) : les arrivées ou les départs de
  l'aéroport sur ce créneau (FIDS).

Les heures s'écrivent « scheduledTime »: {"local": …, "utc": …} ou, dans
une version plus ancienne, « scheduledTimeLocal » à plat : les deux sont
lues. Le module ne fait que les appels et la mise en forme ; il ne connaît
ni Paris ni les missions.

Aucune dépendance supplémentaire : urllib de la stdlib.
"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from app.config import AERODATABOX_API_KEY, AERODATABOX_API_URL

TIMEOUT_SECONDS = 12
USER_AGENT = "planning-kent/1.0"

# Chaque appel est décompté du forfait : une réponse est gardée quelques
# minutes par l'instance (formulaire puis fiche, double clic).
CACHE_SECONDS = 10 * 60
_cache = {}

# « 2026-12-20 13:30+01:00 », « 2026-12-20T13:30:00+01:00 » -> date, heure.
_LOCAL_TIME = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})")

STATUS_LABELS = {
    "Unknown": "",
    "Expected": "Prévu",
    "Scheduled": "Programmé",
    "EnRoute": "En vol",
    "CheckIn": "Enregistrement",
    "Boarding": "Embarquement",
    "GateClosed": "Porte fermée",
    "Departed": "Parti",
    "Delayed": "Retardé",
    "Approaching": "En approche",
    "Arrived": "Arrivé",
    "Canceled": "Annulé",
    "Cancelled": "Annulé",
    "Diverted": "Dérouté",
    "CanceledUncertain": "Annulation possible",
}
CANCELED = ("Canceled", "Cancelled", "CanceledUncertain")


class AeroDataBoxError(Exception):
    """Message à afficher tel quel, et code HTTP de la réponse JSON."""

    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def enabled():
    return bool(AERODATABOX_API_KEY)


def _headers():
    host = urllib.parse.urlsplit(AERODATABOX_API_URL).hostname or ""
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if host.endswith("rapidapi.com"):
        headers["X-RapidAPI-Key"] = AERODATABOX_API_KEY
        headers["X-RapidAPI-Host"] = host
    else:
        # API.market : l'en-tête actuel, et son ancien nom (clés plus
        # anciennes) — celui qui ne sert pas est ignoré.
        headers["x-api-market-key"] = AERODATABOX_API_KEY
        headers["x-magicapi-key"] = AERODATABOX_API_KEY
    return headers


def _get(path, params, ttl=CACHE_SECONDS):
    """Corps JSON de la réponse (None si vide : 204 ou 404). Lève
    AeroDataBoxError avec un message lisible ; la clé n'apparaît dans aucun
    message. `ttl` : durée de vie de la réponse en mémoire, en secondes."""
    key = (path, tuple(sorted(params.items())))
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < ttl:
        return cached[1]
    url = f"{AERODATABOX_API_URL}{path}?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=_headers()),
                                    timeout=TIMEOUT_SECONDS) as resp:
            raw = resp.read()
            data = json.loads(raw.decode("utf-8")) if resp.status != 204 and raw.strip() else None
    except urllib.error.HTTPError as e:
        if e.code in (204, 404):
            data = None
        elif e.code in (401, 403):
            raise AeroDataBoxError("Clé AeroDataBox refusée : vérifiez AERODATABOX_API_KEY et "
                                   "l'abonnement (RapidAPI ou API.market).", 502) from None
        elif e.code == 429:
            raise AeroDataBoxError("Quota AeroDataBox atteint pour le moment : réessayez plus tard.",
                                   503) from None
        elif e.code == 400:
            raise AeroDataBoxError("AeroDataBox a refusé la demande (400).", 400) from None
        else:
            raise AeroDataBoxError(f"AeroDataBox a répondu {e.code}.", 502) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise AeroDataBoxError("AeroDataBox injoignable pour le moment.", 502) from None
    except ValueError:
        raise AeroDataBoxError("Réponse d'AeroDataBox illisible.", 502) from None
    _cache[key] = (time.monotonic(), data)
    return data


# --------------------------------------------------------- mise en forme
def _local_time(movement, kind):
    """Heure locale d'un départ ou d'une arrivée (« scheduled », « revised »,
    « predicted », « runway »), sous l'une ou l'autre écriture de l'API."""
    nested = movement.get(f"{kind}Time")
    if isinstance(nested, dict) and nested.get("local"):
        return nested["local"]
    if isinstance(nested, str):
        return nested
    return movement.get(f"{kind}TimeLocal")


def _split_local(text):
    match = _LOCAL_TIME.search(str(text or ""))
    return (match.group(1), f"{match.group(2)}:{match.group(3)}") if match else (None, None)


def _side(movement, airport_iata=None):
    """Départ ou arrivée, à la forme des vols d'app/flights.py. Sans
    aéroport dans le mouvement (FIDS sans « withLeg »), celui de la
    requête (`airport_iata`)."""
    movement = movement if isinstance(movement, dict) else {}
    airport = movement.get("airport") or {}
    day, scheduled = _split_local(_local_time(movement, "scheduled"))
    revised = None
    for kind in ("revised", "predicted", "actual"):
        _, revised = _split_local(_local_time(movement, kind))
        if revised:
            break
    return {
        "airport": airport.get("iata") or airport_iata or airport.get("icao") or "",
        "city": airport.get("municipalityName") or "",
        "name": airport.get("name") or airport.get("shortName") or "",
        "date": day,
        "time": scheduled,
        "revised": revised if revised and revised != scheduled else None,
        "terminal": movement.get("terminal") or "",
    }


def to_flight(raw):
    """Un vol d'AeroDataBox, à la forme des vols d'app/flights.py."""
    status = raw.get("status") or ""
    departure, arrival = _side(raw.get("departure")), _side(raw.get("arrival"))
    number = re.sub(r"\s+", " ", str(raw.get("number") or "")).strip()
    return {
        "number": number,
        "airline": (raw.get("airline") or {}).get("name") or "",
        "status": STATUS_LABELS.get(status, status),
        "canceled": status in CANCELED,
        "departure": departure,
        "arrival": arrival,
        "route": f"{departure['airport']}-{arrival['airport']}" if departure["airport"] and arrival["airport"] else "",
        "days": [],
        "note": "",
        "source": "AeroDataBox",
    }


# ----------------------------------------------------------------- appels
def flights_by_number(code, date_iso):
    """Les tronçons du vol `code` (« VY8066 ») à cette date locale, de départ
    ou d'arrivée (un vol de nuit qui atterrit ce jour-là compte). Liste,
    vide si AeroDataBox ne le connaît pas."""
    data = _get(f"/flights/number/{urllib.parse.quote(code)}/{date_iso}",
                {"withAircraftImage": "false", "withLocation": "false", "dateLocalRole": "Both"})
    rows = data if isinstance(data, list) else []
    flights = [to_flight(r) for r in rows if isinstance(r, dict)]
    return [f for f in flights if f["departure"]["time"] or f["arrival"]["time"]]


def airport_flights(iata, start, end, arriving):
    """Les arrivées (`arriving`) ou les départs de l'aéroport `iata` entre
    `start` et `end` (datetime locaux, 12 h d'écart au plus), vols de
    passagers de la compagnie qui les opère (sans les doublons des partages
    de code)."""
    fmt = "%Y-%m-%dT%H:%M"
    data = _get(f"/flights/airports/iata/{iata}/{start.strftime(fmt)}/{end.strftime(fmt)}",
                {"direction": "Arrival" if arriving else "Departure", "withLeg": "true",
                 "withCancelled": "true", "withCodeshared": "false", "withCargo": "false",
                 "withPrivate": "false", "withLocation": "false"})
    rows = (data or {}).get("arrivals" if arriving else "departures") if isinstance(data, dict) else None
    flights = []
    for raw in rows if isinstance(rows, list) else []:
        if not isinstance(raw, dict):
            continue
        if raw.get("movement") and not (raw.get("departure") or raw.get("arrival")):
            flight = _movement_flight(raw, iata, arriving)
        else:
            flight = to_flight(raw)
        if flight["departure"]["time"] or flight["arrival"]["time"]:
            flights.append(flight)
    return flights


def _movement_flight(raw, iata, arriving):
    """Vol d'une réponse FIDS sans « withLeg » : « movement » y est le
    passage à l'aéroport demandé (son heure), avec l'aéroport d'en face
    (sans son heure)."""
    movement = raw["movement"]
    here = {**_side(movement), "airport": iata, "city": "", "name": ""}
    there = _side({"airport": movement.get("airport")})
    flight = to_flight({**raw, "departure": None, "arrival": None})
    flight["departure"], flight["arrival"] = (there, here) if arriving else (here, there)
    flight["route"] = f"{flight['departure']['airport']}-{flight['arrival']['airport']}"
    return flight


# ------------------------------------------- réponses brutes (suivi de vol)
# La page « Suivi de vol » (app/flight_tracking.py) montre tout ce que
# l'API donne : elle lit les réponses telles quelles, gardées moins
# longtemps (le statut d'un vol change vite).
TRACKING_CACHE_SECONDS = 2 * 60


def raw_flights_by_number(code, date_iso):
    """Les tronçons du vol `code` à cette date locale, tels qu'AeroDataBox les
    donne (avec la position de l'avion en vol). Liste, vide sinon."""
    data = _get(f"/flights/number/{urllib.parse.quote(code)}/{date_iso}",
                {"withAircraftImage": "false", "withLocation": "true", "dateLocalRole": "Both"},
                ttl=TRACKING_CACHE_SECONDS)
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def raw_airport_flights(iata, start, end, direction):
    """Les arrivées (« Arrival »), départs (« Departure ») ou les deux
    (« Both ») de l'aéroport entre `start` et `end` (datetime locaux, 12 h
    d'écart au plus), avec l'aéroport d'en face. {"arrivals", "departures"}."""
    fmt = "%Y-%m-%dT%H:%M"
    data = _get(f"/flights/airports/iata/{iata}/{start.strftime(fmt)}/{end.strftime(fmt)}",
                {"direction": direction, "withLeg": "true", "withCancelled": "true",
                 "withCodeshared": "false", "withCargo": "false", "withPrivate": "false",
                 "withLocation": "false"},
                ttl=TRACKING_CACHE_SECONDS)
    data = data if isinstance(data, dict) else {}
    return {k: [r for r in (data.get(k) or []) if isinstance(r, dict)] for k in ("arrivals", "departures")}
