from datetime import datetime, timezone
import json
import logging
import os
import secrets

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

        # File FIFO d'alertes sans doublons
        alerte_id = f"alerte:{ruche_id}:{type_alerte}"
        if r.lpos("file:envois", alerte_id) is None:
            r.rpush("file:envois", alerte_id)
        r.set(alerte_id, message, ex=TTL_HISTORIQUE)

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


def lire_synthese_cache(site: str) -> dict | None:
    """Lit la synthèse d'un site depuis Redis (clé `synthese:<site>`)."""
    try:
        r = get_redis()
        brut = r.get(f"synthese:{site}")
        return json.loads(brut) if brut else None
    except Exception as exc:
        journal.warning("Redis indisponible (lecture synthese:%s) : %s", site, exc)
        return None


def ecrire_synthese_cache(site: str, data: dict, ttl: int = 300) -> None:
    """Enregistre la synthèse d'un site dans Redis avec un TTL (par défaut 300 s)."""
    try:
        r = get_redis()
        r.set(f"synthese:{site}", json.dumps(data, ensure_ascii=False), ex=ttl)
    except Exception as exc:
        journal.warning("Redis indisponible (écriture synthese:%s) : %s", site, exc)


def invalider_synthese_cache(site: str) -> None:
    """Supprime le cache de synthèse d'un site après une nouvelle inspection."""
    try:
        r = get_redis()
        r.delete(f"synthese:{site}")
    except Exception as exc:
        journal.warning("Redis indisponible (invalidation synthese:%s) : %s", site, exc)


def enregistrer_ruche_site_redis(site: str, ruche_id: str) -> None:
    try:
        r = get_redis()
        r.sadd(f"site:{site}:ruches", ruche_id)
    except Exception as exc:
        journal.warning("Redis indisponible (SADD site:%s) : %s", site, exc)


def maj_etat_ruche_redis(
    ruche_id: str,
    site: str,
    temperature: float,
    humidite: float,
    poids: float | None,
) -> None:
    score = 10
    if temperature > 38 or temperature < 18:
        score += 40
    if humidite > 80 or humidite < 25:
        score += 20
    score = min(score, 100)

    try:
        r = get_redis()
        r.hset(
            f"ruche:{ruche_id}",
            mapping={
                "site": site,
                "temperature": str(temperature),
                "humidite": str(humidite),
                "poids": str(poids if poids is not None else ""),
            },
        )
        # gt=True : ajoute la ruche si absente et ne baisse jamais un score critique existant
        r.zadd("risque", {ruche_id: score}, gt=True)
        r.zadd(f"risque:{site}", {ruche_id: score}, gt=True)
    except Exception as exc:
        journal.warning("Redis indisponible (HSET/ZADD %s) : %s", ruche_id, exc)


def maj_etat_inspection_redis(ruche_id: str, site: str, etat: str) -> None:
    try:
        r = get_redis()
        r.hset(f"ruche:{ruche_id}", mapping={"site": site, "etat": etat})
        if etat == "critique":
            r.zadd("risque", {ruche_id: 90})
            r.zadd(f"risque:{site}", {ruche_id: 90})
    except Exception as exc:
        journal.warning("Redis indisponible (inspection %s) : %s", ruche_id, exc)


def top_risques_redis(limite: int = 10) -> list[dict]:
    try:
        r = get_redis()
        items = r.zrevrange("risque", 0, limite - 1, withscores=True)
        return [{"ruche_id": rid, "niveau_risque": int(score)} for rid, score in items]
    except Exception as exc:
        journal.warning("Redis indisponible (ZREVRANGE risque) : %s", exc)
        return []


_LUA_COMPTEUR = """
local n = redis.call("INCR", KEYS[1])
if n == 1 then redis.call("EXPIRE", KEYS[1], ARGV[1]) end
return n
"""


def incrementer_compteur(cle: str, fenetre_sec: int = 60) -> int:
    """Incrémente un compteur Redis avec TTL atomique via script Lua."""
    r = get_redis()
    return int(r.eval(_LUA_COMPTEUR, 1, cle, fenetre_sec))


def creer_session(user_email: str, ttl: int = 1800) -> str:
    """Crée une session aléatoire dans Redis avec expiration."""
    sid = secrets.token_urlsafe(24)
    r = get_redis()
    r.set(f"session:{sid}", user_email, ex=ttl)
    return sid


def supprimer_session(sid: str) -> None:
    r = get_redis()
    r.delete(f"session:{sid}")
