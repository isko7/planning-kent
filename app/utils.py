"""Petits utilitaires de formatage (dates/heures en français)."""
import html
import re
import unicodedata

from markupsafe import Markup
from datetime import date, datetime, timedelta

# Libellé du dépôt utilisé dans les trajets. Ce n'est pas une adresse :
# routing.py lui substitue celle de l'entreprise (COMPANY_* du .env).
DEPOT_LABEL = "Dépôt KENT"

# Modele d'email de l'envoi groupe a une agence d'interim (bouton « Envoyer
# a l'interim » de la liste des missions). Chaque agence en garde une copie
# modifiable dans sa fiche Partenaire ; ces valeurs ne servent que de point
# de depart (nouvelle base, ou champ laisse vide). Trois marqueurs sont
# remplaces au moment de l'envoi (voir missions.py:_bulk_email_defaults) :
#   {noms}     les chauffeurs concernes : « NOM Prénom + NOM Prénom »
#   {missions} le recapitulatif date / horaires, groupe par chauffeur
#   {societe}  le nom de l'entreprise (COMPANY du .env)
PARTNER_EMAIL_FIELDS = ["{noms}", "{missions}", "{societe}"]
DEFAULT_PARTNER_EMAIL_SUBJECT = "Missions pour {noms}"
DEFAULT_PARTNER_EMAIL_BODY = """Bonjour,

Veuillez trouver ci-joint des missions pour {noms} :

{missions}

Vous en souhaitant bonne réception.

Cordialement,
{societe}"""

# ------------------------------------------------------------------ emails
# Une fiche Personnel (comme un champ « Destinataires » d'envoi) peut porter
# plusieurs adresses. Le separateur affiche est le point-virgule — celui
# d'Outlook, donc celui que les utilisateurs copient-collent — mais on
# accepte aussi la virgule et les retours a la ligne a la saisie : mieux
# vaut comprendre ce qui est colle que rejeter la fiche.
_EMAIL_SEPARATORS_RE = re.compile(r"[;,\s]+")
# Volontairement permissif : il s'agit d'attraper les fautes de frappe
# evidentes (adresse sans @, espace au milieu), pas de re-implementer la
# RFC 5322 — c'est le serveur d'envoi qui tranche en dernier ressort.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
EMAIL_SEPARATOR = "; "


def split_emails(raw):
    """Les adresses d'un champ multi-destinataires, dans l'ordre de saisie
    et sans doublon (comparaison insensible a la casse : une meme adresse
    ecrite deux fois ferait partir deux copies du meme email)."""
    adresses, vues = [], set()
    for part in _EMAIL_SEPARATORS_RE.split(raw or ""):
        part = part.strip()
        if not part or part.lower() in vues:
            continue
        vues.add(part.lower())
        adresses.append(part)
    return adresses


def join_emails(adresses):
    """Forme stockee / affichee d'une liste d'adresses."""
    return EMAIL_SEPARATOR.join(adresses)


def normalize_emails(raw):
    """Un champ multi-destinataires remis au propre : separateurs uniformes,
    espaces et doublons retires. C'est sous cette forme qu'on l'enregistre,
    pour que la fiche relue ressemble a ce qu'on en attend."""
    return join_emails(split_emails(raw))


def invalid_emails(raw):
    """Les adresses du champ qui ne ressemblent pas a une adresse email."""
    return [a for a in split_emails(raw) if not _EMAIL_RE.match(a)]


WEEKDAYS_FR = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
             "août", "septembre", "octobre", "novembre", "décembre"]


def parse_iso_date(value):
    """'2026-09-15' -> date(2026, 9, 15). Accepte aussi un objet date/None.

    None pour tout ce qui n'est pas une date ISO, plutôt qu'une exception :
    c'est ce que supposent déjà tous les appelants (« ... if d else "" »).
    Une date abîmée — saisie au format français par un POST forgé, reprise
    d'un import — ne doit pas faire tomber en erreur 500 les écrans qui
    l'affichent, à commencer par le formulaire qui permettrait de la
    corriger. Elle apparaît vide, et se ressaisit."""
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def now_paris():
    """Date et heure courantes à Paris. Le serveur tourne en UTC (Vercel) :
    sans correction, une mission qui se termine à 23h50 serait considérée
    comme passée dès 21h50 en France (voir la liste des OM, onglet
    « Missions passées »)."""
    # Import local : ical_service ne dépend de rien, mais utils est importé
    # très tôt (filtres Jinja) — on évite d'y ajouter une dépendance au
    # chargement.
    from app.ical_service import paris_utc_offset_hours
    utc_now = datetime.utcnow()
    return utc_now + timedelta(hours=paris_utc_offset_hours(utc_now.date()))


def fmt_time(hhmm):
    """'11:00' -> '11h00'. Laisse passer une chaîne déjà au format 11h00."""
    if not hhmm:
        return ""
    return hhmm.replace(":", "h")


_TIME_PATTERN = re.compile(r"^(\d{1,2})\s*[:hH]\s*(\d{1,2})$")
_STRICT_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def normalize_time(value):
    """'11h00', '11:00', '9h5' -> '11:00' (HH:MM zero-paddé). Le champ de
    trajet (formulaire OM) est un champ texte libre : rien n'empêche de
    taper le séparateur 'h' qu'on voit partout ailleurs dans l'appli
    (fmt_time) plutôt que ':'. Une valeur qui ne ressemble pas à une heure
    (vide, texte libre type note du chauffeur) est renvoyée telle quelle,
    sans y toucher — seul le séparateur/zéro-padding est corrigé."""
    if not value:
        return value
    m = _TIME_PATTERN.match(value.strip())
    if not m:
        return value
    h, mn = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mn <= 59):
        return value
    return f"{h:02d}:{mn:02d}"


def is_valid_time(value):
    """Vrai si `value` est strictement au format HH:MM (00-23:00-59)."""
    return bool(value) and bool(_STRICT_TIME_PATTERN.match(value))


def service_time_range(legs):
    """Heure de prise de service / fin de service d'une mission : première
    et dernière heure valide parmi ses trajets, dans l'ordre. Ignore les
    points de contrôle sans horaire exploitable (ex. « Prise de service »
    laissée vide, remplie à la main par le chauffeur). (None, None) si
    aucun trajet horodaté."""
    timed = []
    for leg in legs or []:
        s, e = normalize_time(leg.get("start_time")), normalize_time(leg.get("end_time"))
        if is_valid_time(s) and is_valid_time(e):
            timed.append((s, e))
    if not timed:
        return None, None
    return timed[0][0], timed[-1][1]


def _to_minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def legs_time_summary(legs):
    """Amplitude / temps de conduite / temps de pause d'une mission, à
    partir de ses trajets (même calcul que le récap en direct du
    formulaire OM, mission_form.js) :
    - amplitude : prise de service -> fin de service (service_time_range).
    - conduite  : somme des trajets avec un véhicule réel affecté (hors
      relais et points de contrôle).
    - pause     : amplitude - conduite, c'est-à-dire le reste du temps de
      service qui n'est pas passé à conduire (attente, relais...) — ce
      n'est pas une saisie séparée, juste le complément.
    None si pas assez d'horaires pour calculer l'amplitude. Le modulo 1440
    (minutes/jour) gère les missions de nuit qui passent minuit (ex. prise de
    service 19h00, fin de service 02h30 -> 7h30 d'amplitude, pas -16h30)."""
    start, end = service_time_range(legs)
    if start is None:
        return None
    amplitude = (_to_minutes(end) - _to_minutes(start)) % 1440
    driving = 0
    for leg in legs or []:
        if leg.get("is_relay") or leg.get("is_checkpoint") or not leg.get("vehicle_id"):
            continue
        s, e = normalize_time(leg.get("start_time")), normalize_time(leg.get("end_time"))
        if is_valid_time(s) and is_valid_time(e):
            driving += (_to_minutes(e) - _to_minutes(s)) % 1440
    return {"amplitude": amplitude, "driving": driving, "pause": max(0, amplitude - driving)}


def legs_distance_summary(legs):
    """Distances d'une mission, en mètres, à partir des distances estimées
    de ses trajets (mission_legs.distance_m) :
    - total     : dépôt -> dépôt, c'est-à-dire la somme de tous les trajets.
    - à vide    : les trajets dont une extrémité est le dépôt (aller au
      premier point, retour du dernier point) — personne à bord.
    - transport : le reste, du premier au dernier point de la prestation.

    Le sens se lit dans le libellé (« A → B ») : un côté qui désigne le
    dépôt (is_depot, accents et casse indifférents) marque un trajet à
    vide. Les trajets sans distance estimée (point de contrôle, pause,
    libellé libre) sont ignorés. None si aucun trajet n'est estimé — il n'y
    a alors rien à afficher, et surtout pas « 0 km »."""
    total = empty = 0
    known = False
    for leg in legs or []:
        meters = leg.get("distance_m")
        if meters is None:
            continue
        known = True
        total += meters
        sides = (leg.get("label") or "").split(" → ")
        if len(sides) == 2 and any(is_depot(side) for side in sides):
            empty += meters
    if not known:
        return None
    return {"total": total, "empty": empty, "transport": total - empty}


def fmt_km(meters):
    """125400 -> '125 km'. None/manquant -> '—'. L'espace est insécable :
    un nombre ne doit pas se retrouver séparé de son unité en fin de ligne."""
    if meters is None:
        return "—"
    return f"{round(meters / 1000)} km"


def fmt_hours_minutes(minutes):
    """125 -> '2h05'. None/manquant -> '—' (même format que
    formatHoursMinutes en JS, mission_form.js)."""
    if minutes is None:
        return "—"
    h, m = divmod(int(round(minutes)), 60)
    return f"{h}h{m:02d}"


def fmt_date_short(value):
    """date ou 'YYYY-MM-DD' -> '15/09/26'."""
    d = parse_iso_date(value)
    return d.strftime("%d/%m/%y") if d else ""


def fmt_date_long(value):
    """date ou 'YYYY-MM-DD' -> '15/09/2026'."""
    d = parse_iso_date(value)
    return d.strftime("%d/%m/%Y") if d else ""


def day_label(value):
    d = parse_iso_date(value)
    return WEEKDAYS_FR[d.weekday()] if d else ""


def fmt_date_full(value):
    """date ou 'YYYY-MM-DD' -> 'mardi 08/09/2026' (jour en minuscule, comme
    dans une phrase — utilisé pour l'objet/corps des emails)."""
    d = parse_iso_date(value)
    return f"{WEEKDAYS_FR[d.weekday()].lower()} {d.strftime('%d/%m/%Y')}" if d else ""


def fmt_day_header(value):
    """date ou 'YYYY-MM-DD' -> 'Lundi 14 septembre' (en-tête de jour du
    planning hebdomadaire)."""
    d = parse_iso_date(value)
    return f"{WEEKDAYS_FR[d.weekday()]} {d.day} {MONTHS_FR[d.month - 1]}" if d else ""


def _fold(text):
    """Minuscules sans accents, pour comparer « Dépôt » et « Depot »."""
    decomposed = unicodedata.normalize("NFD", (text or "").strip().lower())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def is_depot(text):
    """Vrai si le libellé désigne le dépôt, quelle que soit la casse ou la
    présence des accents (la génération automatique écrit « Dépôt KENT »,
    mais une saisie manuelle peut donner « Depot KENT »)."""
    return _fold(text) == _fold(DEPOT_LABEL)


# ------------------------------------------------- « Ville, adresse »
# Partout dans l'application, un lieu s'écrit « Ville, adresse ». Sa ville et
# son adresse sont connues séparément dès qu'on peut les avoir : colonnes de
# l'arrêt, ville du trajet (mission_legs.from_city / to_city), suggestion
# choisie. Ce qui suit ne sert qu'aux textes d'une seule ligne dont on ne sait
# rien de plus — saisie libre, anciennes fiches —, écrits dans un ordre ou
# dans l'autre :
#   BAN     « 12 Rue de l'Exemple 00000 Exempleville »
#   Google  « 12 Rue de l'Exemple, 00000 Exempleville, France »
#   saisie  « 12, rue de l'Exemple, Exempleville » ou « Exempleville, 12 rue… »
# Une adresse contient souvent des virgules : aucune n'est prise pour la
# séparation sans que ce qu'elle isole puisse être une commune.
#
# Même règle dans le navigateur (static/js/places.js:splitText), qui reçoit
# les listes de mots ci-dessous dans la page (templates/_places.html).

# Mots par lesquels commence une voie ou un complément d'adresse, jamais une
# commune. Sans eux, « 12, rue des Fleurs, Bâtiment B » ferait de « Bâtiment
# B » une ville : mieux vaut une Ville vide, que l'on complète à la main,
# qu'une fausse commune recopiée sur les documents.
STREET_WORDS = (
    "rue", "r", "avenue", "av", "ave", "boulevard", "bd", "bld", "blvd", "place", "pl",
    "chemin", "ch", "che", "route", "rte", "allee", "allees", "all", "impasse", "imp",
    "square", "sq", "quai", "cours", "passage", "sentier", "ruelle", "esplanade", "promenade",
    "rond-point", "rond point", "faubourg", "fbg", "lieu-dit", "lieudit", "lieu dit", "hameau",
    "voie", "autoroute", "sortie", "parvis", "venelle", "traverse", "carrefour",
    "batiment", "bat", "immeuble", "residence", "terminal", "terminaux", "hall", "porte",
    "entree", "escalier", "etage", "appartement", "appt", "lot", "zone", "zi", "za", "zac",
    "parking", "aile", "niveau", "bp", "cs", "acces", "portail", "face", "devant", "derriere",
    "angle", "chez", "monsieur", "madame", "mr", "mme", "mlle", "m",
)
# Mots par lesquels commence le nom d'un lieu : pas une commune non plus,
# mais ce qu'on cherche des yeux quand aucune ville n'est connue (le PDF le
# met en gras). « Château » et « Port » n'y sont pas : trop de communes
# commencent ainsi.
VENUE_WORDS = (
    "aeroport", "airport", "aerogare", "heliport", "gare", "station", "arret", "metro", "rer",
    "tram", "bus", "hotel", "auberge", "restaurant", "brasserie", "cafe", "camping", "gite",
    "domaine", "ferme", "chateau de", "palais", "lycee", "college", "ecole", "universite",
    "campus", "faculte", "creche", "cfa", "iut", "hopital", "clinique", "ehpad", "foyer",
    "maison", "tour", "mairie", "prefecture", "tribunal", "commissariat", "gendarmerie",
    "caserne", "poste", "office", "eglise", "cathedrale", "basilique", "abbaye", "temple",
    "mosquee", "synagogue", "cimetiere", "stade", "gymnase", "piscine", "salle", "parc",
    "centre", "espace", "musee", "theatre", "cinema", "galerie", "magasin", "supermarche",
    "hypermarche", "garage", "entreprise", "societe", "usine", "depot", "hangar", "club",
)

_COUNTRY_SUFFIX = re.compile(r",\s*France\s*$", re.IGNORECASE)
# « 12 Rue de l'Exemple 00000 Exempleville », « 00000 Exempleville » : ce qui
# suit un code postal est la commune.
_POSTCODE_CITY = re.compile(r"^(?:(?P<street>.*?)[\s-]+)?(?P<postcode>\d{5})\s+(?P<city>\D.*)$")
# Chiffres qu'une commune peut porter : code postal, département entre
# parenthèses, Cedex, arrondissement.
_CITY_NUMBERS = re.compile(r"^\d{5}\s+|\s+\d{5}$|\s*\(\d{2,5}\)$|\s+cedex(?:\s+\d{1,2})?$",
                           re.IGNORECASE)
_DISTRICT = re.compile(r"^(?:paris|lyon|marseille)\s+\d{1,2}\s*(?:er|e|eme)?(?:\s+arrondissement)?$")


def _starts_with_word(text, words):
    """Le texte commence-t-il par l'un de ces mots (accents, casse et points
    d'abréviation mis à part) ?"""
    head = " ".join(_fold(text).replace(".", " ").split()) + " "
    return any(head.startswith(word + " ") for word in words)


def looks_like_city(text):
    """Ce morceau d'adresse peut-il être une commune ? Un numéro
    (« Terminal 3 »), un mot de voie ou de lieu (« rue », « gare ») dit que
    non. Ce n'est qu'un garde-fou : le doute profite à l'adresse entière."""
    text = (text or "").strip()
    if _DISTRICT.match(_fold(text)):
        return True
    name = _CITY_NUMBERS.sub("", text).strip()
    if len(re.sub(r"[^a-z]", "", _fold(name))) < 2 or re.search(r"\d", name):
        return False
    return not _starts_with_word(name, STREET_WORDS + VENUE_WORDS)


def _city_key(text):
    """Clé de comparaison d'une commune, code postal mis à part."""
    return " ".join(_fold(bare_city(text)).split())


def bare_city(text):
    """La commune sans son code postal : « 00000 Exempleville » -> « Exempleville »."""
    return re.sub(r"^\d{5}\s+|\s+\d{5}$", "", (text or "").strip())


def split_line(text, cities=()):
    """Un lieu écrit sur une ligne -> (ville, adresse, ville_en_tete), la
    ville vide si rien n'en désigne une — l'adresse est alors le texte entier.

    Dans l'ordre : ce qui suit un code postal ; sinon le premier morceau
    (« Exempleville, 12, rue de l'Exemple ») ou le dernier (« 12, rue de
    l'Exemple, Exempleville »), selon celui qui peut être une commune. Si les
    deux le peuvent, le premier l'emporte, c'est l'ordre de l'application —
    sauf si seul le dernier fait partie des communes déjà connues (`cities`,
    en clés _city_key : villes des arrêts, des adresses prédéfinies), ou si le
    texte finit par « France », la signature de Google."""
    raw = (text or "").strip()
    value = _COUNTRY_SUFFIX.sub("", raw)
    foreign_order = value != raw
    value = value.strip(" ,")
    parts = [part.strip() for part in value.split(",") if part.strip()]

    for i, part in enumerate(parts):
        match = _POSTCODE_CITY.match(part)
        if not match or not re.search(r"[^\W\d_]", match.group("city")):
            continue
        city = match.group("city").strip()
        street = (match.group("street") or "").strip()
        rest = [p for p in parts[:i] + [street] + parts[i + 1:] if p and _city_key(p) != _city_key(city)]
        return (city, ", ".join(rest), i == 0 and not street) if rest else ("", value, False)

    if len(parts) < 2:
        return "", value, False
    first, last = looks_like_city(parts[0]), looks_like_city(parts[-1])
    if first and last:
        known_last = _city_key(parts[-1]) in cities and _city_key(parts[0]) not in cities
        first = not (foreign_order or known_last)
    if first:
        return bare_city(parts[0]), ", ".join(parts[1:]), True
    if last:
        return bare_city(parts[-1]), ", ".join(parts[:-1]), False
    return "", value, False


def split_venue(address):
    """(nom de lieu, reste) d'une adresse sans ville connue qui commence par
    un lieu : « Aéroport de l'Exemple, Terminal 1 » -> (« Aéroport de
    l'Exemple », « Terminal 1 »). Nom vide sinon."""
    head, comma, rest = (address or "").partition(",")
    if comma and rest.strip() and _starts_with_word(head, VENUE_WORDS):
        return head.strip(), rest.strip()
    return "", address


def split_address_city(text, cities=()):
    """(adresse, ville) d'un lieu écrit sur une ligne, pour les deux colonnes
    d'un arrêt : « 12 Rue de l'Exemple 00000 Exempleville » -> (« 12 Rue de
    l'Exemple », « Exempleville »). Le code postal n'a pas de colonne sur un
    arrêt : il sert de repère puis disparaît. Rien de reconnaissable : tout va
    dans l'adresse, la ville reste vide."""
    city, address, _ = split_line(text, cities)
    return address, city


def join_place(city, address):
    """« Ville, adresse », ou l'un des deux si l'autre manque."""
    city, address = (city or "").strip(), (address or "").strip()
    return f"{city}, {address}" if city and address else city or address


def place_line(text):
    """Un lieu écrit sur une ligne, remis dans l'ordre « Ville, adresse »."""
    city, address, _ = split_line(text)
    return join_place(city, address)


def natural_address(text, cities=()):
    """Le même dans l'ordre postal, « adresse, ville », celui qu'attendent
    Google, la BAN et TomTom. Un texte déjà dans cet ordre est rendu tel
    quel, code postal compris."""
    city, address, city_first = split_line(text, cities)
    if not city or not address or not city_first:
        return (text or "").strip()
    postcode = re.search(r"^\s*(\d{5})\s", text)
    return f"{address}, {postcode.group(1) + ' ' if postcode else ''}{city}"


def split_known_city(text, city):
    """(ville, adresse) d'un « Ville, adresse » dont la ville est connue
    (enregistrée avec le trajet, envoyée par le formulaire) : aucune virgule
    n'est à deviner. None si le texte ne commence pas par cette ville — il a
    été retouché depuis."""
    text, city = (text or "").strip(), (city or "").strip()
    if not city:
        return None
    head, rest = text[:len(city)], text[len(city):].strip()
    if _fold(head) != _fold(city) or not rest.startswith(",") or not rest.strip(" ,"):
        return None
    return head, rest.strip(" ,")


def fmt_week_range(monday):
    """date du lundi -> '14 – 20 septembre 2026' (gère mois/année différents
    entre le lundi et le dimanche de la même semaine, ex. 'décembre 2026'
    -> 'janvier 2027')."""
    d = parse_iso_date(monday)
    if not d:
        return ""
    sunday = d + timedelta(days=6)
    if d.year != sunday.year:
        left = f"{d.day} {MONTHS_FR[d.month - 1]} {d.year}"
    elif d.month != sunday.month:
        left = f"{d.day} {MONTHS_FR[d.month - 1]}"
    else:
        left = f"{d.day}"
    right = f"{sunday.day} {MONTHS_FR[sunday.month - 1]} {sunday.year}"
    return f"{left} – {right}"


# Palette par défaut assignée aux chauffeurs sans couleur personnalisée
# (répartition round-robin sur l'id) : couleurs distinctes et lisibles en
# texte blanc, pensées pour un calendrier (pas trop pâles, pas trop criardes).
DRIVER_COLOR_PALETTE = [
    "#1d63d8", "#d6293a", "#1e8a5f", "#b8590a", "#6e3fbf",
    "#0f9aa8", "#c2185b", "#5d7a1f", "#a8471f", "#3457b2",
]


def driver_color(driver):
    """Couleur d'affichage d'un chauffeur : celle choisie sur sa fiche, ou
    une couleur de la palette par défaut assignée à partir de son id (stable
    tant que le chauffeur n'est pas supprimé/recréé)."""
    if not driver:
        return DRIVER_COLOR_PALETTE[0]
    color = (driver.get("color") or "").strip()
    if color:
        return color
    return DRIVER_COLOR_PALETTE[(driver.get("id") or 0) % len(DRIVER_COLOR_PALETTE)]


# ------------------------------------------------ replanification (retour)
def _respace_times(stops, start_minutes):
    """Heures des arrêts d'un aller repris à l'envers, réancrées sur
    `start_minutes`, écarts conservés.

    La suite est décroissante, chaque écart est donc pris en valeur absolue :
    le retour enchaîne les mêmes tronçons dans l'autre sens, donc les mêmes
    durées (45 min, 1 h 20 puis 2 h à l'aller donnent 2 h, 1 h 20 puis 45 min
    au retour) — et les mêmes attentes, si longues soient-elles.

    Deux arrêts à des dates différentes comptent les jours qui les séparent.
    À la même date, une heure qui remonte de plus de 12 heures est lue comme
    un passage de minuit (00:40 puis 23:30 font 1 h 10, pas 22 h 50).

    Renvoie des minutes depuis minuit du premier jour (donc au-delà de 1440
    si la tournée passe minuit), et None là où il n'y avait pas d'heure.
    """
    out = []
    elapsed = 0
    previous = previous_day = None
    for stop in stops:
        value = normalize_time(stop.get("stop_time") or "")
        minutes = _to_minutes(value) if is_valid_time(value) else None
        if minutes is not None:
            day = parse_iso_date(stop.get("stop_date"))
            if previous is not None:
                back = previous - minutes
                if day and previous_day and day != previous_day:
                    back += (previous_day - day).days * 1440
                elapsed += 1440 + back if -1440 < back < -720 else abs(back)
            previous, previous_day = minutes, day
        out.append(start_minutes + elapsed if minutes is not None else None)
    return out


def reschedule_stops(stops, start_date, start_time):
    """Replanifie des arrêts : le premier passe à `start_time` le
    `start_date`, les suivants gardent leurs écarts (voir _respace_times).
    Modifie `stops` sur place et renvoie le décalage appliqué, en minutes
    (utile pour suivre le reste de la mission), ou None si rien n'a bougé."""
    day = parse_iso_date(start_date)
    start = normalize_time(start_time or "")
    if not day or not is_valid_time(start):
        return None
    start_minutes = _to_minutes(start)
    times = _respace_times(stops, start_minutes)
    shift = None
    for stop, total in zip(stops, times):
        if total is None:
            stop["stop_date"] = day.isoformat()
            continue
        if shift is None:
            shift = start_minutes - _to_minutes(normalize_time(stop["stop_time"]))
        stop["stop_date"] = (day + timedelta(days=total // 1440)).isoformat()
        stop["stop_time"] = f"{(total % 1440) // 60:02d}:{total % 60:02d}"
    return shift


# Même flèche que les libellés de trajet du formulaire
# (mission_form.js) et de routing.py.
LEG_ARROW = " → "


def stop_city_address(stop):
    """(ville, adresse) d'un arrêt : ses deux colonnes. Ville laissée vide,
    elle est cherchée dans l'adresse, où elle a pu être tapée."""
    city = (stop.get("city") or "").strip()
    address = (stop.get("address") or "").strip()
    if city:
        return city, address
    found, rest, _ = split_line(address)
    return (found, rest) if found else ("", address)


def stop_place_label(stop):
    """Libellé d'un arrêt, sur la fiche comme dans un trajet : « Ville,
    adresse », ou l'un des deux si l'autre manque. Même règle que le bouton
    « Générer les trajets depuis les arrêts » (stop_point.js:stopLabel)."""
    return join_place(*stop_city_address(stop))


def _place_key(text):
    """Comparaison d'un lieu sans tenir compte de la casse, des accents ni
    des espaces."""
    return " ".join(_fold(text or "").split())


def stops_by_bc(stops):
    """Les arrêts d'une mission, un groupe par Billet Collectif, dans l'ordre
    de leur numéro (`bc_number`, 1 s'il manque)."""
    groups = {}
    for stop in stops or []:
        groups.setdefault(stop.get("bc_number") or 1, []).append(stop)
    return [groups[number] for number in sorted(groups)]


def renumber_bcs(stops):
    """Numérote les Billets Collectifs 1, 2, 3… dans l'ordre où ils se
    présentent, et renvoie les arrêts rangés BC par BC."""
    numbers = {}
    for stop in stops:
        stop["bc_number"] = numbers.setdefault(stop.get("bc_number") or 1, len(numbers) + 1)
    return sorted(stops, key=lambda stop: stop["bc_number"])


def _stop_moments(stops):
    """Le moment de chaque arrêt d'un BC, en minutes, jamais avant celui de
    l'arrêt qui le précède : l'ordre du BC est celui de la saisie. Une heure
    qui recule de plus de 12 heures a passé minuit. Sans heure, un arrêt suit
    le précédent, à défaut le suivant ; un BC sans aucune heure vient après
    les autres."""
    moments, previous = [], None
    for stop in stops:
        time = normalize_time(stop.get("stop_time") or "")
        if is_valid_time(time):
            day = parse_iso_date(stop.get("stop_date"))
            moment = (day.toordinal() if day else 0) * 1440 + _to_minutes(time)
            if previous is not None and moment < previous:
                moment = max(previous, moment + 1440) if previous - moment > 720 else previous
            previous = moment
        moments.append(previous)
    first = next((m for m in moments if m is not None), float("inf"))
    return [first if m is None else m for m in moments]


def chronological_stops(stops):
    """Les arrêts de tous les Billets Collectifs d'une mission, dans l'ordre
    de passage. Même règle que bc_blocks.js:tripStops, d'où le formulaire tire
    les trajets."""
    groups = stops_by_bc(stops)
    if len(groups) < 2:
        return list(stops or [])
    timed = [pair for group in groups for pair in zip(_stop_moments(group), group)]
    return [stop for _moment, stop in sorted(timed, key=lambda pair: pair[0])]


def _trip_places(stops):
    """Les lieux de passage — { label, time, stops } — d'arrêts pris dans
    l'ordre de passage. Deux arrêts qui se suivent au même endroit et à la
    même heure (deux BC pris en charge ensemble) n'en font qu'un, comme dans
    bc_blocks.js:tripStops."""
    places = []
    for stop in stops or []:
        label, time = stop_place_label(stop), normalize_time(stop.get("stop_time") or "")
        here = places[-1] if places else None
        if here and _place_key(here["label"]) == _place_key(label) and (
                (time and time == here["time"])
                or (here["stops"][0].get("stop_type") == stop.get("stop_type")
                    and not (time and here["time"]))):
            here["time"] = here["time"] or time
            here["stops"].append(stop)
        else:
            places.append({"label": label, "time": time, "stops": [stop]})
    return places


def retime_legs_from_stops(legs, stops):
    """Recale les heures des trajets sur celles des arrêts, exactement comme
    le bouton « Générer les trajets depuis les arrêts » du formulaire.

    Un trajet « A → B » prend l'heure de l'arrêt A en début et celle de
    l'arrêt B en fin. Le dépôt n'étant pas un arrêt, les heures qui le
    concernent restent vides : c'est le chauffeur qui renseigne sa prise et
    sa fin de service. Les lignes sans flèche (prise/fin de service, pause,
    relais) sont vidées — elles se rapportaient à l'ancien horaire —, sauf
    l'attente sur place entre deux arrêts au même endroit (déposer un groupe,
    le reprendre plus tard) : elle va de l'un à l'autre.

    Sert au trajet retour : ses trajets sont ceux de l'aller dans l'ordre
    inverse, leurs heures d'origine n'ont donc plus aucun sens. `stops` est
    dans l'ordre de passage. Modifie `legs` sur place."""
    arrets = _trip_places(stops)
    suivant = 0       # prochain arrêt attendu, dans l'ordre des trajets
    precedent = ""    # heure de l'arrêt d'où part le trajet courant
    arrive = False    # le trajet d'avant a mené à l'arrêt attendu
    for leg in legs or []:
        label = leg.get("label") or ""
        if LEG_ARROW not in label:
            leg["start_time"] = ""
            leg["end_time"] = ""
            if (arrive and suivant < len(arrets) and _is_pause(leg)
                    and _place_key(arrets[suivant]["label"]) == _place_key(arrets[suivant - 1]["label"])):
                leg["start_time"], leg["end_time"] = precedent, arrets[suivant]["time"]
                precedent = arrets[suivant]["time"]
                suivant += 1
            continue
        _, _, destination = label.partition(LEG_ARROW)
        arrivee = ""
        arrive = (suivant < len(arrets)
                  and _place_key(arrets[suivant]["label"]) == _place_key(destination))
        if arrive:
            arrivee = arrets[suivant]["time"]
            suivant += 1
        leg["start_time"] = precedent
        leg["end_time"] = arrivee
        precedent = arrivee


def _is_pause(leg):
    """Une pause : ni véhicule, ni relais, ni prise ou fin de service."""
    return (not leg.get("vehicle_id") and not leg.get("is_relay")
            and not _fold(leg.get("label") or "").startswith(("prise de service", "fin de service")))


# Un aéroport, dans un libellé d'arrêt ou dans l'adresse d'une adresse
# prédéfinie. Même règle que mission_form.js:isAirportStop.
_AIRPORT = re.compile(r"\b(aeroport|airport|aerogare|cdg|orly)\b")


def is_airport(*texts):
    """Vrai si l'un des textes nomme un aéroport (« Aéroport CDG T2 »,
    « AEROPORT PARIS ORLY T3 », « Orly T3 »…), casse et accents mis à part."""
    return any(_AIRPORT.search(_fold(text)) for text in texts if text)


def airport_pause_label(labels):
    """Libellé de la pause d'attente des clients à l'aéroport : celle des
    formulations de pause (PAUSE_LABELS) qui parle d'attente, à défaut la
    première."""
    for label in labels or []:
        if "attente" in _fold(label):
            return label
    return (labels or ["Pause + Attente Clients"])[0]


def place_airport_pause(legs, stops, is_airport_stop, pause_label):
    """La pause d'attente des clients suit l'arrivée au premier arrêt quand
    c'est un aéroport (vol, bagages) — comme le bouton « Générer les trajets
    depuis les arrêts ». Pour le trajet retour, fait de l'aller retourné :
    l'attente de l'aller, qui suivait sa prise en charge à l'aéroport, se
    retrouve derrière la dépose finale à l'aéroport et n'a plus lieu d'être ;
    elle est retirée, et une autre est posée si le premier arrêt du retour
    est un aéroport. Heures vides, à renseigner. Modifie `legs` sur place.

    Avec plusieurs Billets Collectifs, la règle vaut pour chacun : la
    première prise en charge et la dernière dépose d'un BC. L'attente entre
    deux arrêts au même endroit, elle, reste. `stops` est dans l'ordre de
    passage ; `is_airport_stop(stop)` : l'arrêt est-il un aéroport."""
    if not stops:
        return
    groups = stops_by_bc(stops)
    firsts = [stops[0]] + [g[0] for g in groups if g[0].get("stop_type") == "prise_en_charge"]
    lasts = [stops[-1]] + [g[-1] for g in groups if g[-1].get("stop_type") == "depose"]

    def among(place, group):
        return any(stop is other for stop in place["stops"] for other in group)

    def destination(leg):
        _origin, arrow, end = (leg.get("label") or "").partition(LEG_ARROW)
        return _place_key(end) if arrow else None

    def is_wait(leg):
        return (not leg.get("vehicle_id") and not leg.get("is_relay")
                and _fold(leg.get("label")) == _fold(pause_label))

    position = 0  # trajets déjà parcourus
    places = _trip_places(stops)
    keys = [_place_key(place["label"]) for place in places]
    for index, (place, key) in enumerate(zip(places, keys)):
        # Arrêt sur place : aucun trajet n'y mène.
        if index and keys[index - 1] == key:
            continue
        arrival = next((i for i in range(position, len(legs)) if destination(legs[i]) == key), None)
        if arrival is None:
            continue
        position = arrival + 1
        # Suivi d'un arrêt au même endroit : la pause est l'attente entre eux.
        if keys[index + 1:index + 2] == [key] or not is_airport_stop(place["stops"][0]):
            continue
        waiting = position < len(legs) and is_wait(legs[position])
        if among(place, firsts):
            if not waiting:
                legs.insert(position, {
                    "start_time": "", "end_time": "", "vehicle_id": None, "label": pause_label,
                    "is_checkpoint": False, "is_relay": False, "relay_driver_id": None,
                    "distance_m": None, "from_latitude": None, "from_longitude": None,
                    "to_latitude": None, "to_longitude": None,
                })
        elif waiting and among(place, lasts):
            del legs[position]


def balance_passenger_counts(stops):
    """Équilibre le nombre de voyageurs des arrêts du Billet Collectif.

    Quand tout le monde est ramassé (une ou plusieurs prises en charge) puis
    déposé au même point, la dépose porte forcément le total des prises en
    charge. Symétriquement, un ramassage unique suivi de plusieurs déposes
    porte le total des déposes.

    L'arrêt « agrégé » est donc recalculé, jamais saisi. Reste ambigu, et
    laissé à la saisie, le seul cas N <-> N.

    Modifie `stops` sur place et renvoie l'index recalculé, ou None.
    """
    pickups = [s for s in stops if s.get("stop_type") == "prise_en_charge"]
    dropoffs = [s for s in stops if s.get("stop_type") == "depose"]

    def total(group):
        return sum(int(s.get("passenger_count") or 1) for s in group)

    if len(dropoffs) == 1 and len(pickups) >= 1:
        aggregated = dropoffs[0]
        aggregated["passenger_count"] = total(pickups)
    elif len(pickups) == 1 and len(dropoffs) >= 2:
        aggregated = pickups[0]
        aggregated["passenger_count"] = total(dropoffs)
    else:
        return None
    return stops.index(aggregated)


def normalize_flight_number(value):
    """Numéro de vol tel qu'on l'enregistre : espaces superflus retirés, en
    majuscules (« af  1234 » -> « AF 1234 »). Le reste est laissé tel quel
    — un vol peut s'écrire « AF1234 » comme « AF 1234 », et le champ reste
    libre (deux vols : « AF1234 / TO3456 »). '' si rien n'est saisi."""
    return " ".join((value or "").split()).upper()


FLIGHT_ARRIVAL = "arrival"       # atterrissage : prise en charge à l'aéroport
FLIGHT_DEPARTURE = "departure"   # décollage : dépose à l'aéroport
FLIGHT_DIRECTIONS = (FLIGHT_DEPARTURE, FLIGHT_ARRIVAL)
# Libellé du sens, et ce qui précède la ville : « Atterrissage … en
# provenance de », « Décollage … à destination de ».
FLIGHT_DIRECTION_WORDS = {
    FLIGHT_ARRIVAL: ("Atterrissage", "en provenance de"),
    FLIGHT_DEPARTURE: ("Décollage", "à destination de"),
}
FLIGHT_DIRECTION_ICONS = {FLIGHT_ARRIVAL: "🛬", FLIGHT_DEPARTURE: "🛫"}

# Même lecture de la lettre de sens que repo._swap_direction_suffix : un A ou
# un R isolé en toute fin de nom.
_DIRECTION_LETTER = re.compile(r"(?:^|\s)([AaRr])$")


def flight_direction_from_name(name):
    """Sens du vol d'après la lettre de fin du nom de mission : « A »
    (aller) = décollage, « R » (retour) = atterrissage. None sans lettre."""
    m = _DIRECTION_LETTER.search((name or "").strip())
    if not m:
        return None
    return FLIGHT_DEPARTURE if m.group(1).upper() == "A" else FLIGHT_ARRIVAL


def opposite_flight_direction(direction):
    if direction == FLIGHT_ARRIVAL:
        return FLIGHT_DEPARTURE
    if direction == FLIGHT_DEPARTURE:
        return FLIGHT_ARRIVAL
    return None


def _of_city(preposition, city):
    """« en provenance de » + ville, élidé devant une voyelle : « en
    provenance d'Exempleville », « à destination de Ville B »."""
    if preposition.endswith(" de") and _fold(city[:1]) in "aeiouy":
        return f"{preposition[:-3]} d'{city}"
    return f"{preposition} {city}"


def flight_summary(number, time, direction, city, as_html=False):
    """« Vol AF 1234 : Atterrissage à 14h30 en provenance de Ville » — la
    phrase du vol. Texte brut (planning, flux iCalendar), ou HTML pour l'OM
    (`as_html` : échappé, numéro et heure en gras). Ce qui manque est
    simplement omis ; '' sans numéro ni heure."""
    number, time, city = (number or "").strip(), fmt_time(time or ""), (city or "").strip()
    if not number and not time:
        return ""
    if as_html:
        bold = lambda value: f"<strong>{html.escape(value)}</strong>"  # noqa: E731
        plain = html.escape
    else:
        bold = plain = lambda value: value  # noqa: E731
    text = "Vol" + (f" {bold(number)}" if number else "")
    words = FLIGHT_DIRECTION_WORDS.get(direction)
    if words:
        text += f" : {words[0]}" + (f" à {bold(time)}" if time else "")
        if city:
            text += " " + plain(_of_city(words[1], city))
    elif time:
        text += f" à {bold(time)}"
    return text


# ------------------------------------------------------ liens cliquables
# Téléphones, emails et adresses web d'un texte (remarques, coordonnées) :
# cliquables dans les PDF. Téléphone français (« 06 12 34 56 78 »,
# « 06.12.34.56.78 », « +33 6 12 34 56 78 ») ou international (« +1 … ») ;
# jamais un morceau d'une suite de chiffres plus longue (SIRET, référence).
_LINKS = re.compile(
    r"(?P<url>\bhttps?://[^\s<>\"']+|\bwww\.[^\s<>\"']+)"
    r"|(?P<email>\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+)"
    r"|(?P<phone>(?<![\w+])(?:\+33[\s.]?(?:\(0\)[\s.]?)?[1-9]|0[1-9])(?:[\s.-]?\d{2}){4}(?!\d))"
    r"|(?P<intl>(?<![\w+])\+\d{1,3}(?:[\s.-]?\d{1,4}){2,5}(?!\d))"
)
# Lien discret (couleur du texte) pour les coordonnées, souligné pour une
# adresse web : on voit qu'elle s'ouvre.
CONTACT_LINK_STYLE = "color:inherit;text-decoration:none"
WEB_LINK_STYLE = "color:#1d63d8;text-decoration:underline"


def _tel_href(text):
    digits = re.sub(r"[^\d+]", "", text.replace("(0)", ""))
    if digits.startswith("0"):
        digits = "+33" + digits[1:]
    return "tel:" + digits


def linkify(text, styled=True):
    """Texte -> HTML : échappé, avec ses téléphones (tel:), emails (mailto:)
    et adresses web (https://) en liens. Sert au rendu des PDF, où les
    gabarits insèrent ces champs tels quels (`styled` : style en ligne, la
    seule mise en forme qui tienne quel que soit le gabarit), et aux pages de
    l'application (filtre « linkify », sans style : celui des liens de la
    page)."""
    text = text or ""
    out, last = [], 0
    for m in _LINKS.finditer(text):
        found, kind = m.group(0), m.lastgroup
        tail = ""
        if kind == "url":
            # La ponctuation qui suit une adresse n'en fait pas partie.
            stripped = found.rstrip(".,;:!?)»")
            tail, found = found[len(stripped):], stripped
            href, style = (found if found.lower().startswith("http") else "https://" + found), WEB_LINK_STYLE
        elif kind == "email":
            href, style = "mailto:" + found, CONTACT_LINK_STYLE
        else:
            if kind == "intl" and len(re.sub(r"\D", "", found)) < 8:
                continue
            href, style = _tel_href(found), CONTACT_LINK_STYLE
        out.append(html.escape(text[last:m.start()]))
        attrs = f' style="{style}"' if styled else ""
        out.append(f'<a href="{html.escape(href)}"{attrs}>{html.escape(found)}</a>{html.escape(tail)}')
        last = m.end()
    out.append(html.escape(text[last:]))
    return "".join(out)


def flight_label(number, time):
    """« AF 1234 - 14h30 » (numéro de vol - heure du vol) pour le planning et
    l'OM ; l'un des deux seul s'il manque l'autre, '' sans aucun."""
    return " - ".join(part for part in ((number or "").strip(), fmt_time(time or "")) if part)


def pickup_dropoff_times(stops):
    """Heure de prise en charge et heure de dépose d'une mission, d'après les
    arrêts de ses Billets Collectifs (dans l'ordre de passage) : la première
    prise en charge horodatée et la dernière dépose horodatée — tout le monde est
    à bord de la première à la seconde. (None, None) sans arrêt horodaté ;
    l'une des deux peut manquer (que des déposes, par exemple)."""
    pickup = dropoff = None
    for stop in chronological_stops(stops):
        time = normalize_time((stop.get("stop_time") or "").strip())
        if not is_valid_time(time):
            continue
        if stop.get("stop_type") == "prise_en_charge":
            pickup = pickup or time
        elif stop.get("stop_type") == "depose":
            dropoff = time
    return pickup, dropoff


def pickup_dropoff_label(pickup, dropoff):
    """« 13h00 - 18h30 » pour le planning : heure de prise en charge, puis
    heure de dépose, sans les mots. L'une seule garde son côté du tiret
    (« 13h00 - » : prise en charge ; « - 18h30 » : dépose) ; '' sans
    aucune."""
    if not pickup and not dropoff:
        return ""
    return " - ".join([fmt_time(pickup) if pickup else "", fmt_time(dropoff) if dropoff else ""]).strip()


def shuttle_number(value):
    """Le champ « Numéro de navette » ne contient que le numéro ('3'), mais
    on tolère une saisie du type 'Navette 3' pour ne pas afficher
    « NAVETTE NAVETTE 3 ». Renvoie '' si rien n'est renseigné."""
    number = (value or "").strip()
    if number.lower().startswith("navette"):
        number = number[len("navette"):].strip()
    return number


def register_jinja_filters(app):
    app.jinja_env.filters["fmt_time"] = fmt_time
    app.jinja_env.filters["fmt_date_short"] = fmt_date_short
    app.jinja_env.filters["fmt_date_long"] = fmt_date_long
    app.jinja_env.filters["fmt_date_full"] = fmt_date_full
    app.jinja_env.filters["fmt_day_header"] = fmt_day_header
    app.jinja_env.filters["day_label"] = day_label
    app.jinja_env.filters["driver_color"] = driver_color
    app.jinja_env.filters["fmt_week_range"] = fmt_week_range
    app.jinja_env.filters["fmt_hours_minutes"] = fmt_hours_minutes
    app.jinja_env.filters["fmt_km"] = fmt_km
    app.jinja_env.filters["shuttle_number"] = shuttle_number
    app.jinja_env.filters["linkify"] = lambda text: Markup(linkify(text, styled=False))
    app.jinja_env.globals["flight_direction_from_name"] = flight_direction_from_name
    app.jinja_env.filters["stop_place"] = stop_place_label
    app.jinja_env.filters["stops_by_bc"] = stops_by_bc
    app.jinja_env.filters["place_line"] = place_line
    # Lus par places.js (templates/_places.html) : une seule liste de mots.
    app.jinja_env.globals["street_words"] = STREET_WORDS
    app.jinja_env.globals["venue_words"] = VENUE_WORDS
    app.jinja_env.globals["flight_direction_icons"] = FLIGHT_DIRECTION_ICONS
