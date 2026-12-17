from contextlib import asynccontextmanager
import logging

from dotenv import load_dotenv
from fastapi import FastAPI

load_dotenv()

from app.database import init_db
from app.mongo import fermer_mongo, init_mongo
from app.redis_client import fermer_redis
from app.routeurs import alertes, ingestion, inspections, mesures, recoltes, ruches, sites, users

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    init_mongo()
    yield
    fermer_mongo()
    fermer_redis()


app = FastAPI(
    title="API QueenBee",
    description="Passerelle API QueenBee (PostgreSQL : users/sites/ruches/recoltes · MongoDB : inspections/measures · Redis : alertes)",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(ingestion.routeur)
app.include_router(sites.routeur)
app.include_router(ruches.routeur)
app.include_router(users.routeur)
app.include_router(recoltes.routeur)
app.include_router(inspections.routeur)
app.include_router(mesures.routeur)
app.include_router(alertes.routeur)


@app.get("/", tags=["Système"])
def sante():
    return {"statut": "API QueenBee opérationnelle"}
