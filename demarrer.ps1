# Lance toute la plateforme et l'agent Projet 37 en une commande :  .\demarrer.ps1
# Option GPU NVIDIA pour Ollama :  .\demarrer.ps1 -Gpu
param([switch]$Gpu)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

docker info *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker Desktop n'est pas démarré." }

$csv = "data\raw\continuous_factory_process.csv"
if (-not (Test-Path $csv)) {
    throw "Fichier manquant : $csv. Le télécharger depuis https://www.kaggle.com/datasets/supergus/multistage-continuousflow-manufacturing-process"
}

if (-not (Test-Path .env)) {
    @("POSTGRES_PASSWORD=$([Guid]::NewGuid().ToString('N'))",
      "GRAFANA_PASSWORD=$([Guid]::NewGuid().ToString('N'))") | Set-Content -Encoding ascii .env
    Write-Host ".env créé avec des mots de passe aléatoires."
}
if (-not (Select-String -Path .env -Pattern "^POSTGRES_LECTEUR_PASSWORD=" -Quiet)) {
    Add-Content -Encoding ascii .env "POSTGRES_LECTEUR_PASSWORD=$([Guid]::NewGuid().ToString('N'))"
    Write-Host "Mot de passe du rôle lecteur_restitution ajouté à .env."
}

$fichiers = @("-f", "docker-compose.yml")
if ($Gpu) { $fichiers += @("-f", "docker-compose.gpu.yml") }

Write-Host "1/5 Construction de l'image Spark..."
docker compose @fichiers build spark
Write-Host "2/5 Démarrage des services..."
docker compose @fichiers up -d
if ($LASTEXITCODE -ne 0) { throw "docker compose up a échoué." }

# À partir d'ici, les outils (Airflow, Kafka) écrivent leurs journaux sur stderr :
# sous Windows PowerShell 5.1, avec "Stop", ces lignes arrêteraient le script.
# On contrôle donc le code de sortie de chaque commande.
$ErrorActionPreference = "Continue"

Write-Host "3/5 Téléchargement et configuration du modèle Ollama (long la première fois)..."
$code = docker wait ollama-init
if ($code -ne "0") { docker compose logs ollama-init; throw "ollama-init a échoué." }

Write-Host "4/5 Topic Kafka et flux des capteurs via Kafka Connect..."
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9093 --create --if-not-exists --topic process_events --partitions 1
docker compose exec spark python src/generator/simuler_capteurs.py --rate 500 --attendre
if ($LASTEXITCODE -ne 0) { throw "Kafka Connect n'a pas publié tout le flux. Voir : docker compose logs kafka-connect" }

Write-Host "5/5 Déclenchement du DAG Airflow..."
for ($i = 0; $i -lt 30; $i++) {
    docker compose exec airflow airflow dags list *> $null
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 10
}
if ($LASTEXITCODE -ne 0) { throw "Airflow ne répond pas après 5 minutes. Voir : docker compose logs airflow" }
docker compose exec airflow airflow dags unpause pipeline_process_industriel 2>&1 | Out-Null
docker compose exec airflow airflow dags trigger pipeline_process_industriel 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Le déclenchement du DAG a échoué. Le lancer depuis http://localhost:8080" }

Write-Host ""
Write-Host "Plateforme lancée. Suivre le DAG : http://localhost:8080 (sept tâches vertes)."
Write-Host "MLflow http://localhost:5000 | Metabase http://localhost:3000 | Grafana http://localhost:3001 | Kafka Connect http://localhost:8083/connectors"
Write-Host "Console de l'agent : http://localhost:8501 (une fois le DAG terminé)"
Write-Host "Agent en ligne de commande :"
Write-Host '  docker compose exec spark python src/serving/agent_procede.py --session demo --question "Explique la dérive du 6 mars 2019 à 14 h 03."'
