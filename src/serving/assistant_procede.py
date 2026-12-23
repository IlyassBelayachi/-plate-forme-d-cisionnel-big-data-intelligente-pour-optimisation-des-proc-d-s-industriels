"""Explique un état S1-M4 et compare des réglages dans un simulateur pédagogique."""

import argparse
from datetime import datetime
import json
from pathlib import Path
from typing import Any

from calibrer_derive import lire_csv
from detecter_derive import CIBLE, detecter, lire_gold, parametres_detecteur
from typage import Ligne, Resultat


RACINE = Path(__file__).resolve().parents[2]
RAPPORT = RACINE / "docs" / "ml" / "calibration_derive_s1m4.json"
REGLAGES = (-2, -1, 0, 1, 2)
GAIN_SIMULE = 0.75


def comparer_reglages(ecart: float) -> dict[str, Any]:
    """Une variation d'un pas normalisé modifie l'écart simulé de 0,75 unité."""
    scenarios = []
    for variation in REGLAGES:
        ecart_simule = ecart + GAIN_SIMULE * variation
        scenarios.append({
            "variation_consigne_alimentation": variation,
            "ecart_simule": ecart_simule,
            "objectif_ecart_absolu": abs(ecart_simule),
        })
    reference = scenarios[REGLAGES.index(0)]
    meilleur = min(
        scenarios,
        key=lambda scenario: (
            scenario["objectif_ecart_absolu"],
            abs(scenario["variation_consigne_alimentation"]),
        ),
    )
    return {
        "source": "simulateur_pedagogique",
        "commande": "Consigne d'alimentation normalisée",
        "unite_commande": "pas normalisés du simulateur",
        "gain_par_pas_simule": GAIN_SIMULE,
        "variations_autorisees": REGLAGES,
        "reference": reference,
        "scenarios": scenarios,
        "scenario_retenu": meilleur,
        "amelioration_simulee": reference["objectif_ecart_absolu"] - meilleur["objectif_ecart_absolu"],
    }


def expliquer(lignes: list[Ligne], minute: datetime, calibration: dict[str, Any], source: str) -> Resultat:
    parametres = parametres_detecteur(calibration)
    seuil, duree = parametres["seuil"], parametres["minutes"]
    observation = next(
        (ligne for ligne in detecter(lignes, **parametres) if ligne["minute"] >= minute.isoformat()),
        None,
    )
    reponse = {
        "cible": CIBLE,
        "source_observation": source,
        "minute": minute.isoformat(),
        "seuil": seuil,
        "duree_minimale_minutes": duree,
    }
    if observation is None or observation["minute"] != minute.isoformat() or observation["statut"] == "indisponible":
        return {**reponse, "decision": "abstention", "motif": "Écart à la consigne indisponible à cette minute."}

    reponse["observation"] = observation
    statut = observation["statut"]
    if statut == "ecart_persistant":
        return {
            **reponse, "decision": "surveiller_ecart_persistant",
            "seuil_persistant": parametres["seuil_persistant"],
            "motif": (f"L’écart de la minute reste sous le seuil, mais sa moyenne sur {parametres['fenetre']} minutes "
                      f"({observation['moyenne_glissante']:+.3f}) dépasse le seuil de persistance "
                      f"({parametres['seuil_persistant']:.3f}) calibré sur l’entraînement."),
        }
    if statut == "stable":
        return {**reponse, "decision": "surveiller", "motif": "L’écart moyen est inférieur au seuil."}
    if statut == "ecart_a_confirmer":
        return {**reponse, "decision": "attendre_confirmation", "motif": "La durée minimale du dépassement reste à atteindre."}

    simulation = comparer_reglages(observation["ecart_consigne_moy"])
    return {
        **reponse,
        "decision": "examiner_scenario_simule" if simulation["amelioration_simulee"] > 0 else "garder_reference_simulee",
        "motif": "L’écart moyen dépasse le seuil dans le même sens sur plusieurs minutes consécutives.",
        "simulation": simulation,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minute", type=datetime.fromisoformat, required=True)
    parser.add_argument("--calibration", type=Path, default=RAPPORT)
    parser.add_argument("--csv", type=Path, help="rejouer la période de test du CSV historique")
    args = parser.parse_args()
    if args.minute.second or args.minute.microsecond or args.minute.tzinfo is not None:
        parser.error("Indiquer une minute locale du procédé, sans secondes ni fuseau.")
    with args.calibration.open(encoding="utf-8") as fichier:
        calibration = json.load(fichier)
    reevaluation = None
    if args.csv:
        _, lignes, _ = lire_csv(args.csv)
        source = "csv_historique_test"
    else:
        lignes, reevaluation = lire_gold(avec_reevaluation=True)
        source = "gold_kpi_minute"
    debut_test = datetime.fromisoformat(calibration["test"]["debut"])
    fin_test = datetime.fromisoformat(calibration["test"]["fin"])
    lignes_test = [(minute, ecart) for minute, ecart in lignes if debut_test <= minute <= fin_test]
    resultat = expliquer(lignes_test, args.minute, calibration, source)
    if reevaluation is not None:
        resultat["derniere_reevaluation_modele"] = reevaluation
    print(json.dumps(resultat, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
