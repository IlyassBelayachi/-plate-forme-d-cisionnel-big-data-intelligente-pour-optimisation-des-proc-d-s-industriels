# Remet le chemin flux à zéro avant une démonstration :  .\reinitialiser_flux.ps1
# Efface : le topic Kafka process_events, les offsets de Kafka Connect, data\flux\evenements.jsonl,
# la table lakehouse\bronze_stream, son checkpoint Spark et les relevés stream_metrics (Grafana).
# Ne touche pas : le CSV, bronze_batch, Silver, Gold, MLflow, les autres tables PostgreSQL.
# Ensuite : simuler_capteurs.py renvoie les mesures, puis le DAG reconstruit Bronze flux et la suite.
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

function Verifier($message) {
    if ($LASTEXITCODE -ne 0) { throw $message }
}

Write-Host "1/6 Arrêt de Kafka Connect..."
docker compose stop kafka-connect
Verifier "Impossible d'arrêter kafka-connect."

Write-Host "2/6 Suppression des offsets de Kafka Connect..."
docker compose run --rm --no-deps --entrypoint rm kafka-connect -f /var/lib/kafka/data/connect.offsets
Verifier "Impossible d'effacer les offsets de Kafka Connect."

Write-Host "3/6 Suppression puis recréation du topic process_events..."
docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9093 --delete --if-exists --topic process_events 2>&1 | Out-Null
# La suppression est asynchrone : on recrée le topic dès que Kafka l'accepte.
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 2
    docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9093 --create --topic process_events --partitions 1 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) { break }
}
Verifier "Impossible de recréer le topic process_events."

Write-Host "4/6 Suppression du fichier des mesures, de bronze_stream et de son checkpoint..."
foreach ($chemin in @("data\flux\evenements.jsonl", "lakehouse\bronze_stream", "lakehouse\_checkpoints\bronze_stream")) {
    if (Test-Path $chemin) { Remove-Item -Recurse -Force $chemin }
}

Write-Host "5/6 Remise à zéro des relevés de débit (stream_metrics)..."
docker compose exec -T postgres psql -q -U bigdata -d bigdata -c 'DO $$ BEGIN IF to_regclass(''stream_metrics'') IS NOT NULL THEN TRUNCATE stream_metrics; END IF; END $$;'
Verifier "Impossible de vider stream_metrics."

Write-Host "6/6 Redémarrage de Kafka Connect..."
docker compose start kafka-connect
Verifier "Impossible de redémarrer kafka-connect."
for ($i = 0; $i -lt 30; $i++) {
    try {
        $etat = Invoke-RestMethod -Uri "http://localhost:8083/connectors/source-capteurs/status" -TimeoutSec 3
        if ($etat.connector.state -eq "RUNNING") { break }
    } catch { }
    Start-Sleep -Seconds 2
}
if ($etat.connector.state -ne "RUNNING") { throw "Le connecteur source-capteurs n'est pas RUNNING. Voir : docker compose logs kafka-connect" }

$fin = docker compose exec -T kafka /opt/kafka/bin/kafka-run-class.sh org.apache.kafka.tools.GetOffsetShell --bootstrap-server kafka:9093 --topic process_events 2>$null
Write-Host ""
Write-Host "Flux remis à zéro. Topic : $fin (0 attendu). Connecteur : RUNNING."
Write-Host "Envoi lent pour Grafana :  docker compose exec spark python src/generator/simuler_capteurs.py --rate 20 --max 600"
