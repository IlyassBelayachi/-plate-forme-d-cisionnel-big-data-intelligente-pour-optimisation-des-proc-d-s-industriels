from datetime import datetime, timedelta

from assistant_procede import GAIN_SIMULE, comparer_reglages, expliquer

CALIBRATION = {"seuil": 1.0, "duree_minimale_minutes": 3}
T0 = datetime(2019, 3, 6, 14, 0)


def lignes(ecarts):
    return [(T0 + timedelta(minutes=i), e) for i, e in enumerate(ecarts)]


def test_simulateur_choisit_le_plus_petit_ecart_absolu():
    simulation = comparer_reglages(1.5)
    assert simulation["scenario_retenu"]["variation_consigne_alimentation"] == -2
    assert abs(simulation["amelioration_simulee"] - (1.5 - abs(1.5 - 2 * GAIN_SIMULE))) < 1e-9


def test_simulateur_garde_la_reference_si_ecart_nul():
    simulation = comparer_reglages(0.0)
    assert simulation["scenario_retenu"]["variation_consigne_alimentation"] == 0
    assert simulation["amelioration_simulee"] == 0


def test_expliquer_derive_propose_un_scenario_simule():
    resultat = expliquer(lignes([1.5, 1.5, 1.5]), T0 + timedelta(minutes=2), CALIBRATION, "test")
    assert resultat["decision"] == "examiner_scenario_simule"
    assert "simulation" in resultat


def test_expliquer_stable_et_a_confirmer():
    donnees = lignes([0.1, 1.5])
    assert expliquer(donnees, T0, CALIBRATION, "test")["decision"] == "surveiller"
    assert expliquer(donnees, T0 + timedelta(minutes=1), CALIBRATION, "test")["decision"] == "attendre_confirmation"


def test_expliquer_minute_absente_donne_une_abstention():
    resultat = expliquer(lignes([0.1]), T0 + timedelta(hours=3), CALIBRATION, "test")
    assert resultat["decision"] == "abstention"


def test_expliquer_ecart_persistant():
    calibration = {**CALIBRATION, "seuil_persistant": 0.5, "fenetre_persistance_minutes": 10}
    resultat = expliquer(lignes([0.8] * 12), T0 + timedelta(minutes=11), calibration, "test")
    assert resultat["decision"] == "surveiller_ecart_persistant"
    assert "moyenne sur 10 minutes" in resultat["motif"]
    assert "simulation" not in resultat
