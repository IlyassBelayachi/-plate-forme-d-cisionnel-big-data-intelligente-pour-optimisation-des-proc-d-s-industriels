"""Détecte les écarts persistants de S1-M4 à partir des KPI Gold par minute."""

import argparse
from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import datetime, timedelta
import json
from math import isfinite
import os
from typing import Any

from typage import Ligne


CIBLE = "Stage1_Output_Measurement4_U_Actual"
UNE_MINUTE = timedelta(minutes=1)


FENETRE_PERSISTANCE = 10  # minutes, fixée avant tout calcul (≈ 3 fois la durée minimale d’alerte)


def moyennes_glissantes(lignes: Iterable[Ligne], fenetre: int = FENETRE_PERSISTANCE
                        ) -> Iterator[tuple[datetime, float | None]]:
    """Moyenne des écarts valides des `fenetre` dernières minutes (None si moins de la moitié sont valides)."""
    historique = []
    for minute, ecart in lignes:
        if ecart is not None and isfinite(ecart):
            historique.append((minute, ecart))
        debut = minute - (fenetre - 1) * UNE_MINUTE
        historique = [(m, e) for m, e in historique if m >= debut]
        valeurs = [e for _, e in historique]
        yield minute, (sum(valeurs) / len(valeurs) if len(valeurs) > fenetre // 2 else None)


def detecter(lignes: Iterable[Ligne], seuil: float, minutes: int, seuil_persistant: float | None = None,
             fenetre: int = FENETRE_PERSISTANCE) -> Iterator[dict[str, Any]]:
    """Une alerte exige plusieurs minutes consécutives d'écart du même signe.

    Si `seuil_persistant` est fourni, une minute sous le seuil instantané devient « ecart_persistant »
    quand la moyenne glissante des écarts sur `fenetre` minutes dépasse ce seuil en valeur absolue.
    """
    lignes = list(lignes)
    glissantes = dict(moyennes_glissantes(lignes, fenetre)) if seuil_persistant is not None else {}
    minute_precedente = None
    sens_precedent = 0
    duree = 0
    for minute, ecart in lignes:
        if minute_precedente is not None and minute <= minute_precedente:
            raise ValueError("Les minutes Gold doivent être uniques et triées.")
        manquantes = (
            (minute - minute_precedente) // UNE_MINUTE - 1
            if minute_precedente is not None
            else 0
        )
        if manquantes > 0:
            duree = sens_precedent = 0
        valide = ecart is not None and isfinite(ecart)
        moyenne = glissantes.get(minute)
        if ecart is None or not isfinite(ecart):
            duree = sens_precedent = 0
            statut = "indisponible"
        elif abs(ecart) < seuil:
            duree = sens_precedent = 0
            persistant = moyenne is not None and seuil_persistant is not None and abs(moyenne) >= seuil_persistant
            statut = "ecart_persistant" if persistant else "stable"
        else:
            sens = 1 if ecart > 0 else -1
            duree = duree + 1 if sens == sens_precedent else 1
            sens_precedent = sens
            statut = "derive" if duree >= minutes else "ecart_a_confirmer"
        resultat = {
            "minute": minute.isoformat(),
            "ecart_consigne_moy": ecart if valide else None,
            "statut": statut,
            "minutes_consecutives": duree,
            "minutes_manquantes_avant": manquantes,
        }
        if seuil_persistant is not None:
            resultat["moyenne_glissante"] = moyenne
        yield resultat
        minute_precedente = minute


def parametres_detecteur(calibration: dict[str, Any]) -> dict[str, Any]:
    """Arguments de `detecter` lus dans le rapport de calibration (persistance absente des anciens rapports)."""
    return {
        "seuil": calibration["seuil"],
        "minutes": calibration["duree_minimale_minutes"],
        "seuil_persistant": calibration.get("seuil_persistant"),
        "fenetre": calibration.get("fenetre_persistance_minutes", FENETRE_PERSISTANCE),
    }


def connexion_gold() -> Any:
    import psycopg2

    return psycopg2.connect(
        host=os.environ.get("POSTGRES_HOST", "postgres"),
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        dbname=os.environ.get("POSTGRES_DB", "bigdata"),
        user=os.environ.get("POSTGRES_USER", "bigdata"),
        password=os.environ.get("POSTGRES_PASSWORD"),
    )


class DonneesIndisponibles(RuntimeError):
    """La base Gold (PostgreSQL) ne répond pas ou ne contient pas les tables attendues."""


def lire_gold(avec_reevaluation: bool = False) -> Any:
    import psycopg2

    try:
        return _lire_gold(avec_reevaluation)
    except psycopg2.Error as erreur:
        premiere_ligne = str(erreur).strip().splitlines()[0] if str(erreur).strip() else type(erreur).__name__
        raise DonneesIndisponibles(
            f"Base Gold PostgreSQL indisponible ({premiere_ligne}). Vérifier le service postgres et l’export du DAG."
        ) from erreur


def _lire_gold(avec_reevaluation: bool = False) -> Any:
    from contextlib import closing

    with closing(connexion_gold()) as connexion:
        connexion.set_session(readonly=True, isolation_level="REPEATABLE READ")
        with connexion.cursor() as curseur:
            curseur.execute("""
                SELECT minute, ecart_consigne_moy
                FROM gold_kpi_minute
                WHERE minute IS NOT NULL
                ORDER BY minute
            """)
            lignes = curseur.fetchall()
            if not avec_reevaluation:
                return lignes
            curseur.execute("SELECT to_regclass('model_reevaluation')")
            if curseur.fetchone()[0] is None:
                return lignes, None
            curseur.execute("SELECT decision FROM model_reevaluation")
            ligne = curseur.fetchone()
            return lignes, ligne[0] if ligne else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seuil", type=float, required=True, help="écart en unités de la cible")
    parser.add_argument("--minutes", type=int, default=3, help="durée minimale de l'écart")
    parser.add_argument("--demo", action="store_true", help="utiliser des KPI synthétiques")
    args = parser.parse_args()
    if not isfinite(args.seuil) or args.seuil <= 0 or args.minutes <= 0:
        parser.error("Le seuil et le nombre de minutes doivent être strictement positifs.")

    if args.demo:
        debut = datetime(2026, 12, 10, 10)
        ecarts = [0.0, *([args.seuil] * args.minutes), None, 0.0]
        lignes = [(debut + i * UNE_MINUTE, ecart) for i, ecart in enumerate(ecarts)]
    else:
        lignes = lire_gold()
    resultats = list(detecter(lignes, args.seuil, args.minutes))
    print(json.dumps({
        "source": "demo_synthetique" if args.demo else "gold_kpi_minute",
        "cible": CIBLE,
        "seuil": args.seuil,
        "duree_minimale_minutes": args.minutes,
        "comptages": dict(Counter(ligne["statut"] for ligne in resultats)),
        "resultats": resultats,
    }, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
