"""
Script d'ingestion automatique lancé par le conteneur `queenbee-loader`.

Chaque fichier de `Data/` passe par le point d'entrée unique `POST /ingestion`
de l'API QueenBee, qui applique les contrôles suivants avant d'écrire en base :
  - Anti-injection NoSQL : rejet de toute clé commençant par '$'
  - Validation de schéma : vérification des champs obligatoires et des types
  - Anti-doublon         : ruches (code), inspections (_id), mesures (ruche_id + date)
  - Cohérence climatique : température et humidité cohérentes selon le pays et le mois
  - Traçabilité          : tout document refusé est enregistré dans MongoDB (`rejets`)
"""

import json
import os
from pathlib import Path
import time
import urllib.request

# Configuration injectée par docker-compose.yml
API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
DATA_DIR = Path(os.getenv("DATA_DIR", "Data"))
TAILLE_LOT = 2000  # Nombre de mesures envoyées par requête HTTP


def requete_json(methode: str, chemin: str, corps=None):
    """Envoie une requête HTTP JSON vers l'API QueenBee et retourne la réponse décodée."""
    url = f"{API_URL}{chemin}"
    data = json.dumps(corps).encode("utf-8") if corps is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=methode,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def attendre_api(max_essais: int = 30):
    """Test de disponibilité : attend que GET / réponde avant de lancer l'import."""
    for essai in range(1, max_essais + 1):
        try:
            requete_json("GET", "/")
            print("API QueenBee prête.")
            return
        except Exception:
            print(f"En attente de l'API ({essai}/{max_essais})...")
            time.sleep(2)
    raise RuntimeError("L'API QueenBee n'a pas répondu à temps.")


def lire_ndjson(chemin: Path):
    """Lit un fichier NDJSON (un objet JSON par ligne)."""
    with chemin.open(encoding="utf-8") as f:
        for ligne in f:
            ligne = ligne.strip()
            if ligne:
                yield json.loads(ligne)


def normaliser_date(val):
    """Convertit le format Extended JSON MongoDB ({'$date': '...'}) en chaîne ISO."""
    if isinstance(val, dict) and "$date" in val:
        return val["$date"]
    return val


def main():
    # Étape 0 : vérifier que l'API est joignable
    attendre_api()

    # Test d'idempotence : ne pas réimporter si des mesures existent déjà en base
    existantes = requete_json("GET", "/measures?limite=1")
    if existantes:
        print("Données déjà chargées dans MongoDB — import ignoré.")
        return

    # -------------------------------------------------------------------------
    # Étape 1 : Import des ruches & sites (Data/hives.json -> PostgreSQL + ref MongoDB)
    # Contrôles testés par l'API :
    #   - Anti-injection '$'
    #   - Validation du schéma HiveImportInput
    #   - Anti-doublon sur le code de la ruche
    #   - Création des sites avant les ruches (intégrité clé étrangère PostgreSQL)
    # -------------------------------------------------------------------------
    hives = list(lire_ndjson(DATA_DIR / "hives.json"))
    res_hives = requete_json("POST", "/ingestion", {"type": "hive", "documents": hives})
    print(f"[Hives -> PostgreSQL] {res_hives}")

    # -------------------------------------------------------------------------
    # Étape 2 : Import des inspections (Data/inspections.json -> MongoDB)
    # Contrôles testés par l'API :
    #   - Anti-injection '$'
    #   - Validation du schéma InspectionInput (état autorisé, observations)
    #   - Vérification que ruche_id existe bien dans PostgreSQL
    #   - Écriture idempotente ($setOnInsert + version=1) -> évite les doublons
    # -------------------------------------------------------------------------
    inspections = []
    for doc in lire_ndjson(DATA_DIR / "inspections.json"):
        doc["date"] = normaliser_date(doc["date"])
        doc["origine"] = "import_initial"
        inspections.append(doc)
    res_insp = requete_json("POST", "/ingestion", {"type": "inspection", "documents": inspections})
    print(f"[Inspections -> MongoDB] {res_insp}")

    # -------------------------------------------------------------------------
    # Étape 3 : Import des 115 200 mesures par lots de 2 000 (Data/measures.json -> MongoDB)
    # Contrôles testés par l'API sur chaque mesure :
    #   - Anti-injection '$' et validation du schéma MeasureInput
    #   - Vérification que ruche_id existe dans PostgreSQL (et récupération du pays)
    #   - Anti-doublon sur (ruche_id, date) dans le lot et via l'index unique MongoDB
    #   - Cohérence climatique selon le pays et le mois (ex. Sénégal saison sèche :
    #     15–44 °C et 15–90 % ; Côte d'Ivoire / Cameroun : 16–44 °C et 20–100 %)
    #   - Les mesures incohérentes (~1%) sont rejetées et journalisées dans `rejets`
    # -------------------------------------------------------------------------
    total_ok = 0
    total_doublons = 0
    total_rejetes = 0
    lot = []

    for doc in lire_ndjson(DATA_DIR / "measures.json"):
        doc["date"] = normaliser_date(doc["date"])
        lot.append(doc)
        if len(lot) >= TAILLE_LOT:
            res = requete_json("POST", "/ingestion", {"type": "measure", "documents": lot})
            total_ok += res["acceptes"]
            total_doublons += res["doublons"]
            total_rejetes += res["rejetes"]
            lot = []

    # Envoyer le dernier lot incomplet s'il reste des mesures
    if lot:
        res = requete_json("POST", "/ingestion", {"type": "measure", "documents": lot})
        total_ok += res["acceptes"]
        total_doublons += res["doublons"]
        total_rejetes += res["rejetes"]

    # Bilan final affiché dans `docker logs queenbee-loader`
    # Vérifiable dans Swagger : GET /sites/all, GET /ruches/all, GET /measures/all, GET /ingestion/rejets/all
    total = total_ok + total_doublons + total_rejetes
    taux = ((total_rejetes + total_doublons) / total * 100) if total else 0
    print(
        f"[Measures -> MongoDB] total={total} | acceptées={total_ok} | "
        f"doublons={total_doublons} | rejetées_climat={total_rejetes} ({taux:.2f}%)"
    )


if __name__ == "__main__":
    main()
