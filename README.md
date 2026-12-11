# Plateforme décisionnelle Big Data et agent d’optimisation de procédé

Le pipeline Lambda réunit un chargement CSV historique et un rejeu Kafka. Spark écrit les couches Bronze, Silver et Gold dans Delta Lake. Great Expectations vérifie Silver. Airflow orchestre les traitements, MLflow journalise les modèles et PostgreSQL sert Metabase, Grafana et l’agent du Projet 37.

```mermaid
flowchart LR
  CSV --> Batch --> Bronze
  CSV --> Rejeu --> Kafka --> Bronze
  Bronze --> Silver --> Gold
  Silver --> Qualité
  Gold --> MLlib --> MLflow
  Gold --> PostgreSQL
  MLflow --> PostgreSQL
  PostgreSQL --> Metabase
  PostgreSQL --> Grafana
  PostgreSQL --> Agent
  Agent --> LLM
  Agent --> Mémoire
```

## Reproduire le pipeline

Prérequis : Docker Desktop avec WSL2 et PowerShell. Télécharger le [jeu historique de Supergus](https://www.kaggle.com/datasets/supergus/multistage-continuousflow-manufacturing-process) et placer `continuous_factory_process.csv` dans `data/raw/`. Le CSV est conservé localement. Les lignes 0 à 11 269 alimentent le batch, les suivantes sont rejouées dans Kafka avec `source=simulated_replay`.

```powershell
if (-not (Test-Path .env)) {
    $postgresSecret = [Guid]::NewGuid().ToString('N')
    $grafanaSecret = [Guid]::NewGuid().ToString('N')
    @("POSTGRES_PASSWORD=$postgresSecret", "GRAFANA_PASSWORD=$grafanaSecret") |
        Set-Content -Encoding ascii .env
}
docker compose build spark
docker compose up -d
docker compose ps
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9093 --create --if-not-exists --topic process_events --partitions 1
docker compose exec spark python src/generator/replay_to_kafka.py --rate 500
```

Déclencher `pipeline_process_industriel` depuis [Airflow](http://localhost:8080). Le mot de passe de l’utilisateur `admin` est disponible dans le conteneur avec `docker compose exec airflow cat /opt/airflow/simple_auth_manager_passwords.json.generated`. Vérifier le succès des sept tâches. Sur l’historique fourni, les résultats vérifiés sont 11 270 lignes Bronze batch, 2 818 lignes Bronze flux, 14 088 lignes Silver, 14 contrôles réussis et 236 lignes dans `gold_kpi_minute`.

- [Metabase et Grafana](docs/tableaux-de-bord.md) pour reconstruire les vues à partir de PostgreSQL.
- [Validation des requêtes et du débit Kafka](docs/validation_restitution.json).
- [Gouvernance des données](docs/GOUVERNANCE.md) pour les sources, les accès et le catalogue.
- [Résultat du test de bout en bout](docs/ml/validation_projet37_gold.json) et [dernier exemple de réponse opérateur](docs/ml/validation_assistant_reevaluation.json).
- [MLflow](http://localhost:5000) pour les expériences `s1m4_regression` et `s1m4_reevaluation`.

Arrêter les services avec `docker compose stop` pour conserver les données Kafka du conteneur. Si Kafka est recréé, reconstruire ensemble la couche Bronze flux et son checkpoint avant de rejouer la source.

## Démontrer l’agent Projet 37

Sur le poste Windows, démarrer Ollama et installer le modèle local avec `ollama pull qwen3:4b`. Depuis le conteneur Spark, l’agent contacte par défaut `http://host.docker.internal:11434/v1`. Une API compatible Chat Completions acceptant les appels d’outils peut être sélectionnée via `AGENT_LLM_URL`, `AGENT_LLM_MODEL` et, si nécessaire, `AGENT_LLM_KEY`, passés au processus de l’agent.

```powershell
docker compose exec spark python src/serving/agent_procede.py --session soutenance --question "Explique la dérive du 6 mars 2019 à 14 h 03."
docker compose exec spark python src/serving/agent_procede.py --session soutenance --question "Compare les réglages pour cette minute et donne la dernière décision MLflow."
```

Le LLM choisit parmi trois outils en lecture seule et reçoit leurs résultats. L’agent affiche ensuite les mesures historiques, les résultats simulés et le verdict MLflow directement à partir des sorties d’outils. La mémoire SQLite réinjecte les six derniers échanges de la session. Une nouvelle valeur de `--session` ouvre une conversation distincte. Le simulateur compare une commande normalisée à cinq niveaux bornés. Ses coefficients servent à la démonstration.

[Trace initiale de validation des appels d’outils, avant le formatage contrôlé des réponses](docs/ml/validation_agent_llm.json).
