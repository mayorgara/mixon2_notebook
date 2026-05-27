param(
  [string]$MasterVideo = '',
  [string]$MasterName = '',
  [string]$Refs = '',
  [string]$AnalysisDir = '',
  [string]$Manifest = 'F:\mixon2_notebook\config\clips_manifest.csv',
  [string]$Prefix = 'gp_auto',
  [int]$BeforeSec = 12,
  [int]$AfterSec = 180,
  [int]$Fps = 60,
  [string]$SettingsPath = 'F:\mixon2_notebook\config\settings.json',
  [string]$Program = 'giro_perfecto',
  [ValidateSet('active','manifest')] [string]$SequenceMode = 'active',
  [string]$OnlyClip = '',
  [string]$PythonExe = 'python',
  [switch]$NoQueue,
  [switch]$StartExecutor,
  [switch]$RunFase1,
  [switch]$RunFase2,
  [switch]$RunFase3,
  [switch]$RunFase5,
  [string]$Fase5Script = 'F:\mixon2_notebook\AUTOMATIZACION\fase 5\subtitular_7.py',
  [string]$Fase5Mp3Dir = ''
)

$ErrorActionPreference = 'Stop'
$root = 'F:\mixon2_notebook'
Set-Location $root

function Write-Step($msg) {
  $ts = Get-Date -Format 'HH:mm:ss'
  Write-Host "[$ts] $msg" -ForegroundColor Cyan
}

function Assert-Path([string]$PathValue, [string]$Label) {
  if (-not (Test-Path $PathValue)) {
    throw "$Label no existe: $PathValue"
  }
}

function Require-Value([string]$Value, [string]$Label) {
  if ([string]::IsNullOrWhiteSpace($Value)) {
    throw "$Label es obligatorio para esta fase."
  }
}

function Update-SettingsAnalysisDir([string]$settingsPath, [string]$analysisDir) {
  Write-Step "Actualizando settings.json (analysis_dir)"
  Assert-Path $settingsPath 'settings.json'
  $settings = Get-Content -Raw -Encoding UTF8 $settingsPath | ConvertFrom-Json
  $settings.analysis_dir = ($analysisDir -replace '\\','/')
  $settings | ConvertTo-Json -Depth 10 | Set-Content -Encoding UTF8 $settingsPath
}

function Resolve-PromptTemplateByProgram([string]$program) {
  $p = ''
  if ($null -ne $program) {
    $p = $program.Trim().ToLower()
  }
  switch ($p) {
    'giro_perfecto' { return 'F:/mixon2_notebook/templates/claude_prompt_legacy.md' }
    'hoy_hay_que_ganar' { return 'F:/mixon2_notebook/templates/claude_prompt_hoy_hay_que_ganar.md' }
    default { throw "Programa no soportado: $program. Usá giro_perfecto o hoy_hay_que_ganar." }
  }
}

function Update-SettingsPromptTemplate([string]$settingsPath, [string]$program) {
  $template = Resolve-PromptTemplateByProgram $program
  Assert-Path $settingsPath 'settings.json'
  if (-not (Test-Path $template)) {
    throw "No existe prompt template para '$program': $template"
  }
  Write-Step "Actualizando settings.json (prompt_template) -> $program"
  $settings = Get-Content -Raw -Encoding UTF8 $settingsPath | ConvertFrom-Json
  $settings.prompt_template = ($template -replace '\\','/')
  $settings | ConvertTo-Json -Depth 10 | Set-Content -Encoding UTF8 $settingsPath
}

# Si no se selecciona nada, por compatibilidad corre 1+2+3.
if (-not ($RunFase1 -or $RunFase2 -or $RunFase3 -or $RunFase5)) {
  $RunFase1 = $true
  $RunFase2 = $true
  $RunFase3 = $true
}

$didRunFase3 = $false

if ($RunFase1) {
  Require-Value $MasterVideo 'MasterVideo'
  Require-Value $MasterName 'MasterName'
  Require-Value $Refs 'Refs'
  Require-Value $AnalysisDir 'AnalysisDir'
  Assert-Path $MasterVideo 'MasterVideo'
  Assert-Path $Refs 'Refs'
  if (!(Test-Path $AnalysisDir)) {
    New-Item -ItemType Directory -Force -Path $AnalysisDir | Out-Null
  }

  Write-Step "Fase 1: recortando clips desde master"
  & $PythonExe .\fase1_from_refs.py `
    --master-video "$MasterVideo" `
    --master-name "$MasterName" `
    --refs "$Refs" `
    --analysis-dir "$AnalysisDir" `
    --manifest "$Manifest" `
    --before-sec $BeforeSec `
    --after-sec $AfterSec `
    --fps $Fps `
    --prefix "$Prefix"

  if ($LASTEXITCODE -ne 0) {
    throw "Fase 1 fallo con exit code $LASTEXITCODE"
  }
}

if ($RunFase2 -or $RunFase3) {
  if ([string]::IsNullOrWhiteSpace($AnalysisDir)) {
    $settingsTmp = Get-Content -Raw -Encoding UTF8 $SettingsPath | ConvertFrom-Json
    $AnalysisDir = [string]$settingsTmp.analysis_dir
  }
  Require-Value $AnalysisDir 'AnalysisDir'
  if (!(Test-Path $AnalysisDir)) {
    New-Item -ItemType Directory -Force -Path $AnalysisDir | Out-Null
  }
  Update-SettingsAnalysisDir -settingsPath $SettingsPath -analysisDir $AnalysisDir
}

if ($RunFase3) {
  Update-SettingsPromptTemplate -settingsPath $SettingsPath -program $Program
}

if ($RunFase2) {
  Write-Step "Fase 2: transcripcion"
  & $PythonExe .\run_pipeline.py --settings "$SettingsPath" --phase2-only
  if ($LASTEXITCODE -ne 0) {
    throw "Fase 2 fallo con exit code $LASTEXITCODE"
  }
}

if ($RunFase3) {
  Write-Step "Fase 3: Claude + JSX"
  $cmd = @($PythonExe, '.\run_pipeline.py', '--settings', $SettingsPath, '--manifest', $Manifest, '--skip-fase2', '--sequence-mode', $SequenceMode)
  if (-not [string]::IsNullOrWhiteSpace($OnlyClip)) { $cmd += @('--only', $OnlyClip) }
  if ($NoQueue) { $cmd += '--no-queue' }
  & $cmd[0] $cmd[1..($cmd.Length-1)]
  if ($LASTEXITCODE -ne 0) {
    throw "Fase 3 fallo con exit code $LASTEXITCODE"
  }
  $didRunFase3 = $true
}

if ($RunFase5) {
  Require-Value $Fase5Mp3Dir 'Fase5Mp3Dir'
  Assert-Path $Fase5Script 'Fase5Script'
  Assert-Path $Fase5Mp3Dir 'Fase5Mp3Dir'
  Write-Step "Fase 5: subtitulado desde MP3"
  Push-Location (Split-Path -Parent $Fase5Script)
  try {
    & $PythonExe $Fase5Script $Fase5Mp3Dir
    if ($LASTEXITCODE -ne 0) {
      throw "Fase 5 fallo con exit code $LASTEXITCODE"
    }
  }
  finally {
    Pop-Location
  }
}

if ($StartExecutor -and $didRunFase3) {
  Write-Step "Iniciando executor automatico (Premiere)"
  Start-Process powershell -ArgumentList '-ExecutionPolicy','Bypass','-File','F:\mixon2_notebook\premiere_executor.ps1' -WindowStyle Normal
}

$fases = @()
if ($RunFase1) { $fases += '1' }
if ($RunFase2) { $fases += '2' }
if ($RunFase3) { $fases += '3' }
if ($RunFase5) { $fases += '5' }

Write-Step ("Flujo completado | fases: " + ($fases -join ' + '))
if ($didRunFase3 -and -not $NoQueue) {
  Write-Host "Cola Premiere: F:\mixon2_notebook\jobs\pending, done, error" -ForegroundColor Green
}


