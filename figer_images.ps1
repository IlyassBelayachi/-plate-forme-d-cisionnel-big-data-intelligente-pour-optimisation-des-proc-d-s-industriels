# Remplace metabase:latest et grafana:latest par l'empreinte exacte des images DÉJÀ installées.
# Même image qu'aujourd'hui : aucune migration ni retour en arrière des volumes Metabase et Grafana.
# Usage, depuis la racine du dépôt :  .\figer_images.ps1
$ErrorActionPreference = "Stop"
$racine = $PSScriptRoot
$compose = Join-Path $racine "docker-compose.yml"
$texte = [IO.File]::ReadAllText($compose, [Text.Encoding]::UTF8)

foreach ($image in @("metabase/metabase", "grafana/grafana")) {
    $ligne = "image: ${image}:latest"
    if (-not $texte.Contains($ligne)) { Write-Host "$image : déjà figée ou absente, rien à faire."; continue }
    $empreinte = docker image inspect "${image}:latest" --format "{{index .RepoDigests 0}}" 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $empreinte) {
        throw "Image ${image}:latest introuvable sur ce poste. Lancer d'abord docker compose up -d."
    }
    $version = docker image inspect "${image}:latest" --format '{{index .Config.Labels "org.opencontainers.image.version"}}' 2>$null
    $commentaire = if ($version -and $version -ne "<no value>") { "  # version $version" } else { "" }
    $texte = $texte.Replace($ligne, "image: $empreinte$commentaire")
    Write-Host "$image -> $empreinte$commentaire"
}
[IO.File]::WriteAllText($compose, $texte, (New-Object Text.UTF8Encoding $false))
Write-Host "docker-compose.yml mis à jour. Vérifier avec : docker compose config --quiet"
