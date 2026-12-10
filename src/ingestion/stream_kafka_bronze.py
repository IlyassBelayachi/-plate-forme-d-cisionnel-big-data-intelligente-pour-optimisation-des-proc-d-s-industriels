import argparse

from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession, functions as F
from pyspark.sql.types import LongType, StringType, StructField, StructType

BATCH = "/app/lakehouse/bronze_batch"
SORTIE = "/app/lakehouse/bronze_stream"
CHECKPOINT = "/app/lakehouse/_checkpoints/bronze_stream"
META = {"event_seq", "source", "source_file", "ingestion_ts"}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--topic", default="process_events")
    p.add_argument("--bootstrap", default="kafka:9093")
    p.add_argument("--continu", action="store_true",
                   help="tourne en continu au lieu de traiter l'existant puis s'arreter")
    a = p.parse_args()

    builder = (
        SparkSession.builder.appName("bronze_stream")
        .master("local[4]")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog",
                "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        .config("spark.driver.memory", "2g")
    )
    spark = configure_spark_with_delta_pip(
        builder,
        extra_packages=["org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.10"],
    ).getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    # Les colonnes du flux sont celles de bronze_batch (meme contrat de donnees)
    colonnes = [f.name for f in spark.read.format("delta").load(BATCH).schema
                if f.name not in META]
    schema = StructType(
        [StructField("event_seq", LongType())]
        + [StructField(c, StringType()) for c in colonnes]
        + [StructField("source", StringType()), StructField("emit_ts", StringType())]
    )

    flux = (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", a.bootstrap)
        .option("subscribe", a.topic)
        .option("startingOffsets", "earliest")
        .load()
    )

    evenements = (
        flux.select(
            F.from_json(F.col("value").cast("string"), schema).alias("e"),
            F.col("partition").alias("kafka_partition"),
            F.col("offset").alias("kafka_offset"),
            F.col("timestamp").alias("kafka_timestamp"),
        )
        .select("e.*", "kafka_partition", "kafka_offset", "kafka_timestamp")
        .withColumn("source_file", F.lit("kafka:" + a.topic))
        .withColumn("ingestion_ts", F.current_timestamp())
    )

    ecriture = (
        evenements.writeStream.format("delta")
        .option("checkpointLocation", CHECKPOINT)
        .outputMode("append")
    )
    if a.continu:
        requete = ecriture.trigger(processingTime="5 seconds").start(SORTIE)
    else:
        requete = ecriture.trigger(availableNow=True).start(SORTIE)
    requete.awaitTermination()

    if not a.continu:
        bronze = spark.read.format("delta").load(SORTIE)
        print("Lignes Bronze stream :", bronze.count())
        bronze.agg(F.min("event_seq").alias("seq_min"),
                   F.max("event_seq").alias("seq_max")).show()
        bronze.select("event_seq", "time_stamp", "source", "kafka_offset").show(3, truncate=False)
    spark.stop()


main()