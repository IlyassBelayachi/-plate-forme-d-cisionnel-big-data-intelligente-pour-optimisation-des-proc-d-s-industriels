"""Construit la couche Silver a partir de bronze_batch et bronze_stream,
puis lance les controles de qualite Great Expectations."""
import sys

sys.path.append("/app/src")

from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from quality.ge_silver import valider
from transform.silver import to_silver

BRONZE_BATCH = "/app/lakehouse/bronze_batch"
BRONZE_STREAM = "/app/lakehouse/bronze_stream"
SILVER = "/app/lakehouse/silver_process_events"
RAPPORTS = "/app/docs/quality"


def main():
    builder = (
        SparkSession.builder.appName("build_silver")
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

    batch = spark.read.format("delta").load(BRONZE_BATCH)
    flux = spark.read.format("delta").load(BRONZE_STREAM)
    bronze = batch.unionByName(flux, allowMissingColumns=True)
    n_bronze = bronze.count()

    silver = to_silver(bronze)
    (silver.write.format("delta").mode("overwrite")
        .option("overwriteSchema", "true").save(SILVER))

    silver = spark.read.format("delta").load(SILVER)
    n_silver = silver.count()
    print("\n=== SILVER ===")
    print(f"Lignes Bronze (batch + flux) : {n_bronze}")
    print(f"Lignes Silver                : {n_silver}")
    print(f"Doublons retires (event_seq) : {n_bronze - n_silver}")
    print(f"Colonnes Silver              : {len(silver.columns)}")
    silver.agg(
        F.min("event_seq").alias("seq_min"),
        F.max("event_seq").alias("seq_max"),
        F.sum(F.col("is_startup").cast("int")).alias("lignes_demarrage"),
        F.sum(F.col("stage1_setpoint_defined").cast("int")).alias("consigne_etape1_definie"),
    ).show()
    silver.groupBy("source").count().show()
    silver.groupBy("material_segment").count().orderBy("material_segment").show()

    print("=== QUALITE (Great Expectations) ===")
    resume, chemin_json, chemin_md, succes = valider(silver, RAPPORTS)
    reussies = sum(1 for r in resume if r["reussie"])
    print(f"Regles reussies : {reussies} sur {len(resume)}")
    for r in resume:
        if not r["reussie"]:
            print(f"  ECHEC : {r['regle']} sur {r['colonne']} "
                  f"({r['pct_hors_regle']} % hors regle)")
    print("Rapport Markdown :", chemin_md)
    print("Rapport JSON     :", chemin_json)
    spark.stop()


main()