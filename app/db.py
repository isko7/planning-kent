"""
Connexion MySQL + schéma de la base.

On utilise PyMySQL (pilote pur Python : aucune compilation, donc
déployable tel quel sur Vercel). La connexion est réutilisée entre les
invocations « chaudes » de la fonction serverless (ré-ouverte si elle est
tombée, voir `_get_conn`).

Chaque échange avec la base coûte un aller-retour réseau : c'est lui, plus
que les requêtes, qui fait la durée d'une page. D'où, plus bas, le schéma
vérifié en une seule requête au démarrage, la lecture sans transaction et la
connexion qui n'est pas retestée à chaque fois.

`repo.py` est écrit avec des placeholders SQLite (`?`) ; le petit wrapper
`_Cursor` ci-dessous les traduit en `%s` pour PyMySQL, ce qui garde la
couche d'accès aux données lisible et portable. Aucune requête de `repo.py`
ne contient de `?` ou de `%` littéral, la traduction est donc sûre.
"""
import hashlib
import random
import threading
import time
from contextlib import contextmanager

import pymysql
from pymysql.cursors import DictCursor

from app.config import DB_CONFIG, env
from app.utils import DEFAULT_PARTNER_EMAIL_BODY, DEFAULT_PARTNER_EMAIL_SUBJECT

# Index déclarés en ligne dans les CREATE TABLE (MySQL ne connaît pas
# « CREATE INDEX IF NOT EXISTS »). Pas de contraintes FOREIGN KEY : la
# cohérence référentielle est gérée côté application (repo.py), et les DDL
# de FK sont lents / capricieux sur TiDB serverless. La suppression en
# cascade des lignes filles est faite explicitement dans repo.delete_*.
SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS crew (
        id INT AUTO_INCREMENT PRIMARY KEY,
        last_name VARCHAR(120) NOT NULL,
        first_name VARCHAR(120) NOT NULL,
        -- Une ou plusieurs adresses separees par « ; » (voir
        -- utils.split_emails) : d'ou une colonne plus large qu'un email.
        email VARCHAR(1024) NOT NULL,
        phone VARCHAR(40),
        license_number VARCHAR(60),
        active TINYINT(1) NOT NULL DEFAULT 1,
        color VARCHAR(9),
        send_itinerary TINYINT(1) NOT NULL DEFAULT 0,
        personal_notes TEXT,
        can_login TINYINT(1) NOT NULL DEFAULT 0,
        is_admin TINYINT(1) NOT NULL DEFAULT 0,
        -- Compte limité au Plan de Ramassage (voir app/auth.py) ; sans
        -- effet sur un administrateur.
        pickup_plan_only TINYINT(1) NOT NULL DEFAULT 0,
        must_change_password TINYINT(1) NOT NULL DEFAULT 0,
        username VARCHAR(80) NULL,
        password_hash VARCHAR(255) NULL,
        notes TEXT,
        remarks TEXT,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        -- Nom d'index hérité de l'ancienne table « drivers » : RENAME TABLE
        -- le conserve tel quel, on garde donc le même nom ici pour que les
        -- deux chemins (base neuve / base renommée) aient le même schéma.
        UNIQUE KEY uq_drivers_username (username)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS vehicles (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(120),
        plate VARCHAR(32) NOT NULL UNIQUE,
        seats INT,
        active TINYINT(1) NOT NULL DEFAULT 1,
        notes TEXT,
        remarks TEXT,
        -- Dates au format 'YYYY-MM-DD' (VARCHAR, comme missions.mission_date) :
        -- elles se comparent et se trient telles quelles.
        technical_control_date VARCHAR(10),
        maintenance_date VARCHAR(10),
        last_maintenance_km INT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS clients (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(255) NOT NULL,
        address VARCHAR(255),
        postal_code VARCHAR(20),
        city VARCHAR(120),
        phone VARCHAR(40),
        email VARCHAR(255),
        notes TEXT,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS templates (
        id INT AUTO_INCREMENT PRIMARY KEY,
        type VARCHAR(4) NOT NULL,
        name VARCHAR(255) NOT NULL,
        is_active TINYINT(1) NOT NULL DEFAULT 0,
        definition_html MEDIUMTEXT NOT NULL,
        version INT NOT NULL DEFAULT 1,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        KEY idx_templates_type (type)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS missions (
        id INT AUTO_INCREMENT PRIMARY KEY,
        reference VARCHAR(64) UNIQUE,
        mission_name VARCHAR(255),
        shuttle_label VARCHAR(120),
        driver_id INT NOT NULL,
        mission_date VARCHAR(10) NOT NULL,
        motif VARCHAR(255) NOT NULL DEFAULT 'Transport Occasionnel',
        remarks TEXT,
        client_id INT NULL,
        bc_client_name VARCHAR(255),
        bc_client_address VARCHAR(255),
        bc_client_postal_code VARCHAR(20),
        bc_client_city VARCHAR(120),
        bc_client_phone VARCHAR(255),
        emission_date VARCHAR(10),
        price VARCHAR(60),
        -- Bascule « Masquer le prix » de la fiche mission (reservee aux
        -- administrateurs) : retire le prix du PDF, et des ecrans pour les
        -- non-administrateurs. 0 = prix visible.
        price_hidden TINYINT(1) NOT NULL DEFAULT 0,
        -- Vol des voyageurs : numéro en majuscules (« AF 1234 »), heure HH:MM,
        -- sens ('arrival' = atterrissage, prise en charge à l'aéroport ;
        -- 'departure' = décollage, dépose à l'aéroport ; NULL = d'après la
        -- lettre A/R du nom de mission) et ville de provenance ou de
        -- destination. Imprimés sur l'OM au-dessus des remarques, repris par
        -- la fiche et le planning.
        flight_number VARCHAR(40) NULL,
        flight_time VARCHAR(10) NULL,
        flight_direction VARCHAR(10) NULL,
        flight_city VARCHAR(120) NULL,
        -- Aéroports du vol, « ORIGINE-DESTINATION » (codes IATA), repris de
        -- la recherche de vol : ils adressent le lien de suivi Paris Aéroport.
        flight_route VARCHAR(16) NULL,
        status VARCHAR(30) NOT NULL DEFAULT 'brouillon',
        om_template_id INT NULL,
        bc_template_id INT NULL,
        amplitude_minutes INT NULL,
        driving_minutes INT NULL,
        pause_minutes INT NULL,
        notes TEXT,
        -- Date d'envoi a l'agence d'interim. Nom historique (l'envoi
        -- groupe s'appelait « Envoyer a Randstad ») : renommer la colonne
        -- couterait une migration risquee pour un simple libelle.
        sent_randstad_at DATETIME NULL,
        sent_driver_at DATETIME NULL,
        -- Rempli par le bouton « Archiver » de l'onglet Missions passees :
        -- la mission sort de la liste courante et bascule dans l'onglet
        -- Missions archivees. NULL = mission active.
        archived_at DATETIME NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        KEY idx_missions_driver (driver_id),
        KEY idx_missions_date (mission_date)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS mission_legs (
        id INT AUTO_INCREMENT PRIMARY KEY,
        mission_id INT NOT NULL,
        position INT NOT NULL,
        start_time VARCHAR(10) NOT NULL,
        end_time VARCHAR(10) NOT NULL,
        vehicle_id INT NULL,
        label VARCHAR(255) NOT NULL,
        is_checkpoint TINYINT(1) NOT NULL DEFAULT 0,
        is_relay TINYINT(1) NOT NULL DEFAULT 0,
        relay_driver_id INT NULL,
        -- Distance du trajet en mètres, telle qu'estimée par le service
        -- d'itinéraire au moment de l'enregistrement (formulaire OM).
        -- NULL = non estimée (libellé libre, point de contrôle...).
        distance_m INT NULL,
        -- Points GPS du départ et de l'arrivée d'un trajet « A → B », posés
        -- sur une carte (bouton 📍 du formulaire) : ils remplacent le
        -- libellé pour les itinéraires (voir app/places.py:MissionPlaces).
        -- NULL = aucun.
        from_latitude DOUBLE NULL,
        from_longitude DOUBLE NULL,
        to_latitude DOUBLE NULL,
        to_longitude DOUBLE NULL,
        -- Villes du départ et de l'arrivée, quand elles sont connues (arrêt,
        -- suggestion d'adresse choisie) : le libellé « Ville, adresse » se
        -- coupe alors sans deviner, même si l'adresse contient des virgules.
        -- NULL = non connue, elle est cherchée dans le texte.
        from_city VARCHAR(120) NULL,
        to_city VARCHAR(120) NULL,
        KEY idx_legs_mission (mission_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS mission_stops (
        id INT AUTO_INCREMENT PRIMARY KEY,
        mission_id INT NOT NULL,
        position INT NOT NULL,
        stop_type VARCHAR(20) NOT NULL,
        stop_date VARCHAR(10) NOT NULL,
        stop_time VARCHAR(10) NOT NULL,
        address VARCHAR(255) NOT NULL,
        city VARCHAR(120),
        passenger_count INT NOT NULL DEFAULT 1,
        passenger_name VARCHAR(160),
        passenger_phone VARCHAR(40),
        booking_ref VARCHAR(80),
        -- Billet Collectif de l'arrêt : une mission peut en avoir plusieurs
        -- (un aller le matin, le retour le soir), numérotés à partir de 1.
        bc_number INT NOT NULL DEFAULT 1,
        -- Point GPS posé à la main sur une carte (formulaire OM) : Google
        -- Maps, TomTom et Waze le reçoivent à la place du libellé, qui
        -- reste libre (voir app/places.py:MissionPlaces). NULL = aucun.
        latitude DOUBLE NULL,
        longitude DOUBLE NULL,
        KEY idx_stops_mission (mission_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS attachments (
        id INT AUTO_INCREMENT PRIMARY KEY,
        mission_id INT NOT NULL,
        filename VARCHAR(255) NOT NULL,
        content_type VARCHAR(120),
        content LONGBLOB NOT NULL,
        insert_after_page INT NOT NULL DEFAULT 1,
        position INT NOT NULL DEFAULT 0,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        KEY idx_attachments_mission (mission_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS email_log (
        id INT AUTO_INCREMENT PRIMARY KEY,
        mission_id INT NOT NULL,
        to_addresses TEXT NOT NULL,
        cc_addresses TEXT,
        subject VARCHAR(500) NOT NULL,
        body MEDIUMTEXT,
        status VARCHAR(20) NOT NULL,
        error_message TEXT,
        -- En-tete Message-ID pose a l'envoi, quand le mode d'envoi nous
        -- laisse la main dessus (SMTP). Sert a rattacher l'email
        -- « itineraire » a l'ordre de mission deja envoye (In-Reply-To).
        message_id VARCHAR(255) NULL,
        -- Identifiant du message chez le fournisseur (Graph), une fois range
        -- dans le dossier de l'application : le seul qui permette d'y
        -- repondre par createReply. NULL en SMTP.
        provider_message_id VARCHAR(512) NULL,
        sent_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        KEY idx_email_mission (mission_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    # Missions liées entre elles : chaque lien est écrit dans les deux sens
    # (voir repo._replace_links).
    """
    CREATE TABLE IF NOT EXISTS mission_links (
        mission_id INT NOT NULL,
        linked_mission_id INT NOT NULL,
        PRIMARY KEY (mission_id, linked_mission_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS partners (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(120) NOT NULL,
        phone VARCHAR(40),
        email VARCHAR(255),
        email_subject VARCHAR(255),
        email_body TEXT,
        -- Ordre d'affichage dans le menu deroulant « Interim » d'une fiche
        -- Personnel : impose Randstad, Artus, Adecco plutot que l'alphabetique.
        position INT NOT NULL DEFAULT 0,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS app_settings (
        setting_key VARCHAR(100) PRIMARY KEY,
        setting_value VARCHAR(255),
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    # Adresses prédéfinies (écran Adresses) : leur nom s'écrit dans les
    # arrêts et les trajets comme « Dépôt KENT » (voir app/places.py). Pas
    # d'index unique sur le nom : l'unicité vaut casse et accents mis à part,
    # ce que vérifie l'écran (routes/addresses.py) quelle que soit la
    # collation de la base.
    """
    CREATE TABLE IF NOT EXISTS addresses (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(120) NOT NULL,
        address VARCHAR(255) NOT NULL,
        -- Coordonnées GPS en degrés décimaux (celles de Google Maps). NULL =
        -- non renseignées : le lieu est alors cherché d'après l'adresse.
        latitude DOUBLE NULL,
        longitude DOUBLE NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    # Devis enregistrés (page Devis). `data` : la saisie de la page en JSON —
    # adresses, points GPS, détours, cases du dépôt, tarifs, arrêts lus sur
    # le plan (heure, sens, voyageurs) —, relue telle quelle par quote.js.
    # Distances et prix HT du dernier calcul en colonnes, pour la liste. Le
    # plan de ramassage chargé (PDF ou image) est gardé avec ses pages
    # choisies, et repart dans l'ordre de mission créé depuis le devis
    # (mission_id : le dernier créé). Dates en heure de Paris : elles ne
    # servent qu'à l'affichage.
    """
    CREATE TABLE IF NOT EXISTS quotes (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(255) NULL,
        mission_date DATE NULL,
        data LONGTEXT NOT NULL,
        km_empty DOUBLE NULL,
        km_loaded DOUBLE NULL,
        km_total DOUBLE NULL,
        price DOUBLE NULL,
        file_name VARCHAR(255) NULL,
        file_type VARCHAR(120) NULL,
        file_content LONGBLOB NULL,
        file_pages VARCHAR(255) NULL,
        mission_id INT NULL,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
]


# Migrations légères pour les bases déjà créées (les CREATE TABLE IF NOT
# EXISTS ci-dessus ne modifient pas une table existante). Chaque instruction
# est jouée en ignorant l'erreur « déjà appliquée » (voir
# MIGRATION_ALREADY_APPLIED).
MIGRATIONS = [
    "ALTER TABLE mission_legs ADD COLUMN is_relay TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE mission_legs ADD COLUMN relay_driver_id INT NULL",
    "ALTER TABLE missions ADD COLUMN mission_name VARCHAR(255)",
    "ALTER TABLE missions ADD COLUMN sent_randstad_at DATETIME NULL",
    "ALTER TABLE missions ADD COLUMN sent_driver_at DATETIME NULL",
    "ALTER TABLE missions ADD COLUMN shuttle_label VARCHAR(120)",
    "ALTER TABLE crew ADD COLUMN color VARCHAR(9)",
    "ALTER TABLE missions ADD COLUMN amplitude_minutes INT NULL",
    "ALTER TABLE missions ADD COLUMN driving_minutes INT NULL",
    "ALTER TABLE missions ADD COLUMN pause_minutes INT NULL",
    "ALTER TABLE crew ADD COLUMN send_itinerary TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE crew ADD COLUMN can_login TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE crew ADD COLUMN username VARCHAR(80) NULL",
    "ALTER TABLE crew ADD COLUMN password_hash VARCHAR(255) NULL",
    "ALTER TABLE crew ADD UNIQUE KEY uq_drivers_username (username)",
    "ALTER TABLE crew ADD COLUMN is_admin TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE crew ADD COLUMN must_change_password TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE missions ADD COLUMN bc_client_name VARCHAR(255)",
    "ALTER TABLE missions ADD COLUMN bc_client_address VARCHAR(255)",
    "ALTER TABLE missions ADD COLUMN bc_client_postal_code VARCHAR(20)",
    "ALTER TABLE missions ADD COLUMN bc_client_city VARCHAR(120)",
    "ALTER TABLE missions ADD COLUMN bc_client_phone VARCHAR(255)",
    "ALTER TABLE missions ADD COLUMN notes TEXT",
    "ALTER TABLE crew ADD COLUMN personal_notes TEXT",
    "ALTER TABLE crew ADD COLUMN remarks TEXT",
    "ALTER TABLE vehicles ADD COLUMN remarks TEXT",
    "ALTER TABLE vehicles ADD COLUMN technical_control_date VARCHAR(10)",
    "ALTER TABLE vehicles ADD COLUMN maintenance_date VARCHAR(10)",
    "ALTER TABLE vehicles ADD COLUMN last_maintenance_km INT NULL",
    "ALTER TABLE mission_legs ADD COLUMN distance_m INT NULL",
    "ALTER TABLE crew ADD COLUMN partner_id INT NULL",
    "ALTER TABLE missions ADD COLUMN archived_at DATETIME NULL",
    "ALTER TABLE email_log ADD COLUMN message_id VARCHAR(255) NULL",
    "ALTER TABLE email_log ADD COLUMN provider_message_id VARCHAR(512) NULL",
    "ALTER TABLE missions ADD COLUMN price_hidden TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE mission_stops ADD COLUMN latitude DOUBLE NULL",
    "ALTER TABLE mission_stops ADD COLUMN longitude DOUBLE NULL",
    "ALTER TABLE mission_legs ADD COLUMN from_latitude DOUBLE NULL",
    "ALTER TABLE mission_legs ADD COLUMN from_longitude DOUBLE NULL",
    "ALTER TABLE mission_legs ADD COLUMN to_latitude DOUBLE NULL",
    "ALTER TABLE mission_legs ADD COLUMN to_longitude DOUBLE NULL",
    "ALTER TABLE crew ADD COLUMN pickup_plan_only TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE missions ADD COLUMN flight_number VARCHAR(40) NULL",
    "ALTER TABLE missions ADD COLUMN flight_time VARCHAR(10) NULL",
    "ALTER TABLE missions ADD COLUMN flight_direction VARCHAR(10) NULL",
    "ALTER TABLE missions ADD COLUMN flight_city VARCHAR(120) NULL",
    "ALTER TABLE missions ADD COLUMN flight_route VARCHAR(16) NULL",
    "ALTER TABLE mission_legs ADD COLUMN from_city VARCHAR(120) NULL",
    "ALTER TABLE mission_legs ADD COLUMN to_city VARCHAR(120) NULL",
    "ALTER TABLE mission_stops ADD COLUMN bc_number INT NOT NULL DEFAULT 1",
]

# Elargissements de colonnes existantes. Contrairement aux ALTER ... ADD
# ci-dessus, « MODIFY COLUMN » ne signale pas qu'il a deja ete applique : on
# interroge donc information_schema avant, pour ne pas rejouer une DDL a
# chaque demarrage (elles sont lentes sur TiDB serverless).
# (table, colonne, longueur voulue, definition complete)
COLUMN_WIDENINGS = [
    ("crew", "email", 1024, "VARCHAR(1024) NOT NULL"),
]


# Codes d'erreur MySQL qui signifient « migration déjà appliquée » :
# 1060 colonne déjà présente, 1061 index déjà présent.
MIGRATION_ALREADY_APPLIED = (1060, 1061)

# Renommages de tables, joués AVANT les CREATE TABLE : « CREATE TABLE IF
# NOT EXISTS crew » créerait sinon une table vide, et le renommage
# échouerait en laissant les données dans l'ancienne table.
TABLE_RENAMES = [("drivers", "crew")]


# Agences d'interim de depart, dans l'ordre voulu au menu deroulant
# « Interim » d'une fiche Personnel. Posees une seule fois, a la creation de
# la table : ensuite l'ecran Partenaires fait foi (une agence supprimee ne
# revient pas au demarrage suivant).
SEED_PARTNERS = ["Randstad", "Artus", "Adecco"]


def _seed_partners(cur):
    """Renvoie le nombre d'agences creees (0 si la table est deja peuplee)."""
    cur.execute("SELECT COUNT(*) AS n FROM partners")
    row = cur.fetchone()
    already = int(row["n"] if isinstance(row, dict) else row[0])
    if already:
        return 0
    for rank, name in enumerate(SEED_PARTNERS, start=1):
        cur.execute(
            "INSERT INTO partners (name, position, email_subject, email_body) "
            "VALUES (%s, %s, %s, %s)",
            (name, rank, DEFAULT_PARTNER_EMAIL_SUBJECT, DEFAULT_PARTNER_EMAIL_BODY),
        )
    return len(SEED_PARTNERS)


def _widen_columns(cur):
    """Applique COLUMN_WIDENINGS aux colonnes encore trop courtes. Renvoie
    la liste des elargissements effectues."""
    done = []
    for table, column, length, definition in COLUMN_WIDENINGS:
        cur.execute(
            """SELECT CHARACTER_MAXIMUM_LENGTH AS len FROM information_schema.COLUMNS
               WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s""",
            (table, column),
        )
        row = cur.fetchone()
        if not row:
            continue
        current = row["len"] if isinstance(row, dict) else row[0]
        if current is not None and int(current) >= length:
            continue
        cur.execute(f"ALTER TABLE {table} MODIFY COLUMN {column} {definition}")
        done.append(f"{table}.{column} -> {definition}")
    return done


def _table_exists(cur, name):
    cur.execute("SHOW TABLES LIKE %s", (name,))
    return cur.fetchone() is not None


def _rename_legacy_tables(cur):
    """Applique TABLE_RENAMES. Ne fait rien si la nouvelle table existe
    déjà (renommage déjà joué) ou si l'ancienne n'existe pas (base neuve).
    Renvoie la liste des renommages effectués."""
    done = []
    for old_name, new_name in TABLE_RENAMES:
        if _table_exists(cur, new_name) or not _table_exists(cur, old_name):
            continue
        cur.execute(f"RENAME TABLE {old_name} TO {new_name}")
        done.append(f"{old_name} -> {new_name}")
    return done


def _connect():
    cfg = DB_CONFIG
    kwargs = dict(
        host=cfg["host"],
        port=cfg["port"],
        user=cfg["user"],
        password=cfg["password"],
        database=cfg["database"],
        charset="utf8mb4",
        cursorclass=DictCursor,
        # Une lecture n'ouvre pas de transaction, donc rien à refermer. La
        # première écriture d'un bloc get_db() en ouvre une (voir _Cursor).
        autocommit=True,
        # Timeouts courts : sur Vercel une fonction a ~60 s. Mieux vaut une
        # erreur claire tout de suite qu'un FUNCTION_INVOCATION_FAILED.
        connect_timeout=int(env("MYSQL_CONNECT_TIMEOUT", "8")),
        read_timeout=20,
        write_timeout=20,
    )
    if cfg.get("ssl"):
        # ssl={} suffit pour activer TLS sans vérification stricte du CA,
        # ce que la plupart des MySQL managés acceptent.
        kwargs["ssl"] = {}
    return pymysql.connect(**kwargs)


def sanitized_config():
    """Config de connexion sans le mot de passe (pour /admin/dbcheck)."""
    cfg = DB_CONFIG
    return {
        "host": cfg["host"], "port": cfg["port"], "user": cfg["user"],
        "database": cfg["database"], "ssl": cfg["ssl"],
        "password_set": bool(cfg["password"]),
    }


def check_connection():
    """Tente une connexion + SELECT VERSION(). Renvoie un dict de diagnostic."""
    import traceback
    out = {"config": sanitized_config()}
    try:
        conn = _connect()
        with conn.cursor() as cur:
            cur.execute("SELECT VERSION() AS v")
            out["version"] = cur.fetchone()["v"]
        conn.close()
        out["ok"] = True
    except Exception as e:
        out["ok"] = False
        out["error"] = f"{type(e).__name__}: {e}"
        out["trace"] = traceback.format_exc().splitlines()[-5:]
    return out


_conn = None

# La connexion est unique et partagée par tout le processus. PyMySQL n'est
# pas sûr entre threads : une socket MySQL porte une requête à la fois, et
# deux threads qui s'en servent ensemble mélangent leurs paquets — la
# connexion se ferme sous les pieds des deux (InterfaceError « (0, '') »),
# et l'un des deux se retrouve déconnecté de l'application. Un serveur
# serverless n'exécute qu'une invocation à la fois par instance, ce qui
# masque le problème en production ; le serveur de développement, lui, sert
# les requêtes en parallèle (run.py, threaded=True), et une page qui en
# déclenche plusieurs d'un coup (le récap kilométrique du formulaire OM)
# tombe systématiquement dessus.
#
# On garde une seule connexion — c'est ce qui évite de repayer la poignée de
# main TLS vers TiDB à chaque requête, et le nombre de connexions y est
# compté — mais on n'y laisse entrer qu'un thread à la fois. Un verrou
# réentrant : deux blocs get_db() imbriqués dans le même thread se bloqueraient
# eux-mêmes (il n'y en a aucun aujourd'hui, autant que ça le reste sans
# provoquer d'interblocage).
_lock = threading.RLock()


@contextmanager
def _connection():
    """La connexion partagée, un thread à la fois. Tout ce qui s'en sert
    passe par ici : `get_db()` pour les requêtes, `init_db()` pour le schéma
    — celui-ci la garde le temps de ses migrations, pendant lesquelles une
    requête entrante attend plutôt que de casser la connexion."""
    with _lock:
        yield _get_conn()


# Au-delà de ce délai sans s'en servir (secondes), la connexion est testée
# avant usage : la base a pu la fermer entre-temps. En deçà, on s'en dispense
# — une page fait plusieurs lectures d'affilée.
PING_AFTER = 20
_last_used = 0.0

# Erreurs de PyMySQL quand la connexion est tombée : 0 (déjà refermée de
# notre côté), 2006 (fermée par la base), 2013 (coupée pendant l'échange).
CONNECTION_LOST = (0, 2006, 2013)


def _get_conn():
    global _conn, _last_used
    if _conn is not None:
        # time.time() et non monotonic() : l'horloge doit compter le temps où
        # l'instance serverless était en veille. Un écart négatif (horloge
        # remise à l'heure) fait aussi retester.
        if 0 <= time.time() - _last_used < PING_AFTER:
            return _conn
        try:
            _conn.ping(reconnect=True)
            _last_used = time.time()
            return _conn
        except Exception:
            try:
                _conn.close()
            except Exception:
                pass
            _conn = None
    _conn = _connect()
    _last_used = time.time()
    return _conn


class _Cursor:
    """Enveloppe le curseur PyMySQL pour accepter la syntaxe de repo.py :
    `db.execute(sql, params)` renvoie un objet avec .fetchone()/.fetchall()/
    .lastrowid/.rowcount, en traduisant les placeholders `?` en `%s`.

    Tout ce qui n'est pas une lecture ouvre d'abord une transaction : les
    écritures d'un même bloc get_db() valent toutes, ou aucune."""

    def __init__(self, cursor):
        self._c = cursor
        self._used = False
        self.in_transaction = False

    def execute(self, sql, params=None):
        if not self.in_transaction and sql.lstrip()[:6].upper() != "SELECT":
            self._send(self._c.connection.begin)
            self.in_transaction = True
        self._send(self._c.execute, sql.replace("?", "%s"), tuple(params) if params else None)
        return self

    def _send(self, action, *args):
        """Si la base avait fermé la connexion, on la rouvre et on refait
        l'échange — le premier du bloc seulement : c'est une lecture ou
        l'ouverture d'une transaction, le refaire est sans conséquence."""
        first, self._used = not self._used, True
        try:
            return action(*args)
        except (pymysql.err.OperationalError, pymysql.err.InterfaceError) as e:
            if not first or e.args[0] not in CONNECTION_LOST:
                raise
            self._c.connection.ping(reconnect=True)
            return action(*args)

    def fetchone(self):
        return self._c.fetchone()

    def fetchall(self):
        return self._c.fetchall()

    @property
    def lastrowid(self):
        return self._c.lastrowid

    @property
    def rowcount(self):
        """Lignes reellement modifiees par le dernier UPDATE/DELETE : sert a
        compter ce qui a change (archivage d'une selection, par exemple)."""
        return self._c.rowcount


@contextmanager
def get_db():
    """`with get_db() as db:` puis db.execute(...). Commit auto en sortie si
    le bloc a écrit, rollback si exception. La connexion reste ouverte
    (réutilisée à chaud) et n'est prêtée qu'à un thread à la fois (voir
    _connection)."""
    global _last_used
    with _connection() as conn:
        cur = conn.cursor()
        db = _Cursor(cur)
        try:
            yield db
            if db.in_transaction:
                conn.commit()
            _last_used = time.time()
        except Exception:
            _last_used = 0.0  # connexion peut-être tombée : à retester
            if db.in_transaction:
                conn.rollback()
            raise
        finally:
            cur.close()


_initialized = False

# Vu en même temps que le schéma, d'une seule requête : un administrateur
# peut se connecter. Faux tant qu'on ne le sait pas (voir create_app).
admin_seen = False

# Erreurs passagères de TiDB (« try again later ») quand deux démarrages
# mettent le schéma à jour en même temps : 8028 table modifiée par un autre
# pendant l'instruction, 8022 validation à refaire, 9007 et 1213 deux
# écritures en conflit.
SCHEMA_COLLISION = (8028, 8022, 9007, 1213)

# Attente avant chaque nouvelle tentative (secondes), allongée d'une part de
# hasard : deux démarrages qui repartiraient ensemble se gêneraient encore.
SCHEMA_RETRY_AFTER = (0.2, 0.4, 0.8)


# Administrateurs réellement capables de se connecter.
COUNT_ADMINS = """SELECT COUNT(*) FROM crew
                  WHERE is_admin = 1 AND can_login = 1 AND active = 1 AND password_hash IS NOT NULL"""


def _schema_mark():
    """Clé, dans app_settings, qui dit que cette version-ci du schéma est en
    place. C'est une empreinte de tout ce que joue init_db() : ajouter une
    table ou une migration la change, et init_db() rejoue alors tout une
    fois. Une clé par version, et non une valeur écrasée : deux versions du
    site sur la même base (production et déploiement d'essai) se
    rejoueraient sinon les migrations à tour de rôle."""
    content = repr((TABLE_RENAMES, SCHEMA_STATEMENTS, MIGRATIONS, COLUMN_WIDENINGS, SEED_PARTNERS))
    return "schema:" + hashlib.sha256(content.encode("utf-8")).hexdigest()[:20]


def _schema_ready(cur):
    global admin_seen
    try:
        cur.execute(
            f"""SELECT (SELECT COUNT(*) FROM app_settings WHERE setting_key = %s) AS ready,
                       ({COUNT_ADMINS}) AS admins""", (_schema_mark(),))
    except (pymysql.err.ProgrammingError, pymysql.err.OperationalError) as e:
        # Base neuve ou d'avant ces tables et colonnes.
        if e.args[0] not in (1146, 1054):
            raise
        return False
    row = cur.fetchone()
    admin_seen = bool(row["ready"] and row["admins"])
    return bool(row["ready"])


class _EarlyStart(threading.Thread):
    """Connexion à la base et vérification du schéma pendant que le reste de
    l'application se charge : au réveil du site, les deux attentes n'en font
    plus qu'une."""

    def __init__(self):
        super().__init__(name="base", daemon=True)
        self.error = None
        self.connect_ms = self.check_ms = 0

    def run(self):
        started = time.perf_counter()
        try:
            with _connection():
                self.connect_ms = 1000 * (time.perf_counter() - started)
            init_db()
        except Exception as e:  # rendue par wait()
            self.error = e
        self.check_ms = 1000 * (time.perf_counter() - started) - self.connect_ms


_early = None


def start_early():
    global _early
    if not _initialized and _early is None:
        _early = _EarlyStart()
        _early.start()


def wait_early():
    """Attend la fin de start_early() et renvoie ses durées, (connexion,
    vérification) en ms. Lève l'erreur rencontrée, s'il y en a une."""
    global _early
    early, _early = _early, None
    if early is None:
        init_db()
        return 0, 0
    early.join()
    if early.error:
        raise early.error
    return early.connect_ms, early.check_ms


def init_db(force=False, report=False):
    """Crée le schéma s'il n'existe pas. Idempotent (CREATE TABLE IF NOT
    EXISTS). Exécuté une fois par process au démarrage de l'app — en une
    seule requête quand le schéma est déjà à jour (_schema_ready) : tout
    rejouer demande des dizaines d'allers-retours, à chaque réveil du site.

    Une collision avec un autre démarrage (SCHEMA_COLLISION) est retentée :
    tout y est rejouable, et si l'autre a fini entre-temps, sa marque suffit.

    force=True (/admin/init) -> rejoue tout, sans se fier à cette marque.
    report=True -> renvoie une liste [{table, ms}] au lieu de rien, et
    n'avale pas les exceptions (utile pour /admin/init)."""
    if _initialized and not force:
        return [] if report else None
    for wait in (*SCHEMA_RETRY_AFTER, None):
        try:
            timings = _install_schema(force)
            return timings if report else None
        except pymysql.err.MySQLError as e:
            if wait is None or not e.args or e.args[0] not in SCHEMA_COLLISION:
                raise
            print(f"Schéma : collision avec un autre démarrage ({e.args[0]}), nouvelle tentative", flush=True)
        time.sleep(wait * random.uniform(1, 2))


def _install_schema(force):
    """Une tentative de init_db() : ce qui a été joué, [{table, ms}]."""
    global _initialized
    timings = []
    with _connection() as conn, conn.cursor() as cur:
        if not force and _schema_ready(cur):
            _initialized = True
            return timings
        for renamed in _rename_legacy_tables(cur):
            timings.append({"migration": f"RENAME TABLE {renamed}", "ms": 0})
        for stmt in SCHEMA_STATEMENTS:
            name = stmt.split("IF NOT EXISTS", 1)[-1].split("(", 1)[0].strip()
            t0 = time.monotonic()
            cur.execute(stmt)
            timings.append({"table": name, "ms": round((time.monotonic() - t0) * 1000)})
        for stmt in MIGRATIONS:
            try:
                cur.execute(stmt)
                timings.append({"migration": stmt[:60], "ms": 0})
            except Exception as e:
                if getattr(e, "args", [None])[0] not in MIGRATION_ALREADY_APPLIED:
                    raise
        for widened in _widen_columns(cur):
            timings.append({"migration": f"MODIFY COLUMN {widened}", "ms": 0})
        conn.begin()
        try:
            created = _seed_partners(cur)
            # En dernier : la marque n'est posée que si tout a réussi.
            cur.execute(
                """INSERT INTO app_settings (setting_key, setting_value) VALUES (%s, '1')
                   ON DUPLICATE KEY UPDATE updated_at = CURRENT_TIMESTAMP""",
                (_schema_mark(),))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        if created:
            timings.append({"migration": f"{created} agences d'interim creees", "ms": 0})
    _initialized = True
    return timings
