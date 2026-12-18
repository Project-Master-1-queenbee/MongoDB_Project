"""Chargement initial des datasets NDJSON (Data/) via POST /ingestion."""

import json
import os
from pathlib import Path
import time
import urllib.request

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
DATA_DIR = Path(os.getenv("DATA_DIR", "Data"))
TAILLE_LOT = 2000


def requete_json(methode: str, chemin: str, corps=None):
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
    with chemin.open(encoding="utf-8") as f:
        for ligne in f:
            ligne = ligne.strip()
            if ligne:
                yield json.loads(ligne)


def normaliser_date(val):
    if isinstance(val, dict) and "$date" in val:
        return val["$date"]
    return val


def main():
    attendre_api()

    # Ne pas réimporter si des mesures existent déjà
    if requete_json("GET", "/measures?limite=1"):
        print("Données déjà chargées — import ignoré.")
        return

    # 1. Ruches & sites (PostgreSQL + MongoDB hives + Redis Set)
    hives = list(lire_ndjson(DATA_DIR / "hives.json"))
    res_hives = requete_json("POST", "/ingestion", {"type": "hive", "documents": hives})
    print(f"[Hives] {res_hives}")

    # 2. Inspections (MongoDB + alertes Redis si critique)
    inspections = []
    for doc in lire_ndjson(DATA_DIR / "inspections.json"):
        doc["date"] = normaliser_date(doc["date"])
        doc["origine"] = "import_initial"
        inspections.append(doc)
    res_insp = requete_json("POST", "/ingestion", {"type": "inspection", "documents": inspections})
    print(f"[Inspections] {res_insp}")

    # 3. Mesures par lots de 2000 (filtrage météo + MongoDB + cache Redis)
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

    if lot:
        res = requete_json("POST", "/ingestion", {"type": "measure", "documents": lot})
        total_ok += res["acceptes"]
        total_doublons += res["doublons"]
        total_rejetes += res["rejetes"]

    total = total_ok + total_doublons + total_rejetes
    taux = ((total_rejetes + total_doublons) / total * 100) if total else 0
    print(
        f"[Measures] total={total} | acceptées={total_ok} | "
        f"doublons={total_doublons} | rejetées={total_rejetes} ({taux:.2f}%)"
    )


if __name__ == "__main__":
    main()
