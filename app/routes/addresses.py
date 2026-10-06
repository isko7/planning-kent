"""
Adresses prédéfinies : des lieux nommés — une gare, un terminal d'aéroport,
un lycée — avec leur adresse et, au besoin, leurs coordonnées GPS.

Le nom s'utilise partout comme « Dépôt KENT » : choisi dans les suggestions
d'un champ d'adresse (arrêts d'un ordre de mission, Plan de Ramassage), il
s'écrit tel quel, et Google Maps, TomTom et Waze reçoivent à sa place les
coordonnées enregistrées — ou l'adresse, faute de coordonnées. La
correspondance nom -> lieu est dans app/places.py.
"""
from flask import Blueprint, flash, redirect, render_template, request, url_for

from app import repo
from app.config import GOOGLE_MAPS_API_KEY
from app.places import forget_places, format_coordinates, parse_coordinates, place_key
from app.routes.settings import get_address_search_provider

bp = Blueprint("addresses", __name__, url_prefix="/adresses")


def _form_to_data(form):
    return {
        # Espaces en trop retirés : le nom se compare tel quel aux libellés
        # des trajets (places.place_key les ignore, autant ne pas les garder).
        "name": " ".join(form.get("name", "").split()),
        "address": form.get("address", "").strip(),
        "coordinates": form.get("coordinates", "").strip(),
    }


def _errors(data, address_id=None):
    """Contrôle la saisie et range les coordonnées lues dans `data`
    (latitude / longitude). Renvoie la liste des messages d'erreur."""
    errors = []
    name = data["name"]
    if not name:
        errors.append("Le nom est obligatoire.")
    elif "→" in name:
        errors.append("Le nom ne peut pas contenir de flèche « → » : dans un trajet, "
                      "elle sépare le départ de l'arrivée.")
    elif any(place_key(other["name"]) == place_key(name) and other["id"] != address_id
             for other in repo.list_addresses()):
        errors.append(f"Une adresse porte déjà le nom « {name} ».")
    if not data["address"]:
        errors.append("L'adresse est obligatoire.")
    try:
        point = parse_coordinates(data["coordinates"])
    except ValueError as e:
        errors.append(str(e))
        point = None
    data["latitude"], data["longitude"] = point or (None, None)
    return errors


def _context(place, is_new, address_id=None):
    return {
        "place": place, "is_new": is_new, "address_id": address_id,
        "google_maps_api_key": GOOGLE_MAPS_API_KEY,
        "address_search_provider": get_address_search_provider(),
    }


def _with_coordinates(row):
    """Fiche lue en base, avec ses coordonnées écrites comme dans le champ
    du formulaire (vide si elles ne sont pas renseignées)."""
    has_point = row.get("latitude") is not None and row.get("longitude") is not None
    row["coordinates"] = (format_coordinates(row["latitude"], row["longitude"]).replace(",", ", ")
                          if has_point else "")
    return row


@bp.route("/")
def list_addresses_view():
    places = [_with_coordinates(row) for row in repo.list_addresses()]
    return render_template("addresses/list.html", places=places)


@bp.route("/nouveau", methods=["GET", "POST"])
def new_address():
    if request.method == "POST":
        data = _form_to_data(request.form)
        errors = _errors(data)
        if errors:
            for message in errors:
                flash(message, "error")
            return render_template("addresses/form.html", **_context(data, True))
        repo.create_address(data)
        forget_places()
        flash(f"Adresse « {data['name']} » créée.", "success")
        return redirect(url_for("addresses.list_addresses_view"))
    return render_template("addresses/form.html", **_context({}, True))


@bp.route("/<int:address_id>", methods=["GET", "POST"])
def edit_address(address_id):
    place = repo.get_address(address_id)
    if not place:
        flash("Adresse introuvable.", "error")
        return redirect(url_for("addresses.list_addresses_view"))
    if request.method == "POST":
        data = _form_to_data(request.form)
        errors = _errors(data, address_id)
        if errors:
            for message in errors:
                flash(message, "error")
            return render_template("addresses/form.html", **_context(data, False, address_id))
        repo.update_address(address_id, data)
        forget_places()
        flash("Adresse mise à jour.", "success")
        return redirect(url_for("addresses.list_addresses_view"))
    return render_template("addresses/form.html",
                           **_context(_with_coordinates(place), False, address_id))


@bp.route("/<int:address_id>/supprimer", methods=["POST"])
def delete_address(address_id):
    repo.delete_address(address_id)
    forget_places()
    flash("Adresse supprimée.", "success")
    return redirect(url_for("addresses.list_addresses_view"))
