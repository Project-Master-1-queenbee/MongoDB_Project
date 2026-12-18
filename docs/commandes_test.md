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

## 8. Cache-Aside (`MISS -> HIT -> POST -> MISS`), 5 structures & Benchmark

### Cache synthèse + invalidation

```powershell
(Invoke-WebRequest "http://127.0.0.1:8000/sites/SN-Thies/synthese" -UseBasicParsing).Headers["X-Cache"]
(Invoke-WebRequest "http://127.0.0.1:8000/sites/SN-Thies/synthese" -UseBasicParsing).Headers["X-Cache"]
```

### 5 structures Redis & Top risques

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/alertes/structures"
Invoke-RestMethod "http://127.0.0.1:8000/alertes/risques"
```

### Benchmark 100 GET (sans cache vs avec cache)

```powershell
.\.venv\Scripts\python.exe scripts\benchmark_cache.py
```

## 9. Sécurité Redis (5 échecs login `429` & Rate Limiting `429`)

### Blocage après 5 échecs de connexion

```powershell
1..6 | ForEach-Object {
  try { Invoke-RestMethod -Uri "http://127.0.0.1:8000/auth/login" -Method Post -ContentType "application/json" -Body '{"email":"aminata@queenbee.org","mot_de_passe":"faux"}' }
  catch { Write-Output "Essai $_ -> $($_.Exception.Response.StatusCode.value__)" }
}
```

### Limitation de débit (60 req/min par IP)

```powershell
1..61 | ForEach-Object {
  try { $null = Invoke-RestMethod "http://127.0.0.1:8000/auth/debit" }
  catch { Write-Output "Requete $_ -> $($_.Exception.Response.StatusCode.value__)" }
}
```

## 10. Inspection des bases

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
docker exec -it api-ruches-redis redis-cli -a queenbee_redis INFO stats
```

## 11. Reset complet

```powershell
docker compose down -v
docker compose up --build -d --remove-orphans
docker logs -f queenbee-api
```
