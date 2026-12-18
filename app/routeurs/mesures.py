from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pymongo import DESCENDING
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError
from sqlmodel import Session, select

from app.services.coherence import verifier_coherence_mesure
from app.db.postgres import get_session
from app.modeles import MeasureInput, RucheTable, SiteTable
from app.db.mongo import get_mongo_db
from app.db.redis import enregistrer_derniere_mesure, lire_derniere_mesure

routeur = APIRouter(prefix="/measures", tags=["Mesures (MongoDB)"])


def charger_pays_par_ruche(session: Session) -> dict[str, str]:
    sites = {s.id: s.pays for s in session.exec(select(SiteTable)).all()}
    ruches = session.exec(select(RucheTable)).all()
    return {r.id: sites.get(r.id_site, "Sénégal") for r in ruches}


@routeur.post("", status_code=201, include_in_schema=False)
def recevoir_mesure(
    mesure: MeasureInput,
    session: Session = Depends(get_session),
    mongo_db: Database = Depends(get_mongo_db),
):
    ruche = session.get(RucheTable, mesure.ruche_id)
    if ruche is None:
        raise HTTPException(status_code=404, detail=f"Ruche '{mesure.ruche_id}' introuvable")
    site = session.get(SiteTable, ruche.id_site)
    pays = site.pays if site else "Sénégal"

    valide, motif = verifier_coherence_mesure(
        mesure.temperature, mesure.humidite, mesure.poids_kg, mesure.date, pays
    )
    if not valide:
        mongo_db.rejets.insert_one(
            {
                "collection": "measures",
                "motif": motif,
                "pays": pays,
                "document": mesure.model_dump(mode="json"),
                "date_rejet": datetime.now(timezone.utc),
            }
        )
        raise HTTPException(status_code=400, detail=motif)

    doc = {
        "ruche_id": mesure.ruche_id,
        "date": mesure.date,
        "temperature": mesure.temperature,
        "humidite": mesure.humidite,
        "poids_kg": mesure.poids_kg,
        "origine": mesure.origine,
    }
    try:
        res = mongo_db.measures.insert_one(doc)
    except DuplicateKeyError:
        mongo_db.rejets.insert_one(
            {
                "collection": "measures",
                "motif": f"Doublon mesure ({mesure.ruche_id}, {mesure.date.isoformat()})",
                "pays": pays,
                "document": mesure.model_dump(mode="json"),
                "date_rejet": datetime.now(timezone.utc),
            }
        )
        raise HTTPException(status_code=409, detail="Mesure déjà enregistrée (doublon)")
    doc["_id"] = str(res.inserted_id)
    enregistrer_derniere_mesure(mesure.ruche_id, doc)
    return doc


@routeur.post("/batch", status_code=201, include_in_schema=False)
def importer_mesures_batch(
    mesures: list[MeasureInput],
    session: Session = Depends(get_session),
    mongo_db: Database = Depends(get_mongo_db),
):
    """Filtre un lot de mesures selon la cohérence climatique avant insertion MongoDB."""
    pays_par_ruche = charger_pays_par_ruche(session)
    a_inserer = []
    rejets = []
    maintenant = datetime.now(timezone.utc)

    for m in mesures:
        pays = pays_par_ruche.get(m.ruche_id)
        if pays is None:
            rejets.append(
                {
                    "collection": "measures",
                    "motif": f"Ruche '{m.ruche_id}' introuvable",
                    "document": m.model_dump(mode="json"),
                    "date_rejet": maintenant,
                }
            )
            continue

        valide, motif = verifier_coherence_mesure(
            m.temperature, m.humidite, m.poids_kg, m.date, pays
        )
        if not valide:
            rejets.append(
                {
                    "collection": "measures",
                    "motif": motif,
                    "pays": pays,
                    "document": m.model_dump(mode="json"),
                    "date_rejet": maintenant,
                }
            )
            continue

        a_inserer.append(
            {
                "ruche_id": m.ruche_id,
                "date": m.date,
                "temperature": m.temperature,
                "humidite": m.humidite,
                "poids_kg": m.poids_kg,
                "origine": m.origine,
            }
        )

    if a_inserer:
        mongo_db.measures.insert_many(a_inserer, ordered=False)
    if rejets:
        mongo_db.rejets.insert_many(rejets, ordered=False)

    return {"acceptees": len(a_inserer), "rejetees": len(rejets)}


@routeur.get("")
def lister_mesures(
    ruche_id: str | None = None,
    limite: int = 20,
    mongo_db: Database = Depends(get_mongo_db),
):
    filtre = {"ruche_id": ruche_id} if ruche_id else {}
    docs = list(mongo_db.measures.find(filtre).sort("date", DESCENDING).limit(limite))
    for d in docs:
        d["_id"] = str(d["_id"])
    return docs


@routeur.get("/all")
def lister_toutes_les_mesures(mongo_db: Database = Depends(get_mongo_db)):
    total = mongo_db.measures.count_documents({})
    docs = list(mongo_db.measures.find().sort("date", DESCENDING).limit(100))
    for d in docs:
        d["_id"] = str(d["_id"])
    return {"total": total, "affichees": len(docs), "measures": docs}


@routeur.get("/rejets")
def lister_rejets(limite: int = 20, mongo_db: Database = Depends(get_mongo_db)):
    """Consulte le journal des documents rejetés par les contrôles de qualité/cohérence."""
    total = mongo_db.rejets.count_documents({})
    docs = list(mongo_db.rejets.find().sort("date_rejet", DESCENDING).limit(limite))
    for d in docs:
        d["_id"] = str(d["_id"])
    return {"total_rejets": total, "exemples": docs}


@routeur.get("/{ruche_id}/derniere")
def obtenir_derniere_mesure(ruche_id: str, mongo_db: Database = Depends(get_mongo_db)):
    """Retourne la dernière mesure d'une ruche (cache Redis en priorité, sinon MongoDB)."""
    en_cache = lire_derniere_mesure(ruche_id)
    if en_cache is not None:
        return {"source": "redis_cache", "mesure": en_cache}

    doc = mongo_db.measures.find_one({"ruche_id": ruche_id}, sort=[("date", DESCENDING)])
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Aucune mesure trouvée pour la ruche '{ruche_id}'")
    doc["_id"] = str(doc["_id"])
    enregistrer_derniere_mesure(ruche_id, doc)
    return {"source": "mongodb", "mesure": doc}
