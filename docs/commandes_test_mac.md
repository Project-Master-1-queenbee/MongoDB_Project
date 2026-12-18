# Commandes de test — QueenBee (macOS / Linux)

## 1. Démarrage Docker & Logs

```bash
docker compose up --build -d --remove-orphans
docker compose ps
docker logs -f queenbee-api
```

## 2. Swagger & Endpoints GET

- Swagger : `http://127.0.0.1:8000/docs`

```bash
curl -s http://127.0.0.1:8000/
curl -s http://127.0.0.1:8000/sites/all
curl -s http://127.0.0.1:8000/ruches/all | head -c 500
curl -s http://127.0.0.1:8000/recoltes/all
curl -s "http://127.0.0.1:8000/measures?limite=3"
curl -s http://127.0.0.1:8000/measures/QB-0001/derniere
curl -s "http://127.0.0.1:8000/inspections?limite=3"
curl -s "http://127.0.0.1:8000/ingestion/rejets?limite=3"
curl -s http://127.0.0.1:8000/alertes/all
```

## 3. Anti-injection NoSQL (`$`)

```bash
curl -s -X POST http://127.0.0.1:8000/ingestion \
  -H "Content-Type: application/json" \
  -d '{
    "type": "measure",
    "documents": [
      { "ruche_id": { "$ne": null }, "date": "2026-01-15T12:00:00Z", "temperature": 28.5, "humidite": 55.0 }
    ]
  }'
```

## 4. Cohérence météo (température incohérente Sénégal)

```bash
curl -s -X POST http://127.0.0.1:8000/ingestion \
  -H "Content-Type: application/json" \
  -d '{
    "type": "measure",
    "documents": [
      { "ruche_id": "QB-0001", "date": "2026-01-15T12:00:00Z", "temperature": -2.0, "humidite": 50.0, "poids_kg": 32.0 }
    ]
  }'
```

## 5. Anti-doublon

```bash
curl -s -X POST http://127.0.0.1:8000/ingestion \
  -H "Content-Type: application/json" \
  -d '{
    "type": "measure",
    "documents": [
      { "ruche_id": "QB-0001", "date": "2026-12-20T10:00:00Z", "temperature": 28.0, "humidite": 45.0, "poids_kg": 35.0 },
      { "ruche_id": "QB-0001", "date": "2026-12-20T10:00:00Z", "temperature": 28.0, "humidite": 45.0, "poids_kg": 35.0 }
    ]
  }'
```

## 6. Vérifier les rejets

```bash
curl -s "http://127.0.0.1:8000/ingestion/rejets?limite=5"
```

## 7. Alertes temps réel Redis (Pub/Sub)

### Terminal 1 — Abonnement

```bash
docker exec -it api-ruches-redis redis-cli -a queenbee_redis PSUBSCRIBE "alertes:*"
```

### Terminal 2 — Déclencher une alerte critique

```bash
ID=$(uuidgen)
curl -s -X POST http://127.0.0.1:8000/ingestion \
  -H "Content-Type: application/json" \
  -d "{
    \"type\": \"inspection\",
    \"documents\": [
      {
        \"_id\": \"$ID\",
        \"ruche_id\": \"QB-0001\",
        \"date\": \"2026-12-20T14:00:00Z\",
        \"etat\": \"critique\",
        \"observations\": { \"texte\": \"Présence de frelons asiatiques\" },
        \"auteur\": \"demo-jury\"
      }
    ]
  }"
```

## 8. Cache-Aside (`MISS -> HIT -> POST -> MISS`), 5 structures & Benchmark

### Cache synthèse + en-tête `X-Cache`

```bash
curl -s -D - -o /dev/null http://127.0.0.1:8000/sites/SN-Thies/synthese | grep -i x-cache
curl -s -D - -o /dev/null http://127.0.0.1:8000/sites/SN-Thies/synthese | grep -i x-cache
```

### 5 structures Redis & Top risques

```bash
curl -s http://127.0.0.1:8000/alertes/structures
curl -s http://127.0.0.1:8000/alertes/risques
```

### Benchmark 100 GET (sans cache vs avec cache)

```bash
uv run python scripts/benchmark_cache.py
```

## 9. Sécurité Redis (5 échecs login `429` & Rate Limiting `429`)

### Blocage après 5 échecs de connexion

```bash
for i in {1..6}; do
  code=$(curl -s -o /dev/null -w "%{http_code}" -X POST http://127.0.0.1:8000/auth/login \
    -H "Content-Type: application/json" \
    -d '{"email":"aminata@queenbee.org","mot_de_passe":"faux"}')
  echo "Essai $i -> HTTP $code"
done
```

### Limitation de débit (60 req/min par IP)

```bash
for i in {1..61}; do
  code=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/auth/debit)
  if [ "$code" != "200" ]; then echo "Requete $i -> HTTP $code"; fi
done
```

## 10. Inspection des bases

### PostgreSQL

```bash
docker exec -it queenbee-postgres psql -U queenbee -d queenbee -c "SELECT 'sites' AS t, count(*) FROM sites UNION ALL SELECT 'ruches', count(*) FROM ruches UNION ALL SELECT 'users', count(*) FROM users UNION ALL SELECT 'recoltes', count(*) FROM recoltes;"
```

### MongoDB

```bash
docker exec -it api-ruches-mongodb mongosh queenbee --quiet --eval "['hives','inspections','measures','rejets'].forEach(c => print(c, ':', db[c].countDocuments()))"
```

### Redis

```bash
docker exec -it api-ruches-redis redis-cli -a queenbee_redis KEYS "*"
docker exec -it api-ruches-redis redis-cli -a queenbee_redis LLEN alertes:historique
docker exec -it api-ruches-redis redis-cli -a queenbee_redis INFO stats
```

## 11. Reset complet

```bash
docker compose down -v
docker compose up --build -d --remove-orphans
docker logs -f queenbee-api
```
