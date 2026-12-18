from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pymongo import DESCENDING
from pymongo.database import Database
from sqlmodel import Session

from app.services.coherence import contient_operateur_mongo
from app.db.postgres import get_session
from app.modeles import InspectionInput, InspectionUpdate, RucheTable
from app.db.mongo import get_mongo_db
from app.db.redis import invalider_synthese_cache, publier_alerte

routeur = APIRouter(tags=["Inspections (MongoDB)"])


def enregistrer_rejet(mongo_db: Database, motif: str, document: dict):
    mongo_db.rejets.insert_one(
        {
            "collection": "inspections",
            "motif": motif,
            "document": document,
            "date_rejet": datetime.now(timezone.utc),
        }
    )


@routeur.post("/inspections", status_code=201, include_in_schema=False)
def creer_inspection(
    inspection: InspectionInput,
    response: Response,
    session: Session = Depends(get_session),
    mongo_db: Database = Depends(get_mongo_db),
):
    donnees = inspection.model_dump(by_alias=True)

    # Protection anti-injection NoSQL (rejet des clés commençant par '$')
    if contient_operateur_mongo(donnees):
        enregistrer_rejet(mongo_db, "Clé interdite commençant par '$'", donnees)
        raise HTTPException(status_code=400, detail="Entrée invalide : opérateur '$' interdit")

    ruche = session.get(RucheTable, inspection.ruche_id)
    if ruche is None:
        enregistrer_rejet(mongo_db, f"Ruche '{inspection.ruche_id}' inconnue", donnees)
        raise HTTPException(status_code=400, detail=f"Ruche '{inspection.ruche_id}' inconnue")

    id_doc = inspection.id or str(uuid4())
    maintenant = datetime.now(timezone.utc)
    doc_a_inserer = {
        "ruche_id": inspection.ruche_id,
        "date": inspection.date,
        "etat": inspection.etat,
        "observations": inspection.observations,
        "version": 1,
        "auteur": inspection.auteur,
        "origine": inspection.origine,
        "cree_le": maintenant,
        "modifie_le": maintenant,
    }

    resultat = mongo_db.inspections.update_one(
        {"_id": id_doc},
        {"$setOnInsert": doc_a_inserer},
        upsert=True,
    )

    if resultat.upserted_id is None:
        response.status_code = 200
        existant = mongo_db.inspections.find_one({"_id": id_doc})
        return {"statut": "deja_recue", "inspection": existant}

    invalider_synthese_cache(ruche.id_site)

    if inspection.etat == "critique":
        publier_alerte(
            site=ruche.id_site,
            ruche_id=inspection.ruche_id,
            type_alerte="inspection_critique",
            message=f"Inspection critique détectée sur la ruche {inspection.ruche_id}",
        )

    return {"statut": "creee", "inspection": {"_id": id_doc, **doc_a_inserer}}


@routeur.post("/inspections/batch", status_code=201, include_in_schema=False)
def importer_inspections_batch(
    inspections: list[InspectionInput],
    session: Session = Depends(get_session),
    mongo_db: Database = Depends(get_mongo_db),
):
    acceptees = 0
    rejetees = 0
    maintenant = datetime.now(timezone.utc)

    for insp in inspections:
        donnees = insp.model_dump(by_alias=True)
        if contient_operateur_mongo(donnees):
            enregistrer_rejet(mongo_db, "Clé interdite commençant par '$'", donnees)
            rejetees += 1
            continue
        if session.get(RucheTable, insp.ruche_id) is None:
            enregistrer_rejet(mongo_db, f"Ruche '{insp.ruche_id}' inconnue", donnees)
            rejetees += 1
            continue

        id_doc = insp.id or f"{insp.ruche_id}_{insp.date.isoformat()}"
        res = mongo_db.inspections.update_one(
            {"_id": id_doc},
            {
                "$setOnInsert": {
                    "ruche_id": insp.ruche_id,
                    "date": insp.date,
                    "etat": insp.etat,
                    "observations": insp.observations,
                    "version": 1,
                    "auteur": insp.auteur,
                    "origine": insp.origine,
                    "cree_le": maintenant,
                    "modifie_le": maintenant,
                }
            },
            upsert=True,
        )
        if res.upserted_id is not None:
            acceptees += 1

    return {"acceptees": acceptees, "rejetees": rejetees}


@routeur.put("/inspections/{id_inspection}", include_in_schema=False)
def modifier_inspection(
    id_inspection: str,
    maj: InspectionUpdate,
    mongo_db: Database = Depends(get_mongo_db),
):
    champs = {}
    if maj.etat is not None:
        champs["etat"] = maj.etat
    if maj.observations is not None:
        if contient_operateur_mongo(maj.observations):
            raise HTTPException(status_code=400, detail="Entrée invalide : opérateur '$' interdit")
        champs["observations"] = maj.observations
    champs["modifie_le"] = datetime.now(timezone.utc)
    champs["auteur"] = maj.auteur

    resultat = mongo_db.inspections.update_one(
        {"_id": id_inspection, "version": maj.version},
        {"$set": champs, "$inc": {"version": 1}},
    )
    if resultat.matched_count == 0:
        if mongo_db.inspections.find_one({"_id": id_inspection}) is None:
            raise HTTPException(status_code=404, detail="Inspection introuvable")
        raise HTTPException(
            status_code=409,
            detail="Conflit de version : le document a été modifié entre-temps",
        )
    return mongo_db.inspections.find_one({"_id": id_inspection})


@routeur.get("/inspections")
def lister_inspections(limite: int = 20, mongo_db: Database = Depends(get_mongo_db)):
    return list(mongo_db.inspections.find().sort("date", DESCENDING).limit(limite))


@routeur.get("/inspections/all")
def lister_toutes_les_inspections(mongo_db: Database = Depends(get_mongo_db)):
    return list(mongo_db.inspections.find().sort("date", DESCENDING))


@routeur.get("/inspections/{id_inspection}")
def lire_inspection(id_inspection: str, mongo_db: Database = Depends(get_mongo_db)):
    doc = mongo_db.inspections.find_one({"_id": id_inspection})
    if doc is None:
        raise HTTPException(status_code=404, detail="Inspection introuvable")
    return doc


@routeur.get("/ruches/{id_ruche}/inspections")
def lister_inspections_ruche(
    id_ruche: str,
    limite: int = 20,
    curseur_date: datetime | None = None,
    curseur_id: str | None = None,
    mongo_db: Database = Depends(get_mongo_db),
):
    """Pagination par curseur sur (date, _id) avec l'index {date: -1, _id: -1}."""
    filtre: dict = {"ruche_id": id_ruche}
    if curseur_date is not None and curseur_id is not None:
        filtre["$or"] = [
            {"date": {"$lt": curseur_date}},
            {"date": curseur_date, "_id": {"$lt": curseur_id}},
        ]

    docs = list(
        mongo_db.inspections.find(filtre)
        .sort([("date", DESCENDING), ("_id", DESCENDING)])
        .limit(limite)
    )
    prochain_curseur = None
    if len(docs) == limite:
        prochain_curseur = {"date": docs[-1]["date"], "_id": docs[-1]["_id"]}
    return {"items": docs, "prochain_curseur": prochain_curseur}
