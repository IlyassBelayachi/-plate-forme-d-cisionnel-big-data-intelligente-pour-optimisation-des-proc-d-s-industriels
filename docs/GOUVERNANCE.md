# Gouvernance des données

La source est le CSV historique [Multi-stage continuous-flow manufacturing process](https://www.kaggle.com/datasets/supergus/multistage-continuousflow-manufacturing-process). Elle contient des horodatages et des mesures de procédé. Le flux Kafka rejoue les dernières lignes de ce même fichier. Le fichier original est conservé hors Git, avec les conditions de diffusion indiquées sur la fiche de la source.

## Catalogue

Le catalogue est publié dans PostgreSQL à chaque export : table `catalogue_donnees` (couche, description, propriétaire, sensibilité, durée de conservation, source, nombre de lignes, date de mise à jour) et commentaire SQL sur chaque table (`\d+ gold_kpi_minute` sous psql). Metabase l’affiche dans la carte **Catalogue des données**. La source unique est [`src/governance/catalogue.py`](../src/governance/catalogue.py) ; un test vérifie que chaque table exportée y est décrite.

- **Bronze batch et flux** conservent les mesures brutes, l’identifiant `event_seq`, la provenance et l’heure d’ingestion. Le flux ajoute la partition et l’offset Kafka. La rétention locale suit la durée de la démonstration, puis les couches peuvent être reconstruites depuis la source.
- **Silver** conserve une observation par `event_seq`, des colonnes typées, les indicateurs de démarrage et de qualité et le segment de matière. Un même horodatage peut désigner plusieurs observations. Le rapport Great Expectations est conservé dans `docs/quality/`.
- **Gold** contient les KPI par minute, le cube par segment et la table de variables de la cible S1-M4. Les sorties sont recalculées à partir de Silver. Le jeu ML conserve un découpage chronologique par `event_seq`.
- **PostgreSQL** expose `gold_kpi_minute`, `gold_cube_segments`, `quality_rules`, `pipeline_layers`, `model_runs` et `model_reevaluation`. Ces tables sont republiées par l’export. `stream_metrics` contient l’horodatage, le topic et l’offset de fin du broker par relevé. Une hausse de cet offset indique de nouvelles écritures.
- **MLflow** conserve les paramètres, les métriques et les décisions de réévaluation par identifiant d’exécution. Le rejeu de validation est identifié par le mode `rejeu_historique`.
- **Mémoire de l’agent** conserve localement les échanges et résultats d’outils, par session. Le contexte fourni au LLM est limité aux six derniers tours. La suppression du fichier SQLite local met fin à la conservation une fois l’agent arrêté.

## Lignage

CSV Kaggle → `bronze_batch` (lignes 0 à 11 269) ; CSV → simulateur de capteurs → Kafka Connect `source-capteurs` → topic `process_events` → `bronze_stream` (lignes 11 270 et suivantes). Les deux Bronze → `silver_process_events` (une ligne par `event_seq`) → tables Gold → PostgreSQL. La table `gold_reconciliation_lambda` prouve la fusion : nombre de lignes par chemin, bornes `event_seq` et nombre de trous dans la séquence fusionnée (0 attendu).

## Sécurité et accès

| Compte | Droits | Utilisé par |
|---|---|---|
| `bigdata` | propriétaire de la base | export Gold, moniteur Kafka, Airflow |
| `lecteur_restitution` | `SELECT` seulement, aucune création ni modification | Grafana, Metabase |
| `admin` Grafana, compte Metabase | administration des tableaux | équipe |

Le rôle `lecteur_restitution` est créé ou mis à jour par l’export et par le moniteur Kafka. Les droits par défaut du schéma lui donnent la lecture des tables recréées ensuite. Les mots de passe sont générés aléatoirement par `demarrer.ps1` dans `.env`, ignoré par Git (`POSTGRES_PASSWORD`, `POSTGRES_LECTEUR_PASSWORD`, `GRAFANA_PASSWORD`). L’inscription libre est désactivée dans Grafana. Les requêtes de l’agent passent par des transactions PostgreSQL en lecture seule. Pour un déploiement partagé, il resterait à chiffrer les connexions (TLS), à ne plus publier les ports sur l’hôte et à stocker les secrets dans un coffre.

## RGPD

**Mesures du procédé :** les 116 colonnes décrivent des machines, des températures et des mesures de sortie. Aucune ne désigne une personne, le traitement principal est donc hors RGPD.

**Seules données potentiellement personnelles :** le texte libre des questions posées à l’agent et le nom de l’opérateur qui valide une recommandation.

| Traitement | Finalité | Données | Base légale | Conservation |
|---|---|---|---|---|
| Mémoire de l’agent (`data/agent/memoire.sqlite3`) | contexte de conversation | questions, réponses, résultats d’outils | intérêt légitime (aide à la conduite) | jusqu’à effacement de la session |
| Journal (`data/agent/journal.jsonl`) | traçabilité des actions | questions, appels d’outils, refus, décisions | obligation de traçabilité interne | 30 jours |
| Recommandations validées | décision humaine | nom de l’opérateur, commentaire | intérêt légitime | nom pseudonymisé après 30 jours |

Mesures appliquées :

- **Minimisation :** aucune donnée personnelle dans le lakehouse ni dans PostgreSQL. Le LLM tourne en local (Ollama), les questions ne quittent pas le poste.
- **Droit à l’effacement :** `docker compose exec spark python src/governance/purge_rgpd.py --session <id>` supprime la mémoire, les recommandations et les lignes de journal de la session.
- **Limitation de conservation :** `purge_rgpd.py --jours 30` supprime les lignes de journal plus anciennes et remplace le nom des opérateurs des décisions plus anciennes par un pseudonyme (empreinte SHA-256 tronquée). `--simulation` affiche le bilan sans rien modifier.
- **Consigne d’usage :** dans la démonstration, utiliser des identifiants de session de test et des questions sur les mesures uniquement.
