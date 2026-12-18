from datetime import datetime
from typing import Any


def contient_operateur_mongo(valeur: Any) -> bool:
    """Protection anti-injection NoSQL : détecte toute clé commençant par '$'."""
    if isinstance(valeur, dict):
        for cle, sous_valeur in valeur.items():
            if isinstance(cle, str) and cle.startswith("$"):
                return True
            if contient_operateur_mongo(sous_valeur):
                return True
    elif isinstance(valeur, list):
        return any(contient_operateur_mongo(item) for item in valeur)
    return False


def bornes_climatiques(pays: str, date_mesure: datetime) -> tuple[float, float, float, float]:
    """Renvoie (temp_min, temp_max, hum_min, hum_max) cohérentes avec le pays et la saison."""
    mois = date_mesure.month

    if pays == "Sénégal":
        # Saison sèche : novembre -> mai (inclut décembre/janvier)
        if mois in (11, 12, 1, 2, 3, 4, 5):
            return (15.0, 44.0, 15.0, 90.0)
        # Hivernage (saison des pluies) : juin -> octobre
        return (20.0, 45.0, 35.0, 100.0)

    # Côte d'Ivoire / Cameroun (climat tropical humide)
    return (16.0, 44.0, 20.0, 100.0)


def verifier_coherence_mesure(
    temperature: float,
    humidite: float,
    poids_kg: float,
    date_mesure: datetime,
    pays: str,
) -> tuple[bool, str | None]:
    """Vérifie la validité physique et la cohérence météo/saisonnière d'une mesure."""
    if poids_kg <= 0 or poids_kg > 150:
        return False, f"Poids hors bornes physiques ({poids_kg} kg)"

    if humidite < 0 or humidite > 100:
        return False, f"Humidité physiquement impossible ({humidite} %)"

    t_min, t_max, h_min, h_max = bornes_climatiques(pays, date_mesure)

    if temperature < t_min or temperature > t_max:
        return (
            False,
            f"Température incohérente pour {pays} (mois {date_mesure.month}) : "
            f"{temperature} °C hors [{t_min}, {t_max}] °C",
        )

    if humidite < h_min or humidite > h_max:
        return (
            False,
            f"Humidité incohérente pour {pays} (mois {date_mesure.month}) : "
            f"{humidite} % hors [{h_min}, {h_max}] %",
        )

    return True, None
