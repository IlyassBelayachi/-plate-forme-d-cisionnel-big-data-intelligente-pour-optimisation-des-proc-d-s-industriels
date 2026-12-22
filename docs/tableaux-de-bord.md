# Recréer les tableaux de bord

Dans Metabase, ajouter PostgreSQL avec l’hôte `postgres`, le port `5432`, la base `bigdata` et les identifiants du déploiement. La base d’application Metabase et la base métier sont distinctes. Docker Compose provisionne la source de données et le tableau **Supervision du procédé** dans Grafana. Les requêtes ci-dessous servent aussi à recréer les panneaux manuellement.

## Metabase

Le script `docker/metabase/provisionner.py` recrée les huit cartes et les réunit dans **Pilotage du procédé industriel**. Une fois le pipeline et Metabase lancés, renseigner dans l’environnement du terminal `METABASE_ADMIN_EMAIL`, `METABASE_ADMIN_PASSWORD` et `POSTGRES_LECTEUR_PASSWORD` (valeur de `.env`), puis lancer `python docker/metabase/provisionner.py`. Au premier lancement, le script peut initialiser un compte administratif local avec ces identifiants. Les lancements suivants réutilisent les cartes déjà associées à la source métier.

Créer une carte par requête. Utiliser une série temporelle pour les trois premières, des barres par segment pour la quatrième, un tableau pour le modèle, un indicateur pour la qualité, puis un tableau pour la réconciliation Lambda et un pour le catalogue. Metabase se connecte avec le rôle `lecteur_restitution`, qui ne peut que lire. Une source « Procédé industriel » déjà créée avec `bigdata` est conservée : la supprimer dans Metabase avant de relancer le script pour passer au rôle lecteur.

```sql
SELECT minute, cible_moy FROM gold_kpi_minute ORDER BY minute;
SELECT minute, ecart_consigne_moy FROM gold_kpi_minute ORDER BY minute;
SELECT minute, zeros_etape1 FROM gold_kpi_minute ORDER BY minute;
SELECT material_segment, cible_moy, cible_ecart_type
FROM gold_cube_segments WHERE libelle LIKE '%toutes consignes' ORDER BY material_segment;
SELECT run_name, mae, rmse, r2 FROM model_runs ORDER BY mae;
SELECT count(*) FILTER (WHERE reussie) AS reussies, count(*) AS total FROM quality_rules;
SELECT chemin, nb_lignes, event_seq_min, event_seq_max, event_seq_manquants, debut, fin, nb_minutes
FROM gold_reconciliation_lambda ORDER BY CASE chemin WHEN 'batch' THEN 1 WHEN 'flux' THEN 2 ELSE 3 END;
SELECT couche, table_name, description, proprietaire, sensibilite, conservation, nb_lignes
FROM catalogue_donnees ORDER BY couche, table_name;
```

## Grafana

Utiliser le format **Time series** pour les deux premières requêtes. `messages_total` est l’offset de fin du topic et représente une position cumulée dans ce scénario à une partition. Pour le débit, la requête écarte les écarts négatifs lorsqu’un topic a été recréé.

```sql
SELECT ts AS time, messages_total
FROM stream_metrics
WHERE $__timeFilter(ts) AND topic = 'process_events'
ORDER BY ts;

WITH relevés AS (
  SELECT ts, messages_total,
         lag(ts) OVER (ORDER BY ts) AS ts_precedent,
         lag(messages_total) OVER (ORDER BY ts) AS total_precedent
  FROM stream_metrics
  WHERE $__timeFilter(ts) AND topic = 'process_events'
)
SELECT ts AS time,
       (messages_total - total_precedent) / NULLIF(EXTRACT(EPOCH FROM ts - ts_precedent), 0)
           AS evenements_par_seconde
FROM relevés
WHERE messages_total >= total_precedent
ORDER BY ts;

SELECT table_name, nb_lignes FROM pipeline_layers ORDER BY couche, table_name;
SELECT count(*) FILTER (WHERE reussie) AS reussies, count(*) AS total FROM quality_rules;
SELECT chemin, nb_lignes, event_seq_min, event_seq_max, event_seq_manquants, debut, fin, nb_minutes
FROM gold_reconciliation_lambda ORDER BY CASE chemin WHEN 'batch' THEN 1 WHEN 'flux' THEN 2 ELSE 3 END;
SELECT couche, table_name, description, proprietaire, sensibilite, conservation, nb_lignes
FROM catalogue_donnees ORDER BY couche, table_name;
```

Pour la démonstration du débit, `demarrer.ps1` a déjà envoyé tout le flux : il faut d’abord remettre le chemin flux à zéro. `reinitialiser_flux.ps1` (ou `reinitialiser_flux.sh`) vide le topic `process_events`, les offsets de Kafka Connect, `data/flux/evenements.jsonl`, `lakehouse/bronze_stream`, son checkpoint et `stream_metrics`. Le CSV, `bronze_batch`, Silver, Gold et MLflow ne sont pas touchés.

Ensuite, lancer le moniteur depuis une fenêtre et le simulateur de capteurs depuis une autre. Kafka Connect publie les nouvelles lignes au fil de l’eau, environ 20 par seconde dans le panneau de débit de Grafana. Le second appel du simulateur envoie le reste du flux sans pause, puis le DAG reconstruit Bronze flux et les couches suivantes.

```powershell
.\reinitialiser_flux.ps1
docker compose exec spark python src/serving/monitor_kafka.py --intervalle 2 --duree 90
docker compose exec spark python src/generator/simuler_capteurs.py --rate 20 --max 600
docker compose exec spark python src/generator/simuler_capteurs.py --rate 0 --attendre
docker compose exec airflow airflow dags trigger pipeline_process_industriel
```

Pour la démo sur le dashboard historique, sélectionner le 6 mars 2019 à partir de 14 h 01, heure du procédé. Les relevés de débit Kafka utilisent l’heure de la démonstration.
