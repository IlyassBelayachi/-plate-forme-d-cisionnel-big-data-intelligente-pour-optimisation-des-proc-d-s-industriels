from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession, functions as F
from pyspark.sql.types import LongType, StringType, StructField, StructType

CSV = "/app/data/raw/continuous_factory_process.csv"
SORTIE = "/app/lakehouse/bronze_batch"
COUPE = 11270  # lignes 0 a 11269 = chemin batch (80 %)

builder = (
    SparkSession.builder.appName("bronze_batch")
    .master("local[4]")
    .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
    .config("spark.sql.catalog.spark_catalog",
            "org.apache.spark.sql.delta.catalog.DeltaCatalog")
    .config("spark.driver.memory", "2g")
)
spark = configure_spark_with_delta_pip(builder).getOrCreate()
spark.sparkContext.setLogLevel("WARN")

# Lecture brute : tout en texte, noms de colonnes sans points
brut = spark.read.option("header", True).option("inferSchema", False).csv(CSV)
colonnes = [c.replace(".", "_") for c in brut.columns]

# event_seq = numero de ligne d'origine (0, 1, 2, ...)
schema = StructType(
    [StructField("event_seq", LongType(), False)]
    + [StructField(c, StringType(), True) for c in colonnes]
)
indexe = brut.rdd.zipWithIndex().map(lambda t: (t[1],) + tuple(t[0]))
df = spark.createDataFrame(indexe, schema)

df = (
    df.filter(F.col("event_seq") < COUPE)
    .withColumn("source", F.lit("batch_csv"))
    .withColumn("source_file", F.lit("continuous_factory_process.csv"))
    .withColumn("ingestion_ts", F.current_timestamp())
)

df.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(SORTIE)

bronze = spark.read.format("delta").load(SORTIE)
print("Lignes Bronze batch :", bronze.count())
print("Colonnes :", len(bronze.columns))
bronze.agg(F.min("event_seq").alias("seq_min"), F.max("event_seq").alias("seq_max")).show()
bronze.select("event_seq", "time_stamp", "source", "ingestion_ts").show(3, truncate=False)
spark.stop()