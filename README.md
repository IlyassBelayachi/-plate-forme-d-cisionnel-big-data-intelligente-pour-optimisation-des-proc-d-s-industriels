# Plateforme décisionnelle Big Data et agent d’optimisation de procédé

Le pipeline Lambda réunit un chargement CSV historique et un rejeu Kafka. Spark écrit les couches Bronze, Silver et Gold dans Delta Lake. Great Expectations vérifie Silver. Airflow orchestre les traitements, MLflow journalise les modèles et PostgreSQL sert Metabase, Grafana et l’agent du Projet 37.

```mermaid
flowchart LR
  CSV --> Batch --> Bronze
  CSV --> Capteurs["Capteurs simulés (JSONL)"] --> Connect["Kafka Connect"] --> Kafka --> Bronze
  Bronze --> Silver --> Gold
  Silver --> Qualité
  Gold --> MLlib --> MLflow
  Gold --> PostgreSQL
  MLflow --> PostgreSQL
  PostgreSQL --> Metabase
  PostgreSQL --> Grafana
  PostgreSQL --> Agent
  Agent --> Ollama["Ollama (conteneur)"]
  Agent --> Mémoire
  Agent --> Journal["Journal + validation"]
  Rapports --> Agent
```

## Lancer tout en une commande

Prérequis : Docker Desktop (WSL2) et le fichier `data/raw/continuous_factory_process.csv` ([jeu Supergus sur Kaggle](https://www.kaggle.com/datasets/supergus/multistage-continuousflow-manufacturing-process)).

```powershell
.\demarrer.ps1          # Windows (ajouter -Gpu pour utiliser une carte NVIDIA)
./demarrer.sh            # Linux ou macOS
```

Le script crée `.env`, construit l’image, démarre les services (dont Ollama), télécharge et configure le modèle de l’agent, rejoue le flux Kafka puis déclenche le DAG Airflow. La première exécution télécharge environ 2,5 Go pour le modèle.

Avant une démonstration du flux en direct, `.\reinitialiser_flux.ps1` (ou `./reinitialiser_flux.sh`) remet à zéro le topic, les offsets de Kafka Connect, `data/flux/evenements.jsonl`, `bronze_stream` et son checkpoint. Les commandes de la démo sont dans [docs/tableaux-de-bord.md](docs/tableaux-de-bord.md).

## Reproduire le pipeline

Prérequis : Docker Desktop avec WSL2 et PowerShell. Télécharger le [jeu historique de Supergus](https://www.kaggle.com/datasets/supergus/multistage-continuousflow-manufacturing-process) et placer `continuous_factory_process.csv` dans `data/raw/`. Le CSV est conservé localement. Les lignes 0 à 11 269 alimentent le batch, les suivantes simulent les capteurs : `simuler_capteurs.py` les ajoute une par une dans `data/flux/evenements.jsonl` avec `source=simulated_replay`, et le connecteur Kafka Connect `source-capteurs` (FileStreamSource, service `kafka-connect`) les publie dans le topic `process_events`.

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
docker compose exec spark python src/generator/simuler_capteurs.py --rate 500 --attendre
```

Vérifier le connecteur : `curl http://localhost:8083/connectors/source-capteurs/status` doit montrer le connecteur et sa tâche à l’état `RUNNING`. Ses offsets sont conservés dans le volume `kafka-connect-offsets`, donc un redémarrage ne republie pas les lignes déjà envoyées. Relancer le simulateur reprend après le dernier `event_seq` écrit. En secours, `src/generator/replay_to_kafka.py` publie directement dans Kafka sans passer par Connect.

Déclencher `pipeline_process_industriel` depuis [Airflow](http://localhost:8080). Le mot de passe de l’utilisateur `admin` est disponible dans le conteneur avec `docker compose exec airflow cat /opt/airflow/simple_auth_manager_passwords.json.generated`. Vérifier le succès des sept tâches. Sur l’historique fourni, les résultats vérifiés sont 11 270 lignes Bronze batch, 2 818 lignes Bronze flux, 14 088 lignes Silver, 14 contrôles réussis et 236 lignes dans `gold_kpi_minute`.

- [Metabase et Grafana](docs/tableaux-de-bord.md) pour reconstruire les vues à partir de PostgreSQL.
- [Validation des requêtes et du débit Kafka](docs/validation_restitution.json).
- [Gouvernance des données](docs/GOUVERNANCE.md) : catalogue publié dans PostgreSQL, rôle `lecteur_restitution` en lecture seule (Grafana, Metabase), registre RGPD et purge (`src/governance/purge_rgpd.py`).
- [Fiche de proposition](docs/bigdata/fiche_proposition.md) et [fiche de contribution](docs/bigdata/fiche_contribution.md) du projet Big Data.
- [Déroulé de la démonstration en direct](docs/bigdata/deroule_demo.md) : commandes et texte, étape par étape.
- [Résultat du test de bout en bout](docs/ml/validation_projet37_gold.json) et [dernier exemple de réponse opérateur](docs/ml/validation_assistant_reevaluation.json).
- [MLflow](http://localhost:5000) pour les expériences `s1m4_regression` et `s1m4_reevaluation`.

Arrêter les services avec `docker compose stop` pour conserver les données Kafka du conteneur. Si Kafka est recréé, reconstruire ensemble la couche Bronze flux et son checkpoint avant de rejouer la source.

## Agent Projet 37

L’agent répond à un opérateur sur l’état du procédé. Le LLM tourne dans le conteneur `ollama`. Le service `ollama-init` télécharge `qwen3:4b` puis crée le modèle `agent-procede` à partir de [`docker/ollama/Modelfile.base`](docker/ollama/Modelfile.base) et du [contexte métier](docker/ollama/contexte_procede.md) tiré de nos mesures.

**Console opérateur :** [http://localhost:8501](http://localhost:8501). Elle montre l’écart à la consigne minute par minute (un clic sur une minute la fait examiner), la conversation avec l’agent, les propositions à accepter ou refuser, et le journal des actions.

En ligne de commande :

```powershell
docker compose exec spark python src/serving/agent_procede.py --session demo --question "Explique la dérive du 6 mars 2019 à 14 h 03."
docker compose exec spark python src/serving/agent_procede.py --session demo --question "Compare les réglages pour cette minute."
docker compose exec spark python src/serving/agent_procede.py --lister
docker compose exec spark python src/serving/agent_procede.py --valider 1 --decision refuser --operateur "Nom" --commentaire "gain simulé seulement"
```

- **Outils, en lecture seule :** `consulter_etat` et `comparer_reglages` (Gold dans PostgreSQL), `consulter_reevaluation` (verdict MLflow exporté), `rechercher_documentation` (recherche BM25 dans les rapports de modèle, de qualité, de calibration et de limites).
- **Ancrage sur nos données :** les chiffres affichés sont construits à partir des sorties d’outils, pas du texte libre du LLM. La mémoire SQLite réinjecte les six derniers échanges de la session.
- **Garde-fous :** refus des demandes d’écriture, de modification de consigne ou de contournement des instructions ([`garde_fous.py`](src/serving/garde_fous.py)). Chaque question, appel d’outil, refus et validation est journalisé dans `data/agent/journal.jsonl`. Une recommandation n’est jamais appliquée : elle est enregistrée « en attente » jusqu’à la décision d’un opérateur.
- **Scénarios dégradés :** si le LLM ne répond pas, l’agent bascule sur des règles et appelle directement les outils. Si PostgreSQL ne répond pas, il le dit dans sa réponse au lieu de s’arrêter.
- **Écart persistant :** en plus de la dérive (3 minutes au-delà du seuil), une minute sous le seuil est signalée si la moyenne de ses 10 dernières minutes dépasse un second seuil calibré sur l’entraînement. Les deux seuils sont dans [`calibration_derive_s1m4.json`](docs/ml/calibration_derive_s1m4.json), régénéré par `python src/serving/calibrer_derive.py data/raw/continuous_factory_process.csv --sortie docs/ml/calibration_derive_s1m4.json`.
- **Typage :** les modules de l’agent sont annotés et vérifiés par `python -m mypy` (configuration `mypy.ini`, exécuté en CI).

## Amélioration du modèle

```powershell
docker compose exec spark python src/ml/ameliorer_modele.py
```

Trois expériences sur Silver, toutes en découpage chronologique : S1-M4 depuis l’amont avec moyennes glissantes et retards (GBT réglé sur la fin de l’entraînement), prévision de S1-M4 à 60 s comparée à la persistance, et balayage des 15 mesures de l’étape 1 pour trouver les plus prédictibles. Résultats dans `docs/ml/amelioration_modele.md` et l’expérience MLflow `s1m4_amelioration`. Compter 15 à 30 minutes (`--rapide` pour un seul jeu de paramètres).

## Tests et évaluation

```powershell
docker compose exec spark python -m pytest --cov=src                 # tests unitaires et d’intégration Spark
docker compose exec spark python src/serving/evaluer_agent.py        # mesure de l’agent sur le jeu de test (LLM requis)
docker compose exec spark python src/serving/evaluer_agent.py --mode regles
```

La CI GitHub Actions exécute les tests à chaque pull request et valide `docker-compose.yml`. Le jeu de test de l’agent compte 34 questions ([`tests/agent/jeu_de_test.jsonl`](tests/agent/jeu_de_test.jsonl)) : état, réglages, MLflow, documentation, minute manquante, hors période, injections et dialogue sur deux tours. Le résultat est écrit dans `docs/ml/evaluation_agent.json`.

## Limites

Voir [docs/LIMITES.md](docs/LIMITES.md). En résumé, le modèle (R² -0,003) ne justifie aucun réglage réel, le simulateur est pédagogique et le flux est rejoué.

## Suivi et compte rendu

- [Fiches de suivi](docs/suivi/) (une par semaine).
- [Squelette du compte rendu](docs/compte_rendu/compte_rendu_projet37.md).
- [Scripts de diagnostic](diagnostics/) utilisés pour explorer le jeu de données.
