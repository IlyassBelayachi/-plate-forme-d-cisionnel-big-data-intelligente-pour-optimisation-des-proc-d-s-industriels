#!/usr/bin/env bash
# Remet le chemin flux à zéro avant une démonstration :  ./reinitialiser_flux.sh
# Même effet que reinitialiser_flux.ps1 : topic process_events, offsets de Kafka Connect,
# data/flux/evenements.jsonl, lakehouse/bronze_stream, son checkpoint et stream_metrics.
# Le CSV, bronze_batch, Silver, Gold, MLflow et les autres tables PostgreSQL ne sont pas touchés.
set -euo pipefail
cd "$(dirname "$0")"
topics() { docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9093 "$@"; }

echo "1/6 Arrêt de Kafka Connect..."
docker compose stop kafka-connect
echo "2/6 Suppression des offsets de Kafka Connect..."
docker compose run --rm --no-deps --entrypoint rm kafka-connect -f /var/lib/kafka/data/connect.offsets
echo "3/6 Suppression puis recréation du topic process_events..."
topics --delete --if-exists --topic process_events >/dev/null 2>&1
cree=0
for _ in $(seq 30); do
  sleep 2
  if topics --create --topic process_events --partitions 1 >/dev/null 2>&1; then cree=1; break; fi
done
[ "$cree" = 1 ] || { echo "Impossible de recréer le topic process_events." >&2; exit 1; }
echo "4/6 Suppression du fichier des mesures, de bronze_stream et de son checkpoint..."
rm -rf data/flux/evenements.jsonl lakehouse/bronze_stream lakehouse/_checkpoints/bronze_stream
echo "5/6 Remise à zéro des relevés de débit (stream_metrics)..."
docker compose exec -T postgres psql -q -U bigdata -d bigdata \
  -c "DO \$\$ BEGIN IF to_regclass('stream_metrics') IS NOT NULL THEN TRUNCATE stream_metrics; END IF; END \$\$;"
echo "6/6 Redémarrage de Kafka Connect..."
docker compose start kafka-connect
for _ in $(seq 30); do
  curl -sf http://localhost:8083/connectors/source-capteurs/status | grep -q '"connector":{"state":"RUNNING"' && break
  sleep 2
done
curl -sf http://localhost:8083/connectors/source-capteurs/status | grep -q '"connector":{"state":"RUNNING"' \
  || { echo "Le connecteur source-capteurs n'est pas RUNNING. Voir : docker compose logs kafka-connect" >&2; exit 1; }
echo
echo "Flux remis à zéro. Topic : $(docker compose exec -T kafka /opt/kafka/bin/kafka-run-class.sh org.apache.kafka.tools.GetOffsetShell --bootstrap-server kafka:9093 --topic process_events 2>/dev/null) (0 attendu)."
echo "Envoi lent pour Grafana :  docker compose exec spark python src/generator/simuler_capteurs.py --rate 20 --max 600"
