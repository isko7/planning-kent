"""
Page « Suivi de vol » : un vol par son numéro, ou les arrivées et départs
d'un aéroport autour d'une heure (app/flight_tracking.py fait les appels).

Formulaires en GET : l'adresse d'un résultat se garde, se partage et se
recharge (bouton « Actualiser »). Ouverte aux administrateurs et aux
chauffeurs (app.auth.DRIVER_ENDPOINTS), qui suivent les vols de leurs
voyageurs.
"""
from flask import Blueprint, abort, redirect, render_template, request, url_for

from app.app_links import app_url, direct_link
from app.flight_tracking import (ARRIVALS, DEPARTURES, airport_board, flightradar24_destination,
                                 flightradar24_signature_ok, track_flight)
from app.flights import FlightLookupError
from app.utils import now_paris

bp = Blueprint("tracking", __name__, url_prefix="/suivi-vol")

# Raccourcis de la recherche par aéroport.
QUICK_AIRPORTS = (("CDG", "Roissy-CDG"), ("ORY", "Orly"), ("BVA", "Beauvais"))


@bp.route("/fr24/<code>/<date>/<sig>")
def flightradar24(code, date, sig):
    """Bouton Flightradar24 (email, page Suivi de vol, fiche mission) : au
    clic, la carte en direct si le vol est en l'air, sinon sa fiche. Publique
    (app.auth.PUBLIC_ENDPOINTS) mais signée : voir flight_tracking."""
    if not flightradar24_signature_ok(code, date, sig):
        abort(404)
    return redirect(app_url(flightradar24_destination(code, date)))


@bp.route("/")
def index():
    args = request.args
    mode = args.get("mode") or ("aeroport" if args.get("aeroport") else "vol")
    if mode not in ("vol", "aeroport"):
        mode = "vol"
    now = now_paris()
    form = {
        "numero": " ".join(args.get("numero", "").split()).upper(),
        "aeroport": " ".join(args.get("aeroport", "").split()),
        # Provenance (arrivées) ou destination (départs) : facultative.
        "autre": " ".join(args.get("autre", "").split()),
        "date": args.get("date") or now.date().isoformat(),
        "heure": args.get("heure") or f"{now.hour:02d}:00",
        "sens": DEPARTURES if args.get("sens") == DEPARTURES else ARRIVALS,
    }
    result = board = error = None
    try:
        if mode == "vol" and form["numero"]:
            result = track_flight(form["numero"], form["date"])
        elif mode == "aeroport" and form["aeroport"]:
            board = airport_board(form["aeroport"], form["date"], form["heure"], form["sens"], form["autre"])
            # Un seul vol trouvé pour cette provenance (ou destination) : son
            # suivi détaillé s'affiche tout de suite, sous le tableau.
            if form["autre"] and len(board["flights"]) == 1:
                only = board["flights"][0]
                try:
                    result = track_flight(only["number"], only["date"] or form["date"])
                except FlightLookupError:
                    result = None
    except FlightLookupError as e:
        error = str(e)
    return render_template("tracking/index.html", mode=mode, form=form, result=result, board=board,
                           error=error, quick_airports=QUICK_AIRPORTS, arrivals=ARRIVALS,
                           departures=DEPARTURES, direct_link=direct_link, refresh_url=url_for("tracking.index", **args))
