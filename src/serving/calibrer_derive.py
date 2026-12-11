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

from detecter_derive import CIBLE, detecter


COUPURE = 11270
DUREE = 3
ACTUAL = CIBLE.replace("_", ".")
SETPOINT = ACTUAL.replace(".Actual", ".Setpoint")
CONSIGNE_DEFINIE = "Stage1.Output.Measurement0.U.Setpoint"


def lire_csv(chemin):
    periodes = [defaultdict(list), defaultdict(list)]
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

    def moyennes(periode):
        return [(minute, mean(valeurs) if valeurs else None) for minute, valeurs in sorted(periode.items())]

    return moyennes(train), moyennes(test), sorted(minute.isoformat() for minute in communes)


def bilan(lignes, seuil):
    resultats = list(detecter(lignes, seuil, DUREE))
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()

    train, test, communes = lire_csv(args.csv)
    valeurs_train = [abs(ecart) for _, ecart in train if ecart is not None]
    if len(valeurs_train) < 20 or not any(ecart is not None for _, ecart in test):
        parser.error("Périodes insuffisantes pour calibrer et évaluer le détecteur.")
    seuil = quantiles(valeurs_train, n=100, method="inclusive")[94]
    if seuil <= 0:
        parser.error("Le percentile d'entraînement ne fournit pas un seuil positif.")
    with args.csv.open("rb") as fichier:
        sha256 = file_digest(fichier, "sha256").hexdigest()
    print(json.dumps({
        "csv_sha256": sha256,
        "cible": CIBLE,
        "calibration": "95e percentile de la valeur absolue des écarts moyens par minute en entraînement",
        "premier_event_seq_test": COUPURE,
        "minutes_communes_exclues": communes,
        "seuil": seuil,
        "duree_minimale_minutes": DUREE,
        "entrainement": bilan(train, seuil),
        "test": bilan(test, seuil),
    }, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
