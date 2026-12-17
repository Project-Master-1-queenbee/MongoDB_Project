from datetime import datetime
import pytest

from app.analyse import controler_ecart_thermique
from app.erreurs import ChocThermique
from app.modeles import MesureTable
from tests.outils import client, mesure_valide


def test_recevoir_mesure():
    reponse = client.post("/mesures", json=mesure_valide())
    assert reponse.status_code == 201
    assert reponse.json()["id_ruche"] == "SN-CASA-014"


def test_trame_rejouee():
    assert client.post("/mesures", json=mesure_valide()).status_code == 201
    reponse = client.post("/mesures", json=mesure_valide())
    assert reponse.status_code == 409
    assert reponse.json()["erreur"] == "trame_rejouee"


def test_mesure_ruche_inconnue():
    reponse = client.post("/mesures", json=mesure_valide(id_ruche="SN-CASA-999"))
    assert reponse.status_code == 404
    assert reponse.json()["erreur"] == "ruche_introuvable"


def test_choc_thermique_hausse():
    releve_1 = mesure_valide(horodatage="2027-03-14T08:00:00Z", temps_interne_c=30.0)
    releve_2 = mesure_valide(horodatage="2027-03-14T09:00:00Z", temps_interne_c=42.5)

    assert client.post("/mesures", json=releve_1).status_code == 201
    assert client.post("/mesures", json=releve_2).status_code == 201

    alertes = client.get("/alertes", params={"categorie": "temperature"}).json()
    assert len(alertes) == 1
    assert alertes[0]["type"] == "temperature"
    assert "augmenté" in alertes[0]["message"]
    assert "12.5 °C" in alertes[0]["message"]


def test_choc_thermique_baisse():
    releve_1 = mesure_valide(horodatage="2027-03-14T08:00:00Z", temps_interne_c=35.0)
    releve_2 = mesure_valide(horodatage="2027-03-14T09:00:00Z", temps_interne_c=20.0)

    assert client.post("/mesures", json=releve_1).status_code == 201
    assert client.post("/mesures", json=releve_2).status_code == 201

    alertes = client.get("/alertes", params={"categorie": "temperature"}).json()
    assert len(alertes) == 1
    assert "baissé" in alertes[0]["message"]
    assert "15.0 °C" in alertes[0]["message"]


def test_pas_alerte_temperature_normale():
    releve_1 = mesure_valide(horodatage="2027-03-14T08:00:00Z", temps_interne_c=32.0)
    releve_2 = mesure_valide(horodatage="2027-03-14T09:00:00Z", temps_interne_c=35.0)

    assert client.post("/mesures", json=releve_1).status_code == 201
    assert client.post("/mesures", json=releve_2).status_code == 201

    alertes = client.get("/alertes", params={"categorie": "temperature"}).json()
    assert alertes == []


def test_filtre_alertes_temperature():
    releve_1 = mesure_valide(horodatage="2027-03-14T08:00:00Z", poids_kg=35.0, temps_interne_c=30.0)
    releve_2 = mesure_valide(horodatage="2027-03-14T09:00:00Z", poids_kg=28.0, temps_interne_c=45.0)

    assert client.post("/mesures", json=releve_1).status_code == 201
    assert client.post("/mesures", json=releve_2).status_code == 201

    toutes = client.get("/alertes").json()
    assert len(toutes) == 2

    alertes_temp = client.get("/alertes", params={"categorie": "temperature"}).json()
    assert len(alertes_temp) == 1
    assert alertes_temp[0]["type"] == "temperature"


def test_exception_choc_thermique():
    releve_1 = MesureTable(
        id_ruche="SN-CASA-014",
        horodatage=datetime(2027, 3, 14, 8, 0),
        poids_kg=34.2,
        temps_interne_c=30.0,
        humidite=58,
        batterie_pct=91,
    )
    releve_2 = MesureTable(
        id_ruche="SN-CASA-014",
        horodatage=datetime(2027, 3, 14, 9, 0),
        poids_kg=34.2,
        temps_interne_c=43.0,
        humidite=58,
        batterie_pct=91,
    )

    with pytest.raises(ChocThermique):
        controler_ecart_thermique(releve_2, releve_1)
