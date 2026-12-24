"""
Adresses prédéfinies (écran Adresses), vues comme des lieux nommés.

Le nom d'une adresse prédéfinie s'écrit dans les arrêts, les trajets et le
Plan de Ramassage comme « Dépôt KENT » : c'est un libellé, pas une adresse.
Au moment de parler à Google Maps, TomTom, Waze ou la Base Adresse
Nationale, routing.py lui substitue ce qui a été enregistré — les
coordonnées GPS quand elles sont connues (le point exact : l'entrée d'un
parking, un quai de gare), l'adresse sinon.

Dans un arrêt de Billet Collectif, l'adresse choisie se répartit entre les
colonnes Ville et Adresse (stop_parts) : un nom « Ville - Lieu » se coupe à
son « - » (« Exempleville - Gare » : Exempleville, Gare), un autre nom va
tel quel en Adresse, avec la commune de son adresse en Ville. Les trajets
générés depuis les arrêts écrivent ensuite « Ville, Adresse »
(mission_form.js).

C'est aussi ici que tout libellé de lieu se partage entre sa ville et son
adresse (split_place), pour s'écrire partout « Ville, adresse » : d'après ce
que la mission sait de ses arrêts et de ses trajets (MissionPlaces), sans
interpréter les virgules, et en lisant le texte seulement à défaut.

Un libellé désigne donc une adresse prédéfinie :
- s'il est son nom, casse, accents et espaces en trop mis à part ;
- s'il est « Ville, Lieu » pour un nom « Ville - Lieu » ;
- ou s'il est « VILLE, nom », VILLE étant la commune de son adresse.

Même règle dans le navigateur (static/js/places.js), qui reçoit la liste
toute faite (places_for_page) : les deux côtés doivent reconnaître
exactement les mêmes libellés, et répartir un nom de la même façon.
"""
import logging
import re
import time

from app import repo
from app.utils import (LEG_ARROW, _fold, is_depot, join_place, split_address_city,
                       split_known_city, split_line, stop_city_address)

log = logging.getLogger(__name__)

# La liste est relue en base au plus une fois par CACHE_SECONDS : routing.py
# la consulte pour chaque lieu d'un itinéraire, et le Plan de Ramassage
# géocode ses arrêts depuis plusieurs threads à la fois. Une modification
# faite depuis l'écran Adresses vide le cache (forget_places) ; une autre
# instance du serveur la voit au plus tard au bout de ce délai.
CACHE_SECONDS = 30

# (instant de lecture, adresses) — remplacé d'un bloc, jamais modifié en
# place : un thread qui lit pendant qu'un autre relit la base voit l'ancienne
# liste ou la nouvelle, jamais un mélange.
_cache = (0.0, None)

# Coupure d'un nom « Ville - Lieu ». Espaces compris : un trait d'union seul
# fait partie du nom (« Saint-Malo », « Roissy-en-France »).
STOP_SEPARATOR = " - "


def place_key(text):
    """Clé de comparaison d'un nom de lieu : minuscules, sans accents, un
    seul espace entre les mots. Deux noms de même clé désignent le même
    lieu — c'est aussi ce qui interdit les doublons à l'enregistrement."""
    return " ".join(_fold(text).split())


def format_coordinates(lat, lng):
    """(48.44385, 1.48178) -> « 48.44385,1.48178 » : six décimales au plus,
    zéros inutiles retirés. Même écriture que places.js : le formulaire, qui
    construit ses liens dans le navigateur, et la fiche, qui les reçoit du
    serveur, donnent ainsi le même lien pour le même trajet."""
    return ",".join(f"{float(value):.6f}".rstrip("0").rstrip(".") for value in (lat, lng))


# Un nombre décimal, à point ou à virgule : « 48.4438 », « 1,4817 », « -0.57 ».
_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?")
# Position d'une URL Google Maps collée telle quelle : « …/@48.4438,1.4817,17z ».
_URL_POINT = re.compile(r"@(-?\d+\.\d+),(-?\d+\.\d+)")

COORDINATES_ERROR = ("Coordonnées GPS illisibles : il faut « latitude, longitude » en degrés "
                     "décimaux, par exemple 48.443854, 1.481780.")


def parse_coordinates(text):
    """« 48.443854, 1.481780 » -> (48.443854, 1.48178). Accepte aussi la
    virgule décimale (« 48,4438 ; 1,4817 »), l'espace comme séparateur et
    une URL Google Maps (« …/@48.4438,1.4817,17z »). None si le champ est
    vide ; ValueError si on n'y lit pas un point du globe.

    Arrondi à six décimales, le dixième de mètre : au-delà, ce n'est que du
    bruit de copier-coller. Même lecture que places.js:parsePoint."""
    value = (text or "").strip()
    if not value:
        return None
    in_url = _URL_POINT.search(value)
    numbers = list(in_url.groups()) if in_url else _NUMBER.findall(value)
    if len(numbers) != 2:
        raise ValueError(COORDINATES_ERROR)
    lat, lng = (float(number.replace(",", ".")) for number in numbers)
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError(COORDINATES_ERROR)
    return round(lat, 6), round(lng, 6)


# Un libellé qui n'est que des coordonnées : « 48.4512,1.4623 », points
# décimaux obligatoires. Volontairement strict — « 12 rue X, 45 » ne doit pas
# passer pour un point du globe. C'est ce qu'envoie la page Devis pour un
# point posé sur la carte.
_COORDINATES_ONLY = re.compile(r"^\s*(-?\d{1,2}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)\s*$")


def coordinates_in(text):
    """(lat, lng) si le texte n'est que des coordonnées en degrés décimaux
    (« 48.4512,1.4623 »), None sinon."""
    match = _COORDINATES_ONLY.match(text or "")
    if not match:
        return None
    lat, lng = float(match.group(1)), float(match.group(2))
    return (lat, lng) if -90 <= lat <= 90 and -180 <= lng <= 180 else None


def _stop_point(stop):
    """(lat, lng) posé sur la carte pour cet arrêt, ou None."""
    lat, lng = stop.get("latitude"), stop.get("longitude")
    return (float(lat), float(lng)) if lat is not None and lng is not None else None


class MissionPlaces:
    """Ce qu'une mission sait de ses lieux, par libellé (place_key) :

    - `points` : leur point GPS posé à la main, sur un arrêt ou sur le départ
      / l'arrivée d'un trajet ; il passe avant tout le reste, adresses
      prédéfinies comprises ;
    - `parts` : leur (ville, adresse), prise dans les colonnes de l'arrêt ou
      dans la ville enregistrée avec le trajet. Un trajet qui cite ce lieu
      n'a donc aucune virgule à interpréter, quel que soit l'ordre dans
      lequel il l'écrit ;
    - `cities` : les communes déjà citées, qui départagent un texte ambigu
      (utils.split_line).

    Les trajets d'abord, puis les arrêts ; le premier renseigné gagne. Un
    arrêt y figure sous « Ville, adresse », sous « adresse, Ville » et sous
    son adresse seule. Les fonctions d'itinéraire de routing.py le reçoivent
    en `known` ; le navigateur en a l'équivalent dans places.js."""

    def __init__(self, stops=None, legs=None):
        self.points, self.parts = {}, {}
        self.cities = saved_cities()
        self.records = []  # pour le navigateur (for_page)
        for label, city, point in _leg_ends(legs):
            self.learn(label, split_known_city(label, city), point)
        stops = stops or []
        homes = {}  # adresse seule -> villes : la même adresse peut exister dans deux villes
        for stop in stops:
            city, address = stop_city_address(stop)
            homes.setdefault(place_key(address), set()).add(place_key(city))
        for stop in stops:
            city, address = pair = stop_city_address(stop)
            point = _stop_point(stop)
            self.learn(join_place(city, address), pair, point)
            if city and address:
                self.learn(f"{address}, {city}", pair, point)
                alone = pair if len(homes[place_key(address)]) == 1 else None
                self.learn(address, alone, point)
                self.learn(stop.get("address"), alone, point)

    def learn(self, label, pair=None, point=None):
        """Retient ce qu'on sait de ce libellé : sa (ville, adresse), son
        point GPS. Ce qui est déjà connu n'est pas remplacé."""
        key = place_key(label)
        if not key or not (pair or point):
            return
        if point:
            self.points.setdefault(key, point)
        if pair:
            self.parts.setdefault(key, pair)
            if pair[0]:
                self.cities.add(place_key(pair[0]))
        self.records.append({
            "label": (label or "").strip(),
            "city": pair[0] if pair else None, "address": pair[1] if pair else None,
            "lat": point[0] if point else None, "lng": point[1] if point else None,
        })

    def for_page(self):
        """La même chose pour le navigateur (#kent-stop-points, lu par
        places.js) : les estimations de durée de la fiche s'en servent."""
        return self.records


def _leg_ends(legs):
    """(libellé, ville enregistrée, (lat, lng) posé sur la carte) de chaque
    départ et arrivée de trajet ; ville et point valent None s'ils manquent."""
    for leg in legs or []:
        origin, arrow, destination = (leg.get("label") or "").partition(LEG_ARROW)
        if not arrow:
            continue
        for label, prefix in ((origin, "from"), (destination, "to")):
            lat, lng = leg.get(f"{prefix}_latitude"), leg.get(f"{prefix}_longitude")
            point = (float(lat), float(lng)) if lat is not None and lng is not None else None
            if label.strip():
                yield label.strip(), leg.get(f"{prefix}_city"), point


def _entry(row):
    lat, lng = row.get("latitude"), row.get("longitude")
    point = (float(lat), float(lng)) if lat is not None and lng is not None else None
    address = row.get("address") or ""
    city = split_address_city(address)[1]
    return {
        "id": row["id"], "name": row["name"], "address": address, "city": city,
        "point": point, "key": place_key(row["name"]), "city_key": place_key(city),
    }


def _entries():
    global _cache
    read_at, entries = _cache
    if entries is None or time.monotonic() - read_at > CACHE_SECONDS:
        try:
            entries = [_entry(row) for row in repo.list_addresses()]
        except Exception as e:
            # Base injoignable, table pas encore créée : les itinéraires
            # continuent sans les adresses prédéfinies plutôt que d'échouer.
            log.warning("Lecture des adresses prédéfinies impossible : %s", e)
            entries = entries or []
        _cache = (time.monotonic(), entries)
    return entries


def saved_cities():
    """Communes des adresses prédéfinies (clés place_key)."""
    return {entry["city_key"] for entry in _entries() if entry["city_key"]}


def forget_places():
    """À appeler après toute modification de la table : la consultation
    suivante relit la base."""
    global _cache
    _cache = (0.0, None)


def stop_parts(entry):
    """(adresse, ville) d'un arrêt de Billet Collectif qui cite cette adresse
    prédéfinie. Un nom « Ville - Lieu » se coupe à son premier « - » : la
    Ville d'abord, le Lieu en Adresse. Un autre nom va tel quel en Adresse,
    avec la commune de son adresse en Ville. Même découpage que
    places.js:stopParts, au choix d'une suggestion dans le formulaire."""
    city, sep, rest = entry["name"].partition(STOP_SEPARATOR)
    if sep and city.strip() and rest.strip():
        return rest.strip(), city.strip()
    return entry["name"], entry["city"]


def find_place(label):
    """Adresse prédéfinie que désigne ce libellé de lieu, ou None. Renvoie
    un dict : name, address, city (la commune de l'adresse, peut être vide)
    et point ((lat, lng), ou None sans coordonnées)."""
    key = place_key(label)
    if not key:
        return None
    entries = _entries()
    for entry in entries:
        if entry["key"] == key:
            return entry
    city, sep, rest = (label or "").strip().partition(",")
    if not sep:
        return None
    city_key, rest_key = place_key(city), place_key(rest)
    # « Ville, Lieu » : un arrêt qui a reçu un nom « Ville - Lieu » coupé en
    # deux (stop_parts)…
    split_key = city_key + STOP_SEPARATOR + rest_key
    for entry in entries:
        if entry["key"] == split_key:
            return entry
    # … ou le nom entier en Adresse, avec la commune de l'adresse en Ville.
    for entry in entries:
        if entry["city_key"] and entry["key"] == rest_key and entry["city_key"] == city_key:
            return entry
    return None


def place_point(label, known=None):
    """(lat, lng) connus pour ce libellé, ou None — lieu inconnu, ou adresse
    prédéfinie sans coordonnées GPS. Dans l'ordre : les points de la mission
    (`known`, une MissionPlaces), les adresses prédéfinies, puis un libellé
    qui n'est lui-même que des coordonnées (coordinates_in)."""
    if known:
        point = known.points.get(place_key(label))
        if point:
            return point
    entry = find_place(label)
    if entry:
        return entry["point"]
    return coordinates_in(label)


def split_place(label, known=None):
    """(ville, adresse) d'un libellé de lieu ; ville vide si on ne la connaît
    pas, l'adresse est alors le libellé entier. Dans l'ordre : ce que la
    mission en sait (`known`, une MissionPlaces), l'adresse prédéfinie qu'il
    désigne, et seulement à défaut la lecture du texte (utils.split_line).
    Même règle que places.js:split."""
    text = (label or "").strip()
    if not text or is_depot(text):
        return "", text
    pair = known.parts.get(place_key(text)) if known else None
    if pair:
        return pair
    entry = find_place(text)
    if entry:
        address, city = stop_parts(entry)
        return city, address
    city, address, _ = split_line(text, known.cities if known else saved_cities())
    return (city, address) if city else ("", text)


def place_label(label, known=None):
    """Le libellé remis dans l'ordre « Ville, adresse »."""
    return join_place(*split_place(label, known))


# « Prise de service - Exempleville, 1 rue de l'Exemple » : un lieu derrière
# un intitulé.
SERVICE_LABEL = re.compile(r"^((?:prise|fin) de service\s*-\s*)(.+)$", re.IGNORECASE)


def arrange_legs(mission):
    """Remet les trajets d'une mission en « Ville, adresse → Ville, adresse »,
    quel que soit l'ordre dans lequel ils ont été enregistrés. Fait à la
    lecture (repo.get_mission) : la fiche, le formulaire, les PDF, les emails
    et les liens montrent tous le même libellé. Les textes libres (pause,
    relais, point de contrôle sans flèche) restent tels quels."""
    legs = mission.get("legs") or []
    known = MissionPlaces(mission.get("stops"), legs)
    for leg in legs:
        label = leg.get("label") or ""
        origin, arrow, destination = label.partition(LEG_ARROW)
        service = SERVICE_LABEL.match(label)
        if arrow:
            ends = [split_place(origin, known), split_place(destination, known)]
            leg["label"] = LEG_ARROW.join(join_place(city, address) for city, address in ends)
            # La ville reconnue reste avec le trajet : relu ou réenregistré,
            # son libellé se coupe au même endroit.
            leg["from_city"], leg["to_city"] = [city or None for city, _address in ends]
        elif service:
            leg["label"] = service.group(1) + place_label(service.group(2), known)
    return mission


def places_for_page():
    """La liste telle que la reçoit le navigateur (templates/_places.html,
    lu par static/js/places.js) : de quoi proposer les adresses dans les
    champs de saisie, et faire les mêmes substitutions que routing.py."""
    return [{
        "name": e["name"], "address": e["address"], "city": e["city"],
        "lat": e["point"][0] if e["point"] else None,
        "lng": e["point"][1] if e["point"] else None,
    } for e in _entries()]
