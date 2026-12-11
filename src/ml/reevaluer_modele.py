"""Compare la forêt de référence et un candidat réentraîné sur un lot rejoué."""

import argparse
import json
from math import isfinite
from pathlib import Path

import mlflow
from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession, functions as F

from train_model import (
    DOSSIER_MLFLOW,
    NIVEAU_RECENT,
    NON_FEATURES,
    TRACKING_URI,
    ajuster_foret,
    metriques,
)


EXPERIENCE = "s1m4_reevaluation"


def reevaluer(df, debut_evaluation):
    entrees = [col for col in df.columns if col not in NON_FEATURES]
    df = df.dropna(subset=[*entrees, "event_time", "cible"])
    evaluation = df.filter((F.col("jeu") == "test") & (F.col("event_seq") >= debut_evaluation))
    limites = evaluation.agg(F.min("event_time").alias("debut"), F.max("event_time").alias("fin")).first()
    n_eval = evaluation.count()
    if n_eval < 2:
        raise ValueError("Le lot d’évaluation doit contenir au moins deux observations exploitables.")

    historique = df.filter((F.col("jeu") == "train") & (F.col("event_time") < limites.debut))
    nouveau_lot = df.filter(
        (F.col("jeu") == "test") & (F.col("event_seq") < debut_evaluation)
        & (F.col("event_time") < limites.debut)
    )
    n_initial, n_nouveau = historique.count(), nouveau_lot.count()
    if not n_initial or not n_nouveau:
        raise ValueError("Il faut un historique initial et un nouveau lot avant la période d’évaluation.")
    entrainement_candidat = historique.unionByName(nouveau_lot)

    recent = (
        entrainement_candidat.orderBy(F.col("event_seq").desc()).limit(NIVEAU_RECENT)
        .agg(F.avg("cible")).first()[0]
    )
    scores = {
        "reference": metriques(evaluation.withColumn("prediction", F.lit(recent))),
        "foret_initiale": metriques(ajuster_foret(historique, entrees).transform(evaluation)),
        "candidat": metriques(ajuster_foret(entrainement_candidat, entrees).transform(evaluation)),
    }
    raisons = []
    for comparateur in ("foret_initiale", "reference"):
        if scores["candidat"]["mae"] >= scores[comparateur]["mae"]:
            raisons.append(f"MAE du candidat supérieure ou égale à celle de {comparateur}.")
        if scores["candidat"]["rmse"] > scores[comparateur]["rmse"]:
            raisons.append(f"RMSE du candidat supérieure à celle de {comparateur}.")
    if not all(isfinite(valeur) for score in scores.values() for valeur in score.values()):
        raisons.append("Au moins une métrique est non finie.")

    return {
        "mode": "rejeu_historique",
        "decision": "rejet" if raisons else "promotion_simulee",
        "modele_retenu": "foret_initiale" if raisons else "candidat",
        "raisons": raisons,
        "regle": "MAE strictement meilleure et RMSE non dégradée face aux deux comparateurs.",
        "effectifs": {"historique": n_initial, "nouveau_lot": n_nouveau, "evaluation": n_eval},
        "debut_event_seq_evaluation": debut_evaluation,
        "debut_evaluation": limites.debut.isoformat(),
        "fin_evaluation": limites.fin.isoformat(),
        "scores": {
            nom: {metrique: valeur if isfinite(valeur) else None for metrique, valeur in score.items()}
            for nom, score in scores.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--debut-evaluation", type=int, required=True)
    args = parser.parse_args()
    builder = (
        SparkSession.builder.appName("reevaluation_s1m4").master("local[4]")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        .config("spark.driver.memory", "3g")
        .config("spark.sql.shuffle.partitions", "8")
        .config("spark.ui.showConsoleProgress", "false")
    )
    spark = configure_spark_with_delta_pip(builder).getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    try:
        df = spark.read.format("delta").load("/app/lakehouse/gold_features_s1m4")
        resultat = reevaluer(df, args.debut_evaluation)
    finally:
        spark.stop()

    Path(DOSSIER_MLFLOW).mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(TRACKING_URI)
    mlflow.set_experiment(EXPERIENCE)
    with mlflow.start_run(run_name="comparaison_sur_lot_rejoue") as run:
        resultat["mlflow_run_id"] = run.info.run_id
        mlflow.log_params({**resultat["effectifs"], "debut_event_seq_evaluation": args.debut_evaluation})
        mlflow.log_metrics({
            f"{nom}_{metrique}": valeur
            for nom, score in resultat["scores"].items()
            for metrique, valeur in score.items()
            if valeur is not None
        })
        mlflow.set_tags({cle: resultat[cle] for cle in ("mode", "decision", "modele_retenu")})
        mlflow.log_dict(resultat, "decision.json")
    print(json.dumps(resultat, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
