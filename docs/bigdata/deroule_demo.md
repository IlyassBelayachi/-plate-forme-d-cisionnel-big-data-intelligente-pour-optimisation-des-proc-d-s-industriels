# Déroulé de la démonstration en direct (environ 12 minutes)

Objectif : montrer une mesure qui part d’un capteur simulé, traverse Kafka Connect, Kafka, le lakehouse Delta et Airflow, et arrive dans Grafana puis Metabase.

## Avant la séance (15 minutes avant, sans public)

Dans PowerShell, dans `C:\Bureau\projet-bigdata` :

```powershell
docker compose ps
.\reinitialiser_flux.ps1
```

Tous les services doivent être `Up`, et le script doit finir sur `Topic : process_events:0:0` et `RUNNING`.

Ouvrir à l’avance cinq onglets dans le navigateur :

1. http://localhost:8083/connectors/source-capteurs/status
2. http://localhost:3001 (Grafana, Dashboards > Supervision du procédé, période « Last 15 minutes »)
3. http://localhost:8080 (Airflow, DAG `pipeline_process_industriel`)
4. http://localhost:5000 (MLflow)
5. http://localhost:3000 (Metabase, tableau « Pilotage du procédé industriel »)

Préparer deux fenêtres PowerShell côte à côte, toutes les deux dans `C:\Bureau\projet-bigdata`.

Plan de secours : si une étape casse, montrer la capture correspondante du rapport (Airflow, Metabase, Grafana), puis continuer.

## Étape 1 – Architecture (1 min)

Montrer la slide d’architecture, puis taper dans la fenêtre 1 :

```powershell
docker compose ps
```

À dire : « Toute la plateforme tourne en conteneurs : Kafka, Kafka Connect, Spark, Airflow, MLflow, PostgreSQL, Metabase et Grafana. Tout a été démarré avec une seule commande, `demarrer.ps1`. »

## Étape 2 – Ingestion par Kafka Connect (1 min)

Onglet 1 (port 8083) : le connecteur `source-capteurs` est `RUNNING`.

À dire : « Les capteurs écrivent leurs mesures dans un fichier JSON. Kafka Connect le lit au fil de l’eau et publie chaque ligne dans le topic `process_events`, sans code d’ingestion de notre part. »

## Étape 3 – Flux en direct dans Grafana (2 min)

Fenêtre 1 :

```powershell
docker compose exec spark python src/serving/monitor_kafka.py --intervalle 2 --duree 90
```

Fenêtre 2 :

```powershell
docker compose exec spark python src/generator/simuler_capteurs.py --rate 20 --max 600
```

Onglet Grafana : l’offset monte de 0 à 600 et le débit se stabilise autour de 20 événements par seconde (rafraîchissement toutes les 10 s).

À dire : « Le simulateur rejoue la fin du run à 20 mesures par seconde. Grafana lit le débit dans PostgreSQL avec un compte en lecture seule. C’est la vue temps réel de l’architecture Lambda. »

Quand le simulateur a fini, envoyer le reste du flux (environ 30 s) :

```powershell
docker compose exec spark python src/generator/simuler_capteurs.py --rate 0 --attendre
```

Il doit afficher `Kafka Connect a publié 2818 messages dans process_events.`

## Étape 4 – Lancer le DAG (3 min 30 de calcul)

```powershell
docker compose exec airflow airflow dags trigger pipeline_process_industriel
```

Onglet Airflow : ouvrir l’exécution qui vient de démarrer. Les tâches passent au vert l’une après l’autre.

À dire : « Airflow enchaîne sept tâches : Bronze batch, Bronze flux depuis Kafka, Silver avec les 14 contrôles Great Expectations, Gold avec le cube, entraînement, réévaluation du modèle, puis export vers PostgreSQL. Si un contrôle qualité échoue, la suite s’arrête et aucun tableau de bord n’est publié avec des données non contrôlées. »

**Pendant les 3 min 30 du DAG**, montrer ce qui ne dépend pas de ce run :

1. **MLflow (1 min)**, onglet 4, expérience `s1m4_regression` : comparer les quatre modèles. À dire : « La forêt a la meilleure MAE, 0,21, mais un R² proche de 0. Elle ne bat pas vraiment une constante. Nous le disons et nous ne l’utilisons pas pour régler la ligne. » Ouvrir ensuite `s1m4_reevaluation` : la décision (candidat retenu ou rejeté) et sa raison, selon la règle MAE et RMSE.
2. **Gouvernance (1 min)**, fenêtre 2 : le compte des tableaux de bord ne peut pas écrire.

   ```powershell
   $mdp = ((Get-Content .env) -match "^POSTGRES_LECTEUR_PASSWORD=") -replace "^POSTGRES_LECTEUR_PASSWORD=",""
   docker compose exec -e PGPASSWORD=$mdp postgres psql -h localhost -U lecteur_restitution -d bigdata -c "DELETE FROM gold_kpi_minute"
   ```

   Résultat attendu : `ERROR: permission denied for table gold_kpi_minute`. Puis la purge RGPD, en mode simulation :

   ```powershell
   docker compose exec spark python src/governance/purge_rgpd.py --session demo --simulation
   ```

   À dire : « Moindre privilège pour la restitution, droit à l’effacement et conservation limitée à 30 jours pour le journal de l’agent. Le catalogue des 13 tables est publié dans PostgreSQL à chaque export. »
3. **Retour sur Airflow** : les dernières tâches finissent. Ouvrir le journal de `silver_et_qualite` pour montrer le résultat des contrôles Great Expectations.

## Étape 5 – Metabase (2 min)

Quand les sept tâches sont vertes, recharger l’onglet Metabase (F5).

- **Écart à la consigne par minute** : la dérive autour du 6 mars 2019 à 14 h 03.
- **S1-M4 par segment matière** : le résultat du cube Spark SQL.
- **Réconciliation Lambda** : batch 11 270, flux 2 818, total 14 088, 0 manquant.
- **Catalogue des données** : 13 tables avec leur propriétaire, leur sensibilité et leur durée de conservation.

À dire : « Les mesures envoyées il y a cinq minutes sont maintenant dans le tableau métier. La réconciliation prouve que le flux reprend exactement là où s’arrête l’historique, sans perte ni doublon. »

## Étape 6 – Conclusion (30 s)

À dire : « Le cahier des charges est couvert de bout en bout. La limite principale est le modèle : un seul run de 4 heures, sans réglage qui varie, ne permet pas d’apprendre l’effet des réglages. La plateforme sert donc d’abord à surveiller l’écart à la consigne. »

## Questions probables

- **Pourquoi Lambda et pas Kappa ?** L’historique est un fichier : le recharger prend quelques secondes, alors que le rejouer par Kafka imposerait une longue rétention du topic.
- **Pourquoi 236 minutes et pas 189 + 48 ?** La minute de 14 h 00 contient la fin du batch et le début du flux, elle n’est comptée qu’une fois.
- **Pourquoi la forêt des essais a une MAE de 0,267 ?** Mêmes paramètres, mais l’essai part de Silver et garde les lignes où une entrée manque, alors que le DAG les écarte. Dans les deux cas, le R² reste proche de 0.
- **Que se passe-t-il si Kafka Connect tombe ?** Ses offsets sont dans un volume : au redémarrage, il reprend sans republier. En secours, `replay_to_kafka.py` publie le même flux.
