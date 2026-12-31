import json
import re
from pathlib import Path

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash, Response, abort, jsonify
)
from werkzeug.utils import secure_filename

from app import repo
from app.auth import current_user, is_admin, wants_json
from app.config import COMPANY, GOOGLE_MAPS_API_KEY, PAUSE_LABELS
from app.pdf_service import (
    generate_mission_pdf, generate_bc_pdf, extract_pdf_pages, PdfGenerationError,
    POSITION_BEFORE_OM, POSITION_AFTER_OM, POSITION_AFTER_BC,
)
from app.email_service import (send_mission_email, send_bulk_email,
                               send_followup_email, EmailError)
from app.app_links import direct_link
from app.flight_tracking import flight_may_be_live, flightradar24_click_params, flightradar24_url
from app.flights import (FlightLookupError, ensure_flight_route, lookup_flight, paris_aeroport_flight_url,
                         search_flights)
from app.places import MissionPlaces, parse_coordinates, places_for_page, split_place
from app.routing import (estimate_route, format_duration, add_minutes,
                         build_driver_itinerary_url, build_driver_waze_urls,
                         build_leg_maps_url, build_mission_itinerary_url, leg_places,
                         RoutingError)
from app.routes.settings import get_address_search_provider
from app.utils import (
    DEFAULT_PARTNER_EMAIL_BODY, DEFAULT_PARTNER_EMAIL_SUBJECT, FLIGHT_DIRECTION_ICONS,
    FLIGHT_DIRECTIONS, LEG_ARROW, _fold, flight_summary,
    balance_passenger_counts, day_label, fmt_date_full, fmt_date_long, fmt_date_short,
    fmt_hours_minutes, fmt_time, is_depot, is_valid_time, join_place, legs_distance_summary,
    legs_time_summary, normalize_flight_number, normalize_time, now_paris, parse_iso_date,
    place_line, renumber_bcs, service_time_range, shuttle_number, split_emails,
    split_known_city, stop_place_label, stops_by_bc,
)

bp = Blueprint("missions", __name__, url_prefix="/missions")

ATTACHMENT_POSITIONS = [
    (POSITION_BEFORE_OM, "Avant l'Ordre de mission"),
    (POSITION_AFTER_OM, "Après l'OM, avant le BC (page 2 — recommandé pour la feuille de référence)"),
    (POSITION_AFTER_BC, "Après le Billet collectif"),
]

ALLOWED_ATTACHMENT_EXT = {".pdf", ".png", ".jpg", ".jpeg"}

# Adresse géocodable du dépôt : « Dépôt KENT » n'en est pas une. Envoyée au
# navigateur (data-depot-address) pour que l'estimation Google Maps lui
# substitue la même adresse que le géocodage côté serveur (voir
# routing.normalize_place).
DEPOT_ADDRESS = f"{COMPANY['address']}, {COMPANY['postal_code']} {COMPANY['city']}"

PER_PAGE = 50


def _at(lst, i, default=""):
    return lst[i] if i < len(lst) else default


def _parse_legs(form):
    # Indexation "sûre" plutôt que zip() : si un champ optionnel est absent
    # du formulaire pour certaines lignes, on ne désaligne pas les autres.
    starts = form.getlist("leg_start_time[]")
    ends = form.getlist("leg_end_time[]")
    vehicle_ids = form.getlist("leg_vehicle_id[]")
    labels = form.getlist("leg_label[]")
    relay_drivers = form.getlist("leg_relay_driver_id[]")
    # Distance estimée par le formulaire (champ caché, rempli au fil de la
    # saisie par mission_form.js) : on la stocke telle quelle plutôt que de
    # rappeler le service d'itinéraire à chaque enregistrement.
    distances = form.getlist("leg_distance_m[]")
    # Points GPS du départ et de l'arrivée (📍 du formulaire, « lat,lng »).
    from_points = form.getlist("leg_from_point[]")
    to_points = form.getlist("leg_to_point[]")
    # Leurs villes, quand elles sont connues autrement qu'en lisant le texte
    # (arrêt, suggestion choisie, fenêtre du point GPS).
    from_cities = form.getlist("leg_from_city[]")
    to_cities = form.getlist("leg_to_city[]")
    n = max(len(starts), len(ends), len(vehicle_ids), len(labels))
    legs = []
    for i in range(n):
        s, e, v, l = _at(starts, i).strip(), _at(ends, i).strip(), _at(vehicle_ids, i), _at(labels, i).strip()
        if not s and not e and not l:
            continue
        # Le champ est du texte libre : normalise "11h00" saisi par réflexe
        # (c'est le format affiché partout ailleurs) vers "11:00".
        s, e = normalize_time(s), normalize_time(e)
        is_relay = v == "relais"
        rd = _at(relay_drivers, i)
        # Point de contrôle : début = fin, ou une prise/fin de service (dont
        # les heures sont laissées vides, remplies à la main par le chauffeur).
        is_service = l.lower().startswith(("prise de service", "fin de service"))
        meters = _at(distances, i).strip()
        # Un point ne vaut que pour un côté d'un « départ → arrivée ».
        origin, arrow, destination = l.partition(LEG_ARROW)
        start_point = _form_point(_at(from_points, i)) if arrow and origin.strip() else None
        end_point = _form_point(_at(to_points, i)) if arrow and destination.strip() else None
        legs.append({
            "distance_m": int(meters) if meters.isdigit() else None,
            "start_time": s,
            "end_time": e,
            "vehicle_id": int(v) if (v and v.isdigit()) else None,
            "label": l,
            "is_checkpoint": ((bool(s) and s == e) or is_service) and not is_relay,
            "is_relay": is_relay,
            "relay_driver_id": int(rd) if (is_relay and rd and rd.isdigit()) else None,
            "from_latitude": start_point[0] if start_point else None,
            "from_longitude": start_point[1] if start_point else None,
            "to_latitude": end_point[0] if end_point else None,
            "to_longitude": end_point[1] if end_point else None,
            "from_city": _leg_city(origin, _at(from_cities, i)),
            "to_city": _leg_city(destination, _at(to_cities, i)),
        })
    return legs


def _leg_city(place, city):
    """Ville à enregistrer avec un côté de trajet : celle du champ caché,
    tant que le libellé commence encore par elle — retouché à la main, il
    n'en dit plus rien."""
    known = split_known_city(place, city)
    return known[0] if known else None


def _form_point(text):
    """Point GPS d'un champ caché (« 48.4438,1.4817 »), ou None s'il est
    vide ou illisible — il est écrit par le script, pas tapé : on l'ignore
    plutôt que de refuser le formulaire."""
    try:
        return parse_coordinates(text)
    except ValueError:
        return None


def _parse_stops(form):
    types = form.getlist("stop_type[]")
    dates = form.getlist("stop_date[]")
    times = form.getlist("stop_time[]")
    addresses = form.getlist("stop_address[]")
    cities = form.getlist("stop_city[]")
    counts = form.getlist("stop_passenger_count[]")
    names = form.getlist("stop_passenger_name[]")
    phones = form.getlist("stop_passenger_phone[]")
    refs = form.getlist("stop_booking_ref[]")
    # Point posé sur la carte (stop_point.js), un champ par ligne d'arrêt.
    points = form.getlist("stop_point[]")
    # Billet Collectif de la ligne : les BC se suivent dans la page.
    bcs = form.getlist("stop_bc[]")
    n = len(addresses)
    stops = []
    for i in range(n):
        a = _at(addresses, i).strip()
        if not a:
            continue
        cnt = _at(counts, i).strip()
        lat, lng = _form_point(_at(points, i)) or (None, None)
        stops.append({
            "stop_type": _at(types, i) if _at(types, i) in ("prise_en_charge", "depose") else "depose",
            "stop_date": _at(dates, i) or None,
            "stop_time": _at(times, i).strip(),
            "address": a,
            "city": _at(cities, i).strip() or None,
            "passenger_count": int(cnt) if cnt.isdigit() else 1,
            "passenger_name": _at(names, i).strip() or None,
            "passenger_phone": _at(phones, i).strip() or None,
            "booking_ref": _at(refs, i).strip() or None,
            "bc_number": int(bc) if (bc := _at(bcs, i)).isdigit() else 1,
            "latitude": lat,
            "longitude": lng,
        })
    # Un BC resté vide ne laisse pas de trou dans la numérotation.
    return renumber_bcs(stops)


def _mission_form_to_data(form):
    data = {
        "driver_id": int(form["driver_id"]) if form.get("driver_id") else None,
        "mission_date": form.get("mission_date") or None,
        "mission_name": form.get("mission_name", "").strip() or None,
        "shuttle_label": form.get("shuttle_label", "").strip() or None,
        "motif": form.get("motif", "").strip() or "Transport Occasionnel",
        "remarks": form.get("remarks", "").strip() or None,
        "client_id": int(form["client_id"]) if form.get("client_id") else None,
        # Coordonnées portées sur le BC : recopiées de la fiche client à la
        # sélection, puis modifiables pour cette mission seulement.
        "bc_client_name": form.get("bc_client_name", "").strip() or None,
        "bc_client_address": form.get("bc_client_address", "").strip() or None,
        "bc_client_postal_code": form.get("bc_client_postal_code", "").strip() or None,
        "bc_client_city": form.get("bc_client_city", "").strip() or None,
        "bc_client_phone": form.get("bc_client_phone", "").strip() or None,
        "emission_date": form.get("emission_date") or None,
        "price": form.get("price", "").strip() or None,
        # Bascule « Masquer le prix » : un champ caché piloté par le bouton
        # du formulaire (mission_form.js:initPriceVisibility), pour que le
        # réglage soit le même qu'au bouton de la fiche.
        "price_hidden": form.get("price_hidden") == "1",
        # Vol : numéro en majuscules, heure ramenée à HH:MM comme celles des
        # trajets (le champ est libre : « 14h30 » est accepté), sens de
        # l'interrupteur décollage / atterrissage, ville de provenance ou de
        # destination.
        "flight_number": normalize_flight_number(form.get("flight_number")) or None,
        "flight_time": normalize_time(form.get("flight_time", "").strip()) or None,
        "flight_direction": form.get("flight_direction") if form.get("flight_direction") in FLIGHT_DIRECTIONS else None,
        "flight_city": " ".join(form.get("flight_city", "").split()) or None,
        # Aéroports du vol trouvé par la recherche (champ caché, « CDG-XXX ») :
        # ils adressent le lien de suivi sur le site de Paris Aéroport.
        "flight_route": _flight_route(form.get("flight_route")),
        "status": form.get("status") or "brouillon",
        "om_template_id": int(form["om_template_id"]) if form.get("om_template_id") else None,
        "bc_template_id": int(form["bc_template_id"]) if form.get("bc_template_id") else None,
    }
    # Les arrêts (BC) alimentent aussi par défaut les dates des trajets (OM)
    # via mission_date déjà fourni ; on complète stop_date manquant.
    stops = _parse_stops(form)
    for s in stops:
        s["stop_date"] = s["stop_date"] or data["mission_date"]
    # Dans chaque BC, l'arrêt qui regroupe tous les voyageurs porte la somme
    # des autres. Le formulaire le calcule déjà en direct (champ en lecture
    # seule) ; on le refait ici pour que la règle tienne aussi sans JavaScript.
    for bc_stops in stops_by_bc(stops):
        balance_passenger_counts(bc_stops)
    data["legs"] = _parse_legs(form)
    data["stops"] = stops
    data["linked_mission_ids"] = _parse_ids(form.getlist("linked_mission_ids[]"))
    return data


def _check_form(data):
    """Envoi du formulaire OM : (message d'erreur ou None, pièce jointe
    éventuelle). Le fichier est contrôlé avant d'enregistrer quoi que ce
    soit, pour ne pas créer une mission à qui il manquerait sa pièce."""
    if not data["driver_id"] or not data["mission_date"]:
        return "Chauffeur et date de mission sont obligatoires.", None
    # Le champ est un input[type=date], donc déjà au format ISO — sauf envoi
    # forgé ou navigateur exotique. On refuse plutôt que d'enregistrer une
    # date que plus aucun écran ne saura relire (utils.parse_iso_date).
    if not parse_iso_date(data["mission_date"]):
        return "Date de mission illisible : attendu JJ/MM/AAAA.", None
    try:
        return None, _read_attachment(request.form, request.files)
    except ValueError as e:
        return str(e), None


def _form_context(mission=None):
    # Liens renvoyés par le formulaire (erreur de saisie), sinon ceux déjà
    # enregistrés pour la mission modifiée.
    linked_ids = mission.get("linked_mission_ids")
    if linked_ids is None:
        linked_ids = repo.get_linked_mission_ids(mission["id"]) if mission.get("id") else []
    return {
        "linked_missions": _linked_rows_for(linked_ids),
        "positions": ATTACHMENT_POSITIONS,
        "drivers": repo.list_drivers(include_inactive=False),
        "vehicles": repo.list_vehicles(include_inactive=False),
        "clients": repo.list_clients(pinned_first=True),
        "clients_by_id": {
            c["id"]: {"name": c["name"], "address": c.get("address") or "",
                      "postal_code": c.get("postal_code") or "", "city": c.get("city") or "",
                      "phone": c.get("phone") or c.get("email") or ""}
            for c in repo.list_clients()
        },
        "om_templates": repo.list_templates("OM"),
        "bc_templates": repo.list_templates("BC"),
        "mission": mission,
        "google_maps_api_key": GOOGLE_MAPS_API_KEY,
        "address_search_provider": get_address_search_provider(),
        "depot_address": DEPOT_ADDRESS,
        "pause_labels": PAUSE_LABELS,
        # Adresses prédéfinies : proposées dans les suggestions des arrêts,
        # et traduites pour Google Maps comme sur la fiche (places.js).
        "places": places_for_page(),
    }


def _add_service_times(missions):
    """Prise / fin de service et amplitude de chaque mission, calculées
    depuis ses trajets : colonnes de la liste des OM et des missions liées."""
    repo.attach_legs(missions)
    for m in missions:
        m["service_start"], m["service_end"] = service_time_range(m["legs"])
        summary = legs_time_summary(m["legs"])
        m["amplitude_minutes"] = summary["amplitude"] if summary else None
    return missions


@bp.route("/")
def list_missions_view():
    driver_id = request.args.get("driver_id", type=int)
    # Un chauffeur non administrateur ne voit que ses propres OM, quel que
    # soit le paramètre d'URL.
    own = _own_driver_id()
    if own is not None:
        driver_id = own
    date_from = request.args.get("date_from") or None
    date_to = request.args.get("date_to") or None
    status = request.args.get("status") or None
    name = request.args.get("name", "").strip() or None
    tab = request.args.get("tab")
    tab = tab if tab in ("past", "archived") else "current"

    # L'onglet pose une borne de date automatique, combinée (ET) avec les
    # bornes saisies dans les filtres : c'est la plus restrictive qui gagne.
    # La journée en cours appartient aux deux onglets : c'est l'heure de fin
    # de service qui tranche, mission par mission (repo._service_cutoff).
    # L'onglet Archivées, lui, ne borne rien : une mission archivée s'y
    # retrouve quelle que soit sa date.
    now = now_paris()
    today = now.date().isoformat()
    if tab == "archived":
        eff_from, eff_to, cutoff = date_from, date_to, None
    elif tab == "past":
        eff_from, eff_to = date_from, min(date_to, today) if date_to else today
        cutoff = (tab, today, now.strftime("%H:%M"))
    else:
        eff_from, eff_to = (max(date_from, today) if date_from else today), date_to
        cutoff = (tab, today, now.strftime("%H:%M"))

    criteria = dict(driver_id=driver_id, date_from=eff_from, date_to=eff_to,
                    status=status, name=name, service_cutoff=cutoff,
                    archived=(tab == "archived"))
    total = repo.count_missions(**criteria)
    total_pages = max(1, -(-total // PER_PAGE))  # division entière arrondie au supérieur
    page = min(max(request.args.get("page", type=int) or 1, 1), total_pages)

    missions = repo.list_missions(
        **criteria,
        ascending=(tab == "current"),  # à venir : le plus proche d'abord
        limit=PER_PAGE, offset=(page - 1) * PER_PAGE,
    )
    _add_service_times(missions)
    return render_template(
        "missions/list.html", missions=missions, drivers=repo.list_drivers(), tab=tab,
        total=total, page=page, total_pages=total_pages,
        filters={"driver_id": driver_id, "date_from": date_from, "date_to": date_to,
                 "status": status, "name": name},
    )


@bp.route("/estimer-duree", methods=["POST"])
def estimate_leg_duration():
    """Estimation de la durée d'une ligne de trajet (bouton « Estimer »
    du formulaire). Appelé en fetch, répond en JSON. La clé TomTom reste
    côté serveur."""
    origin = request.form.get("from", "").strip()
    destination = request.form.get("to", "").strip()
    if not origin or not destination:
        return jsonify({"ok": False, "error": "Le libellé doit être de la forme « départ → arrivée »."}), 400
    # Heure de début prioritaire ; à défaut, heure de fin (arriver à l'heure).
    start_time = request.form.get("start_time", "").strip() or None
    end_time = request.form.get("end_time", "").strip() or None
    # Ce que le navigateur sait des deux lieux : le point GPS (arrêt posé sur
    # la carte, adresse prédéfinie), qui sert tel quel, et la ville séparée de
    # l'adresse, sans virgule à interpréter.
    known = MissionPlaces()
    for label, side in ((origin, "from"), (destination, "to")):
        city = request.form.get(f"{side}_city", "").strip()
        address = request.form.get(f"{side}_address", "").strip()
        known.learn(label, (city, address) if city else None,
                    _form_point(request.form.get(f"{side}_point")))
    try:
        result = estimate_route(
            origin, destination,
            mission_date=request.form.get("mission_date") or None,
            start_time=start_time, end_time=end_time, known=known,
        )
    except RoutingError as e:
        return jsonify({"ok": False, "error": str(e)}), 502

    return jsonify({
        "ok": True,
        "duration": format_duration(result["duration_s"]),
        "km": round(result["distance_m"] / 1000),
        # Mètres bruts : c'est ce que le formulaire enregistre, pour que la
        # somme de plusieurs trajets courts ne parte pas en arrondis.
        "meters": result["distance_m"],
        "traffic_min": round(result["traffic_delay_s"] / 60),
        "with_traffic_at": result["departure"],
        # Heure estimée, affichée seulement — les champs ne sont pas modifiés.
        "arrival_time": add_minutes(start_time, result["duration_s"]) if start_time else None,
        "departure_time": add_minutes(end_time, -result["duration_s"]) if not start_time and end_time else None,
    })


@bp.route("/nouveau", methods=["GET", "POST"])
def new_mission():
    if request.method == "POST":
        data = _mission_form_to_data(request.form)
        quote = _origin_quote(request.form.get("quote_id", type=int))
        error, attachment = _check_form(data)
        if error:
            flash(error, "error")
            if quote:
                # Le fichier choisi ne revient pas avec la page : celui du
                # devis se recharge, comme à l'ouverture.
                data.update(quote_id=quote["id"], preload_file=_quote_file_preload(quote))
            return render_template("missions/form.html", is_new=True, **_form_context(data))
        mission_id = repo.create_mission(data)
        if attachment:
            repo.add_attachment(mission_id, *attachment)
        if quote:
            repo.set_quote_mission(quote["id"], mission_id)
        flash("Ordre de mission créé.", "success")
        return (_created_return_redirect(mission_id)
                or redirect(url_for("missions.detail_mission", mission_id=mission_id)))
    return render_template("missions/form.html", is_new=True,
                           **_form_context(_blank_mission()))


def _blank_mission(stops=None):
    """Mission vierge du formulaire de création. `stops` ouvre le formulaire
    avec des arrêts déjà posés — ceux d'un itinéraire du Plan de Ramassage."""
    return {
        "status": "brouillon", "motif": "Transport Occasionnel",
        "driver_id": None, "client_id": None, "om_template_id": None, "bc_template_id": None,
        "mission_date": "", "mission_name": "", "emission_date": now_paris().date().isoformat(),
        "shuttle_label": "", "price": "", "remarks": "", "flight_number": "", "flight_time": "",
        "flight_direction": None, "flight_city": "", "flight_route": "",
        "bc_client_name": "", "bc_client_address": "", "bc_client_postal_code": "",
        "bc_client_city": "", "bc_client_phone": "",
        "legs": [], "stops": stops or [],
    }


def _is_depot_stop(address):
    """Le dépôt n'est pas un arrêt de voyageurs : le Plan de Ramassage le
    propose (bouton « + Dépôt KENT ») pour boucler l'itinéraire, mais sur un
    ordre de mission ce sont les trajets qui en partent et y reviennent."""
    return is_depot(address) or _fold(place_line(address)) == _fold(place_line(DEPOT_ADDRESS))


def _line_parts(label, city=None):
    """(adresse, ville) d'un lieu écrit sur une ligne (Plan de Ramassage,
    devis), pour les deux colonnes d'un arrêt. `city` : la ville que la page
    connaît, si le texte commence toujours par elle ; à défaut l'adresse
    prédéfinie que le texte désigne, puis sa lecture (places.split_place)."""
    known = split_known_city(label, city)
    city, street = known or split_place(label)
    return street, city


def _tour_stops(form):
    """Arrêts du Billet Collectif repris d'un itinéraire du Plan de
    Ramassage : une adresse et une heure de passage par ligne, dans l'ordre
    affiché à l'écran.

    - l'adresse d'une ligne est en un seul morceau, les deux colonnes de
      l'arrêt sont séparées ici (_line_parts), avec la ville que la page
      connaît quand l'adresse vient d'une suggestion ;
    - le dernier arrêt est proposé en dépose et les autres en prise en
      charge : la forme d'un ramassage, qui fait aussi porter la somme des
      voyageurs à la dépose (balance_passenger_counts). Rien n'est figé, le
      type se change d'un menu sur chaque ligne ;
    - la date reste vide : elle suit celle de la mission, qui n'est pas
      encore choisie (mission_form.js:syncStopDates)."""
    addresses = form.getlist("tour_address[]")
    times = form.getlist("tour_time[]")
    cities = form.getlist("tour_city[]")
    stops = []
    for i, raw in enumerate(addresses):
        address = (raw or "").strip()
        if not address or _is_depot_stop(address):
            continue
        street, city = _line_parts(address, _at(cities, i))
        stops.append({
            "stop_type": "prise_en_charge",
            "stop_date": "", "stop_time": normalize_time(_at(times, i).strip()),
            "address": street, "city": city, "passenger_count": 1,
        })
    if len(stops) > 1:
        stops[-1]["stop_type"] = "depose"
    return stops


def _origin_quote(quote_id):
    """Le devis d'où vient le formulaire (champ caché quote_id), ou None."""
    return repo.get_quote(quote_id) if quote_id else None


def _quote_file_preload(quote):
    """Le plan de ramassage d'un devis, que le formulaire OM charge dans ses
    pièces jointes (attachment_upload.js) — avec les pages choisies sur le
    devis. None si le devis n'en a pas."""
    if not quote.get("file_name"):
        return None
    return {"url": url_for("quotes.quote_file", quote_id=quote["id"]),
            "name": quote["file_name"], "pages": quote.get("file_pages") or ""}


def _quote_stops(rows):
    """Arrêts du Billet Collectif repris d'un devis, dans l'ordre de sa liste.

    - les détours (points de passage glissés sur la carte) et le dépôt ne
      sont pas des arrêts : ils sont laissés de côté ;
    - une adresse lue sur le plan de ramassage garde ce que le plan disait d'elle
      — sens, date, heure, voyageurs —, et sa ville et son adresse telles
      que lues tant que la ligne n'a pas été retouchée ;
    - sinon l'adresse se répartit entre Ville et Adresse comme celles du
      Plan de Ramassage (_line_parts), et sans sens connu le dernier arrêt
      est une dépose, les autres des prises en charge ;
    - un point GPS posé sur le devis devient celui de l'arrêt."""
    stops = []
    for row in rows:
        if not isinstance(row, dict) or row.get("pass"):
            continue
        label = str(row.get("label") or "").strip()
        if not label or _is_depot_stop(label):
            continue
        read = row.get("stop") if isinstance(row.get("stop"), dict) else {}
        read_street, read_city = (str(read.get(k) or "").strip() for k in ("address", "city"))
        # Ligne non retouchée : dans l'ordre d'aujourd'hui, ou « adresse,
        # ville » pour un devis enregistré avant.
        if label in (join_place(read_city, read_street), join_place(read_street, read_city)):
            street, city = read_street, read_city
        else:
            street, city = _line_parts(label, str(row.get("city") or ""))
        point = _form_point(row.get("point"))
        count = read.get("count")
        stops.append({
            "stop_type": read.get("type") if read.get("type") in ("prise_en_charge", "depose") else None,
            "stop_date": read.get("date") if parse_iso_date(read.get("date")) else "",
            "stop_time": normalize_time(str(read.get("time") or "").strip()),
            "address": street, "city": city,
            "passenger_count": count if isinstance(count, int) and count > 0 else 1,
            "latitude": point[0] if point else None,
            "longitude": point[1] if point else None,
        })
    if not any(s["stop_type"] for s in stops):
        for s in stops:
            s["stop_type"] = "prise_en_charge"
        if len(stops) > 1:
            stops[-1]["stop_type"] = "depose"
    for s in stops:
        s["stop_type"] = s["stop_type"] or "prise_en_charge"
    balance_passenger_counts(stops)
    return stops


def _quote_price(price):
    """Prix HT du devis pour le champ « Prix du transport » : « 1 234,50 € HT »."""
    if price is None:
        return ""
    text = f"{price:,.2f}".replace(",", " ").replace(".", ",")
    return f"{text} € HT"


@bp.route("/nouveau-depuis-devis/<int:quote_id>")
def new_mission_from_quote(quote_id):
    """« Transformer en OM » de la page Devis (qui vient d'enregistrer le
    devis) : le formulaire de création pré-rempli — nom et date de la
    mission, numéro de navette, arrêts, prix HT —, et le plan de ramassage du devis chargé dans
    les pièces jointes. Rien n'est enregistré avant la validation du
    formulaire, qui relie alors le devis à l'ordre de mission créé."""
    quote = repo.get_quote(quote_id)
    if not quote:
        abort(404)
    try:
        state = json.loads(quote["data"] or "{}")
        rows = state.get("rows") or []
    except (ValueError, AttributeError):
        state, rows = {}, []
    mission = _blank_mission(_quote_stops(rows))
    mission_date = quote.get("mission_date")
    mission.update(
        mission_name=quote.get("name") or "",
        mission_date=mission_date.isoformat() if hasattr(mission_date, "isoformat") else (mission_date or ""),
        price=_quote_price(quote.get("price")),
        shuttle_label=str(state.get("shuttle") or "").strip(),
        quote_id=quote["id"],
        preload_file=_quote_file_preload(quote),
    )
    missing = "le chauffeur" + ("" if mission["mission_date"] else " et la date")
    flash(f"Ordre de mission pré-rempli depuis le devis « {quote.get('name') or 'sans nom'} » : "
          f"complétez {missing}, puis enregistrez.", "success")
    return render_template("missions/form.html", is_new=True, **_form_context(mission))


@bp.route("/nouveau-depuis-plan", methods=["POST"])
def new_mission_from_tour():
    """Bouton « Créer OM » du Plan de Ramassage : ouvre le formulaire de
    création avec l'itinéraire calculé en arrêts. Rien n'est enregistré — la
    mission n'existera qu'une fois le formulaire validé, chauffeur et date
    renseignés."""
    stops = _tour_stops(request.form)
    if not stops:
        flash("Aucune adresse à reprendre : calculez d'abord un itinéraire.", "error")
        return redirect(url_for("tours.planner_view"))
    flash(f"{len(stops)} arrêts repris du Plan de Ramassage. "
          "Complétez le chauffeur et la date, puis enregistrez.", "success")
    return render_template("missions/form.html", is_new=True,
                           **_form_context(_blank_mission(stops)))


def _own_driver_id():
    """Identifiant du chauffeur connecté quand il n'est PAS administrateur
    — c'est-à-dire quand sa vue doit être limitée à ses propres missions.
    None pour un administrateur (aucune restriction)."""
    if is_admin():
        return None
    user = current_user()
    return user["id"] if user else None


def _require_mission_access(mission):
    """404 si la mission n'appartient pas au chauffeur connecté. 404 plutôt
    que 403 : inutile de confirmer l'existence d'une mission qu'il n'a pas
    à voir."""
    own = _own_driver_id()
    if own is not None and mission.get("driver_id") != own:
        abort(404)


def _billing_summary(mission):
    """Récapitulatif à copier-coller pour la facturation (affiché sur la
    fiche mission, jamais dans le PDF) :

        NAVETTE 3 - Aller - JJ/MM/AAAA 03h30

        Prise en charge : Ville A, 1 rue de l'Exemple - 2 pax
        Dépose : Ville B, Parking - 6 pax

    Le sens est déduit des arrêts : une dépose unique = aller (on ramasse
    puis on dépose tout le monde au même endroit), une prise en charge
    unique = retour. Un bloc par Billet Collectif ; celui qui repart d'où le
    précédent est arrivé est son retour."""
    blocks, before, direction = [], None, None
    for stops in stops_by_bc(mission.get("stops")) or [[]]:
        n_pickup = sum(1 for s in stops if s["stop_type"] == "prise_en_charge")
        n_dropoff = len(stops) - n_pickup
        if before and n_pickup == n_dropoff and stop_place_label(stops[0]) == stop_place_label(before[-1]):
            direction = "Retour" if direction == "Aller" else "Aller"
        else:
            direction = "Aller" if n_pickup >= n_dropoff else "Retour"
        day = (stops[0]["stop_date"] if before else None) or mission["mission_date"]
        blocks.append(_billing_block(mission, stops, direction, day))
        before = stops
    return "\n\n".join(blocks)


def _billing_block(mission, stops, direction, day):
    """Le récapitulatif d'un Billet Collectif : son en-tête et ses arrêts."""
    number = shuttle_number(mission.get("shuttle_label"))
    # Heure du 1er arrêt du Billet Collectif (pas celle de la prise de service).
    start = stops[0]["stop_time"] if stops else ""
    header = " - ".join([
        # Sans numéro de navette renseigné, on écrit « NAVETTE » tout court
        # plutôt qu'un « NAVETTE X » qui se retrouverait tel quel en facture.
        f"NAVETTE {number}".strip(),
        direction,
        f"{fmt_date_long(day)} {fmt_time(start)}".strip(),
    ])

    lines = []
    for s in stops:
        place = stop_place_label(s)
        if not place:
            continue
        label = "Prise en charge" if s["stop_type"] == "prise_en_charge" else "Dépose"
        lines.append(f"{label} : {place} - {s.get('passenger_count') or 1} pax")
    return header + "\n\n" + "\n".join(lines) if lines else header


@bp.route("/<int:mission_id>")
def detail_mission(mission_id):
    mission = repo.get_mission(mission_id)
    if not mission:
        abort(404)
    _require_mission_access(mission)
    emails = repo.list_email_log(mission_id)
    # ?embed=1 : fiche ouverte dans le panneau flottant d'une mission liée.
    # Seule l'enveloppe de la page change (base.html : ni barre du haut, ni
    # pied de page) — le contenu, lui, est la fiche entière, droits compris.
    embed = bool(request.args.get("embed"))
    linked = _linked_rows_for(repo.get_linked_mission_ids(mission_id)) if is_admin() else []
    # Itinéraires : un lien Maps par trajet, plus celui de l'itinéraire
    # entier sous le tableau. Réservés aux administrateurs, comme
    # l'estimation de durée qui les accompagne (le point d'entrée
    # missions.estimer-duree n'est pas dans auth.DRIVER_ENDPOINTS) — le
    # chauffeur, lui, reçoit l'itinéraire par email.
    itinerary_url = None
    known = MissionPlaces(mission["stops"], mission["legs"])
    vehicles = _mission_vehicles(mission)
    quick_edit = {}
    if is_admin():
        # Arrêts posés sur la carte : leur point remplace le libellé.
        for leg in mission["legs"]:
            leg["route_from"], leg["route_to"] = leg_places(leg) or (None, None)
            leg["maps_url"] = build_leg_maps_url(leg, known)
        itinerary_url = build_mission_itinerary_url(mission["legs"], known)
        # Fenêtres « Changer de chauffeur » / « Changer de véhicule ».
        quick_edit = {"drivers": _driver_choices(mission),
                      "vehicles": _vehicle_choices(vehicles)}
    return render_template("missions/detail.html", mission=mission, emails=emails,
                            mission_vehicles=vehicles, quick_edit=quick_edit,
                            flight=_flight_display(mission),
                            positions=ATTACHMENT_POSITIONS,
                            billing_summary=_billing_summary(mission),
                            legs_summary=legs_time_summary(mission["legs"]),
                            legs_distance=legs_distance_summary(mission["legs"]),
                            itinerary_url=itinerary_url,
                            estimate_url=url_for("missions.estimate_leg_duration"),
                            google_maps_api_key=GOOGLE_MAPS_API_KEY if is_admin() else "",
                            depot_address=DEPOT_ADDRESS,
                            places=places_for_page() if is_admin() else [],
                            stop_points=known.for_page() if is_admin() else [],
                            linked_missions=linked, embed=embed)


def _mission_vehicles(mission):
    """Véhicules qui roulent sur les trajets d'une mission, dans l'ordre de
    leur première apparition : plaque, nom, nombre de trajets et plage
    horaire. Une mission peut en compter plusieurs (changement de véhicule
    en route) : chacun a sa ligne dans la fenêtre « Changer de véhicule ».
    Pauses et relais n'ont pas de véhicule."""
    found = {}
    for leg in mission.get("legs") or []:
        vehicle_id = leg.get("vehicle_id")
        if not vehicle_id or leg.get("is_relay"):
            continue
        entry = found.setdefault(vehicle_id, {
            "id": vehicle_id, "plate": leg.get("vehicle_plate") or "?",
            "name": leg.get("vehicle_name") or "", "legs": 0, "start": None, "end": None,
        })
        entry["legs"] += 1
        start, end = normalize_time(leg.get("start_time")), normalize_time(leg.get("end_time"))
        if entry["start"] is None and is_valid_time(start):
            entry["start"] = start
        if is_valid_time(end):
            entry["end"] = end
    return list(found.values())


def _driver_choices(mission):
    """Chauffeurs proposés par la fenêtre « Changer de chauffeur » : les
    mêmes que le formulaire (fiches actives), plus le chauffeur actuel s'il
    ne l'est plus — la liste doit pouvoir le montrer sélectionné."""
    drivers = repo.list_drivers(include_inactive=False)
    if mission.get("driver") and all(d["id"] != mission["driver_id"] for d in drivers):
        drivers.append(mission["driver"])
    return drivers


def _vehicle_choices(mission_vehicles):
    """Véhicules proposés pour en remplacer un : les véhicules actifs, plus
    ceux de la mission qui ne le sont plus (pour qu'ils restent affichés)."""
    vehicles = repo.list_vehicles(include_inactive=False)
    known = {v["id"] for v in vehicles}
    for v in mission_vehicles:
        if v["id"] not in known:
            vehicles.append({"id": v["id"], "plate": v["plate"], "name": v["name"]})
    return vehicles


def _flight_display(mission):
    """Le vol tel que la fiche l'affiche : icône du sens, phrase de l'OM
    (« Vol AF 1234 : Atterrissage à 14h30 en provenance de … »), lien de
    suivi sur le site de Paris Aéroport, et de quoi le vérifier (sens,
    aéroport). None sans numéro ni heure."""
    if not mission.get("flight_number") and not mission.get("flight_time"):
        return None
    direction = repo.mission_flight_direction(mission)
    airport = repo.mission_airport(mission, direction)
    return {
        "direction": direction or "",
        "airport": airport or "",
        "icon": FLIGHT_DIRECTION_ICONS.get(direction, "✈"),
        "text": flight_summary(mission.get("flight_number"), mission.get("flight_time"),
                               direction, mission.get("flight_city")),
        # Trajet retrouvé s'il manque : le lien mène alors à la fiche du vol.
        "url": paris_aeroport_flight_url(mission.get("flight_number"), mission.get("mission_date"),
                                         direction=direction, route=ensure_flight_route(mission),
                                         airport=airport),
        "fr24_url": _fr24_page_url(mission),
    }


def _fr24_page_url(mission):
    """Bouton Flightradar24 de la fiche. Sur iPhone, l'adresse de
    Flightradar24 elle-même (elle seule ouvre son appli), sauf autour du jour
    du vol : le clic doit alors choisir entre la carte en direct et la fiche."""
    number, day = mission.get("flight_number"), mission.get("mission_date")
    through_us = flightradar24_button_url(number, day)
    return through_us if flight_may_be_live(day) else direct_link(through_us, flightradar24_url(number))


def flightradar24_button_url(number, day, absolute=False):
    """Adresse du bouton Flightradar24 : celle, signée, qui choisit au clic
    entre la carte en direct (vol en l'air) et la fiche du vol. Complète
    (https://…) pour un email. '' sans numéro ou date lisible."""
    params = flightradar24_click_params(number, day)
    if not params:
        return ""
    url = url_for("tracking.flightradar24", **params, _external=absolute)
    host = (request.host or "").split(":")[0]
    if absolute and url.startswith("http://") and host not in ("localhost", "127.0.0.1"):
        url = "https://" + url[len("http://"):]
    return url


def _flight_route(value):
    """« cdg-xxx » -> « CDG-XXX » ; None si ce ne sont pas deux codes IATA."""
    route = (value or "").strip().upper()
    return route if re.fullmatch(r"[A-Z0-9]{3}-[A-Z0-9]{3}", route) else None


@bp.route("/<int:mission_id>/chauffeur", methods=["POST"])
def change_driver(mission_id):
    """Fenêtre « Changer de chauffeur » de la fiche : la mission passe à un
    autre chauffeur, sans repasser par le formulaire. L'ordre de mission
    déjà envoyé ne vaut plus (voir repo.set_mission_driver)."""
    mission = repo.get_mission(mission_id)
    if not mission:
        abort(404)
    retour = redirect(_detail_url(mission_id))
    driver_id = request.form.get("driver_id", type=int)
    driver = repo.get_driver(driver_id) if driver_id else None
    # Mêmes chauffeurs que la liste de la fenêtre : une fiche active, ou
    # celui qui a déjà la mission.
    if not driver or not (driver.get("active") or driver_id == mission["driver_id"]):
        flash("Choisissez un chauffeur dans la liste.", "error")
        return retour
    if repo.set_mission_driver(mission_id, driver_id) is None:
        flash("Chauffeur inchangé.", "success")
        return retour
    old = mission["driver"]
    message = (f"Mission confiée à {driver['last_name']} {driver['first_name']} "
               f"(à la place de {old['last_name']} {old['first_name']}).")
    if mission.get("sent_driver_at") or mission.get("sent_randstad_at"):
        message += " L'ordre de mission déjà envoyé ne vaut plus : pensez à le renvoyer."
    flash(message, "success")
    return retour


@bp.route("/<int:mission_id>/vehicules", methods=["POST"])
def change_vehicles(mission_id):
    """Fenêtre « Changer de véhicule » de la fiche : une ligne par véhicule
    de la mission (vehicle_from[] / vehicle_to[]), chacun remplacé sur tous
    les trajets où il roule."""
    mission = repo.get_mission(mission_id)
    if not mission:
        abort(404)
    current = {v["id"] for v in _mission_vehicles(mission)}
    plates = {v["id"]: v["plate"] for v in repo.list_vehicles()}
    replacements = {}
    for old, new in zip(request.form.getlist("vehicle_from[]"), request.form.getlist("vehicle_to[]")):
        if old.isdigit() and new.isdigit() and int(old) in current and int(new) in plates:
            if int(old) != int(new):
                replacements[int(old)] = int(new)
    changed = repo.replace_mission_vehicles(mission_id, replacements) if replacements else 0
    if not changed:
        flash("Aucun véhicule changé.", "success")
        return redirect(_detail_url(mission_id))
    details = ", ".join(f"{plates.get(old, '?')} → {plates.get(new, '?')}"
                        for old, new in replacements.items())
    message = f"Véhicule changé ({details}) sur {changed} trajet{'s' if changed > 1 else ''}."
    if mission.get("sent_driver_at"):
        message += " L'ordre de mission était déjà parti chez le chauffeur : pensez à le renvoyer."
    flash(message, "success")
    return redirect(_detail_url(mission_id))


@bp.route("/vol")
def flight_lookup():
    """Numéro de vol -> heure et ville (« ✈ Rechercher » du formulaire,
    « ✈ Vérifier » de la fiche), en JSON : le vol trouvé à la date de la
    mission, et ce qu'il faut en reprendre selon le sens — l'heure
    d'atterrissage et la ville de provenance, ou l'heure de décollage et la
    ville de destination. La clé de l'API reste côté serveur."""
    try:
        result = lookup_flight(request.args.get("number"), request.args.get("date"),
                               direction=request.args.get("direction") or "")
    except FlightLookupError as e:
        return jsonify({"ok": False, "error": str(e)}), e.status
    return jsonify({"ok": True, **result})


@bp.route("/vol/par-ville")
def flight_search():
    """Ville et heure -> numéro de vol (« 🔎 Trouver le vol » du formulaire),
    en JSON : les vols entre cette ville et l'aéroport de la mission
    (`airport`, à défaut Roissy et Orly), à la date de la mission, les plus
    proches de l'heure donnée en tête."""
    airports = [a for a in (request.args.get("airport") or "").upper().split(",") if a.strip()]
    try:
        result = search_flights(request.args.get("city"), request.args.get("time"),
                                request.args.get("date"),
                                direction=request.args.get("direction") or "",
                                airports=airports or None)
    except FlightLookupError as e:
        return jsonify({"ok": False, "error": str(e)}), e.status
    return jsonify({"ok": True, **result})


def _detail_url(mission_id, anchor=""):
    """Adresse de la fiche après une action. `embed=1` est reconduit quand
    l'action est partie du panneau flottant d'une mission liée : sans lui, la
    barre de navigation réapparaîtrait à l'intérieur du panneau."""
    url = url_for("missions.detail_mission", mission_id=mission_id,
                  embed=1 if request.args.get("embed") else None)
    return url + anchor


# ---------------------------------------------------------- missions liées
def _parse_ids(values):
    return [int(v) for v in values if v.isdigit()]


def _name_codes(name):
    """Codes en tête d'un nom de mission, en majuscules : « 26ALPHA A »
    -> {'26ALPHA'}. Un nom combiné « 26BETA A + 26ALPHA R »
    compte ses deux parties."""
    return {part.split()[0].upper() for part in (name or "").split("+") if part.split()}


def _link_rows(missions):
    """Missions au format du tableau « Missions liées » et de la fenêtre de
    sélection : textes déjà mis en forme (mêmes formats que la liste des
    OM), affichés tels quels par linked_missions.js."""
    rows = []
    for m in _add_service_times(missions):
        rows.append({
            "id": m["id"],
            "name": m.get("mission_name") or m["reference"],
            "day": day_label(m["mission_date"]),
            "date": fmt_date_long(m["mission_date"]),
            "start": fmt_time(m["service_start"]) or "—",
            "end": fmt_time(m["service_end"]) or "—",
            "driver": f"{m['driver_last_name']} {m['driver_first_name']}",
            "amplitude": fmt_hours_minutes(m["amplitude_minutes"]),
            # Tri du tableau côté navigateur : date, puis prise de service.
            "sort": f"{m['mission_date']} {m['service_start'] or ''}",
            "url": url_for("missions.detail_mission", mission_id=m["id"]),
            "embed_url": url_for("missions.detail_mission", mission_id=m["id"], embed=1),
        })
    return rows


def _linked_rows_for(ids):
    return _link_rows(repo.list_missions(ids=ids, ascending=True)) if ids else []


@bp.route("/a-lier")
def link_candidates():
    """Missions proposées par la fenêtre « Missions liées » (fiche et
    formulaire OM), en JSON : d'abord celles dont le nom commence par le
    même code que la mission en cours (?name=), puis toutes les autres,
    chaque groupe par date et heure de prise de service croissantes.
    ?exclude= écarte la mission elle-même."""
    exclude = request.args.get("exclude", type=int)
    codes = _name_codes(request.args.get("name"))
    rows = _link_rows([m for m in repo.list_missions(ascending=True) if m["id"] != exclude])
    for row in rows:
        row["same_code"] = bool(codes & _name_codes(row["name"]))
    rows.sort(key=lambda row: not row["same_code"])  # tri stable : l'ordre par date tient
    return jsonify({"ok": True, "missions": rows})


@bp.route("/<int:mission_id>/missions-liees", methods=["POST"])
def save_mission_links(mission_id):
    """Enregistre la sélection faite depuis la fiche (dans le formulaire,
    les liens sont enregistrés avec la mission)."""
    if not repo.get_mission(mission_id):
        abort(404)
    repo.set_mission_links(mission_id, _parse_ids(request.form.getlist("linked_mission_ids[]")))
    flash("Missions liées enregistrées.", "success")
    return redirect(_detail_url(mission_id, "#missions-liees"))


@bp.route("/<int:mission_id>/modifier", methods=["GET", "POST"])
def edit_mission(mission_id):
    existing = repo.get_mission(mission_id)
    if not existing:
        abort(404)
    if request.method == "POST":
        data = _mission_form_to_data(request.form)
        error, attachment = _check_form(data)
        if error:
            flash(error, "error")
            data["id"] = mission_id
            data["attachments"] = existing["attachments"]
            return render_template("missions/form.html", is_new=False, mission_id=mission_id,
                                    **_form_context(data))
        repo.update_mission(mission_id, data)
        # Pièces jointes cochées « Retirer » dans le formulaire.
        for attachment_id in _parse_ids(request.form.getlist("remove_attachment_ids[]")):
            att = repo.get_attachment(attachment_id)
            if att and att["mission_id"] == mission_id:
                repo.delete_attachment(attachment_id)
        if attachment:
            repo.add_attachment(mission_id, *attachment)
        flash("Ordre de mission mis à jour.", "success")
        return (_created_return_redirect(mission_id)
                or redirect(url_for("missions.detail_mission", mission_id=mission_id)))
    return render_template("missions/form.html", is_new=False, mission_id=mission_id,
                            **_form_context(existing))


@bp.route("/<int:mission_id>/notes", methods=["POST"])
def save_mission_notes(mission_id):
    """Notes diverses attachées à l'ordre de mission. Réservées aux
    administrateurs (comme toute écriture) et absentes du PDF."""
    mission = repo.get_mission(mission_id)
    if not mission:
        abort(404)
    repo.set_mission_notes(mission_id, request.form.get("notes", "").strip())
    flash("Notes enregistrées.", "success")
    return redirect(_detail_url(mission_id, "#notes"))


@bp.route("/<int:mission_id>/supprimer", methods=["POST"])
def delete_mission(mission_id):
    repo.delete_mission(mission_id)
    flash("Ordre de mission supprimé.", "success")
    return redirect(url_for("missions.list_missions_view"))


@bp.route("/<int:mission_id>/dupliquer", methods=["POST"])
def duplicate_mission(mission_id):
    new_id = repo.duplicate_mission(mission_id)
    if not new_id:
        abort(404)
    flash("Ordre de mission dupliqué — pensez à ajuster la date.", "success")
    return redirect(url_for("missions.edit_mission", mission_id=new_id))


def _return_created_message(start_time):
    replanned = normalize_time(start_time or "")
    if is_valid_time(replanned):
        return (f"Trajet retour créé et lié à l'aller : arrêts inversés et replanifiés à partir de "
                f"{fmt_time(replanned)}, aux mêmes écarts. Vérifiez les trajets — « Générer les "
                f"trajets depuis les arrêts » les refait d'un clic.")
    return "Trajet retour créé et lié à l'aller (arrêts et trajets inversés) — vérifiez date et horaires."


def _created_return_redirect(mission_id):
    """« Enregistrer et créer le retour » : le formulaire vient d'être
    enregistré, la fenêtre a donné date et heure du premier arrêt du retour.
    Renvoie la redirection vers le retour créé, ou None si ce n'est pas ce
    qui a été demandé."""
    # Nom du bouton : envoyé seulement si c'est lui qui a soumis le
    # formulaire, jamais par un « Enregistrer » ordinaire.
    if not request.form.get("create_return"):
        return None
    start_date = request.form.get("create_return_date")
    if not start_date:
        return None
    new_id = repo.create_return_mission(mission_id, start_date=start_date,
                                        start_time=request.form.get("create_return_time"))
    if not new_id:
        return None
    flash(_return_created_message(request.form.get("create_return_time")), "success")
    return redirect(url_for("missions.edit_mission", mission_id=new_id))


@bp.route("/<int:mission_id>/retour", methods=["POST"])
def create_return_mission(mission_id):
    """« Créer le retour » : la fenêtre qui précède demande la date et
    l'heure du premier arrêt du retour, d'où les deux champs."""
    new_id = repo.create_return_mission(mission_id,
                                        start_date=request.form.get("return_date"),
                                        start_time=request.form.get("return_time"))
    if not new_id:
        abort(404)
    flash(_return_created_message(request.form.get("return_time")), "success")
    return redirect(url_for("missions.edit_mission", mission_id=new_id))


@bp.route("/<int:mission_id>/pdf")
def mission_pdf(mission_id):
    mission = repo.get_mission(mission_id)
    if not mission:
        abort(404)
    _require_mission_access(mission)
    try:
        pdf_bytes, filename = generate_mission_pdf(mission_id)
    except PdfGenerationError as e:
        # Aperçu dans la visionneuse (fetch) : l'erreur s'y affiche.
        if wants_json():
            return jsonify({"ok": False, "error": str(e)}), 502
        flash(str(e), "error")
        return redirect(url_for("missions.detail_mission", mission_id=mission_id))
    disposition = "inline" if request.args.get("inline") else "attachment"
    return Response(
        pdf_bytes, mimetype="application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
    )


@bp.route("/<int:mission_id>/bc.pdf")
def mission_bc_pdf(mission_id):
    """Billets Collectifs seuls, en téléchargement (« Télécharger BC ») —
    le PDF complet, lui, reste sur /pdf."""
    mission = repo.get_mission(mission_id)
    if not mission:
        abort(404)
    _require_mission_access(mission)
    try:
        pdf_bytes, filename = generate_bc_pdf(mission_id)
    except PdfGenerationError as e:
        flash(str(e), "error")
        return redirect(url_for("missions.detail_mission", mission_id=mission_id))
    return Response(
        pdf_bytes, mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _read_attachment(form, files):
    """Pièce jointe envoyée avec un formulaire — celui de la fiche, ou le
    formulaire OM qui l'enregistre avec la mission. None sans fichier,
    sinon les arguments de repo.add_attachment (hors mission) : nom,
    contenu (pages choisies seulement), type, position. ValueError avec
    le message à afficher si le fichier est refusé."""
    file = files.get("file")
    if not file or not file.filename:
        return None
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_ATTACHMENT_EXT:
        raise ValueError("Formats acceptés : PDF, PNG, JPG.")
    content = file.read()
    if not content:
        raise ValueError("Fichier vide.")

    filename = secure_filename(file.filename)
    pages_spec = form.get("pages", "").strip()
    if ext == ".pdf" and pages_spec:
        try:
            content = extract_pdf_pages(content, pages_spec)
        except PdfGenerationError as e:
            raise ValueError(f"Sélection de pages invalide : {e}")
        filename = f"{Path(filename).stem}_p{pages_spec.replace(',', '+')}.pdf"

    insert_after_page = form.get("insert_after_page", type=int)
    if insert_after_page is None:
        insert_after_page = POSITION_AFTER_OM
    return filename, content, file.mimetype, insert_after_page


@bp.route("/<int:mission_id>/pieces-jointes", methods=["POST"])
def upload_attachment(mission_id):
    mission = repo.get_mission(mission_id)
    if not mission:
        abort(404)
    try:
        attachment = _read_attachment(request.form, request.files)
    except ValueError as e:
        flash(str(e), "error")
        return redirect(_detail_url(mission_id))
    if attachment is None:
        flash("Aucun fichier sélectionné.", "error")
        return redirect(_detail_url(mission_id))
    repo.add_attachment(mission_id, *attachment)
    flash("Pièce jointe ajoutée.", "success")
    return redirect(_detail_url(mission_id))


@bp.route("/<int:mission_id>/pieces-jointes/<int:attachment_id>/supprimer", methods=["POST"])
def delete_attachment(mission_id, attachment_id):
    att = repo.get_attachment(attachment_id)
    if att and att["mission_id"] == mission_id:
        repo.delete_attachment(attachment_id)
        flash("Pièce jointe supprimée.", "success")
    return redirect(_detail_url(mission_id))


@bp.route("/<int:mission_id>/email", methods=["GET", "POST"])
def email_mission(mission_id):
    mission = repo.get_mission(mission_id)
    if not mission:
        abort(404)
    driver = mission["driver"]

    if request.method == "POST":
        to_list = split_emails(request.form.get("to", ""))
        cc_list = split_emails(request.form.get("cc", ""))
        subject = request.form.get("subject", "").strip()
        body = request.form.get("body", "")
        if not to_list or not subject:
            flash("Au moins un destinataire et un objet sont requis.", "error")
            return redirect(url_for("missions.email_mission", mission_id=mission_id))
        try:
            pdf_bytes, filename = generate_mission_pdf(mission_id)
            send_mission_email(mission_id, to_list, cc_list, subject, body, pdf_bytes, filename)
        except (PdfGenerationError, EmailError) as e:
            flash(f"Échec de l'envoi : {e}", "error")
            return redirect(url_for("missions.email_mission", mission_id=mission_id))
        repo.set_mission_status(mission_id, "envoyé")
        repo.mark_sent_driver(mission_id)
        flash(f"Ordre de mission envoyé à {', '.join(to_list)}.", "success")
        return redirect(url_for("missions.detail_mission", mission_id=mission_id))

    default_subject, default_body = _driver_email_defaults(mission)
    return render_template(
        "missions/email.html", mission=mission, driver=driver,
        default_subject=default_subject, default_body=default_body,
    )


def _itinerary_lines(mission):
    """Les lignes « itinéraire » d'un email au chauffeur : le lien Google
    Maps du trajet complet, puis les arrêts numérotés en liens Waze. Mises
    en forme par email_service._body_to_html — bouton pour le premier,
    pastilles cliquables pour les seconds.

    Partagées par l'email d'ordre de mission et le bouton « Envoyer
    l'itinéraire », pour que le chauffeur retrouve la même présentation.
    Liste vide si la mission n'a pas deux lieux de conduite exploitables."""
    legs = mission.get("legs") or []
    # Arrêts et trajets posés sur la carte : le chauffeur est guidé vers leur point.
    known = MissionPlaces(mission.get("stops"), legs)
    maps_url = build_driver_itinerary_url(legs, known)
    if not maps_url:
        return []
    lignes = [f"Itinéraire : {maps_url}", ""]
    waze = build_driver_waze_urls(legs, known)
    if waze:
        # Arrêts numérotés : l'ordre de passage se lit d'un coup d'oeil, et
        # le numéro fait partie du libellé du lien. Pas de ligne vide entre
        # eux : l'espacement vient des marges du HTML, ce qui le rend
        # régulier d'un client de messagerie à l'autre.
        lignes.append("Waze, arrêt par arrêt :")
        lignes += [f"{rang}. {place} : {url}"
                   for rang, (place, url) in enumerate(waze, start=1)]
        lignes.append("")
    return lignes


def _flight_lines(mission):
    """Le bloc « Suivi du vol » d'un email au chauffeur, juste après
    l'itinéraire : la fiche du vol sur Paris Aéroport (Roissy et Orly
    seulement) et sur Flightradar24. Mises en forme par
    email_service._body_to_html — deux boutons côte à côte. Liste vide sans
    numéro de vol."""
    number = (mission.get("flight_number") or "").strip()
    # Adresse de l'application, signée : au clic, la carte en direct si le
    # vol est en l'air, sinon sa fiche sur Flightradar24.
    fr24 = flightradar24_button_url(number, mission.get("mission_date"), absolute=True)
    if not fr24:
        return []
    display = _flight_display(mission) or {}
    lignes = [f"Suivi du vol {normalize_flight_number(number) or number} :"]
    if display.get("url"):
        lignes.append(f"Suivre sur Paris Aéroport : {display['url']}")
    lignes += [f"Voir sur Flightradar24 : {fr24}", ""]
    return lignes


def _driver_email_defaults(mission):
    """Objet / corps de l'email envoyé au chauffeur d'une mission. Partagé
    entre l'envoi unitaire (page de rédaction) et l'envoi groupé « chaque
    mission à son chauffeur ». Objet : « Ordre de mission du [jour]
    [dd/mm/YYYY] : [prise de service] - [fin de service] ([nom de
    mission]) »."""
    label = fmt_date_full(mission["mission_date"])
    start, end = service_time_range(mission.get("legs") or [])
    name = mission.get("mission_name") or mission["reference"]
    detail = f" : {fmt_time(start)} - {fmt_time(end)} ({name})" if start and end else f" ({name})"
    subject = f"Ordre de mission du {label}{detail}"
    lignes = [
        f"Bonjour {mission['driver']['first_name']},", "",
        f"Veuillez trouver ci-joint votre ordre de mission et le billet collectif "
        f"pour le {label}{detail}.", "",
    ]
    # La case « Envoyer l'itinéraire » de la fiche du chauffeur décide de la
    # présence de ce bloc dans l'email d'ordre de mission ; le bouton
    # « Envoyer l'itinéraire » de la fiche mission, lui, ne s'en soucie pas.
    if mission["driver"].get("send_itinerary"):
        lignes += _itinerary_lines(mission)
    # Puis le suivi du vol, s'il y en a un.
    lignes += _flight_lines(mission)
    lignes += ["Cordialement,", COMPANY["name"]]
    return subject, chr(10).join(lignes)


def _partner_of(mission, cache):
    """Agence d'intérim du chauffeur d'une mission, ou None. `cache` évite
    de relire la même agence pour chaque mission. Une agence effacée entre
    temps est traitée comme « pas d'intérim »."""
    partner_id = (mission["driver"] or {}).get("partner_id")
    if not partner_id:
        return None
    if partner_id not in cache:
        cache[partner_id] = repo.get_partner(partner_id)
    return cache[partner_id]


def _bulk_groups(missions):
    """Missions regroupées par agence d'intérim, dans l'ordre d'apparition
    — un groupe = un email, avec uniquement ses propres missions en pièces
    jointes. Les missions dont le chauffeur n'a pas d'intérim forment un
    groupe de clé 0, sans destinataire pré-rempli."""
    cache, order, par_agence = {}, [], {}
    for m in missions:
        partner = _partner_of(m, cache)
        key = partner["id"] if partner else 0
        if key not in par_agence:
            par_agence[key] = {"key": key, "partner": partner, "missions": []}
            order.append(key)
        par_agence[key]["missions"].append(m)

    groups = []
    for key in order:
        g = par_agence[key]
        subject, body = _bulk_email_defaults(g["missions"], g["partner"])
        g.update({"to": (g["partner"] or {}).get("email") or "", "cc": "",
                  "subject": subject, "body": body})
        groups.append(g)
    return groups


def _groups_from_form(missions, form):
    """Reconstruit les groupes avec ce qui a été saisi, pour ré-afficher la
    page sans perdre les modifications quand un envoi échoue."""
    par_id = {m["id"]: m for m in missions}
    groups = []
    for key in form.getlist("group_keys", type=int):
        ids = form.getlist(f"mission_ids_{key}", type=int)
        partner = repo.get_partner(key) if key else None
        groups.append({
            "key": key, "partner": partner,
            "missions": [par_id[i] for i in ids if i in par_id],
            "to": form.get(f"to_{key}", ""), "cc": form.get(f"cc_{key}", ""),
            "subject": form.get(f"subject_{key}", ""), "body": form.get(f"body_{key}", ""),
        })
    return groups


def _fill_partner_template(text, names, missions_block):
    """Remplace les marqueurs du modèle d'une agence. `str.replace` et non
    `str.format` : le modèle est saisi à la main, une accolade isolée ne
    doit pas faire échouer l'envoi."""
    return ((text or "")
            .replace(chr(13) + chr(10), chr(10))
            .replace("{noms}", names)
            .replace("{missions}", missions_block)
            .replace("{societe}", COMPANY["name"]))


def _bulk_email_defaults(missions, partner=None):
    """Regroupe les missions sélectionnées par chauffeur (ordre
    d'apparition), trie les dates de chacun, et construit l'objet/corps
    par défaut du bouton « Envoyer à l'intérim ». `partner` = l'agence dont
    on applique le modèle ; sans elle, le modèle d'origine (utils.py)."""
    order = []
    groups = {}
    for m in missions:
        driver = m["driver"]
        key = driver["id"]
        if key not in groups:
            groups[key] = {"name": f"{driver['last_name']} {driver['first_name']}", "rows": []}
            order.append(key)
        legs = m.get("legs") or []
        start, end = (fmt_time(legs[0]["start_time"]), fmt_time(legs[-1]["end_time"])) if legs else ("", "")
        # Trajets générés sans les heures : la date seule, pas un tiret isolé.
        time_range = f"{start}-{end}" if start or end else ""
        groups[key]["rows"].append((m["mission_date"], time_range))
    for key in groups:
        groups[key]["rows"].sort(key=lambda r: r[0])

    names = " + ".join(groups[k]["name"] for k in order)

    blocks = []
    for key in order:
        g = groups[key]
        lines = [f"{g['name']} :", ""]
        for mission_date, time_range in g["rows"]:
            row = fmt_date_short(mission_date)
            if time_range:
                row += f" : {time_range}"
            lines.append(row)
        blocks.append("\n".join(lines))
    missions_block = "\n\n".join(blocks)

    partner = partner or {}
    subject = partner.get("email_subject") or DEFAULT_PARTNER_EMAIL_SUBJECT
    body = partner.get("email_body") or DEFAULT_PARTNER_EMAIL_BODY
    return (_fill_partner_template(subject, names, missions_block),
            _fill_partner_template(body, names, missions_block))


@bp.route("/envoi-groupe", methods=["GET", "POST"])
def bulk_email():
    """Sélection multiple sur la liste des missions -> bouton « Envoyer à
    l'intérim ». Les missions sont regroupées par agence d'intérim (celle de
    la fiche Personnel de leur chauffeur) : **un email par agence**, avec
    seulement ses propres missions en pièces jointes (un PDF par mission).
    Destinataire et modèle viennent de la fiche de l'agence (écran
    Partenaires), et restent modifiables avant l'envoi."""
    ids = (request.form if request.method == "POST" else request.args).getlist("mission_ids", type=int)
    missions = [m for m in (repo.get_mission(i) for i in ids) if m]
    if not missions:
        flash("Sélectionnez au moins un ordre de mission.", "error")
        return redirect(url_for("missions.list_missions_view"))

    # Même règle que le bouton de la liste, qui se désactive dans ce cas :
    # sans agence sur la fiche du chauffeur, l'envoi n'a pas de
    # destinataire. Contrôlé ici aussi, l'URL étant atteignable à la main.
    orphelines = [m for m in missions if not (m["driver"] or {}).get("partner_id")]
    if orphelines:
        noms = ", ".join(m.get("mission_name") or m["reference"] for m in orphelines)
        flash(f"Pas d'intérim sur la fiche du chauffeur pour : {noms}. "
              "Renseignez-le dans Ressources → Personnel, ou retirez ces missions "
              "de la sélection.", "error")
        return redirect(url_for("missions.list_missions_view"))

    def page(groups):
        return render_template("missions/bulk_email.html", missions=missions,
                               mission_ids=ids, groups=groups)

    if request.method != "POST":
        return page(_bulk_groups(missions))

    groups = _groups_from_form(missions, request.form)
    incomplets = [g for g in groups if not split_emails(g["to"]) or not g["subject"].strip()]
    if incomplets:
        for g in incomplets:
            nom = g["partner"]["name"] if g["partner"] else "les missions sans intérim"
            flash(f"Destinataire et objet sont requis pour {nom}.", "error")
        return page(groups)

    # Chaque agence est envoyée indépendamment : l'échec de l'une ne prive
    # pas les autres de leur email, et seules les missions réellement
    # parties sont marquées comme envoyées.
    envoyes, echecs = [], []
    for g in groups:
        group_ids = [m["id"] for m in g["missions"]]
        nom = g["partner"]["name"] if g["partner"] else "sans intérim"
        to_list = split_emails(g["to"])
        try:
            attachments = [generate_mission_pdf(m["id"]) for m in g["missions"]]
            send_bulk_email(group_ids, to_list, split_emails(g["cc"]),
                            g["subject"].strip(),
                            g["body"].replace(chr(13) + chr(10), chr(10)), attachments)
        except (PdfGenerationError, EmailError) as e:
            echecs.append(f"{nom} : {e}")
            continue
        for mission_id in group_ids:
            repo.mark_sent_randstad(mission_id)
        envoyes.append(f"{nom} → {', '.join(to_list)} "
                       f"({len(group_ids)} OM)")

    if envoyes:
        flash(f"{len(envoyes)} email(s) envoyé(s) : {' ; '.join(envoyes)}.", "success")
    if echecs:
        flash(f"Échec de l'envoi : {' ; '.join(echecs)}.", "error")
        return page(groups)
    return redirect(url_for("missions.list_missions_view"))


def _reply_subject(subject):
    """« Re: » en tête de l'objet, sans l'empiler si l'objet en porte déjà
    un : c'est ce que les clients de messagerie attendent pour rattacher
    deux messages au même fil."""
    subject = (subject or "").strip()
    return subject if subject[:3].lower() == "re:" else f"Re: {subject}"


@bp.route("/<int:mission_id>/envoyer-itineraire", methods=["POST"])
def send_itinerary(mission_id):
    """Bouton « Envoyer l'itinéraire » de la fiche mission, proposé dès que
    l'ordre de mission est parti chez le chauffeur. Envoie le lien Google
    Maps de la mission en réponse à cet email-là (même objet précédé de
    « Re: », et In-Reply-To quand le mode d'envoi le permet — voir
    email_service) pour que le chauffeur retrouve les deux au même endroit.

    Indépendant de la case « Envoyer l'itinéraire » de la fiche du
    chauffeur : celle-ci ne décide que de la ligne ajoutée d'office à
    l'email d'ordre de mission."""
    mission = repo.get_mission(mission_id)
    if not mission:
        abort(404)
    retour = redirect(_detail_url(mission_id))

    if not mission.get("sent_driver_at"):
        flash("L'ordre de mission n'a pas encore été envoyé au chauffeur : "
              "envoyez-le d'abord, l'itinéraire viendra en réponse.", "error")
        return retour

    driver = mission["driver"]
    to_list = split_emails(driver.get("email"))
    if not to_list:
        flash(f"{driver['last_name']} {driver['first_name']} n'a pas d'email sur sa fiche.", "error")
        return retour

    itineraire = _itinerary_lines(mission)
    if not itineraire:
        flash("Pas d'itinéraire exploitable : il faut au moins deux lieux de conduite "
              "dans les trajets de la mission.", "error")
        return retour

    # Objet repris de l'email réellement parti au chauffeur, pour tomber
    # dans le même fil ; à défaut (journal purgé), celui qu'on aurait mis.
    # Recherche sur la première adresse de la fiche : le journal enregistre
    # tous les destinataires d'un envoi dans un même champ, une seule suffit
    # donc à retrouver l'email d'origine.
    previous = repo.last_email_to(mission_id, to_list[0])
    base_subject = (previous or {}).get("subject") or _driver_email_defaults(mission)[0]
    label = fmt_date_full(mission["mission_date"])
    lignes = [
        f"Bonjour {driver['first_name']},", "",
        f"Voici l'itinéraire de votre mission du {label}.", "",
    ] + itineraire + _flight_lines(mission) + ["Cordialement,", COMPANY["name"]]
    body = chr(10).join(lignes)
    try:
        send_followup_email(
            mission_id, to_list, _reply_subject(base_subject), body,
            in_reply_to=(previous or {}).get("message_id"),
            reply_to_graph_id=(previous or {}).get("provider_message_id"),
        )
    except EmailError as e:
        flash(f"Échec de l'envoi de l'itinéraire : {e}", "error")
        return retour

    flash(f"Itinéraire envoyé à {', '.join(to_list)}, en réponse à son ordre de mission.",
          "success")
    return retour


@bp.route("/<int:mission_id>/prix-visibilite", methods=["POST"])
def toggle_price_visibility(mission_id):
    """Bascule « prix affiché / masqué » de la fiche mission. Masqué, le
    prix disparaît du PDF (pour tout le monde : c'est le document qui part
    au chauffeur et à l'agence) et des écrans pour les non-administrateurs.
    Un administrateur continue de le voir dans l'application.

    Route hors DRIVER_ENDPOINTS : un chauffeur ne peut pas l'appeler."""
    mission = repo.get_mission(mission_id)
    if not mission:
        abort(404)
    hidden = not mission.get("price_hidden")
    repo.set_price_hidden(mission_id, hidden)
    flash("Prix masqué : il n'apparaîtra plus sur le PDF ni pour les chauffeurs."
          if hidden else "Prix affiché : il réapparaît sur le PDF et pour les chauffeurs.",
          "success")
    return redirect(_detail_url(mission_id))


@bp.route("/archiver", methods=["POST"])
def archive_missions():
    """Sélection multiple de l'onglet « Missions passées » -> bouton
    « Archiver » : les missions sortent des onglets À venir / Missions
    passées et basculent dans « Missions archivées », d'où le bouton
    « Désarchiver » les ramène. Rien n'est supprimé, et le planning
    continue de les afficher."""
    ids = request.form.getlist("mission_ids", type=int)
    archiver = request.form.get("archived") != "0"
    retour = url_for("missions.list_missions_view",
                     tab=request.form.get("tab") or "past")
    if not ids:
        flash("Sélectionnez au moins un ordre de mission.", "error")
        return redirect(retour)

    changed = repo.set_missions_archived(ids, archiver)
    verbe = "archivé" if archiver else "désarchivé"
    if changed:
        flash(f"{changed} ordre(s) de mission {verbe}(s).", "success")
    else:
        flash(f"Aucun ordre de mission à {'archiver' if archiver else 'désarchiver'} "
              "dans la sélection.", "error")
    return redirect(retour)


@bp.route("/envoi-chauffeurs", methods=["POST"])
def bulk_email_drivers():
    """Sélection multiple -> un email distinct par mission, adressé au
    chauffeur de cette mission (contrairement à l'envoi à l'intérim qui
    regroupe tout dans un seul email)."""
    ids = request.form.getlist("mission_ids", type=int)
    missions = [m for m in (repo.get_mission(i) for i in ids) if m]
    if not missions:
        flash("Sélectionnez au moins un ordre de mission.", "error")
        return redirect(url_for("missions.list_missions_view"))

    sent, skipped, failed = [], [], []
    for m in missions:
        driver = m["driver"]
        to_list = split_emails(driver.get("email"))
        if not to_list:
            skipped.append(f"{m['reference']} ({driver['last_name']} : pas d'email)")
            continue
        subject, body = _driver_email_defaults(m)
        try:
            pdf_bytes, filename = generate_mission_pdf(m["id"])
            send_mission_email(m["id"], to_list, [], subject, body, pdf_bytes, filename)
        except (PdfGenerationError, EmailError) as e:
            failed.append(f"{m['reference']} : {e}")
            continue
        repo.set_mission_status(m["id"], "envoyé")
        repo.mark_sent_driver(m["id"])
        sent.append(f"{m['reference']} → {', '.join(to_list)}")

    if sent:
        flash(f"{len(sent)} email(s) envoyé(s) : {', '.join(sent)}.", "success")
    if skipped:
        flash(f"Ignoré(s), chauffeur sans email : {', '.join(skipped)}.", "error")
    if failed:
        flash(f"Échec(s) : {'; '.join(failed)}.", "error")
    return redirect(url_for("missions.list_missions_view"))
