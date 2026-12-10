"""Transformations Bronze -> Silver, partagees par le chemin batch et le chemin flux."""
from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

# Colonnes techniques (hors mesures du procede)
META_COLUMNS = [
    "event_seq", "source", "source_file", "ingestion_ts",
    "emit_ts", "kafka_partition", "kafka_offset", "kafka_timestamp",
]
# Copie exacte de Machine4_Pressure_C_Actual (constate au diagnostic)
DUPLICATE_COLUMNS = ["Machine4_Temperature4_C_Actual"]
STARTUP_ROWS = 20                             # 20 premieres lignes : demarrage
MATERIAL_SEGMENT_STARTS = [3067, 3810, 6670]  # changements de matiere (diagnostic)
ZERO_THRESHOLD = 0.01


def deduplicate(df: DataFrame) -> DataFrame:
    """Une seule ligne par event_seq : la plus recemment ingeree."""
    fenetre = Window.partitionBy("event_seq").orderBy(F.col("ingestion_ts").desc())
    return (
        df.withColumn("_rn", F.row_number().over(fenetre))
        .filter(F.col("_rn") == 1)
        .drop("_rn")
    )


def to_silver(bronze: DataFrame) -> DataFrame:
    df = deduplicate(bronze).drop(*[c for c in DUPLICATE_COLUMNS if c in bronze.columns])

    mesures = [c for c in df.columns if c not in META_COLUMNS and c != "time_stamp"]
    meta = [c for c in META_COLUMNS if c in df.columns and c != "event_seq"]

    df = df.select(
        F.col("event_seq").cast("long").alias("event_seq"),
        F.to_timestamp("time_stamp", "yyyy-MM-dd HH:mm:ss").alias("event_time"),
        *[F.col(c).cast("double").alias(c) for c in mesures],
        *[F.col(c) for c in meta],
    )

    def nb_zeros(etape: int):
        return sum(
            (F.abs(F.col(f"Stage{etape}_Output_Measurement{k}_U_Actual")) < ZERO_THRESHOLD).cast("int")
            for k in range(15)
        )

    segment = 1 + sum((F.col("event_seq") >= s).cast("int") for s in MATERIAL_SEGMENT_STARTS)

    return (
        df.withColumn("is_startup", F.col("event_seq") < STARTUP_ROWS)
        .withColumn("stage1_setpoint_defined", F.col("Stage1_Output_Measurement0_U_Setpoint") > 0)
        .withColumn("material_segment", segment.cast("int"))
        .withColumn("nb_zero_stage1", nb_zeros(1))
        .withColumn("nb_zero_stage2", nb_zeros(2))
        .withColumn("silver_ts", F.current_timestamp())
    )