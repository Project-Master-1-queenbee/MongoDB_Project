from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ValidationError
from pymongo import DESCENDING
from pymongo.database import Database
from pymongo.errors import BulkWriteError
from sqlmodel import Session, select

from app.services.coherence import contient_operateur_mongo, verifier_coherence_mesure
from app.db.postgres import determiner_climat, get_session, seed_recolte_demo
from app.modeles import (
    HiveImportInput,
    InspectionInput,
    MeasureInput,
    RucheTable,
    SiteTable,
)
from app.db.mongo import get_mongo_db
from app.db.redis import (
    enregistrer_derniere_mesure,
    enregistrer_ruche_site_redis,
    invalider_synthese_cache,
    maj_etat_inspection_redis,
    maj_etat_ruche_redis,
    publier_alerte,
)

routeur = APIRouter(prefix="/ingestion", tags=["Ingestion & Contrôle Qualité"])

# Cache mémoire : ruche_id -> (id_site, pays) pour éviter de relire PostgreSQL à chaque lot
_cache_ruches: dict[str, tuple[str, str]] | None = None


def obtenir_cache_ruches(session: Session) -> dict[str, tuple[str, str]]:
    """Charge une seule fois en mémoire le mapping ruche_id -> (id_site, pays) depuis PostgreSQL."""
    global _cache_ruches
    if _cache_ruches is None:
        sites = {s.id: s.pays for s in session.exec(select(SiteTable)).all()}
        _cache_ruches = {
            r.id: (r.id_site, sites.get(r.id_site, "Sénégal"))
            for r in session.exec(select(RucheTable)).all()
        }
    return _cache_ruches


def invalider_cache_ruches() -> None:
    """Vide le cache mémoire des ruches quand de nouvelles ruches sont ajoutées."""
    global _cache_ruches
    _cache_ruches = None


class LotIngestion(BaseModel):
    type: Literal["hive", "inspection", "measure"]
    documents: list[dict[str, Any]]


def ajouter_rejet(rejets: list, collection: str, motif: str, doc: dict):
    """Ajoute un document refusé (avec son motif et la date) dans la liste des rejets à enregistrer."""
    rejets.append(
        {
            "collection": collection,
            "motif": motif,
            "document": doc,
            "date_rejet": datetime.now(timezone.utc),
        }
    )


def ingerer_hives(documents: list[dict], session: Session, mongo_db: Database, rejets: list):
    """Valide et importe les ruches : crée les sites et ruches dans PostgreSQL, copie GeoJSON dans MongoDB et remplit le Set Redis."""
    sites_vus = {s.id for s in session.exec(select(SiteTable)).all()}
    ruches_vues = {r.id for r in session.exec(select(RucheTable)).all()}
    valides = []
    doublons = 0

    for doc in documents:
        # 1. Anti-injection NoSQL : rejette toute clé commençant par '$'
        if contient_operateur_mongo(doc):
            ajouter_rejet(rejets, "hives", "Clé '$' interdite", doc)
            continue
        # 2. Validation du schéma (champs obligatoires et types Pydantic)
        try:
            hive = HiveImportInput(**doc)
        except ValidationError:
            ajouter_rejet(rejets, "hives", "Format ruche invalide", doc)
            continue
        # 3. Anti-doublon sur le code de la ruche
        if hive.code in ruches_vues:
            doublons += 1
            ajouter_rejet(rejets, "hives", f"Doublon ruche {hive.code}", doc)
            continue
        ruches_vues.add(hive.code)
        valides.append(hive)

    # 1. Créer les sites d'abord (clé étrangère)
    for hive in valides:
        if hive.site not in sites_vus:
            session.add(
                SiteTable(
                    id=hive.site,
                    nom=hive.site.split("-", 1)[-1],
                    pays=hive.pays,
                    climat=determiner_climat(hive.pays),
                )
            )
            sites_vus.add(hive.site)
    session.flush()

    # 2. Créer les ruches dans PostgreSQL + copie dans MongoDB
    for hive in valides:
        lon, lat = hive.position.get("coordinates", [0.0, 0.0])
        session.add(
            RucheTable(
                id=hive.code,
                id_site=hive.site,
                espece=hive.espece,
                actif=hive.actif,
                longitude=float(lon),
                latitude=float(lat),
                tags=",".join(hive.tags),
            )
        )
        mongo_db.hives.update_one(
            {"_id": hive.code},
            {"$setOnInsert": {"_id": hive.code, **hive.model_dump()}},
            upsert=True,
        )
        enregistrer_ruche_site_redis(hive.site, hive.code)

    session.commit()
    if valides:
        invalider_cache_ruches()
    seed_recolte_demo(session)
    return len(valides), doublons


def ingerer_inspections(documents: list[dict], session: Session, mongo_db: Database, rejets: list):
    """Valide et insère les inspections dans MongoDB (idempotent par _id), invalide le cache synthèse et publie une alerte Redis si critique."""
    ruches_info = obtenir_cache_ruches(session)
    acceptes = 0
    doublons = 0

    for doc in documents:
        # 1. Anti-injection NoSQL : rejette toute clé commençant par '$'
        if contient_operateur_mongo(doc):
            ajouter_rejet(rejets, "inspections", "Clé '$' interdite", doc)
            continue
        # 2. Validation du schéma Pydantic (état, date, observations)
        try:
            insp = InspectionInput(**doc)
        except ValidationError:
            ajouter_rejet(rejets, "inspections", "Format inspection invalide", doc)
            continue
        # 3. Intégrité référentielle : la ruche doit exister dans PostgreSQL
        if insp.ruche_id not in ruches_info:
            ajouter_rejet(rejets, "inspections", f"Ruche {insp.ruche_id} inconnue", doc)
            continue

        # 4. Anti-doublon idempotent dans MongoDB ($setOnInsert sur _id)
        id_doc = insp.id or f"{insp.ruche_id}_{insp.date.isoformat()}"
        maintenant = datetime.now(timezone.utc)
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
        if res.upserted_id is None:
            doublons += 1
            ajouter_rejet(rejets, "inspections", f"Doublon inspection {id_doc}", doc)
        else:
            acceptes += 1
            site_ruche = ruches_info[insp.ruche_id][0]
            invalider_synthese_cache(site_ruche)
            maj_etat_inspection_redis(insp.ruche_id, site_ruche, insp.etat)
            if insp.etat == "critique":
                publier_alerte(
                    site=site_ruche,
                    ruche_id=insp.ruche_id,
                    type_alerte="inspection_critique",
                    message=f"Inspection critique détectée sur la ruche {insp.ruche_id}",
                )

    return acceptes, doublons


def ingerer_mesures(documents: list[dict], session: Session, mongo_db: Database, rejets: list):
    """Filtre les mesures (anti-$, doublons, cohérence météo par pays/saison), insère les valides dans MongoDB et met à jour le cache Redis."""
    ruches_info = obtenir_cache_ruches(session)

    vus = set()
    a_inserer = []
    dernieres_par_ruche: dict[str, dict] = {}
    doublons = 0

    for doc in documents:
        # 1. Anti-injection NoSQL : rejette toute clé commençant par '$'
        if contient_operateur_mongo(doc):
            ajouter_rejet(rejets, "measures", "Clé '$' interdite", doc)
            continue
        # 2. Validation du schéma Pydantic (types température, humidité, poids, date)
        try:
            m = MeasureInput(**doc)
        except ValidationError:
            ajouter_rejet(rejets, "measures", "Format mesure invalide", doc)
            continue
        # 3. Intégrité référentielle : la ruche doit exister dans PostgreSQL
        if m.ruche_id not in ruches_info:
            ajouter_rejet(rejets, "measures", f"Ruche {m.ruche_id} inconnue", doc)
            continue
        # 4. Anti-doublon dans le lot courant sur le couple (ruche_id, date)
        if (m.ruche_id, m.date) in vus:
            doublons += 1
            ajouter_rejet(rejets, "measures", "Doublon dans le lot", doc)
            continue
        vus.add((m.ruche_id, m.date))

        # 5. Cohérence physique et météo selon le pays et la saison
        valide, motif = verifier_coherence_mesure(
            m.temperature, m.humidite, m.poids_kg, m.date, ruches_info[m.ruche_id][1]
        )
        if not valide:
            ajouter_rejet(rejets, "measures", motif, doc)
            continue

        mesure_dict = m.model_dump()
        a_inserer.append(mesure_dict)
        precedente = dernieres_par_ruche.get(m.ruche_id)
        if precedente is None or m.date >= precedente["date"]:
            dernieres_par_ruche[m.ruche_id] = mesure_dict

    acceptes = 0
    if a_inserer:
        # 6. Insertion en lot MongoDB + anti-doublon global via l'index unique (ruche_id, date)
        try:
            res = mongo_db.measures.insert_many(a_inserer, ordered=False)
            acceptes = len(res.inserted_ids)
        except BulkWriteError as err:
            acceptes = err.details.get("nInserted", 0)
            doublons += len(err.details.get("writeErrors", []))

        for ruche_id, derniere in dernieres_par_ruche.items():
            enregistrer_derniere_mesure(ruche_id, derniere)
            maj_etat_ruche_redis(
                ruche_id=ruche_id,
                site=ruches_info[ruche_id][0],
                temperature=derniere["temperature"],
                humidite=derniere["humidite"],
                poids=derniere.get("poids_kg"),
            )

    return acceptes, doublons


@routeur.post("", status_code=201, include_in_schema=False)
def ingerer_donnees(
    lot: LotIngestion,
    session: Session = Depends(get_session),
    mongo_db: Database = Depends(get_mongo_db),
):
    """Point d'entrée unique POST /ingestion : oriente le lot (hive, inspection, measure) et enregistre les rejets dans MongoDB."""
    rejets = []

    if lot.type == "hive":
        acceptes, doublons = ingerer_hives(lot.documents, session, mongo_db, rejets)
    elif lot.type == "inspection":
        acceptes, doublons = ingerer_inspections(lot.documents, session, mongo_db, rejets)
    else:
        acceptes, doublons = ingerer_mesures(lot.documents, session, mongo_db, rejets)

    if rejets:
        mongo_db.rejets.insert_many(rejets, ordered=False)

    return {
        "type": lot.type,
        "acceptes": acceptes,
        "doublons": doublons,
        "rejetes": len(rejets) - doublons,
    }


@routeur.get("/rejets/all")
def consulter_tous_les_rejets(mongo_db: Database = Depends(get_mongo_db)):
    """Retourne tous les documents rejetés enregistrés dans MongoDB, du plus récent au plus ancien."""
    docs = list(mongo_db.rejets.find().sort("date_rejet", DESCENDING))
    for d in docs:
        d["_id"] = str(d["_id"])
    return {"total_rejets": len(docs), "rejets": docs}


@routeur.get("/rejets")
def consulter_rejets(
    collection: str | None = None,
    limite: int = 20,
    mongo_db: Database = Depends(get_mongo_db),
):
    """Consulte les derniers rejets dans MongoDB, avec filtre optionnel par collection et limite."""
    filtre = {"collection": collection} if collection else {}
    total = mongo_db.rejets.count_documents(filtre)
    docs = list(mongo_db.rejets.find(filtre).sort("date_rejet", DESCENDING).limit(limite))
    for d in docs:
        d["_id"] = str(d["_id"])
    return {"total_rejets": total, "exemples": docs}
