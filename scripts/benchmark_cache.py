"""Benchmark 100 GET /sites/{site}/synthese : sans cache vs avec cache Redis."""

import os
import time
import urllib.request

import redis

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
REDIS_URL = os.getenv("REDIS_URL", "redis://:queenbee_redis@127.0.0.1:6380/0")
SITE = "SN-Thies"
NB_REQUETES = 100


def appeler(url: str) -> tuple[float, str]:
    t0 = time.perf_counter()
    with urllib.request.urlopen(url, timeout=30) as resp:
        resp.read()
        cache_header = resp.headers.get("X-Cache", "")
    dt_ms = (time.perf_counter() - t0) * 1000
    return dt_ms, cache_header


def main():
    r = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    r.delete(f"synthese:{SITE}")

    # 1. Sans cache (calcul MongoDB à chaque requête)
    url_sans_cache = f"{API_URL}/sites/{SITE}/synthese?sans_cache=true"
    temps_sans = [appeler(url_sans_cache)[0] for _ in range(NB_REQUETES)]
    moy_sans = sum(temps_sans) / len(temps_sans)

    # 2. Avec cache Redis (1 MISS + 99 HIT)
    stats_avant = r.info("stats")
    hits_avant = stats_avant["keyspace_hits"]
    misses_avant = stats_avant["keyspace_misses"]

    url_avec_cache = f"{API_URL}/sites/{SITE}/synthese"
    temps_avec = []
    hits_http = 0
    misses_http = 0
    for _ in range(NB_REQUETES):
        dt, header = appeler(url_avec_cache)
        temps_avec.append(dt)
        if header == "HIT":
            hits_http += 1
        elif header == "MISS":
            misses_http += 1

    stats_apres = r.info("stats")
    delta_hits = stats_apres["keyspace_hits"] - hits_avant
    delta_misses = stats_apres["keyspace_misses"] - misses_avant
    hit_ratio = (delta_hits / (delta_hits + delta_misses) * 100) if (delta_hits + delta_misses) else 0.0

    moy_avec = sum(temps_avec) / len(temps_avec)
    gain = moy_sans / moy_avec if moy_avec else 0.0

    print(f"Benchmark ({NB_REQUETES} GET sur /sites/{SITE}/synthese)")
    print(f"  Sans cache : moyenne = {moy_sans:.2f} ms | total = {sum(temps_sans):.1f} ms | calculs MongoDB = {NB_REQUETES}")
    print(f"  Avec cache : moyenne = {moy_avec:.2f} ms | total = {sum(temps_avec):.1f} ms | calculs MongoDB = {misses_http}")
    print(f"  X-Cache    : HIT = {hits_http} | MISS = {misses_http}")
    print(f"  Redis INFO : Δ hits = {delta_hits} | Δ misses = {delta_misses} | Hit ratio = {hit_ratio:.1f} %")
    print(f"  Gain       : x{gain:.1f} plus rapide")


if __name__ == "__main__":
    main()
