from fastapi import APIRouter
from pydantic import BaseModel

from app.redis_client import lister_alertes_redis, publier_alerte

routeur = APIRouter(prefix="/alertes", tags=["Alertes (Redis)"])


class AlerteInput(BaseModel):
    site: str
    ruche_id: str
    type: str = "inspection_critique"
    message: str


@routeur.get("/all")
def lister_toutes_les_alertes():
    """Renvoie les dernières alertes stockées dans Redis (TTL 24 h, sans aucun input)."""
    alertes = lister_alertes_redis()
    return {"total": len(alertes), "alertes": alertes}


@routeur.post("", status_code=201, include_in_schema=False)
def envoyer_alerte(alerte: AlerteInput):
    """Publie une alerte en temps réel sur le canal Redis `alertes:<site>`."""
    return publier_alerte(alerte.site, alerte.ruche_id, alerte.type, alerte.message)
