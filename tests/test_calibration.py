import csv
from datetime import datetime, timedelta
import json

import pytest

import calibrer_derive
from calibrer_derive import ACTUAL, CONSIGNE_DEFINIE, COUPURE, SETPOINT


def ecrire_csv(chemin, ecart_test):
    """CSV synthétique : 10 lignes par minute, écart +0,5 une minute sur trois et -0,3 sinon en entraînement, constant en test."""
    with chemin.open("w", newline="", encoding="utf-8") as fichier:
        ecrivain = csv.writer(fichier)
        ecrivain.writerow(["time_stamp", ACTUAL, SETPOINT, CONSIGNE_DEFINIE])
        debut = datetime(2019, 3, 6)
        for seq in range(COUPURE + 300):
            horodatage = (debut + timedelta(seconds=6 * seq)).isoformat(sep=" ")
            ecart = ecart_test if seq >= COUPURE else (0.5 if (seq // 10) % 3 == 0 else -0.3)
            ecrivain.writerow([horodatage, 13.75 + ecart, 13.75, 13.75])


def test_calibration_ecrit_le_seuil_de_persistance(tmp_path, monkeypatch):
    chemin = tmp_path / "process.csv"
    ecrire_csv(chemin, ecart_test=0.45)
    sortie = tmp_path / "calibration.json"
    monkeypatch.setattr("sys.argv", ["calibrer", str(chemin), "--sortie", str(sortie)])
    calibrer_derive.main()
    rapport = json.loads(sortie.read_text(encoding="utf-8"))
    assert rapport["seuil"] == pytest.approx(0.5)
    assert rapport["fenetre_persistance_minutes"] == 10
    # Entraînement : écarts qui se compensent, la moyenne glissante reste proche de 0.
    assert 0 < rapport["seuil_persistant"] < 0.2
    # Test : écart constant de 0,45, sous le seuil instantané mais durable.
    assert rapport["test"]["statuts"].get("ecart_persistant", 0) > 0
    assert "derive" not in rapport["test"]["statuts"]
