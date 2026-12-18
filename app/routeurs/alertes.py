from fastapi import APIRouter
from pydantic import BaseModel

from app.db.redis import get_redis, lister_alertes_redis, publier_alerte, top_risques_redis

routeur = APIRouter(prefix="/alertes", tags=["Alertes & Redis"])


class AlerteInput(BaseModel):
    site: str
    ruche_id: str
    type: str = "inspection_critique"
    message: str


@routeur.get("/all")
def lister_toutes_les_alertes():
    alertes = lister_alertes_redis()
    return {"total": len(alertes), "alertes": alertes}


@routeur.get("/risques")
def lister_top_risques(limite: int = 10):
    return {"top_risques": top_risques_redis(limite)}


@routeur.get("/structures")
def resumer_structures_redis():
    r = get_redis()
    return {
        "String": {
            "syntheses_en_cache": len(r.keys("synthese:*")),
            "dernieres_mesures": len(r.keys("mesure:derniere:*")),
        },
        "Hash": {
            "ruches_suivies": len(r.keys("ruche:*")),
            "exemple_QB-0001": r.hgetall("ruche:QB-0001"),
        },
        "Set": {
            "sites_indexes": len(r.keys("site:*:ruches")),
            "nb_ruches_SN-Thies": r.scard("site:SN-Thies:ruches"),
        },
        "SortedSet": {
            "total_classees": r.zcard("risque"),
            "top_5_risques": top_risques_redis(5),
        },
        "List": {
            "file_envois": r.llen("file:envois"),
            "alertes_historique": r.llen("alertes:historique"),
        },
    }


@routeur.post("", status_code=201, include_in_schema=False)
def envoyer_alerte(alerte: AlerteInput):
    """Publie une alerte en temps réel sur le canal Redis `alertes:<site>`."""
    return publier_alerte(alerte.site, alerte.ruche_id, alerte.type, alerte.message)
