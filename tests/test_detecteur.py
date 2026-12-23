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


def test_ecart_persistant_sous_le_seuil():
    # 12 minutes à +0,8 : jamais au-dessus du seuil 1,0, mais moyenne sur 10 min au-delà de 0,5.
    resultat = list(detecter(minutes([0.0] * 3 + [0.8] * 12), 1.0, 3, seuil_persistant=0.5, fenetre=10))
    statuts = [r["statut"] for r in resultat]
    assert "derive" not in statuts and "ecart_a_confirmer" not in statuts
    assert statuts[-1] == "ecart_persistant"
    assert statuts[0] == "stable"  # moins de la moitié de la fenêtre disponible : pas de moyenne
    assert resultat[-1]["moyenne_glissante"] == pytest.approx(0.8)


def test_persistance_desactivee_sans_seuil():
    resultat = list(detecter(minutes([0.8] * 12), 1.0, 3))
    assert {r["statut"] for r in resultat} == {"stable"}
    assert "moyenne_glissante" not in resultat[0]


def test_moyenne_glissante_ignore_les_valeurs_manquantes():
    from detecter_derive import moyennes_glissantes

    valeurs = dict(moyennes_glissantes(minutes([1.0, None, 3.0, None]), fenetre=3))
    assert valeurs[T0 + timedelta(minutes=2)] == pytest.approx(2.0)
    assert valeurs[T0] is None  # 1 valeur sur une fenêtre de 3


def test_parametres_lus_dans_la_calibration():
    from detecter_derive import parametres_detecteur

    ancien = parametres_detecteur({"seuil": 1.9, "duree_minimale_minutes": 3})
    assert ancien["seuil_persistant"] is None
    nouveau = parametres_detecteur({"seuil": 1.9, "duree_minimale_minutes": 3, "seuil_persistant": 1.2,
                                    "fenetre_persistance_minutes": 10})
    assert nouveau["seuil_persistant"] == 1.2 and nouveau["fenetre"] == 10


def test_panne_postgres_devient_donnees_indisponibles(monkeypatch):
    psycopg2 = pytest.importorskip("psycopg2")
    import detecter_derive

    def refus():
        raise psycopg2.OperationalError("connection refused")
    monkeypatch.setattr(detecter_derive, "connexion_gold", refus)
    with pytest.raises(detecter_derive.DonneesIndisponibles, match="PostgreSQL indisponible"):
        detecter_derive.lire_gold()
