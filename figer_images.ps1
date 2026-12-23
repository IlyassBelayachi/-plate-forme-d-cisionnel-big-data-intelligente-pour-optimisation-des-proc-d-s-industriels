# Remplace metabase:latest et grafana:latest par l'empreinte exacte des images qui tournent DÉJÀ.
# Même image qu'aujourd'hui : aucune migration ni retour en arrière des volumes Metabase et Grafana.
# Usage, depuis la racine du dépôt, conteneurs démarrés :  .\figer_images.ps1
# Compatible Windows PowerShell 5.1 : aucun guillemet dans les formats docker, erreurs testées par code retour.
$racine = $PSScriptRoot
$compose = Join-Path $racine "docker-compose.yml"
$texte = [IO.File]::ReadAllText($compose, [Text.Encoding]::UTF8)
$modifie = $false

foreach ($service in @("metabase", "grafana")) {
    $image = "$service/$service"
    $ligne = "image: ${image}:latest"
    if (-not $texte.Contains($ligne)) { Write-Host "$service : déjà figé ou absent, rien à faire."; continue }

    # Image du conteneur en cours d'exécution (pas seulement le tag latest local).
    $conteneur = (docker compose ps -q $service | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $conteneur) {
        Write-Host "ERREUR : le service $service ne tourne pas. Lancer d'abord docker compose up -d." -ForegroundColor Red
        exit 1
    }
    $idImage = (docker inspect --format "{{.Image}}" $conteneur | Out-String).Trim()
    $empreintes = (docker image inspect --format "{{json .RepoDigests}}" $idImage | Out-String) | ConvertFrom-Json
    $empreinte = @($empreintes | Where-Object { $_ -like "$image@*" })[0]
    if (-not $empreinte) {
        Write-Host "ERREUR : aucune empreinte trouvée pour $image (image non téléchargée depuis Docker Hub ?)." -ForegroundColor Red
        exit 1
    }

    $etiquettes = (docker image inspect --format "{{json .Config.Labels}}" $idImage | Out-String) | ConvertFrom-Json
    $version = $null
    if ($etiquettes) { $version = $etiquettes."org.opencontainers.image.version" }
    $commentaire = if ($version) { "  # version $version" } else { "" }

    $texte = $texte.Replace($ligne, "image: $empreinte$commentaire")
    $modifie = $true
    Write-Host "$service -> $empreinte$commentaire"
}

if ($modifie) {
    [IO.File]::WriteAllText($compose, $texte, (New-Object Text.UTF8Encoding $false))
    Write-Host "docker-compose.yml mis à jour."
}
Write-Host "Vérification :"
Select-String -Path $compose -Pattern "image: (metabase|grafana)/"
