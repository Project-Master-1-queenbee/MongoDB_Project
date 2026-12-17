from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from app.database import get_session
from app.modeles import SiteReponse, SiteTable

routeur = APIRouter(prefix="/sites", tags=["Sites (PostgreSQL)"])


@routeur.get("", response_model=list[SiteReponse])
def lister_sites(nom: str | None = None, session: Session = Depends(get_session)):
    sites = session.exec(select(SiteTable)).all()
    if nom:
        return [s for s in sites if nom.lower() in s.nom.lower()]
    return sites


@routeur.get("/all", response_model=list[SiteReponse])
def lister_tous_les_sites(session: Session = Depends(get_session)):
    return session.exec(select(SiteTable)).all()


@routeur.get("/{id_site}", response_model=SiteReponse)
def lire_site(id_site: str, session: Session = Depends(get_session)):
    site = session.get(SiteTable, id_site)
    if site is None:
        raise HTTPException(status_code=404, detail=f"Site '{id_site}' introuvable")
    return site
