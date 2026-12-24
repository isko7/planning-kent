"""
Devis : le prix d'une prestation d'après ses arrêts.

Une liste d'adresses — saisies, choisies parmi les adresses prédéfinies, ou
lues sur un plan de ramassage comme dans le formulaire d'ordre de
mission — et des tarifs au kilomètre. Le trajet part du dépôt, passe par
les adresses dans l'ordre de la liste et revient au dépôt : il se partage
en transport à vide (dépôt -> première adresse, dernière adresse -> dépôt),
à charge (de la première à la dernière adresse) et total.

Tout se calcule dans le navigateur (static/js/quote.js) : l'itinéraire avec
Google Maps, ou à défaut avec TomTom par le point d'entrée du Plan de
Ramassage (tours.route_view).

« Sauvegarder » enregistre le devis (table quotes) : sa saisie, son nom de
mission, le dernier calcul et le plan chargé. Un devis neuf garde sa saisie
sur l'appareil tant qu'il n'est pas enregistré. « Transformer en OM » ouvre
le formulaire de création d'ordre de mission pré-rempli
(missions.new_mission_from_quote), plan compris.
"""
import json
from pathlib import Path

from flask import (Blueprint, Response, abort, flash, jsonify, redirect, render_template,
                   request, url_for)
from werkzeug.utils import secure_filename

from app import repo
from app.config import COMPANY, GOOGLE_MAPS_API_KEY, TOMTOM_API_KEY
from app.places import place_label, places_for_page
from app.routes.settings import get_address_search_provider
from app.utils import parse_iso_date

bp = Blueprint("quotes", __name__, url_prefix="/devis")

# Google Directions accepte 25 points au plus : le dépôt au départ et à
# l'arrivée, il en reste 23 pour les adresses.
MAX_STOPS = 23
# Le plan de ramassage : mêmes formats que les pièces jointes d'un OM, où il
# finira.
ALLOWED_FILE_EXT = {".pdf", ".png", ".jpg", ".jpeg"}
VAT_FACTOR = 1.1


def _page_context(quote=None):
    return {
        "quote": quote,
        "google_maps_api_key": GOOGLE_MAPS_API_KEY,
        "address_search_provider": get_address_search_provider(),
        "depot_address": f"{COMPANY['address']}, {COMPANY['postal_code']} {COMPANY['city']}",
        "places": places_for_page(),
        "max_stops": MAX_STOPS,
        "tomtom_enabled": bool(TOMTOM_API_KEY),
    }


def _when(value):
    """« 09/10/2026 14:05 » — les dates des devis sont déjà à l'heure de Paris."""
    return value.strftime("%d/%m/%Y %H:%M") if hasattr(value, "strftime") else (value or "")


def _quote_state(quote):
    """Ce que la page relit d'un devis enregistré (quote.js:applyState)."""
    try:
        data = json.loads(quote["data"] or "{}")
    except ValueError:
        data = {}
    mission_date = quote.get("mission_date")
    return {
        "id": quote["id"],
        "name": quote.get("name") or "",
        "mission_date": mission_date.isoformat() if hasattr(mission_date, "isoformat") else (mission_date or ""),
        "data": data if isinstance(data, dict) else {},
        "updated": _when(quote.get("updated_at")),
        "file": {
            "url": url_for("quotes.quote_file", quote_id=quote["id"]),
            "name": quote["file_name"],
            "pages": quote.get("file_pages") or "",
        } if quote.get("file_name") else None,
        "mission": {
            "reference": quote.get("mission_reference") or f"n° {quote['mission_id']}",
            "url": url_for("missions.detail_mission", mission_id=quote["mission_id"]),
        } if quote.get("mission_found") else None,
    }


@bp.route("/")
def list_quotes_view():
    quotes = repo.list_quotes()
    for q in quotes:
        q["updated_label"] = _when(q.get("updated_at"))
        try:
            rows = json.loads(q["data"] or "{}").get("rows") or []
        except (ValueError, AttributeError):
            rows = []
        labels = [place_label(str(r["label"])) for r in rows
                  if isinstance(r, dict) and r.get("label") and not r.get("pass")]
        q["route_label"] = " → ".join(labels[:1] + labels[-1:]) if labels else ""
        q["stop_count"] = len(labels)
        q["price_ttc"] = round(q["price"] * VAT_FACTOR, 2) if q.get("price") is not None else None
    return render_template("quotes/list.html", quotes=quotes)


@bp.route("/nouveau")
def new_quote_view():
    return render_template("quotes/page.html", **_page_context())


@bp.route("/<int:quote_id>")
def quote_view(quote_id):
    quote = repo.get_quote(quote_id)
    if not quote:
        abort(404)
    return render_template("quotes/page.html", **_page_context(_quote_state(quote)))


def _number(text):
    try:
        value = float(str(text).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def _read_quote(form):
    """Le devis envoyé par la page (quote.js:saveQuote). ValueError avec le
    message à afficher si la saisie n'est pas recevable."""
    try:
        state = json.loads(form.get("data") or "")
    except ValueError:
        raise ValueError("Devis illisible : rechargez la page et réessayez.")
    if not isinstance(state, dict) or not isinstance(state.get("rows"), list):
        raise ValueError("Devis illisible : rechargez la page et réessayez.")
    mission_date = form.get("mission_date", "").strip() or None
    if mission_date and not parse_iso_date(mission_date):
        raise ValueError("Date de mission illisible.")
    return {
        "name": form.get("name", "").strip()[:255] or None,
        "mission_date": mission_date,
        "data": json.dumps(state, ensure_ascii=False),
        "km_empty": _number(form.get("km_empty")),
        "km_loaded": _number(form.get("km_loaded")),
        "km_total": _number(form.get("km_total")),
        "price": _number(form.get("price")),
    }


def _read_file(form, files):
    """Le plan joint à l'envoi : (nom, type, contenu, pages), ou None quand
    la page n'en envoie pas (aucun, ou celui déjà enregistré)."""
    file = files.get("file")
    if not file or not file.filename:
        return None
    if Path(file.filename).suffix.lower() not in ALLOWED_FILE_EXT:
        raise ValueError("Plan de ramassage : formats acceptés PDF, PNG, JPG.")
    content = file.read()
    if not content:
        raise ValueError("Plan de ramassage : fichier vide.")
    return (secure_filename(file.filename) or "plan.pdf", file.mimetype, content,
            form.get("pages", "").strip()[:255] or None)


@bp.route("/enregistrer", methods=["POST"])
@bp.route("/<int:quote_id>/enregistrer", methods=["POST"])
def save_quote(quote_id=None):
    """« Sauvegarder », appelé en fetch : répond en JSON."""
    if quote_id is not None and not repo.get_quote(quote_id):
        return jsonify({"ok": False, "error": "Ce devis n'existe plus."}), 404
    try:
        data = _read_quote(request.form)
        file = _read_file(request.form, request.files)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    if quote_id is None:
        quote_id = repo.create_quote(data, file)
    else:
        repo.update_quote(quote_id, data, file, pages=request.form.get("pages", "").strip()[:255] or None)
    return jsonify({
        "ok": True,
        "id": quote_id,
        "url": url_for("quotes.quote_view", quote_id=quote_id),
        "save_url": url_for("quotes.save_quote", quote_id=quote_id),
        "file_url": url_for("quotes.quote_file", quote_id=quote_id),
        "om_url": url_for("missions.new_mission_from_quote", quote_id=quote_id),
    })


@bp.route("/<int:quote_id>/plan")
def quote_file(quote_id):
    file = repo.get_quote_file(quote_id)
    if not file or not file.get("file_content"):
        abort(404)
    return Response(
        file["file_content"], mimetype=file["file_type"] or "application/octet-stream",
        headers={"Content-Disposition": f'inline; filename="{file["file_name"]}"',
                 "Cache-Control": "no-store"},
    )


@bp.route("/<int:quote_id>/supprimer", methods=["POST"])
def delete_quote(quote_id):
    quote = repo.get_quote(quote_id)
    if not quote:
        abort(404)
    repo.delete_quote(quote_id)
    flash(f"Devis « {quote.get('name') or 'sans nom'} » supprimé.", "success")
    return redirect(url_for("quotes.list_quotes_view"))
