from datetime import datetime, timedelta

import pytest

from detecter_derive import detecter

T0 = datetime(2019, 3, 6, 14, 0)


def minutes(ecarts):
    return [(T0 + timedelta(minutes=i), e) for i, e in enumerate(ecarts)]


def statuts(ecarts, seuil=1.0, duree=3):
    return [ligne["statut"] for ligne in detecter(minutes(ecarts), seuil, duree)]


def test_derive_apres_trois_minutes_du_meme_signe():
    assert statuts([0.1, 1.5, 1.6, 1.7, 0.2]) == ["stable", "ecart_a_confirmer", "ecart_a_confirmer", "derive", "stable"]


def test_changement_de_signe_remet_le_compteur_a_un():
    resultat = list(detecter(minutes([1.5, -1.5, -1.5]), 1.0, 3))
    assert [r["minutes_consecutives"] for r in resultat] == [1, 1, 2]
    assert all(r["statut"] == "ecart_a_confirmer" for r in resultat)


def test_valeur_manquante_ou_infinie_est_indisponible():
    assert statuts([1.5, None, float("nan"), 1.5]) == ["ecart_a_confirmer", "indisponible", "indisponible", "ecart_a_confirmer"]


def test_minute_manquante_remet_le_compteur_a_zero():
    lignes = [(T0, 1.5), (T0 + timedelta(minutes=1), 1.5), (T0 + timedelta(minutes=5), 1.5)]
    resultat = list(detecter(lignes, 1.0, 3))
    assert resultat[2]["minutes_manquantes_avant"] == 3
    assert resultat[2]["minutes_consecutives"] == 1


def test_minutes_non_triees_refusees():
    with pytest.raises(ValueError):
        list(detecter([(T0, 0.0), (T0, 0.0)], 1.0, 3))
