import logging
import os

from pymongo import ASCENDING, DESCENDING, GEOSPHERE, MongoClient, TEXT
from pymongo.database import Database

journal = logging.getLogger("queenBe.mongo")

MONGO_URI = os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017")
MONGO_DB = os.getenv("MONGO_DB", "queenbee")

_client: MongoClient | None = None


def init_mongo() -> Database:
    global _client
    if _client is None:
        _client = MongoClient(
            MONGO_URI,
            maxPoolSize=10,
            serverSelectionTimeoutMS=5000,
        )
    db = _client[MONGO_DB]
    try:
        db.measures.create_index([("ruche_id", ASCENDING), ("date", DESCENDING)], unique=True)
        db.inspections.create_index([("date", DESCENDING), ("_id", DESCENDING)])
        db.inspections.create_index([("observations.texte", TEXT)])
        db.hives.create_index([("position", GEOSPHERE)])
    except Exception as exc:
        journal.warning("Index MongoDB non créés au démarrage : %s", exc)
    return db


def fermer_mongo() -> None:
    global _client
    if _client is not None:
        _client.close()
        _client = None


def get_mongo_db() -> Database:
    if _client is None:
        return init_mongo()
    return _client[MONGO_DB]
