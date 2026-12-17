"""
Recherche d'un vol par son numéro et sa date : bouton « ✈ Rechercher » du
formulaire d'ordre de mission (qui remplit « Heure du vol ») et
« ✈ Vérifier » de la fiche (statut, retard).

Service : AeroDataBox, appelé côté serveur seulement pour que la clé
n'apparaisse jamais dans le navigateur — comme TomTom (routing.py). Il se
loue sur une place de marché d'API, qui fournit la clé ; les chemins sont
les mêmes des deux côtés :

- RapidAPI (défaut) : https://aerodatabox.p.rapidapi.com, en-têtes
  X-RapidAPI-Key et X-RapidAPI-Host ;
- API.market : https://prod.api.market/api/v1/aedbx/aerodatabox, en-tête
  x-api-market-key.

    GET {base}/flights/number/{numéro}/{date locale AAAA-MM-JJ}

La réponse est une liste de vols : un par tronçon (un même numéro peut
faire escale), avec pour le départ et l'arrivée l'aéroport et les heures
locales. Deux écritures des heures existent selon la version de l'API —
« scheduledTime »: {"local": …, "utc": …} ou « scheduledTimeLocal » à plat —,
les deux sont lues.

Aucune dépendance supplémentaire : urllib de la stdlib, comme le reste des
appels sortants de l'application.
"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from app.config import AERODATABOX_API_KEY, AERODATABOX_API_URL
from app.utils import parse_iso_date

TIMEOUT_SECONDS = 12

# Un même vol est souvent cherché deux fois de suite (formulaire puis fiche,
# double clic) : la réponse est gardée quelques minutes par l'instance, ce
# qui ménage le quota du forfait (chaque recherche est décomptée).
CACHE_SECONDS = 10 * 60
_cache = {}

# Un numéro de vol : le code de la compagnie (2 caractères IATA, « AF »,
# « U2 », « 4U », ou 3 lettres OACI, « AFR ») puis 1 à 4 chiffres, et
# parfois une lettre. Le champ du formulaire est libre (« AF1234 / TO3456 ») :
# on cherche le premier qui s'y trouve.
_FLIGHT_NUMBER = re.compile(r"\b([A-Z0-9]{2}|[A-Z]{3})\s?(\d{1,4}[A-Z]?)\b")

# « 2026-12-20 13:30+01:00 », « 2026-12-20T13:30:00+01:00 » -> date, heure.
_LOCAL_TIME = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})")

STATUS_LABELS = {
    "Unknown": "Statut inconnu",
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


class FlightLookupError(Exception):
    """Message à afficher tel quel, et code HTTP de la réponse JSON."""

    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def flight_lookup_enabled():
    return bool(AERODATABOX_API_KEY)


def parse_flight_number(text):
    """« af 1234 / to 3456 » -> « AF1234 » (le premier numéro, sans espace,
    comme l'attend l'API). None si rien n'y ressemble."""
    match = _FLIGHT_NUMBER.search((text or "").upper())
    return match.group(1) + match.group(2) if match else None


def _headers():
    host = urllib.parse.urlsplit(AERODATABOX_API_URL).hostname or ""
    headers = {"Accept": "application/json"}
    if host.endswith("rapidapi.com"):
        headers["X-RapidAPI-Key"] = AERODATABOX_API_KEY
        headers["X-RapidAPI-Host"] = host
    else:
        # API.market : l'en-tête actuel, et son ancien nom (clés plus
        # anciennes) — celui qui ne sert pas est ignoré.
        headers["x-api-market-key"] = AERODATABOX_API_KEY
        headers["x-magicapi-key"] = AERODATABOX_API_KEY
    return headers


def _request(number, date_iso, with_role=True):
    """Corps JSON de la réponse (liste, éventuellement vide). Lève
    FlightLookupError avec un message lisible."""
    url = f"{AERODATABOX_API_URL}/flights/number/{urllib.parse.quote(number)}/{date_iso}"
    params = {"withAircraftImage": "false", "withLocation": "false"}
    if with_role:
        # La date peut être celle du départ OU de l'arrivée : un vol de nuit
        # qui atterrit le jour de la mission doit être trouvé.
        params["dateLocalRole"] = "Both"
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers=_headers())
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            raw = resp.read()
            if resp.status == 204 or not raw.strip():
                return []
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 400 and with_role:
            # Paramètre refusé par une autre version de l'API : une seconde
            # chance sans lui, la date valant alors celle du départ.
            return _request(number, date_iso, with_role=False)
        if e.code in (204, 404):
            return []
        if e.code in (401, 403):
            raise FlightLookupError(
                "Clé AeroDataBox refusée : vérifiez AERODATABOX_API_KEY et l'abonnement "
                "(RapidAPI ou API.market).", 502) from e
        if e.code == 429:
            raise FlightLookupError(
                "Quota AeroDataBox atteint pour le moment : réessayez plus tard, ou saisissez "
                "l'heure à la main.", 503) from e
        detail = e.read().decode("utf-8", "ignore")[:160]
        raise FlightLookupError(f"AeroDataBox a répondu {e.code} : {detail}", 502) from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise FlightLookupError(f"AeroDataBox injoignable : {e}", 502) from e
    except ValueError as e:
        raise FlightLookupError("Réponse d'AeroDataBox illisible.", 502) from e


def _local_time(movement, kind):
    """Heure locale d'un départ ou d'une arrivée (« scheduled », « revised »,
    « predicted »), sous l'une ou l'autre écriture de l'API."""
    nested = movement.get(f"{kind}Time")
    if isinstance(nested, dict) and nested.get("local"):
        return nested["local"]
    if isinstance(nested, str):
        return nested
    return movement.get(f"{kind}TimeLocal")


def _split_local(text):
    """« 2026-12-20 13:30+01:00 » -> ('2026-12-20', '13:30'), ou (None, None)."""
    match = _LOCAL_TIME.search(text or "")
    if not match:
        return None, None
    return match.group(1), f"{match.group(2)}:{match.group(3)}"


def _movement(movement):
    movement = movement if isinstance(movement, dict) else {}
    airport = movement.get("airport") or {}
    day, scheduled = _split_local(_local_time(movement, "scheduled"))
    # L'heure qui a changé depuis le programme : révisée par la compagnie,
    # à défaut estimée, ou réelle (ancienne écriture « actualTimeLocal »).
    revised = None
    for kind in ("revised", "predicted", "actual"):
        _, revised = _split_local(_local_time(movement, kind))
        if revised:
            break
    return {
        "airport": airport.get("iata") or airport.get("icao") or "",
        "name": airport.get("shortName") or airport.get("name") or "",
        "city": airport.get("municipalityName") or "",
        "country": (airport.get("countryCode") or "").upper(),
        "terminal": movement.get("terminal") or "",
        "date": day,
        "time": scheduled,
        "revised": revised if revised and revised != scheduled else None,
    }


def _flight(raw):
    status = raw.get("status") or ""
    return {
        "number": raw.get("number") or "",
        "airline": (raw.get("airline") or {}).get("name") or "",
        "status": STATUS_LABELS.get(status, status),
        "canceled": status in ("Canceled", "Cancelled", "CanceledUncertain"),
        "departure": _movement(raw.get("departure")),
        "arrival": _movement(raw.get("arrival")),
    }


def _suggestion(flights, role, date_iso):
    """L'heure à mettre dans « Heure du vol » : celle de l'arrivée pour une
    prise en charge à l'aéroport, celle du départ pour une dépose — le
    tronçon retenu étant de préférence celui de la date de la mission. Sans
    indication du sens, le tronçon qui arrive en France (on y attend des
    voyageurs), sinon celui qui en part, sinon l'arrivée du premier."""
    def pick(side, keep):
        dated = [i for i, f in enumerate(flights) if f[side]["time"] and keep(f)]
        same_day = [i for i in dated if flights[i][side]["date"] == date_iso]
        index = (same_day or dated or [None])[0]
        if index is None:
            return None
        return {"index": index, "side": side, "time": flights[index][side]["time"]}

    if role in ("arrival", "departure"):
        found = pick(role, lambda f: True)
        if found:
            return found
    return (pick("arrival", lambda f: f["arrival"]["country"] == "FR")
            or pick("departure", lambda f: f["departure"]["country"] == "FR")
            or pick("arrival", lambda f: True)
            or pick("departure", lambda f: True))


def lookup_flight(number_text, date_text, role=""):
    """Vols de ce numéro à cette date (date de la mission), et l'heure
    proposée. Renvoie {"number", "date", "flights": [...], "suggestion"}.
    Lève FlightLookupError (message prêt à afficher, code HTTP)."""
    if not AERODATABOX_API_KEY:
        raise FlightLookupError(
            "Recherche de vol non configurée : renseignez AERODATABOX_API_KEY (clé RapidAPI "
            "ou API.market d'AeroDataBox) pour l'activer. L'heure se saisit à la main en attendant.",
            503)
    number = parse_flight_number(number_text)
    if not number:
        raise FlightLookupError("Numéro de vol illisible : attendu, par exemple, AF 1234.", 400)
    day = parse_iso_date(date_text)
    if not day:
        raise FlightLookupError("Renseignez d'abord la date de la mission : le vol se cherche à cette date.",
                                400)
    date_iso = day.isoformat()

    key = (number, date_iso)
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        raw = cached[1]
    else:
        raw = _request(number, date_iso)
        _cache[key] = (time.monotonic(), raw)

    flights = [_flight(f) for f in (raw if isinstance(raw, list) else []) if isinstance(f, dict)]
    # Un tronçon sans aucune heure n'apprend rien à personne.
    flights = [f for f in flights if f["departure"]["time"] or f["arrival"]["time"]]
    if not flights:
        raise FlightLookupError(
            f"Aucun vol {number} trouvé le {day.strftime('%d/%m/%Y')} : vérifiez le numéro et la "
            "date de la mission.", 404)
    return {"number": number, "date": date_iso, "flights": flights,
            "suggestion": _suggestion(flights, role, date_iso)}
