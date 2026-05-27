param(
  [string]$Root = 'F:\mixon2_notebook',
  [int]$WaitOpenMs = 3500,
  [int]$WaitRunMs = 10000,
  [int]$IdleSleepMs = 2500,
  [string]$LaunchConfigName = ''
)

$ErrorActionPreference = 'Stop'

# Evita dos executores corriendo al mismo tiempo (doble ejecución).
$createdNew = $false
$global:ExecutorMutex = New-Object System.Threading.Mutex($false, 'Global\Mixon2PremiereExecutor', [ref]$createdNew)
if (-not $createdNew) {
  Write-Host "[Mixon2] Ya hay un executor corriendo. Cierro esta instancia."
  exit 0
}

$pendingDir = Join-Path $Root 'jobs\pending'
$doneDir    = Join-Path $Root 'jobs\done'
$errorDir   = Join-Path $Root 'jobs\error'
$runnerDir  = Join-Path $Root 'runner'
$runnerFile = Join-Path $runnerDir 'current.jsx'
$logFile    = Join-Path $Root 'logs\executor_ps.log'
$launchJson = Join-Path $Root '.vscode\launch.json'

New-Item -ItemType Directory -Force -Path $pendingDir,$doneDir,$errorDir,$runnerDir,(Split-Path $logFile) | Out-Null
if (-not (Test-Path $runnerFile)) { '(function(){})();' | Set-Content -Encoding UTF8 $runnerFile }

function Write-Log([string]$msg) {
  $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
  "[$ts] $msg" | Add-Content -Encoding UTF8 $logFile
  Write-Host "[$ts] $msg"
}

function Move-Safe([string]$src,[string]$dstDir) {
  $name = Split-Path $src -Leaf
  $dst = Join-Path $dstDir $name
  if (Test-Path $dst) {
    $dst = Join-Path $dstDir ("{0}_{1}" -f (Get-Date -Format 'yyyyMMdd_HHmmss'), $name)
  }
  Move-Item -Force $src $dst
}

function Sanitize-JsxText([string]$text) {
  if ([string]::IsNullOrWhiteSpace($text)) { return $text }
  $start = $text.IndexOf('(function()')
  if ($start -lt 0) { return $text.Trim() }
  $end = $text.LastIndexOf('})();')
  if ($end -ge $start) {
    return $text.Substring($start, ($end - $start + 5)).Trim()
  }
  return $text.Substring($start).Trim()
}

function Get-LaunchConfigName {
  if (-not [string]::IsNullOrWhiteSpace($LaunchConfigName)) {
    return $LaunchConfigName
  }
  if (Test-Path $launchJson) {
    try {
      $obj = Get-Content -Raw -Encoding UTF8 $launchJson | ConvertFrom-Json
      if ($obj.configurations -and $obj.configurations.Count -gt 0) {
        return [string]$obj.configurations[0].name
      }
    } catch {}
  }
  return 'Run Mixon Current JSX in Premiere'
}

function Run-In-VSCode {
  Add-Type -AssemblyName System.Windows.Forms
  $ws = New-Object -ComObject WScript.Shell
  $cfgName = Get-LaunchConfigName

  Start-Process code -ArgumentList @('-r', '"' + $Root + '"', '"' + $runnerFile + '"') | Out-Null
  Start-Sleep -Milliseconds $WaitOpenMs

  if (-not $ws.AppActivate('Visual Studio Code')) {
    Write-Log 'No pude enfocar VS Code.'
    return $false
  }

  Start-Sleep -Milliseconds 300

  # Camino robusto: no escribir texto en la paleta.
  # F5 ejecuta la configuración de debug activa del workspace.
  # Con launch.json de una sola config, siempre será Premiere.
  $ws.SendKeys('^+d')
  Start-Sleep -Milliseconds 300
  $ws.SendKeys('{F5}')

  Start-Sleep -Milliseconds $WaitRunMs
  Write-Log "Debug lanzado con F5 (config activa): $cfgName"
  return $true
}

Write-Log 'Executor PowerShell iniciado.'

while ($true) {
  $files = Get-ChildItem -Path $pendingDir -Filter '*.jsx' -File -ErrorAction SilentlyContinue
  if (-not $files -or $files.Count -eq 0) {
    Start-Sleep -Milliseconds $IdleSleepMs
    continue
  }

  foreach ($file in $files) {
    try {
      Write-Log "Procesando: $($file.FullName)"
      $raw = Get-Content -Raw -Encoding UTF8 $file.FullName
      $clean = Sanitize-JsxText $raw
      Set-Content -Encoding UTF8 $runnerFile $clean
      $ok = Run-In-VSCode
      if ($ok) {
        Move-Safe $file.FullName $doneDir
        Write-Log "OK -> done: $($file.Name)"
      } else {
        Move-Safe $file.FullName $errorDir
        Write-Log "ERROR -> error: $($file.Name)"
      }
    }
    catch {
      Write-Log "EXCEPTION: $($_.Exception.Message)"
      if (Test-Path $file.FullName) {
        try { Move-Safe $file.FullName $errorDir } catch {}
      }
    }
    Start-Sleep -Milliseconds 1200
  }
}

