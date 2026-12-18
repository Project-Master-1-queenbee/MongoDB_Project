# Rapport de mesure — Cache Redis (QueenBee)

## 1. Protocole de test

- **Endpoint testé** : `GET /sites/SN-Thies/synthese` (50 ruches, ~14 260 mesures, 50+ inspections sur un dataset total de 115 200 mesures).
- **Script** : `scripts/benchmark_cache.py` exécuté sur la stack Docker locale (`PostgreSQL 16`, `MongoDB 7`, `Redis 7`, `FastAPI`).
- **Charge** : **100 requêtes `GET` consécutives** :
  1. **Sans cache** (`?sans_cache=true`, en-tête `X-Cache: BYPASS`) : agrégation MongoDB + lecture PostgreSQL à chaque requête.
  2. **Avec cache Redis** (clé `synthese:SN-Thies`, TTL `300 s`, pattern Cache-Aside) : calcul au 1er appel (`MISS`), puis lecture directe Redis (`HIT`).

---

## 2. Résultats mesurés

| Indicateur | Sans cache | Avec cache Redis | Gain |
| :--- | :---: | :---: | :---: |
| **Latence moyenne (ms)** | **75,43 ms** | **16,83 ms** | **×4,5 plus rapide** (-77,7 %) |
| **Temps total (100 GET)** | 7 543,5 ms | 1 683,2 ms | -5 860,3 ms |
| **Calculs MongoDB** | 100 | **1** | **-99 % de charge BD** |
| **En-tête `X-Cache`** | 100 `BYPASS` | 1 `MISS` / 99 `HIT` | — |
| **Hit ratio (`INFO stats`)** | Sans objet | **99,0 %** (`Δ hits = 99`, `Δ misses = 1`) | — |

$$\text{Hit ratio} = \frac{\Delta\text{hits}}{\Delta\text{hits} + \Delta\text{misses}} \times 100 = \frac{99}{99 + 1} \times 100 = 99{,}0\,\%$$

---

## 3. Validation de l'invalidation (`MISS → HIT → POST → MISS`)

| Étape | Requête | `X-Cache` | `nb_inspections` |
| :---: | :--- | :---: | :---: |
| 1 | `GET /sites/SN-Thies/synthese` | **`MISS`** | 51 |
| 2 | `GET /sites/SN-Thies/synthese` | **`HIT`** | 51 |
| 3 | `POST /ingestion` (nouvelle inspection `QB-0001`) → `DEL synthese:SN-Thies` | — | — |
| 4 | `GET /sites/SN-Thies/synthese` | **`MISS`** | **52** |

---

## 4. Limites observées

1. **Test en local (mono-machine, 1 client séquentiel)** : la latence avec cache (`16,83 ms`) inclut l'ouverture d'une nouvelle connexion HTTP par `urllib` sous Windows ; en production avec pool HTTP (`keep-alive`) et forte concurrence, le gain relatif de Redis est encore plus élevé.
2. **Cache stampede (expiration simultanée)** : si 100 utilisateurs arrivent en même temps juste après l'expiration du TTL (`300 s`), plusieurs calculs MongoDB peuvent partir en parallèle (solution en prod : TTL avec jitter + verrou `SET NX EX`).
3. **Données reconstruites** : Redis reste un cache éphémère (TTL `300 s`) ; MongoDB et PostgreSQL demeurent la source de vérité.
