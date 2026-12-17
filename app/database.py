from datetime import datetime, timezone
import os

from sqlmodel import Session, SQLModel, create_engine, select

from app.modeles import RecolteTable, RucheTable, SiteTable, UserTable

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///queenbee.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)


def determiner_climat(pays: str) -> str:
    if pays == "Sénégal":
        return "soudano-sahélien"
    return "tropical humide"


def init_db(moteur=None) -> None:
    cible = moteur or engine
    SQLModel.metadata.create_all(cible)
    with Session(cible) as session:
        if session.exec(select(UserTable)).first() is None:
            session.add_all(
                [
                    UserTable(nom="Aminata Diop", email="aminata@queenbee.org", role="admin"),
                    UserTable(nom="Moussa Ndiaye", email="moussa@queenbee.org", role="apiculteur"),
                    UserTable(nom="Koffi Kouassi", email="koffi@queenbee.org", role="coordinateur"),
                ]
            )
            session.commit()


def seed_recolte_demo(session: Session) -> None:
    if session.exec(select(RecolteTable)).first() is not None:
        return
    premiere_ruche = session.exec(select(RucheTable)).first()
    if premiere_ruche is not None:
        session.add(
            RecolteTable(
                id_ruche=premiere_ruche.id,
                date_recolte=datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc),
                quantite_kg=14.5,
                notes="Récolte saison sèche",
            )
        )
        session.commit()


def get_session():
    with Session(engine) as session:
        yield session
