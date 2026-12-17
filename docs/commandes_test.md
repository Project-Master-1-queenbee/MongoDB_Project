# Commandes de test — QueenBee

## 1. Démarrage Docker & Loader

```powershell
docker compose up --build -d
docker compose ps
docker logs -f queenbee-api
```

## 2. Swagger & Endpoints GET

- Swagger : `http://127.0.0.1:8000/docs`

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/"
(Invoke-RestMethod "http://127.0.0.1:8000/sites/all").Count
(Invoke-RestMethod "http://127.0.0.1:8000/ruches/all").Count
Invoke-RestMethod "http://127.0.0.1:8000/recoltes/all"
Invoke-RestMethod "http://127.0.0.1:8000/measures?limite=3"
Invoke-RestMethod "http://127.0.0.1:8000/measures/QB-0001/derniere"
Invoke-RestMethod "http://127.0.0.1:8000/inspections?limite=3"
Invoke-RestMethod "http://127.0.0.1:8000/ingestion/rejets?limite=3"
Invoke-RestMethod "http://127.0.0.1:8000/alertes/all"
```

## 3. Anti-injection NoSQL (`$`)

```powershell
$body = '{
  "type": "measure",
  "documents": [
    { "ruche_id": { "$ne": null }, "date": "2026-01-15T12:00:00Z", "temperature": 28.5, "humidite": 55.0 }
  ]
}'
Invoke-RestMethod -Uri "http://127.0.0.1:8000/ingestion" -Method Post -ContentType "application/json" -Body $body
```

## 4. Cohérence météo (température incohérente Sénégal)

```powershell
$body = '{
  "type": "measure",
  "documents": [
    { "ruche_id": "QB-0001", "date": "2026-01-15T12:00:00Z", "temperature": -2.0, "humidite": 50.0, "poids_kg": 32.0 }
  ]
}'
Invoke-RestMethod -Uri "http://127.0.0.1:8000/ingestion" -Method Post -ContentType "application/json" -Body $body
```

## 5. Anti-doublon

```powershell
$body = '{
  "type": "measure",
  "documents": [
    { "ruche_id": "QB-0001", "date": "2026-12-20T10:00:00Z", "temperature": 28.0, "humidite": 45.0, "poids_kg": 35.0 },
    { "ruche_id": "QB-0001", "date": "2026-12-20T10:00:00Z", "temperature": 28.0, "humidite": 45.0, "poids_kg": 35.0 }
  ]
}'
Invoke-RestMethod -Uri "http://127.0.0.1:8000/ingestion" -Method Post -ContentType "application/json" -Body $body
```

## 6. Vérifier les rejets

```powershell
(Invoke-RestMethod "http://127.0.0.1:8000/ingestion/rejets?limite=5").exemples
```

## 7. Alertes temps réel Redis (Pub/Sub)

### Terminal 1 — Abonnement

```powershell
docker exec -it api-ruches-redis redis-cli -a queenbee_redis PSUBSCRIBE "alertes:*"
```

### Terminal 2 — Déclencher une alerte critique

```powershell
$id = [guid]::NewGuid().ToString()
$body = @"
{
  "type": "inspection",
  "documents": [
    {
      "_id": "$id",
      "ruche_id": "QB-0001",
      "date": "2026-12-20T14:00:00Z",
      "etat": "critique",
      "observations": { "texte": "Présence de frelons asiatiques" },
      "auteur": "demo-jury"
    }
  ]
}
"@
Invoke-RestMethod -Uri "http://127.0.0.1:8000/ingestion" -Method Post -ContentType "application/json" -Body $body
```

## 8. Inspection des bases

### PostgreSQL

```powershell
docker exec -it queenbee-postgres psql -U queenbee -d queenbee -c "SELECT 'sites' AS t, count(*) FROM sites UNION ALL SELECT 'ruches', count(*) FROM ruches UNION ALL SELECT 'users', count(*) FROM users UNION ALL SELECT 'recoltes', count(*) FROM recoltes;"
```

### MongoDB

```powershell
docker exec -it api-ruches-mongodb mongosh queenbee --quiet --eval "['hives','inspections','measures','rejets'].forEach(c => print(c, ':', db[c].countDocuments()))"
```

### Redis

```powershell
docker exec -it api-ruches-redis redis-cli -a queenbee_redis KEYS "*"
docker exec -it api-ruches-redis redis-cli -a queenbee_redis LLEN alertes:historique
```

## 9. Reset complet

```powershell
docker compose down -v
docker compose up --build -d
docker logs -f queenbee-api
```
