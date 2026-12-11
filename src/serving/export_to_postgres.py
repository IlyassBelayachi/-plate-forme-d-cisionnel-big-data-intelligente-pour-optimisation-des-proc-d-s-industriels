"""Exporte les tables Gold, les resultats du modele et de la qualite vers PostgreSQL
(couche de service lue par le tableau de bord Metabase et par Grafana)."""
import glob
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

sys.path.append("/app/src")

import psycopg2
from psycopg2.extras import Json, execute_values

LAKEHOUSE = "/app/lakehouse"
MLFLOW_DB = "/app/mlflow/mlflow.db"
RAPPORTS_QUALITE = "/app/docs/quality"
EXPERIENCE = "s1m4_regression"
EXPERIENCE_REEVALUATION = "s1m4_reevaluation"

COUCHES = [
    ("Bronze", "bronze_batch"),
    ("Bronze", "bronze_stream"),
    ("Silver", "silver_process_events"),
    ("Gold", "gold_kpi_minute"),
    ("Gold", "gold_cube_segments"),
    ("Gold", "gold_features_s1m4"),
]

DDL = """
DROP TABLE IF EXISTS gold_kpi_minute, gold_cube_segments, model_runs, quality_rules, pipeline_layers,
    model_reevaluation;
CREATE TABLE gold_kpi_minute (
    minute timestamp, material_segment int, nb_lignes int,
    humidite_moy double precision, temperature_ambiante_moy double precision,
    cible_moy double precision, ecart_consigne_moy double precision,
    zeros_etape1 bigint, zeros_etape2 bigint);
CREATE TABLE gold_cube_segments (
    libelle text, material_segment int, stage1_setpoint_defined boolean,
    nb_lignes bigint, cible_moy double precision, cible_ecart_type double precision,
    zeros_etape1 bigint);
CREATE TABLE model_runs (
    run_name text, mae double precision, rmse double precision, r2 double precision,
    start_time timestamp);
CREATE TABLE model_reevaluation (decision jsonb NOT NULL);
CREATE TABLE quality_rules (
    regle text, colonne text, reussie boolean, pct_hors_regle double precision, rapport text);
CREATE TABLE pipeline_layers (
    couche text, table_name text, nb_lignes bigint, mesure_le timestamp);
"""


def libelle_cube(seg, defini, total_seg, total_cons):
    if total_seg and total_cons:
        return "Total"
    if total_seg:
        return "Tous segments, consigne " + ("definie" if defini else "a 0")
    if total_cons:
        return f"Segment {seg}, toutes consignes"
    return f"Segment {seg}, consigne " + ("definie" if defini else "a 0")


def lire_runs_mlflow(chemin: str) -> list:
    """Dernier essai de chaque modele de l'experience (MAE, RMSE, R2)."""
    if not os.path.exists(chemin):
        return []
    con = sqlite3.connect(chemin)
    lignes = con.execute(
        """SELECT r.name, r.start_time, r.run_uuid FROM runs r
           JOIN experiments e ON e.experiment_id = r.experiment_id
           WHERE e.name = ? AND r.lifecycle_stage = 'active' ORDER BY r.start_time""",
        (EXPERIENCE,),
    ).fetchall()
    derniers = {nom: (debut, uuid) for nom, debut, uuid in lignes}
    sortie = []
    for nom, (debut, uuid) in derniers.items():
        m = dict(con.execute("SELECT key, value FROM latest_metrics WHERE run_uuid = ?", (uuid,)).fetchall())
        quand = datetime.fromtimestamp(debut / 1000, tz=timezone.utc).replace(tzinfo=None)
        sortie.append((nom, m.get("mae"), m.get("rmse"), m.get("r2"), quand))
    con.close()
    return sortie


def lire_regles_qualite(dossier: str) -> list:
    fichiers = sorted(glob.glob(os.path.join(dossier, "ge_silver_*.json")))
    if not fichiers:
        return []
    with open(fichiers[-1], encoding="utf-8") as f:
        contenu = json.load(f)
    nom = os.path.basename(fichiers[-1])
    return [(r["regle"], r["colonne"], bool(r["reussie"]), r["pct_hors_regle"], nom)
            for r in contenu["resume"]]


def lire_derniere_reevaluation(chemin: str):
    """Lit le rapport du dernier rejeu terminé dans MLflow."""
    if not os.path.exists(chemin):
        return None
    from mlflow.tracking import MlflowClient

    client = MlflowClient(tracking_uri=f"sqlite:///{chemin}")
    experience = client.get_experiment_by_name(EXPERIENCE_REEVALUATION)
    if experience is None:
        return None
    runs = client.search_runs(
        [experience.experiment_id], filter_string="attributes.status = 'FINISHED'",
        order_by=["attributes.end_time DESC", "attributes.run_id DESC"], max_results=1,
    )
    if not runs:
        return None
    chemin_rapport = client.download_artifacts(runs[0].info.run_id, "decision.json")
    with open(chemin_rapport, encoding="utf-8") as fichier:
        return json.load(fichier)


def exporter(con, kpi_rows: list, cube_rows: list, couches: list,
             mlflow_db: str = MLFLOW_DB, dossier_qualite: str = RAPPORTS_QUALITE) -> dict:
    """Ecrit toutes les tables de service dans une seule transaction."""
    maintenant = datetime.now(timezone.utc).replace(tzinfo=None)
    kpi = [(r["minute"], r["material_segment"], r["nb_lignes"], r["humidite_moy"],
            r["temperature_ambiante_moy"], r["cible_moy"], r["ecart_consigne_moy"],
            r["zeros_etape1"], r["zeros_etape2"]) for r in kpi_rows]
    cube = [(libelle_cube(r["material_segment"], r["stage1_setpoint_defined"],
                          r["total_segments"], r["total_consigne"]),
             r["material_segment"], r["stage1_setpoint_defined"], r["nb_lignes"],
             r["cible_moy"], r["cible_ecart_type"], r["zeros_etape1"]) for r in cube_rows]
    modeles = lire_runs_mlflow(mlflow_db)
    reevaluation = lire_derniere_reevaluation(mlflow_db)
    regles = lire_regles_qualite(dossier_qualite)
    layers = [(c, t, n, maintenant) for c, t, n in couches]

    with con:
        with con.cursor() as cur:
            cur.execute(DDL)
            execute_values(cur, "INSERT INTO gold_kpi_minute VALUES %s", kpi)
            execute_values(cur, "INSERT INTO gold_cube_segments VALUES %s", cube)
            if modeles:
                execute_values(cur, "INSERT INTO model_runs VALUES %s", modeles)
            if reevaluation is not None:
                cur.execute("INSERT INTO model_reevaluation VALUES (%s)", (Json(reevaluation),))
            if regles:
                execute_values(cur, "INSERT INTO quality_rules VALUES %s", regles)
            execute_values(cur, "INSERT INTO pipeline_layers VALUES %s", layers)
    return {"gold_kpi_minute": len(kpi), "gold_cube_segments": len(cube),
            "model_runs": len(modeles), "model_reevaluation": int(reevaluation is not None),
            "quality_rules": len(regles),
            "pipeline_layers": len(layers)}


def connexion():
    return psycopg2.connect(
        host=os.environ.get("POSTGRES_HOST", "postgres"),
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        dbname=os.environ.get("POSTGRES_DB", "bigdata"),
        user=os.environ.get("POSTGRES_USER", "bigdata"),
        password=os.environ["POSTGRES_PASSWORD"],
    )


def main():
    from delta import configure_spark_with_delta_pip
    from pyspark.sql import SparkSession

    builder = (
        SparkSession.builder.appName("export_postgres")
        .master("local[2]")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog",
                "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        .config("spark.driver.memory", "1g")
        .config("spark.ui.showConsoleProgress", "false")
    )
    spark = configure_spark_with_delta_pip(builder).getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")

    def lire(nom):
        return spark.read.format("delta").load(f"{LAKEHOUSE}/{nom}")

    kpi_rows = [r.asDict() for r in lire("gold_kpi_minute").collect()]
    cube_rows = [r.asDict() for r in lire("gold_cube_segments").collect()]
    couches = [(c, t, lire(t).count()) for c, t in COUCHES]
    spark.stop()

    con = connexion()
    resultat = exporter(con, kpi_rows, cube_rows, couches)
    con.close()
    print("Export PostgreSQL termine :")
    for table, n in resultat.items():
        print(f"  {table:<20} {n} lignes")


if __name__ == "__main__":
    main()
