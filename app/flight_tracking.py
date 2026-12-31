"""
Suivi de vol : la page « Suivi de vol » (app/routes/tracking.py).

Deux recherches :

- par numéro de vol et date : tout ce que la source sait du vol (statut,
  horaires prévus / estimés / réels de chaque côté, retard, terminal, porte,
  enregistrement, tapis à bagages, piste, avion, distance, position en vol) ;
- par aéroport, date et heure : les arrivées ou les départs de l'aéroport
  autour de cette heure, chaque vol menant à son suivi détaillé.

AeroDataBox d'abord (app/aerodatabox.py), AirLabs en secours (app/flights.py)
quand AeroDataBox ne trouve rien ou ne répond pas — le même ordre que les
recherches du formulaire d'ordre de mission. Les réponses sont gardées deux
minutes : un statut de vol change vite.

Chaque vol porte les deux liens de la page : sa fiche sur Paris Aéroport
(Roissy et Orly seulement) et sur Flightradar24.
"""
import hashlib
import hmac
import re
from datetime import datetime, timedelta, timezone

from app import aerodatabox, flights
from app.aerodatabox import AeroDataBoxError
from app.flights import FlightLookupError
from app.utils import (FLIGHT_ARRIVAL, FLIGHT_DEPARTURE, _fold, _of_city, fmt_time, normalize_time, now_paris,
                       parse_iso_date)

TRACKING_TTL = 2 * 60

# Créneau d'un tableau d'aéroport, autour de l'heure demandée : une heure
# avant, trois heures après (quatre heures de vols ; AeroDataBox en accepte
# douze au plus par appel).
BOARD_BEFORE = timedelta(hours=1)
BOARD_AFTER = timedelta(hours=3)

ARRIVALS, DEPARTURES = "arrivees", "departs"

# Statuts, et le ton de leur pastille : ok (posé), info (en vol), warn
# (retard), bad (annulé, dérouté), neutral (le reste).
_ADB_STATUS = {
    "Unknown": ("Statut inconnu", "neutral"),
    "Expected": ("Prévu", "neutral"),
    "Scheduled": ("Programmé", "neutral"),
    "CheckIn": ("Enregistrement", "neutral"),
    "Boarding": ("Embarquement", "info"),
    "GateClosed": ("Porte fermée", "info"),
    "Departed": ("Parti", "info"),
    "EnRoute": ("En vol", "info"),
    "Approaching": ("En approche", "info"),
    "Delayed": ("Retardé", "warn"),
    "Arrived": ("Arrivé", "ok"),
    "Canceled": ("Annulé", "bad"),
    "Cancelled": ("Annulé", "bad"),
    "CanceledUncertain": ("Annulation possible", "bad"),
    "Diverted": ("Dérouté", "bad"),
}
_AIRLABS_STATUS = {
    "scheduled": ("Programmé", "neutral"),
    "active": ("En vol", "info"),
    "en-route": ("En vol", "info"),
    "landed": ("Atterri", "ok"),
    "cancelled": ("Annulé", "bad"),
    "canceled": ("Annulé", "bad"),
    "diverted": ("Dérouté", "bad"),
    "incident": ("Incident", "bad"),
}

# Noms usuels des aéroports de Paris, pour la recherche par aéroport.
_PARIS_NAMES = (("charles de gaulle", "CDG"), ("roissy", "CDG"), ("orly", "ORY"),
                ("beauvais", "BVA"), ("bourget", "LBG"))

_STAMP = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})")


# ---------------------------------------------------------------- outils
def _parse_stamp(text):
    """« 2026-12-23 14:05+01:00 » -> datetime(2026, 12, 23, 14, 5) (sans
    fuseau : l'heure telle qu'écrite). None si illisible."""
    match = _STAMP.search(str(text or ""))
    if not match:
        return None
    return datetime.strptime(f"{match.group(1)} {match.group(2)}:{match.group(3)}", "%Y-%m-%d %H:%M")


def _hm(text):
    stamp = _parse_stamp(text)
    return stamp.strftime("%H:%M") if stamp else None


def _date(text):
    stamp = _parse_stamp(text)
    return stamp.date().isoformat() if stamp else None


def _minutes_between(first, second):
    a, b = _parse_stamp(first), _parse_stamp(second)
    if not a or not b:
        return None
    return round((b - a).total_seconds() / 60)


def _utc_now():
    """Instant présent en UTC, sans fuseau (comme les heures lues)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _duration_text(minutes):
    if not minutes or minutes <= 0:
        return ""
    hours, rest = divmod(int(minutes), 60)
    return f"{hours}h{rest:02d}" if hours else f"{rest} min"


def _paris_time_from_utc(utc_dt):
    """Heure de Paris (« 18/12 à 14h07 ») d'un instant UTC."""
    if not utc_dt:
        return ""
    from app.ical_service import paris_utc_offset_hours
    local = utc_dt + timedelta(hours=paris_utc_offset_hours(utc_dt.date()))
    return local.strftime("%d/%m à %Hh%M")


def _status(code, table):
    label, tone = table.get(code or "", (code or "", "neutral"))
    return label, tone


def _french_city(side):
    """Nom de la ville en français, d'après AirLabs (gardé un jour), quand sa
    clé est là ; sinon celui de la source."""
    if flights.AIRLABS_API_KEY and side.get("airport"):
        place = flights._airport(side["airport"])
        if place["city"]:
            side["city"] = place["city"]
    return side


def flightradar24_url(number):
    """Fiche du vol sur Flightradar24 (« …/data/flights/vy8066 »), '' sans
    numéro lisible."""
    parts = flights.split_flight_number(number)
    if not parts:
        return ""
    return f"https://www.flightradar24.com/data/flights/{(parts[0] + parts[1]).lower()}"


def _links(flight):
    """Les deux boutons du résultat. Paris Aéroport ne suit que Roissy et
    Orly : pour un autre vol, son lien manque et la raison est donnée."""
    dep, arr = flight["departure"], flight["arrival"]
    paris_url, reason = "", ""
    if arr["airport"] in flights.PARIS_AEROPORT_AIRPORTS:
        paris_url = flights.paris_aeroport_flight_url(flight["number"], arr["date"] or dep["date"], FLIGHT_ARRIVAL,
                                                      f"{dep['airport']}-{arr['airport']}", arr["airport"])
    elif dep["airport"] in flights.PARIS_AEROPORT_AIRPORTS:
        paris_url = flights.paris_aeroport_flight_url(flight["number"], dep["date"] or arr["date"], FLIGHT_DEPARTURE,
                                                      f"{dep['airport']}-{arr['airport']}", dep["airport"])
    else:
        reason = "Paris Aéroport ne suit que les vols de Roissy et d'Orly."
    live = flightradar24_live_url(flight.get("position"))
    return {"paris_aeroport": paris_url, "paris_aeroport_reason": reason,
            "flightradar24": live or flightradar24_url(flight["number"]),
            "flightradar24_live": bool(live),
            # Bouton : adresse signée qui décide au clic (voir plus bas).
            "flightradar24_params": flightradar24_click_params(flight["number"], dep["date"] or arr["date"])}


# --------------------------- bouton Flightradar24 : choix au moment du clic
# Le bouton (email, page Suivi de vol, fiche mission) mène à une adresse de
# l'application qui, au clic, regarde où en est le vol : en l'air, la carte
# en direct centrée sur l'avion ; sinon, la fiche du vol sur Flightradar24.
# Un email part des heures avant le vol : il ne peut pas en décider lui-même.
# L'adresse s'ouvre sans être connecté (le chauffeur lit l'email sur son
# téléphone) : elle est signée, seuls les liens produits ici fonctionnent —
# personne ne peut s'en servir pour consommer le quota des API de vols.

def _fr24_signature(code, date_iso):
    from app.config import SECRET_KEY
    message = f"fr24|{code}|{date_iso}".encode("utf-8")
    return hmac.new(SECRET_KEY.encode("utf-8"), message, hashlib.sha256).hexdigest()[:16]


def flightradar24_click_params(number, date_iso):
    """Paramètres de l'adresse signée du bouton Flightradar24 (route
    tracking.flightradar24), None sans numéro ou date lisible."""
    parts = flights.split_flight_number(number)
    day = parse_iso_date(str(date_iso or ""))
    if not parts or not day:
        return None
    code = parts[0] + parts[1]
    return {"code": code, "date": day.isoformat(), "sig": _fr24_signature(code, day.isoformat())}


def flightradar24_signature_ok(code, date_iso, signature):
    return hmac.compare_digest(_fr24_signature(code, date_iso), signature or "")


def flight_may_be_live(date_iso):
    """Le vol est de la veille, du jour ou du lendemain."""
    day = parse_iso_date(str(date_iso or ""))
    return bool(day and abs((day - now_paris().date()).days) <= 1)


def flightradar24_destination(code, date_iso):
    """Où mène le bouton au moment du clic : la carte en direct si le vol
    est en l'air et que sa position est connue, sinon sa fiche. Les sources
    ne sont interrogées que le jour du vol (ou la veille / le lendemain,
    pour un vol de nuit) : avant, il n'y a rien à voir en direct."""
    fallback = flightradar24_url(code)
    day = parse_iso_date(date_iso)
    if not flight_may_be_live(date_iso):
        return fallback
    if aerodatabox.enabled():
        try:
            for raw in aerodatabox.raw_flights_by_number(code, day.isoformat()):
                if (raw.get("status") or "") in ("Departed", "EnRoute", "Approaching"):
                    live = flightradar24_live_url(raw.get("location"))
                    if live:
                        return live
        except AeroDataBoxError:
            pass
    if flights.AIRLABS_API_KEY:
        try:
            parts = flights.split_flight_number(code)
            query = ({"flight_icao": code} if parts and len(parts[0]) == 3 and parts[0].isalpha()
                     else {"flight_iata": code})
            row = flights._call("flight", ttl=TRACKING_TTL, **query)
            if isinstance(row, dict) and str(row.get("status") or "") in ("active", "en-route"):
                live = flightradar24_live_url({"lat": row.get("lat"), "lon": row.get("lng")})
                if live:
                    return live
        except FlightLookupError:
            pass
    return fallback


def flightradar24_live_url(position):
    """Carte en direct de Flightradar24 centrée sur l'avion
    (« …/48.85,2.35/9 »), d'après sa position du moment ; '' sans position.
    Flightradar24 n'ouvre un vol en direct que par son identifiant interne,
    qu'aucune de nos sources ne donne : l'avion est au centre de la carte,
    un toucher dessus suffit à le suivre."""
    lat, lon = (position or {}).get("lat"), (position or {}).get("lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return ""
    return f"https://www.flightradar24.com/{lat:.3f},{lon:.3f}/9"


def _empty_side(iata=""):
    return {"airport": iata or "", "icao": "", "name": "", "city": "", "country": "",
            "date": None, "scheduled": None, "revised": None, "revised_label": "", "actual": None,
            "delay": None, "terminal": "", "gate": "", "check_in": "", "baggage": "", "runway": ""}


def _set_best(side):
    """Heure à afficher en grand pour un côté du vol, et ce qu'elle est :
    réelle (piste), révisée ou estimée, à défaut prévue."""
    side["best"] = side["actual"] or side["revised"] or side["scheduled"]
    side["best_label"] = ("réel" if side["actual"]
                          else (side.get("revised_label") or "estimé").lower() if side["revised"]
                          else "prévu")
    side["late"] = bool(side["delay"] and side["delay"] >= 15)
    return side


def _finish(flight):
    """Ce qui se déduit du reste : heure à afficher en grand, durée,
    progression d'un vol en l'air, liens."""
    for side in (flight["departure"], flight["arrival"]):
        _set_best(side)
    flight["links"] = _links(flight)
    return flight


# ------------------------------------------------- AeroDataBox -> détail
def _adb_time(movement, kind):
    """(heure locale, heure UTC) d'un passage : « scheduled », « revised »,
    « predicted » ou « runway », sous l'une ou l'autre écriture de l'API."""
    value = movement.get(f"{kind}Time")
    if isinstance(value, dict):
        return value.get("local"), value.get("utc")
    if isinstance(value, str):
        return value, None
    return movement.get(f"{kind}TimeLocal"), movement.get(f"{kind}TimeUtc")


def _adb_side(movement):
    movement = movement if isinstance(movement, dict) else {}
    airport = movement.get("airport") or {}
    side = _empty_side(airport.get("iata") or airport.get("icao") or "")
    scheduled, scheduled_utc = _adb_time(movement, "scheduled")
    revised, revised_utc = _adb_time(movement, "revised")
    predicted, predicted_utc = _adb_time(movement, "predicted")
    runway, runway_utc = _adb_time(movement, "runway")
    side.update({
        "icao": airport.get("icao") or "",
        "name": airport.get("name") or airport.get("shortName") or "",
        "city": airport.get("municipalityName") or "",
        "country": (airport.get("countryCode") or "").upper(),
        "date": _date(scheduled),
        "scheduled": _hm(scheduled),
        # Heure annoncée par la compagnie ou l'aéroport, à défaut l'estimation
        # d'AeroDataBox.
        "revised": _hm(revised) or _hm(predicted),
        "revised_label": "Révisé" if _hm(revised) else ("Estimé" if _hm(predicted) else ""),
        "actual": _hm(runway),
        "terminal": movement.get("terminal") or "",
        "gate": movement.get("gate") or "",
        "check_in": movement.get("checkInDesk") or "",
        "baggage": movement.get("baggageBelt") or "",
        "runway": movement.get("runway") or "",
    })
    best_utc = runway_utc or revised_utc or predicted_utc
    side["delay"] = (_minutes_between(scheduled_utc, best_utc) if scheduled_utc and best_utc
                     else _minutes_between(scheduled, runway or revised or predicted))
    side["_utc"] = scheduled_utc
    side["_best_utc"] = best_utc
    return side


def _adb_detail(raw):
    status_code = raw.get("status") or ""
    label, tone = _status(status_code, _ADB_STATUS)
    dep, arr = _adb_side(raw.get("departure")), _adb_side(raw.get("arrival"))
    aircraft = raw.get("aircraft") if isinstance(raw.get("aircraft"), dict) else {}
    distance = (raw.get("greatCircleDistance") or {}).get("km") if isinstance(raw.get("greatCircleDistance"), dict) else None
    flight = {
        "number": re.sub(r"\s+", " ", str(raw.get("number") or "")).strip(),
        "airline": (raw.get("airline") or {}).get("name") or "",
        "callsign": raw.get("callSign") or "",
        "status": label, "tone": tone, "canceled": status_code in aerodatabox.CANCELED,
        "departure": dep, "arrival": arr,
        "aircraft": aircraft.get("model") or "",
        "registration": aircraft.get("reg") or "",
        "distance_km": round(distance) if isinstance(distance, (int, float)) else None,
        "duration": _duration_text(_minutes_between(dep.pop("_utc"), arr.pop("_utc"))),
        "codeshare": "Vol vendu sous ce numéro, opéré par une autre compagnie"
                     if raw.get("codeshareStatus") == "IsCodeshared" else "",
        "updated": _paris_time_from_utc(_parse_stamp(raw.get("lastUpdatedUtc"))),
        "position": None, "progress": None, "days": [], "note": "", "source": "AeroDataBox",
    }
    location = raw.get("location") if isinstance(raw.get("location"), dict) else None
    if location:
        altitude = (location.get("altitude") or {}).get("meter")
        speed = (location.get("groundSpeed") or {}).get("kmPerHour")
        flight["position"] = {
            "altitude_m": round(altitude) if isinstance(altitude, (int, float)) else None,
            "speed_kmh": round(speed) if isinstance(speed, (int, float)) else None,
            "lat": location.get("lat"), "lon": location.get("lon"),
        }
    # Avancement d'un vol en l'air : part du temps écoulé entre le départ
    # réel (ou prévu) et l'arrivée attendue.
    start, end = dep.pop("_best_utc") or None, arr.pop("_best_utc") or None
    if status_code in ("Departed", "EnRoute", "Approaching") and start and end:
        total = _minutes_between(start, end)
        done = _minutes_between(start, _utc_now().strftime("%Y-%m-%d %H:%M"))
        if total and done is not None:
            flight["progress"] = max(3, min(97, round(100 * done / total)))
    _french_city(dep)
    _french_city(arr)
    return _finish(flight)


# ----------------------------------------------------- AirLabs -> détail
def _airlabs_side(row, prefix):
    iata = row.get(f"{prefix}_iata") or ""
    side = _empty_side(iata)
    scheduled, estimated, actual = row.get(f"{prefix}_time"), row.get(f"{prefix}_estimated"), row.get(f"{prefix}_actual")
    delay = row.get(f"{prefix}_delayed")
    terminals = row.get(f"{prefix}_terminals")
    side.update({
        "icao": row.get(f"{prefix}_icao") or "",
        "name": row.get(f"{prefix}_name") or "",
        "city": row.get(f"{prefix}_city") or "",
        "country": (row.get(f"{prefix}_country") or "").upper(),
        "date": _date(scheduled),
        # Base des vols réguliers : « 14:20 » sans date.
        "scheduled": _hm(scheduled) or normalize_time(str(scheduled or "")[:5]) or None,
        "revised": _hm(estimated),
        "revised_label": "Estimé" if _hm(estimated) else "",
        "actual": _hm(actual),
        "terminal": row.get(f"{prefix}_terminal") or (terminals[0] if isinstance(terminals, list) and terminals else ""),
        "gate": row.get(f"{prefix}_gate") or "",
        "baggage": row.get(f"{prefix}_baggage") or "" if prefix == "arr" else "",
        "delay": int(delay) if isinstance(delay, (int, float)) else _minutes_between(scheduled, actual or estimated),
    })
    if not side["city"] or not side["name"]:
        place = flights._airport(iata)
        side["city"] = side["city"] or place["city"]
        side["name"] = side["name"] or place["name"]
    return side


def _airlabs_detail(row):
    status_code = str(row.get("status") or "")
    label, tone = _status(status_code, _AIRLABS_STATUS)
    dep, arr = _airlabs_side(row, "dep"), _airlabs_side(row, "arr")
    updated = row.get("updated")
    flight = {
        "number": flights._spaced(row.get("flight_iata") or row.get("flight_icao") or ""),
        "airline": row.get("airline_name") or "",
        "callsign": "",
        "status": label, "tone": tone, "canceled": status_code in ("cancelled", "canceled"),
        "departure": dep, "arrival": arr,
        "aircraft": row.get("model") or row.get("aircraft_icao") or "",
        "registration": row.get("reg_number") or "",
        "distance_km": None,
        "duration": _duration_text(row.get("duration")),
        "codeshare": (f"Vol opéré sous le numéro {flights._spaced(row['cs_flight_iata'])}"
                      if row.get("cs_flight_iata") else ""),
        "updated": _paris_time_from_utc(datetime.fromtimestamp(updated, timezone.utc).replace(tzinfo=None))
                   if isinstance(updated, (int, float)) else "",
        "position": None,
        "progress": row.get("percent") if status_code in ("active", "en-route") else None,
        "days": [d for d in (row.get("days") or []) if d in flights.WEEKDAYS],
        "note": "", "source": "AirLabs",
    }
    if status_code in ("active", "en-route") and (row.get("alt") or row.get("speed") or row.get("lat")):
        flight["position"] = {"altitude_m": row.get("alt"), "speed_kmh": row.get("speed"),
                              "lat": row.get("lat"), "lon": row.get("lng")}
    _french_city(dep)
    _french_city(arr)
    return _finish(flight)


# -------------------------------------------------- recherche par numéro
def _require_sources():
    if not flights.flight_lookup_enabled():
        raise FlightLookupError(
            "Suivi de vol non configuré : renseignez AERODATABOX_API_KEY (première source) et "
            "AIRLABS_API_KEY (secours) dans les réglages du serveur.", 503)


def track_flight(number_text, date_text):
    """Le vol `number_text` à la date `date_text` (aujourd'hui par défaut) :
    {"number", "date", "flights": [un détail par tronçon], "source", "note"}.
    Lève FlightLookupError (message prêt à afficher, code HTTP)."""
    _require_sources()
    parts = flights.split_flight_number(number_text)
    if not parts:
        raise FlightLookupError("Numéro de vol illisible : attendu, par exemple, AF 1234.", 400)
    day = parse_iso_date(date_text) or now_paris().date()
    code = parts[0] + parts[1]
    number = flights._spaced(code)
    failures = []

    if aerodatabox.enabled():
        try:
            found = [_adb_detail(raw) for raw in aerodatabox.raw_flights_by_number(code, day.isoformat())]
            found = [f for f in found if f["departure"]["scheduled"] or f["arrival"]["scheduled"]]
            if found:
                return {"number": number, "date": day.isoformat(), "flights": found,
                        "source": "AeroDataBox", "note": ""}
            failures.append(("AeroDataBox", FlightLookupError(
                f"AeroDataBox ne connaît pas le vol {number} le {day.strftime('%d/%m/%Y')}.", 404)))
        except AeroDataBoxError as e:
            failures.append(("AeroDataBox", FlightLookupError(str(e), e.status)))

    if flights.AIRLABS_API_KEY:
        try:
            result = _airlabs_track(parts, code, number, day)
            if result:
                why = " ".join(str(e) for _, e in failures)
                if why:
                    result["note"] = " ".join(filter(None, [why, "Trouvé par AirLabs.", result["note"]]))
                return result
            failures.append(("AirLabs", FlightLookupError(f"AirLabs ne connaît pas le vol {number}.", 404)))
        except FlightLookupError as e:
            failures.append(("AirLabs", e))

    raise flights._combined_error(failures, f"Aucune source ne connaît le vol {number} le "
                                            f"{day.strftime('%d/%m/%Y')} : vérifiez le numéro et la date.")


def _airlabs_track(parts, code, number, day):
    """AirLabs : le vol en cours, tout juste posé ou prévu dans les
    prochaines heures (/flight), à défaut son horaire habituel (base des vols
    réguliers). None s'il ne le connaît pas."""
    query = {"flight_icao": code} if len(parts[0]) == 3 and parts[0].isalpha() else {"flight_iata": code}
    row = flights._call("flight", ttl=TRACKING_TTL, **query)
    if isinstance(row, dict) and (row.get("dep_iata") or row.get("arr_iata")):
        flight = _airlabs_detail(row)
        note = ""
        when = flight["departure"]["date"] or flight["arrival"]["date"]
        if when and when != day.isoformat():
            note = (f"AirLabs ne suit en direct que les vols des prochaines heures : voici celui du "
                    f"{flights._fr_date(when)}.")
        return {"number": number, "date": day.isoformat(), "flights": [flight], "source": "AirLabs", "note": note}

    rows = flights._call("routes", **flights._routes_query(query)) or []
    legs = [r for r in rows if isinstance(r, dict) and r.get("dep_iata") and r.get("arr_iata")] \
        if isinstance(rows, list) else []
    if not legs:
        return None
    legs.sort(key=lambda r: not flights._flies_on(r, day))
    flight = _airlabs_detail(legs[0])
    flight["status"], flight["tone"] = "Horaire habituel", "neutral"
    days = flights._days_text(flight["days"]) if flight["days"] else ""
    note = ("Pas de suivi en direct pour ce vol : horaire habituel d'après la base des vols réguliers"
            + (f" (jours de vol : {days})" if days else "") + ".")
    if not flights._flies_on(legs[0], day):
        note += f" Attention : il ne vole pas d'habitude le {flights.WEEKDAY_NAMES[flights.WEEKDAYS[day.weekday()]]}."
    return {"number": number, "date": day.isoformat(), "flights": [flight], "source": "AirLabs", "note": note}


# ------------------------------------------------- recherche par aéroport
def resolve_airport(text):
    """Code IATA d'un aéroport saisi par son code (« CDG »), un nom usuel
    parisien (« Orly ») ou une ville (« Marrakech », via AirLabs)."""
    text = " ".join((text or "").split())
    if not text:
        raise FlightLookupError("Indiquez l'aéroport : son code à 3 lettres (ex. CDG) ou sa ville.", 400)
    if re.fullmatch(r"[A-Za-z]{3}", text):
        return text.upper()
    folded = _fold(text)
    for name, code in _PARIS_NAMES:
        if name in folded:
            return code
    if flights.AIRLABS_API_KEY:
        codes = flights._city_airports(text)
        if codes:
            return codes[0]
    raise FlightLookupError(f"Aéroport « {text} » introuvable : saisissez son code à 3 lettres (ex. RAK).", 404)


def _board_row(flight, arriving):
    """Une ligne du tableau d'un aéroport : le passage à cet aéroport (heure,
    terminal, porte…) et l'aéroport d'en face."""
    here = flight["arrival"] if arriving else flight["departure"]
    there = flight["departure"] if arriving else flight["arrival"]
    return {
        "number": flight["number"], "airline": flight["airline"], "status": flight["status"],
        "tone": flight["tone"], "canceled": flight["canceled"], "source": flight["source"],
        "date": here["date"], "time": here["scheduled"], "revised": here["revised"],
        "actual": here["actual"], "delay": here["delay"], "late": here["late"],
        "best_label": here["best_label"],
        "terminal": here["terminal"], "gate": here["gate"],
        "extra": here["baggage"] if arriving else here["check_in"],
        "other": {"airport": there["airport"], "city": there["city"], "name": there["name"]},
        "here": {"airport": here["airport"], "city": here["city"], "name": here["name"]},
    }


def _other_airport_filter(text):
    """De quoi reconnaître l'aéroport d'en face saisi (« Marrakech »,
    « RAK »…) : ses codes IATA (AirLabs, gardés un jour) et le texte sans
    accents, comparé aux noms de ville et d'aéroport des vols. None si rien
    n'est saisi : le tableau montre alors tous les vols."""
    text = " ".join((text or "").split())
    if not text:
        return None
    codes = set()
    if re.fullmatch(r"[A-Za-z]{3}", text):
        codes.add(text.upper())
    folded = _fold(text)
    codes.update(code for name, code in _PARIS_NAMES if name in folded)
    if flights.AIRLABS_API_KEY and not codes:
        try:
            codes.update(flights._city_airports(text))
        except FlightLookupError:
            pass
    return {"text": text, "codes": codes, "folded": folded}


def _matches_other(row, wanted):
    other = row["other"]
    return (other["airport"] in wanted["codes"]
            or (len(wanted["folded"]) >= 3
                and (wanted["folded"] in _fold(other["city"]) or wanted["folded"] in _fold(other["name"]))))


def airport_board(airport_text, date_text, time_text, direction=ARRIVALS, other_text=""):
    """Arrivées (ou départs) d'un aéroport de BOARD_BEFORE avant à
    BOARD_AFTER après l'heure donnée (l'heure en cours par défaut), venant
    de (ou allant à) `other_text` s'il est donné, tous sinon :
    {"airport", "direction", "other", "date", "start", "end", "earlier",
    "later", "flights", "source", "note"}."""
    _require_sources()
    iata = resolve_airport(airport_text)
    wanted_other = _other_airport_filter(other_text)
    now = now_paris()
    day = parse_iso_date(date_text) or now.date()
    wanted = flights._parse_time(time_text) or (f"{now.hour:02d}:00" if day == now.date() else "08:00")
    center = datetime.strptime(f"{day.isoformat()} {wanted}", "%Y-%m-%d %H:%M")
    start, end = center - BOARD_BEFORE, center + BOARD_AFTER
    arriving = direction != DEPARTURES
    failures, rows, source, note = [], [], "", ""

    if aerodatabox.enabled():
        try:
            data = aerodatabox.raw_airport_flights(iata, start, end, "Arrival" if arriving else "Departure")
            # Villes telles qu'AeroDataBox les donne (en anglais) : les
            # traduire une à une coûterait un appel AirLabs par aéroport.
            details = []
            for raw in data["arrivals" if arriving else "departures"]:
                label, tone = _status(raw.get("status") or "", _ADB_STATUS)
                dep, arr = _adb_side(raw.get("departure")), _adb_side(raw.get("arrival"))
                for side in (dep, arr):
                    side.pop("_utc", None)
                    side.pop("_best_utc", None)
                flight = {"number": re.sub(r"\s+", " ", str(raw.get("number") or "")).strip(),
                          "airline": (raw.get("airline") or {}).get("name") or "",
                          "status": label, "tone": tone,
                          "canceled": (raw.get("status") or "") in aerodatabox.CANCELED,
                          "departure": dep, "arrival": arr, "source": "AeroDataBox"}
                for side in (dep, arr):
                    _set_best(side)
                details.append(flight)
            rows = [_board_row(f, arriving) for f in details]
            source = "AeroDataBox"
        except AeroDataBoxError as e:
            failures.append(("AeroDataBox", FlightLookupError(str(e), e.status)))

    if not rows and flights.AIRLABS_API_KEY:
        try:
            found = flights._call("schedules", ttl=TRACKING_TTL,
                                  **({"arr_iata": iata} if arriving else {"dep_iata": iata})) or []
            prefix = "arr" if arriving else "dep"
            for row in found if isinstance(found, list) else []:
                stamp = _parse_stamp(row.get(f"{prefix}_time")) if isinstance(row, dict) else None
                if stamp and start <= stamp <= end:
                    rows.append(_board_row(_airlabs_board_flight(row), arriving))
            if rows:
                source = "AirLabs"
                note = "AirLabs ne donne que les vols des dix prochaines heures environ."
        except FlightLookupError as e:
            failures.append(("AirLabs", e))

    if not rows and failures and len(failures) == int(aerodatabox.enabled()) + int(bool(flights.AIRLABS_API_KEY)):
        raise flights._combined_error(failures, "Aucun vol trouvé pour cet aéroport sur ce créneau.")
    if failures and rows:
        note = " ".join(filter(None, [" ".join(str(e) for _, e in failures), note]))

    rows.sort(key=lambda r: (r["date"] or "", r["time"] or ""))
    place = next((r["here"] for r in rows if r["here"]["name"] or r["here"]["city"]), None)
    if wanted_other:
        rows = [r for r in rows if _matches_other(r, wanted_other)]
    if not place and flights.AIRLABS_API_KEY:
        try:
            place = flights._airport(iata)
        except FlightLookupError:
            place = None
    earlier, later = center - (BOARD_BEFORE + BOARD_AFTER), center + (BOARD_BEFORE + BOARD_AFTER)
    return {
        "airport": {"iata": iata, "name": (place or {}).get("name") or "", "city": (place or {}).get("city") or ""},
        "direction": ARRIVALS if arriving else DEPARTURES,
        "other": wanted_other["text"] if wanted_other else "",
        # « en provenance d'Exempleville », « à destination de Paris ».
        "other_label": _of_city("en provenance de" if arriving else "à destination de", wanted_other["text"])
                       if wanted_other else "",
        "date": day.isoformat(), "time": wanted,
        "start": fmt_time(start.strftime("%H:%M")), "end": fmt_time(end.strftime("%H:%M")),
        "start_date": start.date().isoformat(), "end_date": end.date().isoformat(),
        "earlier": {"date": earlier.date().isoformat(), "time": earlier.strftime("%H:%M")},
        "later": {"date": later.date().isoformat(), "time": later.strftime("%H:%M")},
        "flights": rows, "source": source, "note": note,
    }


def _airlabs_board_flight(row):
    """Vol d'un tableau AirLabs (/schedules), sans appel de plus : codes des
    aéroports seulement, pas de nom de ville."""
    status_code = str(row.get("status") or "")
    label, tone = _status(status_code, _AIRLABS_STATUS)
    sides = {}
    for prefix in ("dep", "arr"):
        side = _empty_side(row.get(f"{prefix}_iata") or "")
        scheduled = row.get(f"{prefix}_time")
        estimated, actual = row.get(f"{prefix}_estimated"), row.get(f"{prefix}_actual")
        delay = row.get(f"{prefix}_delayed")
        side.update({"date": _date(scheduled), "scheduled": _hm(scheduled), "revised": _hm(estimated),
                     "actual": _hm(actual), "terminal": row.get(f"{prefix}_terminal") or "",
                     "gate": row.get(f"{prefix}_gate") or "",
                     "baggage": (row.get("arr_baggage") or "") if prefix == "arr" else "",
                     "delay": int(delay) if isinstance(delay, (int, float)) else None})
        side["revised_label"] = "Estimé" if side["revised"] else ""
        _set_best(side)
        sides[prefix] = side
    return {"number": flights._spaced(row.get("flight_iata") or row.get("flight_icao") or ""),
            "airline": "", "status": label, "tone": tone,
            "canceled": status_code in ("cancelled", "canceled"),
            "departure": sides["dep"], "arrival": sides["arr"], "source": "AirLabs"}
