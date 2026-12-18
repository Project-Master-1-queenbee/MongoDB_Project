from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from app.db.postgres import get_session
from app.modeles import UserReponse, UserTable

routeur = APIRouter(prefix="/users", tags=["Users (PostgreSQL)"])


@routeur.get("", response_model=list[UserReponse])
def lister_users(session: Session = Depends(get_session)):
    return session.exec(select(UserTable)).all()


@routeur.get("/all", response_model=list[UserReponse])
def lister_tous_les_users(session: Session = Depends(get_session)):
    return session.exec(select(UserTable)).all()
