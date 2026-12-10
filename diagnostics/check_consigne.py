from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession, functions as F

builder = (
    SparkSession.builder.master("local[2]")
    .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
    .config("spark.sql.catalog.spark_catalog",
            "org.apache.spark.sql.delta.catalog.DeltaCatalog")
)
spark = configure_spark_with_delta_pip(builder).getOrCreate()
spark.sparkContext.setLogLevel("ERROR")
s = spark.read.format("delta").load("/app/lakehouse/silver_process_events")

zeros = s.filter(~F.col("stage1_setpoint_defined"))
zeros.agg(
    F.count("*").alias("nb_lignes_consigne_0"),
    F.min("event_seq").alias("premiere"),
    F.max("event_seq").alias("derniere"),
    F.min("event_time").alias("debut"),
    F.max("event_time").alias("fin"),
).show(truncate=False)

(s.filter(F.col("event_seq").isin(0, 3716, 3717, 3772, 3773))
  .select("event_seq", "event_time", "Stage1_Output_Measurement0_U_Setpoint")
  .orderBy("event_seq").show(truncate=False))
spark.stop()