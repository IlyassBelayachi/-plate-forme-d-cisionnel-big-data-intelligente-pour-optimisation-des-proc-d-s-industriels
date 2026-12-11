"""Entraine et evalue des modeles Spark MLlib pour predire la cible (S1-M4),
compares a deux references simples, avec suivi MLflow."""
import json
import os
import sys

sys.path.append("/app/src")

import mlflow
import mlflow.spark
from pyspark.ml import Pipeline
from pyspark.ml.evaluation import RegressionEvaluator
from pyspark.ml.feature import VectorAssembler
from pyspark.ml.regression import LinearRegression, RandomForestRegressor
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

NON_FEATURES = {"event_seq", "event_time", "material_segment", "cible", "jeu"}
NIVEAU_RECENT = 1000          # references : moyenne des 1 000 dernieres lignes d'entrainement
DOSSIER_MLFLOW = "/app/mlflow"
TRACKING_URI = f"sqlite:///{DOSSIER_MLFLOW}/mlflow.db"      # base SQLite locale
ARTIFACTS_URI = f"file://{DOSSIER_MLFLOW}/artifacts"
EXPERIENCE = "s1m4_regression"


def metriques(pred: DataFrame) -> dict:
    sortie = {}
    for nom in ("mae", "rmse", "r2"):
        ev = RegressionEvaluator(labelCol="cible", predictionCol="prediction", metricName=nom)
        sortie[nom] = float(ev.evaluate(pred))
    return sortie


def ajuster_foret(train: DataFrame, entrees: list):
    assembleur = VectorAssembler(inputCols=entrees, outputCol="features", handleInvalid="skip")
    foret = RandomForestRegressor(featuresCol="features", labelCol="cible", numTrees=100,
                                 maxDepth=8, minInstancesPerNode=5, seed=42)
    return Pipeline(stages=[assembleur, foret]).fit(train)


def entrainer(spark: SparkSession, df: DataFrame, tracking_uri: str = TRACKING_URI,
              artifacts_uri: str = ARTIFACTS_URI, dossier_rapport: str = "/app/docs/ml") -> list:
    entrees = [c for c in df.columns if c not in NON_FEATURES]
    train = df.filter(F.col("jeu") == "train")
    test = df.filter(F.col("jeu") == "test")
    n_train, n_test = train.count(), test.count()
    ecart_type_test = test.agg(F.stddev("cible")).first()[0]
    moyenne_train = train.agg(F.avg("cible")).first()[0]
    recent = (train.orderBy(F.col("event_seq").desc()).limit(NIVEAU_RECENT)
              .agg(F.avg("cible")).first()[0])
    print(f"Entrees : {len(entrees)} | train : {n_train} | test : {n_test} "
          f"| ecart-type du test : {ecart_type_test:.3f}")

    mlflow.set_tracking_uri(tracking_uri)
    if mlflow.get_experiment_by_name(EXPERIENCE) is None:
        mlflow.create_experiment(EXPERIENCE, artifact_location=artifacts_uri)
    mlflow.set_experiment(EXPERIENCE)
    resultats = []

    def enregistrer(nom, pred, params, modele=None):
        m = metriques(pred)
        with mlflow.start_run(run_name=nom):
            mlflow.log_params({**params, "n_train": n_train, "n_test": n_test,
                               "n_entrees": len(entrees), "decoupage": "temporel 80/20"})
            mlflow.log_metrics({**m, "ecart_type_test": ecart_type_test})
            mlflow.set_tags({"cible": "Stage1_Output_Measurement4_U_Actual"})
            if modele is not None:
                mlflow.spark.log_model(modele, "model")
        resultats.append({"modele": nom, **m})
        print(f"{nom:<22} MAE {m['mae']:.3f} | RMSE {m['rmse']:.3f} | R2 {m['r2']:.3f}")

    # Deux references sans apprentissage
    enregistrer("baseline_moyenne_train", test.withColumn("prediction", F.lit(float(moyenne_train))),
                {"type": "constante", "valeur": round(moyenne_train, 4)})
    enregistrer("baseline_niveau_recent", test.withColumn("prediction", F.lit(float(recent))),
                {"type": "constante", "valeur": round(recent, 4), "fenetre": NIVEAU_RECENT})

    assembleur = VectorAssembler(inputCols=entrees, outputCol="features", handleInvalid="skip")

    lin = Pipeline(stages=[assembleur, LinearRegression(
        featuresCol="features", labelCol="cible", regParam=0.1, elasticNetParam=0.5)]).fit(train)
    enregistrer("regression_lineaire", lin.transform(test),
                {"algo": "LinearRegression", "regParam": 0.1, "elasticNetParam": 0.5}, lin)

    rf = ajuster_foret(train, entrees)
    enregistrer("random_forest", rf.transform(test),
                {"algo": "RandomForestRegressor", "numTrees": 100, "maxDepth": 8,
                 "minInstancesPerNode": 5, "seed": 42}, rf)

    # Importance des variables (association, pas causalite)
    importances = rf.stages[-1].featureImportances.toArray()
    top = sorted(zip(entrees, importances), key=lambda t: -t[1])[:10]
    os.makedirs(dossier_rapport, exist_ok=True)
    with open(os.path.join(dossier_rapport, "importance_variables.json"), "w", encoding="utf-8") as f:
        json.dump([{"variable": v, "importance": round(float(i), 4)} for v, i in top],
                  f, ensure_ascii=False, indent=2)
    print("\nVariables les plus utilisees par la foret aleatoire (association, pas causalite) :")
    for v, i in top:
        print(f"  {i:.3f}  {v}")

    lignes = ["# Rapport du modele : cible Stage1_Output_Measurement4_U_Actual", "",
              f"Decoupage temporel : {n_train} lignes d'entrainement, {n_test} de test "
              f"(ecart-type du test : {ecart_type_test:.3f}).", "",
              "| Modele | MAE | RMSE | R2 |", "|---|---|---|---|"]
    for r in resultats:
        lignes.append(f"| {r['modele']} | {r['mae']:.3f} | {r['rmse']:.3f} | {r['r2']:.3f} |")
    lignes += ["", "Le R2 est calcule par rapport a la moyenne du jeu de test : "
               "une valeur negative signifie que le modele fait moins bien qu'une constante."]
    with open(os.path.join(dossier_rapport, "rapport_modele.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lignes) + "\n")
    return resultats


def main():
    from delta import configure_spark_with_delta_pip
    builder = (
        SparkSession.builder.appName("train_model")
        .master("local[4]")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog",
                "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        .config("spark.driver.memory", "3g")
        .config("spark.sql.shuffle.partitions", "8")
        .config("spark.ui.showConsoleProgress", "false")
    )
    spark = configure_spark_with_delta_pip(builder).getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    os.makedirs(DOSSIER_MLFLOW, exist_ok=True)
    df = spark.read.format("delta").load("/app/lakehouse/gold_features_s1m4")
    entrainer(spark, df)
    print("\nSuivi MLflow : base", f"{DOSSIER_MLFLOW}/mlflow.db", "| experience", EXPERIENCE)
    spark.stop()


if __name__ == "__main__":
    main()
