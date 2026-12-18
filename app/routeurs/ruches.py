from fastapi import APIRouter, Depends, HTTPException
from pymongo.database import Database
from sqlmodel import Session, select

from app.db.postgres import determiner_climat, get_session, seed_recolte_demo
from app.modeles import HiveImportInput, RucheReponse, RucheTable, SiteTable
from app.db.mongo import get_mongo_db

routeur = APIRouter(prefix="/ruches", tags=["Ruches (PostgreSQL)"])


@routeur.get("", response_model=list[RucheReponse])
def lister_ruches(
    id_site: str | None = None,
    limite: int = 50,
    session: Session = Depends(get_session),
):
    requete = select(RucheTable)
    if id_site is not None:
        requete = requete.where(RucheTable.id_site == id_site)
    return session.exec(requete.limit(limite)).all()


@routeur.get("/all", response_model=list[RucheReponse])
def lister_toutes_les_ruches(session: Session = Depends(get_session)):
    return session.exec(select(RucheTable)).all()


@routeur.get("/statistiques")
def statistiques_ruches(session: Session = Depends(get_session)):
    ruches = session.exec(select(RucheTable)).all()
    sites = session.exec(select(SiteTable)).all()
    actives = sum(1 for r in ruches if r.actif)
    return {
        "nombre_sites": len(sites),
        "nombre_ruches": len(ruches),
        "ruches_actives": actives,
    }


@routeur.get("/{id_ruche}", response_model=RucheReponse)
def lire_ruche(id_ruche: str, session: Session = Depends(get_session)):
    ruche = session.get(RucheTable, id_ruche)
    if ruche is None:
        raise HTTPException(status_code=404, detail=f"Ruche '{id_ruche}' introuvable")
    return ruche


@routeur.post("/import", status_code=201, include_in_schema=False)
def importer_ruches(
    hives: list[HiveImportInput],
    session: Session = Depends(get_session),
    mongo_db: Database = Depends(get_mongo_db),
):
    """Importe les sites et ruches dans PostgreSQL (+ copie de référence GeoJSON dans MongoDB)."""
    sites_crees = 0
    ruches_creees = 0

    sites_existants = {s.id for s in session.exec(select(SiteTable)).all()}
    ruches_existantes = {r.id for r in session.exec(select(RucheTable)).all()}

    for hive in hives:
        if hive.site not in sites_existants:
            nom_site = hive.site.split("-", 1)[-1]
            session.add(
                SiteTable(
                    id=hive.site,
                    nom=nom_site,
                    pays=hive.pays,
                    climat=determiner_climat(hive.pays),
                )
            )
            sites_existants.add(hive.site)
            sites_crees += 1
    session.flush()

    for hive in hives:
        if hive.code not in ruches_existantes:
            coords = hive.position.get("coordinates", [0.0, 0.0])
            session.add(
                RucheTable(
                    id=hive.code,
                    id_site=hive.site,
                    espece=hive.espece,
                    actif=hive.actif,
                    longitude=float(coords[0]),
                    latitude=float(coords[1]),
                    tags=",".join(hive.tags),
                )
            )
            ruches_existantes.add(hive.code)
            ruches_creees += 1

        mongo_db.hives.update_one(
            {"_id": hive.code},
            {"$setOnInsert": {"_id": hive.code, **hive.model_dump()}},
            upsert=True,
        )

    session.commit()
    seed_recolte_demo(session)
    return {"sites_crees": sites_crees, "ruches_creees": ruches_creees}
