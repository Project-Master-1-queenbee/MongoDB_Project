from datetime import datetime, timezone
import json
import logging
import os

import redis

journal = logging.getLogger("queenBe.redis")

REDIS_URL = os.getenv("REDIS_URL", "redis://:queenbee_redis@127.0.0.1:6380/0")
CLE_HISTORIQUE = "alertes:historique"
TTL_HISTORIQUE = 86400  # 24 h

_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    return _client


def fermer_redis() -> None:
    global _client
    if _client is not None:
        _client.close()
        _client = None


def publier_alerte(site: str, ruche_id: str, type_alerte: str, message: str) -> dict:
    """Publie une alerte temps réel sur le canal Redis `alertes:<site>` et la garde 24 h en historique."""
    alerte = {
        "site": site,
        "ruche_id": ruche_id,
        "type": type_alerte,
        "message": message,
        "date": datetime.now(timezone.utc).isoformat(),
    }
    try:
        r = get_redis()
        canal = f"alertes:{site}"
        payload = json.dumps(alerte, ensure_ascii=False)
        abonnes = r.publish(canal, payload)
        r.lpush(CLE_HISTORIQUE, payload)
        r.ltrim(CLE_HISTORIQUE, 0, 99)
        r.expire(CLE_HISTORIQUE, TTL_HISTORIQUE)
        alerte["canal"] = canal
        alerte["abonnes_notifies"] = abonnes
    except Exception as exc:
        journal.warning("Redis indisponible lors de la publication d'alerte : %s", exc)
    return alerte


def lister_alertes_redis() -> list[dict]:
    try:
        r = get_redis()
        bruts = r.lrange(CLE_HISTORIQUE, 0, 99)
        return [json.loads(item) for item in bruts]
    except Exception as exc:
        journal.warning("Redis indisponible lors de la lecture des alertes : %s", exc)
        return []


def enregistrer_derniere_mesure(ruche_id: str, mesure: dict, ttl: int = TTL_HISTORIQUE) -> None:
    """Met en cache dans Redis la dernière mesure valide d'une ruche (TTL 24 h)."""
    try:
        r = get_redis()
        r.setex(f"mesure:derniere:{ruche_id}", ttl, json.dumps(mesure, default=str, ensure_ascii=False))
    except Exception as exc:
        journal.warning("Redis indisponible lors de la mise en cache mesure : %s", exc)


def lire_derniere_mesure(ruche_id: str) -> dict | None:
    """Lit la dernière mesure d'une ruche depuis le cache Redis (ou None si absente/expirée)."""
    try:
        r = get_redis()
        brut = r.get(f"mesure:derniere:{ruche_id}")
        return json.loads(brut) if brut else None
    except Exception as exc:
        journal.warning("Redis indisponible lors de la lecture du cache mesure : %s", exc)
        return None
