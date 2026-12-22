"""Construit les tables Gold a partir de la couche Silver."""
import sys

sys.path.append("/app/src")

from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession

from analytics.gold import cube_segments, features_ml, kpi_par_minute, reconciliation_lambda

SILVER = "/app/lakehouse/silver_process_events"
DOSSIER_GOLD = "/app/lakehouse"


def main():
    builder = (
        SparkSession.builder.appName("build_gold")
        .master("local[4]")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog",
                "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        .config("spark.driver.memory", "2g")
        .config("spark.sql.shuffle.partitions", "8")
        .config("spark.ui.showConsoleProgress", "false")
    )
    spark = configure_spark_with_delta_pip(builder).getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    silver = spark.read.format("delta").load(SILVER)
    print(f"\nLignes Silver lues : {silver.count()}")

    tables = {
        "gold_kpi_minute": kpi_par_minute(spark, silver),
        "gold_cube_segments": cube_segments(spark, silver),
        "gold_features_s1m4": features_ml(silver),
        "gold_reconciliation_lambda": reconciliation_lambda(spark, silver),
    }
    for nom, df in tables.items():
        chemin = f"{DOSSIER_GOLD}/{nom}"
        (df.write.format("delta").mode("overwrite")
            .option("overwriteSchema", "true").save(chemin))
        n = spark.read.format("delta").load(chemin).count()
        print(f"{nom} : {n} lignes")

    print("\n=== Cube : segment de matiere x consigne definie ===")
    spark.read.format("delta").load(f"{DOSSIER_GOLD}/gold_cube_segments").show(20, truncate=False)

    print("=== Réconciliation Lambda (batch + flux) ===")
    spark.read.format("delta").load(f"{DOSSIER_GOLD}/gold_reconciliation_lambda").show(truncate=False)

    print("=== Jeu d'entrainement / de test ===")
    (spark.read.format("delta").load(f"{DOSSIER_GOLD}/gold_features_s1m4")
        .groupBy("jeu").count().show())
    spark.stop()


main()