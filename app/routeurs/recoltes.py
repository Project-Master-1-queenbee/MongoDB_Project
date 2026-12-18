from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from app.db.postgres import get_session
from app.modeles import RecolteReponse, RecolteTable

routeur = APIRouter(prefix="/recoltes", tags=["Récoltes (PostgreSQL)"])


@routeur.get("", response_model=list[RecolteReponse])
def lister_recoltes(session: Session = Depends(get_session)):
    return session.exec(select(RecolteTable)).all()


@routeur.get("/all", response_model=list[RecolteReponse])
def lister_toutes_les_recoltes(session: Session = Depends(get_session)):
    return session.exec(select(RecolteTable)).all()
