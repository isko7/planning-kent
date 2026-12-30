"""
Écran Planning (quatre vues des missions : le mois, la semaine de deux
façons, l'agenda) + flux iCalendar public pour l'abonnement depuis
Calendrier iPhone / Google Agenda (voir app/ical_service.py).
"""
import secrets
from calendar import Calendar
from datetime import date, timedelta

from flask import Blueprint, abort, redirect, render_template, request, url_for, Response

from app import repo
from app.auth import current_user, is_admin
from app.config import CALENDAR_FEED_TOKEN
from app.ical_service import build_ics, local_to_utc
from app.utils import (FLIGHT_DIRECTION_ICONS, MONTHS_FR, driver_color, flight_direction_from_name,
                       flight_summary, fmt_hours_minutes, fmt_time, legs_time_summary, now_paris,
                       pickup_dropoff_label, pickup_dropoff_times, service_time_range)

bp = Blueprint("planning", __name__, url_prefix="/planning")

# Fenêtre du flux .ics : assez large pour qu'un abonnement affiche les
# missions passées récentes et les mois à venir, assez bornée pour rester
# rapide à générer et à parser côté client.
FEED_PAST_DAYS = 14
FEED_FUTURE_DAYS = 180


def _draft_mark(mission):
    """« * » signale un brouillon, dans toutes les vues du planning."""
    return " *" if mission["status"] == "brouillon" else ""


def _build_event(mission, drivers_by_id):
    legs = mission.get("legs") or []
    # service_time_range() normalise ':' / 'h' et ignore les points de
    # contrôle sans horaire exploitable (même règle que la liste des OM).
    start_time, end_time = service_time_range(legs)
    vehicles = []
    for leg in legs:
        plate = leg.get("vehicle_plate")
        if plate and plate not in vehicles:
            vehicles.append(plate)

    driver = drivers_by_id.get(mission["driver_id"])
    driver_name = f"{mission['driver_last_name']} {mission['driver_first_name']}"
    pickup, dropoff = pickup_dropoff_times(mission.get("stops"))
    # Sens du vol : enregistré, à défaut la lettre A/R du nom (les arrêts
    # chargés ici n'ont que leur type et leur heure).
    direction = mission.get("flight_direction") or flight_direction_from_name(mission.get("mission_name"))
    event = {
        "mission_id": mission["id"],
        "reference": mission["reference"],
        "title": mission.get("mission_name") or mission["reference"],
        "driver_id": mission["driver_id"],
        "driver_name": driver_name,
        # Nom affiché sur l'écran Planning, avec la marque des brouillons. Le
        # flux iCalendar garde driver_name (il marque déjà ces missions
        # TENTATIVE).
        "driver_label": driver_name + _draft_mark(mission),
        "color": driver_color(driver or {"id": mission["driver_id"]}),
        "vehicle": " + ".join(vehicles),
        # Deux lignes de plus sur chaque mission : le vol, « 🛬 AF 1234 »
        # (numéro seul, avec l'icône du sens : l'heure est dans l'infobulle),
        # et « 13h00 - 18h30 » (première prise en charge et dernière dépose du
        # Billet Collectif, sans les mots). Vides si la mission n'en dit rien.
        "flight": (mission.get("flight_number") or "").strip(),
        "flight_icon": FLIGHT_DIRECTION_ICONS.get(direction, "✈"),
        # La phrase entière (sens, ville) : infobulle et flux iCalendar.
        "flight_text": flight_summary(mission.get("flight_number"), mission.get("flight_time"),
                                      direction, mission.get("flight_city")),
        "pickup_dropoff": pickup_dropoff_label(pickup, dropoff),
        # La même chose en clair : infobulle et flux iCalendar.
        "pickup_dropoff_text": " - ".join(
            part for part in (f"Prise en charge {fmt_time(pickup)}" if pickup else "",
                              f"Dépose {fmt_time(dropoff)}" if dropoff else "") if part),
        "status": mission["status"],
        "date": mission["mission_date"],
        "url": url_for("missions.detail_mission", mission_id=mission["id"]),
        # Œil de l'écran Planning : le PDF s'ouvre dans le panneau flottant,
        # comme « Aperçu PDF » sur la fiche (static/js/pdf_viewer.js).
        "pdf_url": url_for("missions.mission_pdf", mission_id=mission["id"], inline=1),
    }
    if start_time:
        event["all_day"] = False
        event["start_time"] = start_time
        event["end_time"] = end_time
        # Strictement < : à heures égales (trajet ponctuel), on affiche une
        # durée minimale plutôt que d'étendre le bloc jusqu'à minuit.
        event["crosses_midnight"] = end_time < start_time
        summary = legs_time_summary(legs)
        event["amplitude"] = fmt_hours_minutes(summary["amplitude"]) if summary else None
    else:
        event["all_day"] = True
    return event


MINUTES_PER_DAY = 24 * 60


def _to_minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _split_across_days(event):
    """Découpe un événement en un segment par jour d'affichage.

    Les trajets n'ont qu'une heure, pas de date : une mission dont l'heure
    de fin est antérieure à l'heure de début se termine le lendemain (c'est
    la règle de `crosses_midnight`). Elle doit alors occuper deux cases du
    planning — de son début à minuit le premier jour, de minuit à sa fin le
    second — comme le fait n'importe quel agenda.

    Les deux segments gardent les heures réelles de la mission dans
    `start_time` / `end_time` (pour l'étiquette) ; `span_start_min` et
    `span_end_min` donnent la portion à dessiner *dans la journée du
    segment*, en minutes depuis minuit.
    """
    if event.get("all_day"):
        return [event]

    start_min = _to_minutes(event["start_time"])
    end_min = _to_minutes(event["end_time"])

    if not event.get("crosses_midnight"):
        return [dict(event, span_start_min=start_min,
                     span_end_min=max(end_min, start_min),
                     continues_next_day=False, continued_from_previous_day=False)]

    first = dict(event, span_start_min=start_min, span_end_min=MINUTES_PER_DAY,
                 continues_next_day=True, continued_from_previous_day=False)
    # Fin pile à minuit : la mission s'arrête avec le premier jour, inutile
    # d'ajouter un segment de hauteur nulle le lendemain.
    if end_min == 0:
        return [dict(first, continues_next_day=False)]

    next_day = (date.fromisoformat(event["date"]) + timedelta(days=1)).isoformat()
    second = dict(event, date=next_day, span_start_min=0, span_end_min=end_min,
                  continues_next_day=False, continued_from_previous_day=True,
                  # L'amplitude est celle de la mission entière : l'afficher
                  # sur les deux segments la ferait lire comme un doublon.
                  amplitude=None)
    return [first, second]


# Les vues de l'écran Planning, dans l'ordre du sélecteur. La première est
# celle d'une adresse qui n'en demande aucune (menu, page d'accueil).
VIEWS = {"mois": "Mensuel", "semaine": "Hebdo", "v2": "Hebdo V2", "agenda": "Agenda"}
DEFAULT_VIEW = "mois"


def _driver_scope():
    """(chauffeur affiché ou None pour tous, vue limitée à soi ?) : le filtre
    ?driver_id= pour un administrateur ; toute autre personne ne voit que
    ses propres missions."""
    if is_admin():
        return request.args.get("driver_id", type=int), False
    user = current_user()
    return (user["id"] if user else None), True


def _reference_date(today):
    """Le jour demandé (?date=), qui fixe à la fois la semaine et le mois
    affichés ; aujourd'hui s'il manque ou n'est pas lisible."""
    try:
        day = date.fromisoformat(request.args.get("date") or "")
    except ValueError:
        return today
    return day if 2000 <= day.year <= 2100 else today


def _month_context(day, today, missions, drivers_by_id):
    """Vue Mensuel : une ligne par semaine (numérotée), une colonne par jour,
    et pour chaque mission son nom seul, à la couleur du chauffeur. Pas
    d'heures : une mission figure au jour de sa date, dans l'ordre des prises
    de service. Les semaines sont entières, jours des mois voisins compris."""
    by_day = {}
    for m in missions:
        by_day.setdefault(m["mission_date"], []).append({
            "name": (m.get("mission_name") or m["reference"]) + _draft_mark(m),
            "color": driver_color(drivers_by_id.get(m["driver_id"]) or {"id": m["driver_id"]}),
            "url": url_for("missions.detail_mission", mission_id=m["id"]),
            # La même fiche, sans menu : celle de la sous-fenêtre.
            "embed_url": url_for("missions.detail_mission", mission_id=m["id"], embed=1),
        })
    first = day.replace(day=1)

    def anchor(month):
        # Revenir au mois en cours, c'est revenir à aujourd'hui : les vues
        # hebdomadaires y retrouvent la semaine en cours, pas la première.
        return (today if (month.year, month.month) == (today.year, today.month)
                else month.replace(day=1)).isoformat()

    return {
        "month": first,
        "month_label": f"{MONTHS_FR[first.month - 1].capitalize()} {first.year}",
        "prev_month": anchor(first - timedelta(days=1)),
        "next_month": anchor(first + timedelta(days=31)),
        "month_weeks": [
            {"number": days[0].isocalendar()[1],
             "days": [{"date": d, "missions": by_day.get(d.isoformat(), [])} for d in days]}
            for days in _month_weeks(day)],
    }


def _month_weeks(day):
    """Les semaines entières (lundi à dimanche) qui couvrent le mois."""
    return Calendar().monthdatescalendar(day.year, day.month)


def _week_events(monday, missions, drivers_by_id):
    """Les missions de la semaine, découpées en un segment par jour
    d'affichage : commun aux vues Hebdo, Hebdo V2 et Agenda."""
    first, last = (monday - timedelta(days=1)).isoformat(), (monday + timedelta(days=6)).isoformat()
    # Un jour avant le lundi : une mission commencée le dimanche soir se
    # termine le lundi matin, elle doit apparaître sur cette semaine-là. On
    # ne garde ensuite que les segments qui tombent dans la semaine.
    week = [m for m in missions if first <= m["mission_date"] <= last]
    repo.attach_stops(repo.attach_legs(week))
    return [segment for mission in week
            for segment in _split_across_days(_build_event(mission, drivers_by_id))
            if first < segment["date"] <= last]


@bp.route("/")
def calendar_view():
    """L'écran Planning : les quatre vues d'une même date, toutes dans la
    page. Le sélecteur passe de l'une à l'autre sans rien redemander au
    serveur (static/js/planning_views.js) ; ?vue= dit laquelle montrer."""
    now = now_paris()
    today = now.date()
    day = _reference_date(today)
    view = request.args.get("vue")
    if view not in VIEWS:
        view = DEFAULT_VIEW
    driver_id, own_only = _driver_scope()
    drivers = repo.list_drivers()
    drivers_by_id = {d["id"]: d for d in drivers}

    month_weeks = _month_weeks(day)
    missions = repo.list_missions(
        driver_id=driver_id, ascending=True,
        date_from=(month_weeks[0][0] - timedelta(days=1)).isoformat(),
        date_to=month_weeks[-1][-1].isoformat())

    monday = day - timedelta(days=day.weekday())
    week_days = [monday + timedelta(days=i) for i in range(7)]
    events = _week_events(monday, missions, drivers_by_id)

    # Vue Agenda : les mêmes missions, groupées par jour et triées (celles
    # sans horaire en tête).
    events_by_day = {d.isoformat(): [] for d in week_days}
    for ev in events:
        events_by_day[ev["date"]].append(ev)
    for day_events in events_by_day.values():
        day_events.sort(key=lambda e: (0, 0) if e["all_day"] else (1, e["span_start_min"]))

    # Débuts de mission de la semaine (Hebdo V2) : la suite d'une mission de
    # nuit, qui « commence » à minuit, ne compte pas.
    starts = [ev["span_start_min"] for ev in events
              if not ev["all_day"] and not ev["continued_from_previous_day"]]

    return render_template(
        "planning/index.html",
        view=view,
        views=VIEWS,
        day=day.isoformat(),
        today_date=today.isoformat(),
        drivers=drivers,
        own_only=own_only,
        filters={"driver_id": None if own_only else driver_id},
        # Vues de la semaine
        events=events,
        events_by_day=events_by_day,
        week_days=week_days,
        monday=monday.isoformat(),
        week_number=monday.isocalendar()[1],
        prev_date=(monday - timedelta(days=7)).isoformat(),
        next_date=(monday + timedelta(days=7)).isoformat(),
        rows=_timeline_rows(week_days, events),
        # Écran étroit : la frise défile jusqu'à la première mission de la
        # semaine plutôt que de s'ouvrir sur la nuit.
        first_minute=min(starts) if starts else 6 * 60,
        # Ligne « maintenant », posée sur le jour courant à l'heure de Paris.
        now_pct=round(100 * (now.hour * 60 + now.minute) / MINUTES_PER_DAY, 2),
        # Partage du calendrier
        feed_enabled=bool(CALENDAR_FEED_TOKEN),
        feed_url=(url_for("planning.calendar_feed", token=CALENDAR_FEED_TOKEN, _external=True)
                  if CALENDAR_FEED_TOKEN else None),
        suggested_token=None if CALENDAR_FEED_TOKEN else secrets.token_urlsafe(24),
        **_month_context(day, today, missions, drivers_by_id),
    )


@bp.route("/mois", defaults={"view": "mois"}, endpoint="month_view")
@bp.route("/v2", defaults={"view": "v2"}, endpoint="calendar_v2")
def former_page(view):
    """Anciennes pages à part, devenues des vues du Planning : les adresses
    enregistrées (favoris, onglets restés ouverts) continuent de mener au
    bon endroit."""
    month = request.args.get("mois")
    return redirect(url_for("planning.calendar_view", vue=view,
                            date=request.args.get("date") or (f"{month}-01" if month else None),
                            driver_id=request.args.get("driver_id", type=int)))


# --------------------------------------------------------------- Hebdo V2
# Les axes de la vue Hebdo échangés : un jour par ligne, les heures de 00h00 à
# 24h00 de gauche à droite. Les missions d'un même jour qui se chevauchent
# ne se partagent plus la largeur d'une colonne (illisible dès trois) : elles
# s'empilent en sous-lignes, et chacune garde la largeur de sa durée.

# Largeur minimale d'une mission sur la frise, en minutes : une mission
# courte reste lisible. Le surplus est hachuré (la durée réelle se lit
# toujours), et compte pour l'empilement — deux étiquettes ne se
# recouvrent jamais.
TIMELINE_MIN_MINUTES = 180


def _timeline_rows(week_days, events):
    """Une ligne par jour : ses missions placées sur la frise (colonnes de
    la grille CSS, une par minute) et réparties en sous-lignes. Les missions
    sans horaire occupent chacune une sous-ligne entière, en tête. Les
    autres prennent, dans l'ordre de leur début, la première sous-ligne
    libre : le nombre de sous-lignes est le plus petit possible (le plus
    grand nombre de missions à l'affiche au même instant)."""
    by_day = {d.isoformat(): [] for d in week_days}
    for ev in events:
        by_day[ev["date"]].append(ev)

    rows = []
    for day in week_days:
        day_events = by_day[day.isoformat()]
        placed = [dict(ev, lane=lane, col_start=1, col_end=MINUTES_PER_DAY + 1, short=False)
                  for lane, ev in enumerate(e for e in day_events if e.get("all_day"))]
        top = len(placed)
        lane_ends = []
        timed = sorted((e for e in day_events if not e.get("all_day")),
                       key=lambda e: (e["span_start_min"], -e["span_end_min"]))
        for ev in timed:
            start = ev["span_start_min"]
            real_end = max(ev["span_end_min"], start)
            end = min(MINUTES_PER_DAY, max(real_end, start + TIMELINE_MIN_MINUTES))
            lane = next((i for i, last in enumerate(lane_ends) if last <= start), len(lane_ends))
            if lane == len(lane_ends):
                lane_ends.append(end)
            else:
                lane_ends[lane] = end
            placed.append(dict(
                ev, lane=top + lane, col_start=start + 1, col_end=end + 1,
                short=real_end < end,
                # Part de la largeur affichée que la mission dure vraiment.
                real_pct=round(100 * (real_end - start) / (end - start), 1) if end > start else 100,
            ))
        rows.append({
            "date": day.isoformat(),
            "lanes": max(1, top + len(lane_ends)),
            "events": placed,
            # La suite d'une mission de la veille n'en est pas une de plus.
            "count": sum(1 for ev in day_events if not ev.get("continued_from_previous_day")),
        })
    return rows


def _ics_description(mission, event):
    parts = [f"Chauffeur : {event['driver_name']}"]
    if event.get("vehicle"):
        parts.append(f"Véhicule : {event['vehicle']}")
    if event.get("flight_text"):
        parts.append(event["flight_text"])
    if event.get("pickup_dropoff_text"):
        parts.append(event["pickup_dropoff_text"])
    if mission.get("client_name"):
        parts.append(f"Client : {mission['client_name']}")
    if mission.get("motif"):
        parts.append(f"Motif : {mission['motif']}")
    parts.append(f"Référence : {mission['reference']}")
    return "\n".join(parts)


@bp.route("/calendrier.ics")
def calendar_feed():
    """Flux iCalendar public : GET /planning/calendrier.ics?token=...
    [&driver_id=...]. Comme /admin/init, 404 si CALENDAR_FEED_TOKEN n'est
    pas configuré (pas d'indice qu'une route existe), 403 si le jeton ne
    correspond pas."""
    if not CALENDAR_FEED_TOKEN:
        abort(404)
    # Comparaison à temps constant, comme pour SEED_SECRET (routes/admin.py).
    if not secrets.compare_digest(request.args.get("token") or "", CALENDAR_FEED_TOKEN):
        abort(403)

    driver_id = request.args.get("driver_id", type=int)
    today = date.today()
    date_from = (today - timedelta(days=FEED_PAST_DAYS)).isoformat()
    date_to = (today + timedelta(days=FEED_FUTURE_DAYS)).isoformat()
    missions = repo.list_missions_for_planning(date_from, date_to, driver_id=driver_id)
    drivers_by_id = {d["id"]: d for d in repo.list_drivers()}

    calendar_name = "Planning Transports KENT"
    if driver_id and driver_id in drivers_by_id:
        d = drivers_by_id[driver_id]
        calendar_name = f"Planning {d['last_name']} {d['first_name']} — Transports KENT"

    ics_events = []
    for mission in missions:
        event = _build_event(mission, drivers_by_id)
        ics_event = {
            "mission_id": event["mission_id"],
            "title": f"{event['title']} — {event['driver_name']}",
            "url": url_for("missions.detail_mission", mission_id=event["mission_id"], _external=True),
            "status": event["status"],
            "description": _ics_description(mission, event),
        }
        if event["all_day"]:
            ics_event["all_day"] = True
            ics_event["date"] = event["date"]
        else:
            ics_event["start_utc"] = local_to_utc(event["date"], event["start_time"])
            end_date = event["date"]
            if event["crosses_midnight"]:
                end_date = (date.fromisoformat(event["date"]) + timedelta(days=1)).isoformat()
            ics_event["end_utc"] = local_to_utc(end_date, event["end_time"])
        ics_events.append(ics_event)

    body = build_ics(ics_events, calendar_name=calendar_name)
    return Response(
        body, mimetype="text/calendar",
        headers={"Content-Disposition": 'inline; filename="planning-kent.ics"'},
    )
