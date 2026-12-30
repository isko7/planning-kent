"""Planning KENT. L'application se construit dans app/factory.py.

Rien n'est importé ici : la connexion à la base part d'abord, dans son coin,
et Flask se charge pendant qu'elle s'établit (app.db.start_early). Un site
endormi répond d'autant plus vite à la visite qui le réveille.
"""


def create_app():
    from app import db
    db.start_early()

    from app.factory import create_app as build
    return build()
