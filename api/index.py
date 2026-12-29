"""Point d'entrée Vercel (fonction serverless Python / WSGI).

Vercel détecte la variable `app` et la sert comme application WSGI.
Toutes les routes sont réécrites vers ce fichier par vercel.json.
"""
import os
import sys
import time

_started = time.perf_counter()

# La racine du dépôt (qui contient le paquet `app/`) doit être sur le path.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402

app = create_app()

# Un site resté sans visite démarre à la visite suivante, qui attend : cette
# ligne des logs Vercel dit combien, et quelle part revient à la base.
print(f"Démarrage en {1000 * (time.perf_counter() - _started):.0f} ms"
      f" (dont base {app.config['STARTUP_DATABASE_MS']:.0f} ms)", flush=True)
