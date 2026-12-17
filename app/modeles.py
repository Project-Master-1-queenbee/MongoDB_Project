from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Field as SQLField, SQLModel


### TABLES RELATIONNELLES (PostgreSQL / SQLite) ###
class SiteTable(SQLModel, table=True):
    __tablename__ = "sites"

    id: str = SQLField(primary_key=True)
    nom: str
    pays: str
    climat: str


class UserTable(SQLModel, table=True):
    __tablename__ = "users"

    id: int | None = SQLField(default=None, primary_key=True)
    nom: str
    email: str = SQLField(unique=True)
    role: str = "apiculteur"
    id_site: str | None = SQLField(default=None, foreign_key="sites.id")


class RucheTable(SQLModel, table=True):
    __tablename__ = "ruches"

    id: str = SQLField(primary_key=True)
    id_site: str = SQLField(foreign_key="sites.id")
    espece: str = "Apis mellifera"
    actif: bool = True
    latitude: float = 0.0
    longitude: float = 0.0
    tags: str = ""


class RecolteTable(SQLModel, table=True):
    __tablename__ = "recoltes"

    id: int | None = SQLField(default=None, primary_key=True)
    id_ruche: str = SQLField(foreign_key="ruches.id")
    date_recolte: datetime = SQLField(default_factory=lambda: datetime.now(timezone.utc))
    quantite_kg: float
    notes: str = ""


### SCHEMAS DE REPONSE (Swagger) ###
class SiteReponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    nom: str
    pays: str
    climat: str


class UserReponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nom: str
    email: str
    role: str
    id_site: str | None = None


class RucheReponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    id_site: str
    espece: str
    actif: bool
    latitude: float
    longitude: float
    tags: str


class RecolteReponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_ruche: str
    date_recolte: datetime
    quantite_kg: float
    notes: str


### SCHEMAS D'ENTREE INGESTION & MONGODB ###
class HiveImportInput(BaseModel):
    code: str = Field(..., min_length=2)
    site: str = Field(..., min_length=2)
    pays: str = Field(..., min_length=2)
    espece: str = "Apis mellifera"
    actif: bool = True
    tags: list[str] = Field(default_factory=list)
    position: dict[str, Any]


class InspectionInput(BaseModel):
    id: str | None = Field(default=None, alias="_id")
    ruche_id: str = Field(..., min_length=2)
    date: datetime
    etat: str = Field(..., pattern=r"^(saine|a_surveiller|critique|bon|faible)$")
    observations: dict[str, Any] | list[dict[str, Any]]
    auteur: str = "systeme"
    origine: str = "api"

    model_config = ConfigDict(populate_by_name=True)


class InspectionUpdate(BaseModel):
    version: int = Field(..., ge=1)
    etat: str | None = Field(default=None, pattern=r"^(saine|a_surveiller|critique|bon|faible)$")
    observations: dict[str, Any] | list[dict[str, Any]] | None = None
    auteur: str = "systeme"


class MeasureInput(BaseModel):
    ruche_id: str = Field(..., min_length=2)
    date: datetime
    temperature: float
    humidite: float
    poids_kg: float
    origine: str = "capteur_iot"
