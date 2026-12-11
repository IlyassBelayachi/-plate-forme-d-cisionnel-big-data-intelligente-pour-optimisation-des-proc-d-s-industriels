# Gouvernance des données

La source est le CSV historique [Multi-stage continuous-flow manufacturing process](https://www.kaggle.com/datasets/supergus/multistage-continuousflow-manufacturing-process). Elle contient des horodatages et des mesures de procédé. Le flux Kafka rejoue les dernières lignes de ce même fichier. Le fichier original est conservé hors Git, avec les conditions de diffusion indiquées sur la fiche de la source.

## Catalogue

- **Bronze batch et flux** conservent les mesures brutes, l’identifiant `event_seq`, la provenance et l’heure d’ingestion. Le flux ajoute la partition et l’offset Kafka. La rétention locale suit la durée de la démonstration, puis les couches peuvent être reconstruites depuis la source.
- **Silver** conserve une observation par `event_seq`, des colonnes typées, les indicateurs de démarrage et de qualité et le segment de matière. Un même horodatage peut désigner plusieurs observations. Le rapport Great Expectations est conservé dans `docs/quality/`.
- **Gold** contient les KPI par minute, le cube par segment et la table de variables de la cible S1-M4. Les sorties sont recalculées à partir de Silver. Le jeu ML conserve un découpage chronologique par `event_seq`.
- **PostgreSQL** expose `gold_kpi_minute`, `gold_cube_segments`, `quality_rules`, `pipeline_layers`, `model_runs` et `model_reevaluation`. Ces tables sont republiées par l’export. `stream_metrics` contient l’horodatage, le topic et l’offset de fin du broker par relevé. Une hausse de cet offset indique de nouvelles écritures.
- **MLflow** conserve les paramètres, les métriques et les décisions de réévaluation par identifiant d’exécution. Le rejeu de validation est identifié par le mode `rejeu_historique`.
- **Mémoire de l’agent** conserve localement les échanges et résultats d’outils, par session. Le contexte fourni au LLM est limité aux six derniers tours. La suppression du fichier SQLite local met fin à la conservation une fois l’agent arrêté.

## Accès et données personnelles

Les identifiants locaux sont dans `.env`, ignoré par Git. Garder Docker et ses interfaces sur un poste de démonstration de confiance. Les requêtes de l’agent utilisent des transactions PostgreSQL en lecture seule. Pour un déploiement partagé, attribuer des comptes de lecture dédiés à l’agent et aux tableaux de bord, réserver l’écriture à l’export et limiter l’accès réseau.

Les colonnes inspectées décrivent le procédé et ne contiennent pas d’identifiant de personne. Les questions saisies dans l’agent peuvent, elles, contenir du texte personnel. Dans cette démo utilisez uniquement des questions sur les mesures et des identifiants de session de test. Le modèle local Ollama est le choix par défaut pour ces échanges.
