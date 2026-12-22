"""Tente d'améliorer la prédiction de S1-M4 et cherche une cible mieux prédictible.

Trois expériences, toutes avec un découpage chronologique (train : event_seq < 11 270) :

1. **Capteur logiciel** : S1-M4 à l'instant t à partir des 41 entrées de l'étape 1,
   enrichies de moyennes glissantes et de retards (l'aval réagit à l'amont avec du délai).
2. **Prévision à horizon h** (60 s par défaut) : S1-M4 à t+h à partir de tout ce qui est
   connu à t, dont la dernière valeur de S1-M4. La référence honnête est alors la
   persistance (« la valeur ne bouge pas »), pas une constante.
3. **Balayage des cibles** : même modèle sur chacune des 15 mesures de l'étape 1,
   pour savoir lesquelles sont prédictibles à partir de l'amont.

Le GBT est réglé sur une validation chronologique (les 20 % les plus récents de
l'entraînement), jamais sur le test. Une validation croisée aléatoire mélangerait
des secondes voisines entre ajustement et validation.

Usage : docker compose exec spark python src/ml/ameliorer_modele.py
"""
import argparse
import itertools
import json
import os
import sys
from datetime import datetime, timezone

sys.path.append("/app/src")

from pyspark.ml import Pipeline
from pyspark.ml.evaluation import RegressionEvaluator
from pyspark.ml.feature import VectorAssembler
from pyspark.ml.regression import GBTRegressor, RandomForestRegressor
from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

CIBLE = "Stage1_Output_Measurement4_U_Actual"
POINT_DE_COUPE = 11270
ZERO = 0.01
PREFIXES_ENTREES = ("AmbientConditions", "Machine1", "Machine2", "Machine3", "FirstStage")
FENETRES = (30, 120)              # moyennes glissantes, en secondes
RETARDS = (60,)                   # retards des entrées, en secondes
GRILLE_GBT = {"maxDepth": [3, 5], "maxIter": [60, 120], "stepSize": [0.05, 0.1]}
TRACKING_URI = "sqlite:////app/mlflow/mlflow.db"
ARTIFACTS_URI = "file:///app/mlflow/artifacts"
EXPERIENCE = "s1m4_amelioration"


def colonnes_entrees(df: DataFrame) -> list:
    return [c for c in df.columns if c.startswith(PREFIXES_ENTREES)]


def cibles_etape1(df: DataFrame) -> list:
    return [f"Stage1_Output_Measurement{k}_U_Actual" for k in range(15)
            if f"Stage1_Output_Measurement{k}_U_Actual" in df.columns]


def variables_temporelles(df: DataFrame, entrees: list, fenetres=FENETRES, retards=RETARDS) -> tuple:
    """Ajoute moyennes glissantes et retards de chaque entrée, calculés uniquement sur le passé."""
    ordre = Window.orderBy("event_seq")
    colonnes, nouvelles = [], []
    for c in entrees:
        for w in fenetres:
            nom = f"{c}__moy{w}"
            colonnes.append(F.avg(c).over(ordre.rowsBetween(-(w - 1), 0)).alias(nom))
            nouvelles.append(nom)
        for r in retards:
            nom = f"{c}__ret{r}"
            colonnes.append(F.coalesce(F.lag(c, r).over(ordre), F.col(c)).alias(nom))  # début : valeur actuelle
            nouvelles.append(nom)
    return df.select("*", *colonnes), nouvelles


def ajouter_horizon(df: DataFrame, cible: str, horizon: int) -> tuple:
    """Cible déplacée de `horizon` secondes dans le futur ; la valeur actuelle devient une entrée."""
    ordre = Window.orderBy("event_seq")
    df = (df.withColumn("cible_future", F.lead(cible, horizon).over(ordre))
            .withColumn("cible_actuelle", F.col(cible))
            .withColumn("cible_moy60", F.avg(cible).over(ordre.rowsBetween(-59, 0))))
    return df, ["cible_actuelle", "cible_moy60"]


def preparer(silver: DataFrame) -> DataFrame:
    return silver.filter(~F.col("is_startup")).repartition(1).orderBy("event_seq")


def decouper(df: DataFrame, label: str, point_de_coupe: int = POINT_DE_COUPE, marge: int = 0) -> tuple:
    """Train avant le point de coupe, test après ; lignes de label nul ou absent retirées.

    `marge` retire la fin du train dont le label (futur) tomberait déjà dans la période de test.
    """
    valide = df.filter(F.col(label).isNotNull() & (F.abs(F.col(label)) >= ZERO))
    return (valide.filter(F.col("event_seq") < point_de_coupe - marge),
            valide.filter(F.col("event_seq") >= point_de_coupe))


def metriques(pred: DataFrame, label: str) -> dict:
    return {nom: float(RegressionEvaluator(labelCol=label, predictionCol="prediction",
                                           metricName=nom).evaluate(pred))
            for nom in ("mae", "rmse", "r2")}


def gbt(entrees: list, label: str, **params) -> Pipeline:
    return Pipeline(stages=[
        VectorAssembler(inputCols=entrees, outputCol="features", handleInvalid="keep"),
        GBTRegressor(featuresCol="features", labelCol=label, seed=42, subsamplingRate=0.8, **params)])


def regler_gbt(train: DataFrame, entrees: list, label: str, grille=GRILLE_GBT) -> tuple:
    """Choisit les paramètres sur les 20 % les plus récents de l'entraînement."""
    seuil = train.approxQuantile("event_seq", [0.8], 0.001)[0]
    ajust, valid = train.filter(F.col("event_seq") < seuil), train.filter(F.col("event_seq") >= seuil)
    essais = []
    for valeurs in itertools.product(*grille.values()):
        params = dict(zip(grille.keys(), valeurs))
        mae = metriques(gbt(entrees, label, **params).fit(ajust).transform(valid), label)["mae"]
        essais.append({**params, "mae_validation": mae})
        print(f"  validation {params} -> MAE {mae:.4f}", flush=True)
    meilleur = min(essais, key=lambda e: e["mae_validation"])
    params = {k: meilleur[k] for k in grille}
    return params, essais


def foret(entrees: list, label: str) -> Pipeline:
    return Pipeline(stages=[
        VectorAssembler(inputCols=entrees, outputCol="features", handleInvalid="keep"),
        RandomForestRegressor(featuresCol="features", labelCol=label, numTrees=100, maxDepth=8,
                              minInstancesPerNode=5, seed=42)])


def gain(m: dict, ref: dict) -> float:
    """Part de l'erreur absolue de la référence supprimée par le modèle (1 = parfait, 0 = aucun gain)."""
    return 1.0 - m["mae"] / ref["mae"] if ref["mae"] else float("nan")


def experience_capteur(df: DataFrame, entrees: list, temporelles: list, grille) -> dict:
    train, test = decouper(df, CIBLE)
    moyenne = train.agg(F.avg(CIBLE)).first()[0]
    ref = metriques(test.withColumn("prediction", F.lit(float(moyenne))), CIBLE)
    sortie = {"reference_moyenne_train": ref,
              "foret_entrees_brutes": metriques(foret(entrees, CIBLE).fit(train).transform(test), CIBLE)}
    toutes = entrees + temporelles
    params, essais = regler_gbt(train, toutes, CIBLE, grille)
    sortie["gbt_variables_temporelles"] = {
        **metriques(gbt(toutes, CIBLE, **params).fit(train).transform(test), CIBLE),
        "parametres": params, "essais_validation": essais}
    return sortie


def experience_horizon(df: DataFrame, entrees: list, temporelles: list, horizon: int, grille) -> dict:
    df, propres = ajouter_horizon(df, CIBLE, horizon)
    df = df.filter(F.abs(F.col("cible_actuelle")) >= ZERO)
    train, test = decouper(df, "cible_future", marge=horizon)
    persistance = metriques(test.withColumn("prediction", F.col("cible_actuelle")), "cible_future")
    moy60 = metriques(test.withColumn("prediction", F.col("cible_moy60")), "cible_future")
    toutes = entrees + temporelles + propres
    params, essais = regler_gbt(train, toutes, "cible_future", grille)
    modele = metriques(gbt(toutes, "cible_future", **params).fit(train).transform(test), "cible_future")
    return {"horizon_s": horizon, "reference_persistance": persistance,
            "reference_moyenne_60s": moy60,
            "gbt": {**modele, "parametres": params, "gain_mae_vs_persistance": gain(modele, persistance),
                    "gain_mae_vs_meilleure_reference": gain(modele, min(persistance, moy60, key=lambda m: m["mae"])),
                    "essais_validation": essais}}


def balayer_cibles(df: DataFrame, entrees: list, temporelles: list) -> list:
    lignes = []
    for cible in cibles_etape1(df):
        train, test = decouper(df, cible)
        if train.count() < 1000 or test.count() < 200:
            lignes.append({"cible": cible, "statut": "trop de valeurs nulles"})
            continue
        moyenne = train.agg(F.avg(cible)).first()[0]
        ref = metriques(test.withColumn("prediction", F.lit(float(moyenne))), cible)
        m = metriques(gbt(entrees + temporelles, cible, maxDepth=5, maxIter=60, stepSize=0.1)
                      .fit(train).transform(test), cible)
        ecart = test.agg(F.stddev(cible)).first()[0]
        lignes.append({"cible": cible, **m, "mae_reference": ref["mae"], "gain_mae": gain(m, ref),
                       "ecart_type_test": ecart})
        print(f"  {cible:<40} R2 {m['r2']:7.3f} | gain MAE {gain(m, ref):6.1%}", flush=True)
    return sorted(lignes, key=lambda l: -l.get("r2", -1e9))


def rapport_markdown(res: dict) -> str:
    def ligne(nom, m):
        return f"| {nom} | {m['mae']:.3f} | {m['rmse']:.3f} | {m['r2']:.3f} |"
    c, h = res["capteur_logiciel"], res["prevision"]
    out = [f"# Amélioration du modèle S1-M4 ({res['genere_le']})", "",
           "Découpage chronologique : entraînement avant event_seq 11 270, test après. "
           "Paramètres du GBT choisis sur les 20 % les plus récents de l'entraînement.", "",
           "## 1. Capteur logiciel : S1-M4 à l'instant t, depuis l'amont", "",
           "| Modèle | MAE | RMSE | R² |", "|---|---|---|---|",
           ligne("Référence : moyenne d'entraînement", c["reference_moyenne_train"]),
           ligne("Forêt, 41 entrées brutes", c["foret_entrees_brutes"]),
           ligne("GBT, entrées + moyennes glissantes + retards", c["gbt_variables_temporelles"]), "",
           f"Paramètres retenus : {c['gbt_variables_temporelles']['parametres']}", "",
           f"## 2. Prévision de S1-M4 à {h['horizon_s']} s", "",
           "| Modèle | MAE | RMSE | R² |", "|---|---|---|---|",
           ligne("Référence : persistance (valeur actuelle)", h["reference_persistance"]),
           ligne("Référence : moyenne des 60 dernières secondes", h["reference_moyenne_60s"]),
           ligne("GBT réglé", h["gbt"]), "",
           f"Gain de MAE du GBT face à la persistance : {h['gbt']['gain_mae_vs_persistance']:.1%} ; "
           f"face à la meilleure référence : {h['gbt']['gain_mae_vs_meilleure_reference']:.1%}. "
           "Un gain proche de 0 signifie que le modèle n'apporte rien de plus que de recopier la dernière valeur.", "",
           "## 3. Quelles mesures de l'étape 1 sont prédictibles depuis l'amont ?", "",
           "| Cible | R² | MAE | Gain MAE vs moyenne | Écart-type test |", "|---|---|---|---|---|"]
    for l in res["balayage_cibles"]:
        if "r2" in l:
            out.append(f"| {l['cible']} | {l['r2']:.3f} | {l['mae']:.3f} | {l['gain_mae']:.1%} | {l['ecart_type_test']:.3f} |")
        else:
            out.append(f"| {l['cible']} | – | – | {l['statut']} | – |")
    return "\n".join(out) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--silver", default="/app/lakehouse/silver_process_events")
    p.add_argument("--horizon", type=int, default=60)
    p.add_argument("--rapide", action="store_true", help="grille réduite (un seul jeu de paramètres)")
    p.add_argument("--sans-mlflow", action="store_true")
    p.add_argument("--sortie", default="/app/docs/ml")
    a = p.parse_args()

    from delta import configure_spark_with_delta_pip
    builder = (SparkSession.builder.appName("ameliorer_modele").master("local[4]")
               .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
               .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
               .config("spark.driver.memory", "3g").config("spark.sql.shuffle.partitions", "4")
               .config("spark.ui.showConsoleProgress", "false"))
    spark = configure_spark_with_delta_pip(builder).getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")

    grille = {"maxDepth": [5], "maxIter": [60], "stepSize": [0.1]} if a.rapide else GRILLE_GBT
    silver = preparer(spark.read.format("delta").load(a.silver))
    entrees = colonnes_entrees(silver)
    df, temporelles = variables_temporelles(silver, entrees)
    df = df.cache()
    print(f"{df.count()} lignes, {len(entrees)} entrées, {len(temporelles)} variables temporelles", flush=True)

    print("1/3 Capteur logiciel S1-M4", flush=True)
    capteur = experience_capteur(df, entrees, temporelles, grille)
    print(f"2/3 Prévision à {a.horizon} s", flush=True)
    prevision = experience_horizon(df, entrees, temporelles, a.horizon, grille)
    print("3/3 Balayage des 15 mesures de l'étape 1", flush=True)
    balayage = balayer_cibles(df, entrees, temporelles)

    res = {"genere_le": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
           "capteur_logiciel": capteur, "prevision": prevision, "balayage_cibles": balayage}
    os.makedirs(a.sortie, exist_ok=True)
    with open(os.path.join(a.sortie, "amelioration_modele.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    texte = rapport_markdown(res)
    with open(os.path.join(a.sortie, "amelioration_modele.md"), "w", encoding="utf-8") as f:
        f.write(texte)

    if not a.sans_mlflow:
        import mlflow
        mlflow.set_tracking_uri(TRACKING_URI)
        if mlflow.get_experiment_by_name(EXPERIENCE) is None:
            mlflow.create_experiment(EXPERIENCE, artifact_location=ARTIFACTS_URI)
        mlflow.set_experiment(EXPERIENCE)
        for nom, m in [("capteur_gbt_temporel", capteur["gbt_variables_temporelles"]),
                       (f"prevision_{a.horizon}s_gbt", prevision["gbt"])]:
            with mlflow.start_run(run_name=nom):
                mlflow.log_params({**m["parametres"], "decoupage": "chronologique, event_seq 11270",
                                   "reglage": "validation chronologique 20 % fin du train"})
                mlflow.log_metrics({k: m[k] for k in ("mae", "rmse", "r2")})
        with mlflow.start_run(run_name="rapport_amelioration"):
            mlflow.log_dict(res, "amelioration_modele.json")
            mlflow.log_text(texte, "amelioration_modele.md")

    print("\n" + texte)
    spark.stop()


if __name__ == "__main__":
    main()
