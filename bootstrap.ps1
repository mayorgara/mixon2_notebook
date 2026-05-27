$ErrorActionPreference = "Stop"

$root = "F:\mixon2_notebook"
$configDir = Join-Path $root "config"

$settingsExample = Join-Path $configDir "settings.example.json"
$settingsReal = Join-Path $configDir "settings.json"

$manifestExample = Join-Path $configDir "clips_manifest.example.csv"
$manifestReal = Join-Path $configDir "clips_manifest.csv"

if (!(Test-Path $settingsReal)) {
    Copy-Item $settingsExample $settingsReal
    Write-Host "Creado: $settingsReal"
} else {
    Write-Host "Ya existe: $settingsReal"
}

if (!(Test-Path $manifestReal)) {
    Copy-Item $manifestExample $manifestReal
    Write-Host "Creado: $manifestReal"
} else {
    Write-Host "Ya existe: $manifestReal"
}

Write-Host "Listo. Edita settings.json y clips_manifest.csv antes de correr el pipeline."

