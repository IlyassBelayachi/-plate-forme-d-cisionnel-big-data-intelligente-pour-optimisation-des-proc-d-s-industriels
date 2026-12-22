"""Couche Gold : indicateurs Spark SQL et table de variables pour le modele."""
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

CIBLE = "Stage1_Output_Measurement4_U_Actual"       # cible ML provisoire
CONSIGNE = "Stage1_Output_Measurement4_U_Setpoint"
POINT_DE_COUPE = 11270                               # train : event_seq < 11270
ZERO = 0.01                                          # |valeur| < 0,01 = zero (episodes)
PREFIXES_ENTREES = ("AmbientConditions", "Machine1", "Machine2", "Machine3", "FirstStage")


def colonnes_entrees(silver: DataFrame) -> list:
    """Entrees de l'etape 1 : ambiance, machines 1 a 3, combineur (41 colonnes)."""
    return [c for c in silver.columns if c.startswith(PREFIXES_ENTREES)]


def kpi_par_minute(spark: SparkSession, silver: DataFrame) -> DataFrame:
    silver.createOrReplaceTempView("silver")
    return spark.sql(f"""
        SELECT date_trunc('minute', event_time)                          AS minute,
               MAX(material_segment)                                     AS material_segment,
               COUNT(*)                                                  AS nb_lignes,
               AVG(AmbientConditions_AmbientHumidity_U_Actual)           AS humidite_moy,
               AVG(AmbientConditions_AmbientTemperature_U_Actual)        AS temperature_ambiante_moy,
               AVG(CASE WHEN ABS({CIBLE}) >= {ZERO} THEN {CIBLE} END)    AS cible_moy,
               AVG(CASE WHEN stage1_setpoint_defined AND ABS({CIBLE}) >= {ZERO}
                        THEN {CIBLE} - {CONSIGNE} END)                   AS ecart_consigne_moy,
               SUM(nb_zero_stage1)                                       AS zeros_etape1,
               SUM(nb_zero_stage2)                                       AS zeros_etape2
        FROM silver
        WHERE NOT is_startup
        GROUP BY date_trunc('minute', event_time)
        ORDER BY minute
    """)


def cube_segments(spark: SparkSession, silver: DataFrame) -> DataFrame:
    silver.createOrReplaceTempView("silver")
    return spark.sql(f"""
        SELECT material_segment,
               stage1_setpoint_defined,
               GROUPING(material_segment)         AS total_segments,
               GROUPING(stage1_setpoint_defined)  AS total_consigne,
               COUNT(*)                           AS nb_lignes,
               AVG(CASE WHEN ABS({CIBLE}) >= {ZERO} THEN {CIBLE} END)    AS cible_moy,
               STDDEV(CASE WHEN ABS({CIBLE}) >= {ZERO} THEN {CIBLE} END) AS cible_ecart_type,
               SUM(nb_zero_stage1)                AS zeros_etape1
        FROM silver
        WHERE NOT is_startup
        GROUP BY CUBE (material_segment, stage1_setpoint_defined)
        ORDER BY total_segments, total_consigne, material_segment, stage1_setpoint_defined
    """)


def features_ml(silver: DataFrame) -> DataFrame:
    """Une ligne par instant valide : entrees, cible, jeu train/test (decoupage temporel)."""
    entrees = colonnes_entrees(silver)
    return (
        silver.filter((~F.col("is_startup")) & (F.abs(F.col(CIBLE)) >= ZERO))
        .select("event_seq", "event_time", "material_segment", *entrees,
                F.col(CIBLE).alias("cible"))
        .withColumn("jeu", F.when(F.col("event_seq") < POINT_DE_COUPE, "train").otherwise("test"))
    )

def reconciliation_lambda(spark: SparkSession, silver: DataFrame) -> DataFrame:
    """Réconciliation des deux chemins Lambda dans Gold.

    Une ligne par chemin (batch, flux) et une ligne « total ». Sur le total,
    `event_seq_manquants` compte les trous dans la séquence fusionnée : 0 signifie
    que le flux reprend exactement là où s'arrête l'historique, sans perte ni recouvrement.
    """
    silver.createOrReplaceTempView("silver_reconciliation")
    return spark.sql("""
        WITH lignes AS (
            SELECT event_seq, event_time,
                   CASE WHEN COALESCE(source_file, '') LIKE 'kafka:%' THEN 'flux' ELSE 'batch' END AS chemin
            FROM silver_reconciliation
        )
        SELECT * FROM (
            SELECT COALESCE(chemin, 'total')                           AS chemin,
                   COUNT(*)                                            AS nb_lignes,
                   MIN(event_seq)                                      AS event_seq_min,
                   MAX(event_seq)                                      AS event_seq_max,
                   MAX(event_seq) - MIN(event_seq) + 1 - COUNT(*)      AS event_seq_manquants,
                   MIN(event_time)                                     AS debut,
                   MAX(event_time)                                     AS fin,
                   COUNT(DISTINCT date_trunc('minute', event_time))    AS nb_minutes
            FROM lignes
            GROUP BY ROLLUP (chemin)
        ) ORDER BY CASE chemin WHEN 'batch' THEN 1 WHEN 'flux' THEN 2 ELSE 3 END
    """)
