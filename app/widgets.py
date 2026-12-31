"""
Missions des widgets de l'écran d'accueil (appli Android : dépôt planning-kent-android ;
iPhone : app/templates/widgets/iphone.js, dans l'appli Scriptable).

Un widget reçoit d'un coup ce qu'il lui faut pour se redessiner seul, sans
réseau : les missions du mois précédent au mois suivant, déjà mises en forme.
Un administrateur les reçoit toutes, avec ce qui reste à vérifier dans les
prochains jours ; un chauffeur, les siennes seulement.

Aucune source de vols n'est interrogée ici : un téléphone relit ces données
toutes les heures, le quota y passerait.
"""
from datetime import date, timedelta

from flask import url_for

from app import repo
from app.auth import is_pickup_plan_account
from app.flight_tracking import flightradar24_click_params
from app.flights import paris_aeroport_flight_url
from app.routes.planning import build_event
from app.utils import chronological_stops, driver_color, now_paris, stop_place_label

# Détail d'une mission proche : lieu de prise en charge, liens de son vol,
# points à vérifier.
DETAIL_DAYS = 8
CHECK_DAYS = 7
# L'ordre de mission part en général la veille : plus tôt, ce n'est pas un oubli.
SENT_DAYS = 2


def _period(today):
    """Semaines entières, du mois précédent au mois suivant."""
    first = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    after = (today.replace(day=1) + timedelta(days=63)).replace(day=1)
    last = after - timedelta(days=1)
    return first - timedelta(days=first.weekday()), last + timedelta(days=6 - last.weekday())


def widget_data(driver):
    """Le contenu de /appli/widgets.json pour ce compte."""
    admin = bool(driver.get("is_admin"))
    today = now_paris().date()
    first, last = _period(today)
    data = {
        "version": 1,
        "account": {"id": driver["id"], "name": f"{driver['first_name']} {driver['last_name']}".strip(),
                    "admin": admin, "planning": not is_pickup_plan_account(driver)},
        "from": first.isoformat(), "to": last.isoformat(),
        "drivers": [], "missions": [], "alerts": [],
    }
    if not data["account"]["planning"]:
        return data

    drivers = repo.list_drivers()
    drivers_by_id = {d["id"]: d for d in drivers}
    missions = repo.list_missions(driver_id=None if admin else driver["id"], ascending=True,
                                  date_from=first.isoformat(), date_to=last.isoformat())
    repo.attach_legs(missions)
    # La veille aussi : une mission de nuit n'est pas finie.
    near = {m["id"] for m in missions
            if today - timedelta(days=1) <= date.fromisoformat(m["mission_date"]) <= today + timedelta(days=DETAIL_DAYS)}
    repo.attach_stops([m for m in missions if m["id"] in near], places=True)
    repo.attach_stops([m for m in missions if m["id"] not in near])
    data["missions"] = [_mission(m, drivers_by_id, admin, today, m["id"] in near) for m in missions]
    if admin:
        shown = {m["driver_id"] for m in missions}
        data["drivers"] = [{"id": d["id"], "name": f"{d['last_name']} {d['first_name']}".strip(), "color": driver_color(d)}
                           for d in drivers if d["id"] in shown or d.get("active")]
        data["alerts"] = _alerts()
    return data


def _mission(mission, drivers_by_id, admin, today, near):
    """Une mission, comme sur le planning. Les champs vides sont omis."""
    event = build_event(mission, drivers_by_id)
    item = {
        "id": mission["id"],
        "name": event["title"],
        "draft": mission["status"] == "brouillon",
        "driver_id": mission["driver_id"],
        "driver": event["driver_name"],
        "surname": (drivers_by_id.get(mission["driver_id"]) or {}).get("last_name"),
        "color": event["color"],
        "date": mission["mission_date"],
        "start": event.get("start_time"),
        "end": event.get("end_time"),
        "night": event.get("crosses_midnight"),   # se termine le lendemain
        "vehicle": event["vehicle"],
        "stops": event["pickup_dropoff"],
        "url": event["url"],
    }
    if near:
        item["place"] = _pickup_place(mission)
        if admin:
            item["check"] = _to_check(mission, event, today)
    if event["flight"]:
        item["flight"] = _flight(mission, event, near)
    return {key: value for key, value in item.items() if value not in (None, "", [], False)}


def _pickup_place(mission):
    """Où commence la mission : la première prise en charge, à défaut le
    premier arrêt."""
    stops = chronological_stops(mission.get("stops"))
    first = next((s for s in stops if s.get("stop_type") == "prise_en_charge"), stops[0] if stops else None)
    return stop_place_label(first) if first else ""


def _flight(mission, event, near):
    flight = {"number": event["flight"], "icon": event["flight_icon"], "time": mission.get("flight_time"),
              "city": mission.get("flight_city"),
              "url": url_for("tracking.index", mode="vol", numero=event["flight"].replace(" ", ""),
                             date=mission["mission_date"])}
    if near:
        fr24 = flightradar24_click_params(event["flight"], mission["mission_date"])
        flight["fr24"] = url_for("tracking.flightradar24", **fr24) if fr24 else None
        direction = repo.mission_flight_direction(mission)
        flight["adp"] = paris_aeroport_flight_url(event["flight"], mission["mission_date"], direction=direction,
                                                  route=mission.get("flight_route"),
                                                  airport=repo.mission_airport(mission, direction))
    return {key: value for key, value in flight.items() if value}


def _to_check(mission, event, today):
    """Ce qui manque à une mission des prochains jours."""
    days = (date.fromisoformat(mission["mission_date"]) - today).days
    if not 0 <= days <= CHECK_DAYS:
        return []
    missing = []
    if mission["status"] == "brouillon":
        missing.append("Brouillon")
    if not event["vehicle"]:
        missing.append("Sans véhicule")
    if event["all_day"]:
        missing.append("Sans horaire")
    if days <= SENT_DAYS and not mission.get("sent_driver_at") and mission["status"] not in ("brouillon", "envoyé"):
        missing.append("Pas envoyée au chauffeur")
    return missing


def _alerts():
    from app.routes.vehicles import ct_alert_deadline
    count = repo.count_vehicles_ct_due(ct_alert_deadline())
    if not count:
        return []
    return [{"text": f"{count} contrôle{'s' if count > 1 else ''} technique{'s' if count > 1 else ''} à faire",
             "url": url_for("vehicles.list_vehicles_view")}]
