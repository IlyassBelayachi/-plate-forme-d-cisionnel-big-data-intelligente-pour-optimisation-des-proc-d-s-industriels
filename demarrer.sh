#!/usr/bin/env sh
# Équivalent Linux/macOS de demarrer.ps1 :  ./demarrer.sh   (ou GPU=1 ./demarrer.sh)
set -eu
cd "$(dirname "$0")"
CSV=data/raw/continuous_factory_process.csv
[ -f "$CSV" ] || { echo "Fichier manquant : $CSV (jeu Kaggle Supergus)"; exit 1; }
if [ ! -f .env ]; then
  printf 'POSTGRES_PASSWORD=%s\nGRAFANA_PASSWORD=%s\n' "$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')" "$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')" > .env
fi
grep -q '^POSTGRES_LECTEUR_PASSWORD=' .env || printf 'POSTGRES_LECTEUR_PASSWORD=%s\n' "$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')" >> .env
F="-f docker-compose.yml"
[ "${GPU:-0}" = "1" ] && F="$F -f docker-compose.gpu.yml"
docker compose $F build spark
docker compose $F up -d
[ "$(docker wait ollama-init)" = "0" ] || { docker compose logs ollama-init; exit 1; }
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9093 --create --if-not-exists --topic process_events --partitions 1
docker compose exec spark python src/generator/simuler_capteurs.py --rate 500 --attendre
i=0; until docker compose exec airflow airflow dags list >/dev/null 2>&1 || [ $i -ge 30 ]; do i=$((i+1)); sleep 10; done
docker compose exec airflow airflow dags unpause pipeline_process_industriel
docker compose exec airflow airflow dags trigger pipeline_process_industriel
echo "Plateforme lancée : Airflow http://localhost:8080, MLflow :5000, Metabase :3000, Grafana :3001, Kafka Connect :8083"
