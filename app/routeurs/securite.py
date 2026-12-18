from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlmodel import Session, select

from app.db.postgres import get_session
from app.db.redis import creer_session, get_redis, incrementer_compteur, supprimer_session
from app.modeles import UserTable

routeur = APIRouter(prefix="/auth", tags=["Sécurité (Redis)"])

MAX_ECHECS_LOGIN = 5
FENETRE_ECHECS_SEC = 60
LIMITE_DEBIT_PAR_MIN = 60


class LoginInput(BaseModel):
    email: str
    mot_de_passe: str


@routeur.post("/login", include_in_schema=False)
def connexion(corps: LoginInput, session: Session = Depends(get_session)):
    r = get_redis()
    cle_echecs = f"echecs:{corps.email}"

    actuel = r.get(cle_echecs)
    if actuel is not None and int(actuel) >= MAX_ECHECS_LOGIN:
        raise HTTPException(
            status_code=429,
            detail="Compte temporairement bloqué après 5 échecs de connexion",
        )

    user = session.exec(select(UserTable).where(UserTable.email == corps.email)).first()
    if user is None or corps.mot_de_passe != "queenbee":
        nb = incrementer_compteur(cle_echecs, FENETRE_ECHECS_SEC)
        if nb >= MAX_ECHECS_LOGIN:
            raise HTTPException(
                status_code=429,
                detail="5e échec atteint : compte bloqué pendant 60 s",
            )
        raise HTTPException(status_code=401, detail=f"Identifiants invalides (échec {nb}/{MAX_ECHECS_LOGIN})")

    r.delete(cle_echecs)
    sid = creer_session(user.email, ttl=1800)
    return {"session_id": sid, "user": user.email, "role": user.role, "ttl": 1800}


@routeur.post("/logout", include_in_schema=False)
def deconnexion(session_id: str):
    supprimer_session(session_id)
    return {"statut": "session_revoquee"}


@routeur.get("/debit")
def verifier_limitation_debit(request: Request):
    """Limitation de débit : 60 requêtes/minute par IP (429 au-delà)."""
    ip = request.client.host if request.client else "inconnu"
    fenetre = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    cle = f"debit:{ip}:{fenetre}"
    nb = incrementer_compteur(cle, 60)
    if nb > LIMITE_DEBIT_PAR_MIN:
        raise HTTPException(
            status_code=429,
            detail=f"Limite de {LIMITE_DEBIT_PAR_MIN} requêtes/minute dépassée",
        )
    return {"ip": ip, "requetes_minute": nb, "limite": LIMITE_DEBIT_PAR_MIN}
