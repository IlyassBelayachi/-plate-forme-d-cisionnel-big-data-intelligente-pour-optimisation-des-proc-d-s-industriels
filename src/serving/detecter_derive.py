"""Détecte les écarts persistants de S1-M4 à partir des KPI Gold par minute."""

import argparse
from collections import Counter
from datetime import datetime, timedelta
import json
from math import isfinite
import os


CIBLE = "Stage1_Output_Measurement4_U_Actual"
UNE_MINUTE = timedelta(minutes=1)


def detecter(lignes, seuil, minutes):
    """Une alerte exige plusieurs minutes consécutives d'écart du même signe."""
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
        if not valide:
            duree = sens_precedent = 0
            statut = "indisponible"
        elif abs(ecart) < seuil:
            duree = sens_precedent = 0
            statut = "stable"
        else:
            sens = 1 if ecart > 0 else -1
            duree = duree + 1 if sens == sens_precedent else 1
            sens_precedent = sens
            statut = "derive" if duree >= minutes else "ecart_a_confirmer"
        yield {
            "minute": minute.isoformat(),
            "ecart_consigne_moy": ecart if valide else None,
            "statut": statut,
            "minutes_consecutives": duree,
            "minutes_manquantes_avant": manquantes,
        }
        minute_precedente = minute


def connexion_gold():
    import psycopg2

    return psycopg2.connect(
        host=os.environ.get("POSTGRES_HOST", "postgres"),
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        dbname=os.environ.get("POSTGRES_DB", "bigdata"),
        user=os.environ.get("POSTGRES_USER", "bigdata"),
        password=os.environ.get("POSTGRES_PASSWORD"),
    )


def lire_gold(avec_reevaluation=False):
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


def main():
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
