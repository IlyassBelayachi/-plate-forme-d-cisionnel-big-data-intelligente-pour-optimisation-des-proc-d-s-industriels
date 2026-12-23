"""Calibre le détecteur sur le CSV historique et évalue la période de test."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
from hashlib import file_digest
import json
from math import isfinite
from pathlib import Path
from statistics import mean, quantiles
from typing import Any

from detecter_derive import CIBLE, FENETRE_PERSISTANCE, detecter, moyennes_glissantes
from typage import Ligne


COUPURE = 11270
DUREE = 3
ACTUAL = CIBLE.replace("_", ".")
SETPOINT = ACTUAL.replace(".Actual", ".Setpoint")
CONSIGNE_DEFINIE = "Stage1.Output.Measurement0.U.Setpoint"


def lire_csv(chemin: Path) -> tuple[list[Ligne], list[Ligne], list[str]]:
    periodes: list[defaultdict[datetime, list[float]]] = [defaultdict(list), defaultdict(list)]
    with chemin.open(encoding="utf-8-sig", newline="") as fichier:
        lecteur = csv.DictReader(fichier)
        requises = {"time_stamp", ACTUAL, SETPOINT, CONSIGNE_DEFINIE}
        if not requises.issubset(lecteur.fieldnames or []):
            raise ValueError("Colonnes manquantes dans le CSV historique.")
        for seq, ligne in enumerate(lecteur):
            if seq < 20:
                continue
            minute = datetime.fromisoformat(ligne["time_stamp"]).replace(second=0, microsecond=0)
            valeurs = periodes[seq >= COUPURE][minute]
            try:
                mesure, consigne, reference = (
                    float(ligne[colonne]) for colonne in (ACTUAL, SETPOINT, CONSIGNE_DEFINIE)
                )
            except (ValueError, TypeError):
                continue
            if all(map(isfinite, (mesure, consigne, reference))) and reference > 0 and abs(mesure) >= 0.01:
                valeurs.append(mesure - consigne)

    train, test = periodes
    communes = train.keys() & test.keys()
    for minute in communes:
        del train[minute]
        del test[minute]

    def moyennes(periode: dict[datetime, list[float]]) -> list[Ligne]:
        return [(minute, mean(valeurs) if valeurs else None) for minute, valeurs in sorted(periode.items())]

    return moyennes(train), moyennes(test), sorted(minute.isoformat() for minute in communes)


def bilan(lignes: list[Ligne], seuil: float, seuil_persistant: float | None = None) -> dict[str, Any]:
    resultats = list(detecter(lignes, seuil, DUREE, seuil_persistant, FENETRE_PERSISTANCE))
    episodes = []
    for ligne in resultats:
        if ligne["statut"] != "derive":
            continue
        if ligne["minutes_consecutives"] == DUREE:
            episodes.append({"premiere_alerte": ligne["minute"], "derniere_alerte": ligne["minute"], "minutes_en_alerte": 1})
        else:
            episodes[-1]["derniere_alerte"] = ligne["minute"]
            episodes[-1]["minutes_en_alerte"] += 1
    return {
        "debut": resultats[0]["minute"],
        "fin": resultats[-1]["minute"],
        "minutes": len(resultats),
        "statuts": dict(Counter(ligne["statut"] for ligne in resultats)),
        "episodes": episodes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--sortie", type=Path, help="fichier JSON à écrire (UTF-8) au lieu de la sortie standard")
    args = parser.parse_args()

    train, test, communes = lire_csv(args.csv)
    valeurs_train = [abs(ecart) for _, ecart in train if ecart is not None]
    if len(valeurs_train) < 20 or not any(ecart is not None for _, ecart in test):
        parser.error("Périodes insuffisantes pour calibrer et évaluer le détecteur.")
    seuil = quantiles(valeurs_train, n=100, method="inclusive")[94]
    if seuil <= 0:
        parser.error("Le percentile d'entraînement ne fournit pas un seuil positif.")
    # Persistance : même règle du 95e centile, appliquée à la moyenne glissante des écarts d’entraînement.
    glissantes_train = [abs(m) for _, m in moyennes_glissantes(train, FENETRE_PERSISTANCE) if m is not None]
    seuil_persistant = quantiles(glissantes_train, n=100, method="inclusive")[94] if len(glissantes_train) >= 20 else None
    with args.csv.open("rb") as fichier:
        sha256 = file_digest(fichier, "sha256").hexdigest()
    rapport = json.dumps({
        "csv_sha256": sha256,
        "cible": CIBLE,
        "calibration": "95e percentile de la valeur absolue des écarts moyens par minute en entraînement",
        "premier_event_seq_test": COUPURE,
        "minutes_communes_exclues": communes,
        "seuil": seuil,
        "duree_minimale_minutes": DUREE,
        "calibration_persistance": (
            f"95e percentile de la valeur absolue de la moyenne glissante sur {FENETRE_PERSISTANCE} minutes "
            "des écarts en entraînement ; s’applique aux minutes sous le seuil instantané"
        ),
        "fenetre_persistance_minutes": FENETRE_PERSISTANCE,
        "seuil_persistant": seuil_persistant,
        "entrainement": bilan(train, seuil, seuil_persistant),
        "test": bilan(test, seuil, seuil_persistant),
    }, ensure_ascii=False, indent=2, allow_nan=False)
    if args.sortie:
        args.sortie.write_text(rapport + "\n", encoding="utf-8")
        print(f"Calibration écrite dans {args.sortie}")
    else:
        print(rapport)


if __name__ == "__main__":
    main()
