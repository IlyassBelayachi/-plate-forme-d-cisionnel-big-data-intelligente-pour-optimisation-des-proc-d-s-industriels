"""Tests d’intégration Spark : lancés dans le conteneur et en CI, ignorés si PySpark est absent."""

import os
import sys

import pytest

pyspark = pytest.importorskip("pyspark")
from pyspark.sql import SparkSession  # noqa: E402

from gold import kpi_par_minute, reconciliation_lambda  # noqa: E402
from silver import deduplicate, to_silver  # noqa: E402

pytestmark = pytest.mark.spark


@pytest.fixture(scope="module")
def spark():
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)  # même interpréteur pour le driver et les workers
    session = (SparkSession.builder.master("local[1]").appName("tests")
               .config("spark.ui.enabled", "false").config("spark.sql.shuffle.partitions", "1").getOrCreate())
    yield session
    session.stop()


def ligne_bronze(seq, horodatage, cible, consigne=13.75, ingestion="2026-12-01 10:00:00"):
    ligne = {"event_seq": seq, "time_stamp": horodatage, "ingestion_ts": ingestion, "source": "test",
             "Machine4_Temperature4_C_Actual": 1.0, "Stage1_Output_Measurement0_U_Setpoint": consigne,
             "Stage1_Output_Measurement4_U_Setpoint": consigne,
             "AmbientConditions_AmbientHumidity_U_Actual": 20.0, "AmbientConditions_AmbientTemperature_U_Actual": 15.0}
    for etape in (1, 2):
        for k in range(15):
            ligne[f"Stage{etape}_Output_Measurement{k}_U_Actual"] = 1.0
    ligne["Stage1_Output_Measurement4_U_Actual"] = cible
    return ligne


def test_deduplication_garde_la_derniere_ingestion(spark):
    df = spark.createDataFrame([
        {"event_seq": 1, "ingestion_ts": "2026-12-01 10:00:00", "v": "ancien"},
        {"event_seq": 1, "ingestion_ts": "2026-12-01 11:00:00", "v": "recent"},
        {"event_seq": 2, "ingestion_ts": "2026-12-01 10:00:00", "v": "seul"},
    ])
    lignes = {r["event_seq"]: r["v"] for r in deduplicate(df).collect()}
    assert lignes == {1: "recent", 2: "seul"}


def test_silver_drapeaux_segments_et_colonne_dupliquee(spark):
    bronze = spark.createDataFrame([
        ligne_bronze(5, "2019-03-06 10:52:05", 14.0),
        ligne_bronze(3067, "2019-03-06 11:44:00", 14.0, consigne=0.0),
        ligne_bronze(6670, "2019-03-06 12:43:00", 0.0),
    ])
    silver = {r["event_seq"]: r for r in to_silver(bronze).collect()}
    assert "Machine4_Temperature4_C_Actual" not in to_silver(bronze).columns
    assert silver[5]["is_startup"] and silver[5]["material_segment"] == 1
    assert silver[3067]["material_segment"] == 2 and not silver[3067]["stage1_setpoint_defined"]
    assert silver[6670]["material_segment"] == 4 and silver[6670]["nb_zero_stage1"] == 1


def test_gold_ecart_moyen_par_minute(spark):
    bronze = spark.createDataFrame([
        ligne_bronze(100, "2019-03-06 14:03:01", 15.75),
        ligne_bronze(101, "2019-03-06 14:03:02", 14.75),
        ligne_bronze(102, "2019-03-06 14:03:03", 0.0),     # mesure nulle exclue
        ligne_bronze(10, "2019-03-06 14:03:04", 99.0),     # démarrage exclu
    ])
    kpi = kpi_par_minute(spark, to_silver(bronze)).collect()
    assert len(kpi) == 1
    assert kpi[0]["nb_lignes"] == 3
    assert kpi[0]["ecart_consigne_moy"] == pytest.approx(1.5)


def test_reconciliation_lambda_compte_chaque_chemin_et_les_trous(spark):
    lignes = [dict(ligne_bronze(s, f"2019-03-06 14:0{s - 100}:00", 14.0), source_file="continuous_factory_process.csv")
              for s in (100, 101, 102)]
    lignes += [dict(ligne_bronze(s, f"2019-03-06 14:0{s - 100}:30", 14.0), source_file="kafka:process_events")
               for s in (103, 105)]
    lignes.append(dict(ligne_bronze(105, "2019-03-06 14:05:30", 14.0, ingestion="2026-12-01 11:00:00"),
                       source_file="kafka:process_events"))          # doublon Kafka, retiré par Silver
    resultat = {r["chemin"]: r for r in reconciliation_lambda(spark, to_silver(spark.createDataFrame(lignes))).collect()}
    assert resultat["batch"]["nb_lignes"] == 3 and resultat["batch"]["event_seq_max"] == 102
    assert resultat["flux"]["nb_lignes"] == 2 and resultat["flux"]["event_seq_min"] == 103
    assert resultat["total"]["nb_lignes"] == 5
    assert resultat["total"]["event_seq_manquants"] == 1          # event_seq 104 absent
