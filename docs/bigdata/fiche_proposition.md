# Fiche de proposition – Projet Processus Décisionnel Big Data

EMSI (École Marocaine des Sciences de l’Ingénieur) · Filière 5AIDO · Encadrante : Pr Fatima Ezzahra MDARBI

**Trinôme :** Ilyass Belayachi (pilotage, ingestion, lakehouse, qualité, analytics et ML) · Hicham Drief (orchestration Airflow et Docker, tests) · Mouad Essalak (visualisation Metabase et Grafana, gouvernance)

## 1. Titre et problème métier
**Plateforme décisionnelle pour un procédé industriel continu.** Sur une ligne de production à deux étapes, l’opérateur ne voit qu’a posteriori les écarts des mesures de sortie à leur consigne et ne sait pas quelles variables amont les accompagnent. La plateforme suit ces écarts minute par minute, en historique et en temps réel.

## 2. Sources de données
| Source | Nature | Volumétrie | Accès |
|---|---|---|---|
| CSV Kaggle « Multi-stage continuous-flow manufacturing process » (lignes 0 à 11 269) | mesures capteurs historiques | 11 270 lignes × 116 colonnes | fichier, chargé en batch |
| Capteurs simulés (lignes 11 270 et suivantes du même run) | flux de mesures JSON, une par seconde | 2 818 événements, débit réglable | **flux Kafka alimenté par Kafka Connect** |

Un run réel de près de 4 heures produit 1,6 million de valeurs ; une usine de plusieurs lignes en produirait des dizaines de millions par jour, ce qui justifie Spark.

## 3. Architecture : Lambda
Deux besoins distincts : un historique complet pour les indicateurs et le modèle, et une visibilité en quelques secondes sur les nouvelles mesures. Lambda garde l’historique rechargeable depuis le fichier, sans rétention longue dans Kafka. Les deux chemins traversent Bronze, Silver et Gold (Delta Lake) avec une seule logique Silver, et Gold publie leur réconciliation.

## 4. Questions et indicateurs
- **Analytique :** écart de S1-M4 à la consigne par minute et par segment de matière, mesures nulles par étape (cube Spark SQL).
- **Prédictive :** régression de S1-M4 à partir des 41 variables amont de l’étape 1 (Spark MLlib), évaluée en MAE, RMSE, R² face à des références.
- **Temps réel :** débit du topic Kafka, lignes par couche, contrôles qualité (Grafana).

## 5. Données personnelles et RGPD
Les mesures ne contiennent aucune donnée personnelle. Seuls les échanges avec l’agent opérateur peuvent en contenir (texte libre, nom de l’opérateur qui valide). Mesures : LLM local, rôle PostgreSQL en lecture seule pour la restitution, effacement par session, journal conservé 30 jours, pseudonymisation des opérateurs.

## 6. Stack
Docker Compose · Kafka 4.3.1 + Kafka Connect · Spark 3.5 (Structured Streaming, SQL, MLlib) · Delta Lake 3.3 · Great Expectations · Airflow 3.1 · MLflow · PostgreSQL 16 · Metabase · Grafana.
