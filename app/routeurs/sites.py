from fastapi import APIRouter, Depends, HTTPException, Response
from pymongo.database import Database
from sqlmodel import Session, select

from app.db.postgres import get_session
from app.modeles import RucheTable, SiteReponse, SiteTable
from app.db.mongo import get_mongo_db
from app.db.redis import ecrire_synthese_cache, lire_synthese_cache

routeur = APIRouter(prefix="/sites", tags=["Sites (PostgreSQL)"])


def calculer_synthese(id_site: str, session: Session, mongo_db: Database) -> dict:
    """Calcule la synthèse d'un site depuis PostgreSQL + MongoDB (sans cache)."""
    site = session.get(SiteTable, id_site)
    if site is None:
        raise HTTPException(status_code=404, detail=f"Site '{id_site}' introuvable")

    ruches = session.exec(select(RucheTable).where(RucheTable.id_site == id_site)).all()
    ruche_ids = [r.id for r in ruches]

    nb_inspections = mongo_db.inspections.count_documents({"ruche_id": {"$in": ruche_ids}})
    nb_critiques = mongo_db.inspections.count_documents(
        {"ruche_id": {"$in": ruche_ids}, "etat": "critique"}
    )

    pipeline = [
        {"$match": {"ruche_id": {"$in": ruche_ids}}},
        {
            "$group": {
                "_id": None,
                "nb_mesures": {"$sum": 1},
                "temp_moy": {"$avg": "$temperature"},
                "hum_moy": {"$avg": "$humidite"},
                "poids_moy": {"$avg": "$poids_kg"},
            }
        },
    ]
    agg = list(mongo_db.measures.aggregate(pipeline))
    stats = agg[0] if agg else {"nb_mesures": 0, "temp_moy": 0.0, "hum_moy": 0.0, "poids_moy": 0.0}

    return {
        "site": id_site,
        "pays": site.pays,
        "nb_ruches": len(ruche_ids),
        "nb_inspections": nb_inspections,
        "nb_inspections_critiques": nb_critiques,
        "nb_mesures": stats["nb_mesures"],
        "temperature_moyenne": round(stats["temp_moy"] or 0.0, 2),
        "humidite_moyenne": round(stats["hum_moy"] or 0.0, 2),
        "poids_moyen_kg": round(stats["poids_moy"] or 0.0, 2),
    }


@routeur.get("", response_model=list[SiteReponse])
def lister_sites(nom: str | None = None, session: Session = Depends(get_session)):
    sites = session.exec(select(SiteTable)).all()
    if nom:
        return [s for s in sites if nom.lower() in s.nom.lower()]
    return sites


@routeur.get("/all", response_model=list[SiteReponse])
def lister_tous_les_sites(session: Session = Depends(get_session)):
    return session.exec(select(SiteTable)).all()


@routeur.get("/{id_site}/synthese")
def synthese_site(
    id_site: str,
    response: Response,
    sans_cache: bool = False,
    session: Session = Depends(get_session),
    mongo_db: Database = Depends(get_mongo_db),
):
    """Synthèse d'un site avec pattern Cache-Aside Redis (en-tête X-Cache: HIT / MISS, TTL 300 s)."""
    if not sans_cache:
        cache = lire_synthese_cache(id_site)
        if cache is not None:
            response.headers["X-Cache"] = "HIT"
            return cache

    data = calculer_synthese(id_site, session, mongo_db)

    if not sans_cache:
        ecrire_synthese_cache(id_site, data, ttl=300)
        response.headers["X-Cache"] = "MISS"
    else:
        response.headers["X-Cache"] = "BYPASS"

    return data


@routeur.get("/{id_site}", response_model=SiteReponse)
def lire_site(id_site: str, session: Session = Depends(get_session)):
    site = session.get(SiteTable, id_site)
    if site is None:
        raise HTTPException(status_code=404, detail=f"Site '{id_site}' introuvable")
    return site
