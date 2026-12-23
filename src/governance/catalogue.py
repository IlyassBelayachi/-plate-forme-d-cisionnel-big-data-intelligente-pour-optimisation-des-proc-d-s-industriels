"""Catalogue de métadonnées et droits d'accès de la couche de service PostgreSQL.

Le catalogue est publié dans la table `catalogue_donnees` et en commentaires SQL
(`COMMENT ON TABLE`), visibles dans Metabase, Grafana et `\\d+` sous psql.
Le rôle `lecteur_restitution` ne peut que lire : il sert aux tableaux de bord.
"""
import os

ROLE_LECTEUR = "lecteur_restitution"

# couche, table, description, propriétaire (rôle du trinôme), sensibilité, conservation, source
CATALOGUE = [
    ("Bronze", "bronze_batch", "Mesures brutes du CSV historique, lignes 0 à 11 269, avec provenance et heure d'ingestion.",
     "Ingestion et lakehouse", "interne, sans donnée personnelle", "durée du projet, reconstructible depuis la source",
     "CSV Kaggle Supergus"),
    ("Bronze", "bronze_stream", "Mesures reçues par Kafka Connect (topic process_events), avec partition et offset Kafka.",
     "Ingestion et lakehouse", "interne, sans donnée personnelle", "durée du projet, reconstructible par rejeu",
     "Kafka Connect source-capteurs"),
    ("Silver", "silver_process_events", "Une observation par event_seq, colonnes typées, drapeaux de démarrage et segment de matière. Contrôlée par Great Expectations.",
     "Ingestion et lakehouse", "interne, sans donnée personnelle", "recalculée à chaque exécution du DAG",
     "bronze_batch + bronze_stream"),
    ("Gold", "gold_kpi_minute", "Indicateurs par minute : cible S1-M4, écart à la consigne, zéros par étape.",
     "Analytics et ML", "interne", "recalculée à chaque exécution du DAG", "silver_process_events"),
    ("Gold", "gold_cube_segments", "Cube Spark SQL (GROUP BY CUBE) segment de matière x consigne définie, avec totaux.",
     "Analytics et ML", "interne", "recalculée à chaque exécution du DAG", "silver_process_events"),
    ("Gold", "gold_features_s1m4", "Variables d'entrée de l'étape 1 et cible S1-M4, découpage chronologique train/test.",
     "Analytics et ML", "interne", "recalculée à chaque exécution du DAG", "silver_process_events"),
    ("Gold", "gold_reconciliation_lambda", "Réconciliation des chemins batch et flux : lignes, bornes event_seq, trous dans la séquence fusionnée.",
     "Analytics et ML", "interne", "recalculée à chaque exécution du DAG", "silver_process_events"),
    ("Service", "model_runs", "Dernière exécution MLflow de chaque modèle : MAE, RMSE, R².",
     "Analytics et ML", "interne", "republiée par l'export", "MLflow s1m4_regression"),
    ("Service", "model_reevaluation", "Décision du dernier rejeu de réévaluation du modèle.",
     "Analytics et ML", "interne", "republiée par l'export", "MLflow s1m4_reevaluation"),
    ("Service", "quality_rules", "Résultat de chaque règle Great Expectations du dernier contrôle Silver.",
     "Ingestion et lakehouse", "interne", "republiée par l'export", "docs/quality/ge_silver_*.json"),
    ("Service", "pipeline_layers", "Nombre de lignes par table du médaillon au moment de l'export.",
     "Orchestration, visualisation et gouvernance", "interne", "republiée par l'export", "lakehouse Delta"),
    ("Service", "stream_metrics", "Offset de fin du topic process_events relevé à intervalle régulier (débit temps réel).",
     "Orchestration, visualisation et gouvernance", "interne", "durée de la démonstration", "monitor_kafka.py"),
    ("Service", "catalogue_donnees", "Ce catalogue.",
     "Orchestration, visualisation et gouvernance", "interne", "republiée par l'export", "src/governance/catalogue.py"),
]

DDL_CATALOGUE = """
DROP TABLE IF EXISTS catalogue_donnees;
CREATE TABLE catalogue_donnees (
    couche text, table_name text, description text, proprietaire text,
    sensibilite text, conservation text, source text, nb_lignes bigint, mis_a_jour timestamp);
"""


def mot_de_passe_lecteur() -> str:
    return os.environ.get("POSTGRES_LECTEUR_PASSWORD") or os.environ["POSTGRES_PASSWORD"]


def appliquer_droits(cur, mot_de_passe: str) -> None:
    """Crée ou met à jour le rôle en lecture seule. Idempotent."""
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE_LECTEUR,))
    action = "ALTER" if cur.fetchone() else "CREATE"
    cur.execute(f"{action} ROLE {ROLE_LECTEUR} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %s",
                (mot_de_passe,))
    cur.execute(f"GRANT CONNECT ON DATABASE {os.environ.get('POSTGRES_DB', 'bigdata')} TO {ROLE_LECTEUR}")
    cur.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE_LECTEUR}")
    cur.execute(f"REVOKE CREATE ON SCHEMA public FROM {ROLE_LECTEUR}")
    cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {ROLE_LECTEUR}")
    # Les tables recréées par l'export ou le moniteur restent lisibles, jamais modifiables.
    cur.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO {ROLE_LECTEUR}")


def publier_catalogue(cur, comptes: dict, maintenant) -> int:
    """Écrit le catalogue et les commentaires des tables présentes dans PostgreSQL."""
    cur.execute(DDL_CATALOGUE)
    lignes = [(*entree, comptes.get(entree[1]), maintenant) for entree in CATALOGUE]
    cur.executemany("INSERT INTO catalogue_donnees VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)", lignes)
    cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    presentes = {nom for (nom,) in cur.fetchall()}
    for couche, table, description, proprietaire, sensibilite, *_ in CATALOGUE:
        if table in presentes:
            cur.execute(f"COMMENT ON TABLE {table} IS %s",
                        (f"[{couche}] {description} Propriétaire : {proprietaire}. Sensibilité : {sensibilite}.",))
    return len(lignes)
