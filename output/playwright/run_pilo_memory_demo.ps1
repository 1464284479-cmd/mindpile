param(
    [switch]$Headless,
    [int]$Port = 0,
    [int]$StepDelayMs = 300,
    [switch]$KeepData
)

$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$runtimeDir = Join-Path $PSScriptRoot "demo-runtime"
$demoDb = Join-Path $runtimeDir "pilo-demo.db"
$serverOut = Join-Path $runtimeDir "server.out.log"
$serverErr = Join-Path $runtimeDir "server.err.log"
$nodeScript = Join-Path $PSScriptRoot "pilo-memory-demo.mjs"
$seedScript = Join-Path $PSScriptRoot "seed_pilo_demo.py"
$python = "D:\python\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    $python = (Get-Command python -ErrorAction Stop).Source
}
if (-not (Test-Path -LiteralPath $nodeScript)) {
    throw "Demo script not found: $nodeScript"
}

New-Item -ItemType Directory -Force -Path $runtimeDir | Out-Null
foreach ($file in @($demoDb, "$demoDb-wal", "$demoDb-shm", $serverOut, $serverErr)) {
    if (Test-Path -LiteralPath $file) {
        Remove-Item -LiteralPath $file -Force
    }
}

if ($Port -eq 0) {
    $probe = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $probe.Start()
    $Port = ([System.Net.IPEndPoint]$probe.LocalEndpoint).Port
    $probe.Stop()
}

$baseUrl = "http://127.0.0.1:$Port"
$serverProcess = $null
$previousDb = $env:COGNITIVE_DB
$previousDisableLlm = $env:DISABLE_LLM

try {
    $env:COGNITIVE_DB = $demoDb
    $env:DISABLE_LLM = "1"

    $token = (& $python $seedScript).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $token) {
        throw "Failed to create the isolated demo account."
    }

    $serverProcess = Start-Process `
        -FilePath $python `
        -ArgumentList @("-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "$Port") `
        -WorkingDirectory $projectRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $serverOut `
        -RedirectStandardError $serverErr `
        -PassThru

    $ready = $false
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        try {
            $status = Invoke-RestMethod -Uri "$baseUrl/api/system-status" -TimeoutSec 2
            if ($status.ok) {
                $ready = $true
                break
            }
        } catch {
            Start-Sleep -Milliseconds 250
        }
    }
    if (-not $ready) {
        $tail = if (Test-Path -LiteralPath $serverErr) {
            (Get-Content -LiteralPath $serverErr -Tail 40) -join [Environment]::NewLine
        } else {
            ""
        }
        throw "Demo server did not start.$([Environment]::NewLine)$tail"
    }

    $env:PILO_BASE_URL = $baseUrl
    $env:PILO_SESSION_TOKEN = $token
    $env:PILO_ARTIFACTS_DIR = $PSScriptRoot
    $env:PILO_STEP_DELAY_MS = "$StepDelayMs"
    $env:PILO_HEADLESS = if ($Headless) { "1" } else { "0" }

    Write-Host "Pilo memory demo: $baseUrl"
    Write-Host "Artifacts: $PSScriptRoot"
    & node $nodeScript
    if ($LASTEXITCODE -ne 0) {
        $tail = if (Test-Path -LiteralPath $serverErr) {
            (Get-Content -LiteralPath $serverErr -Tail 40) -join [Environment]::NewLine
        } else {
            ""
        }
        throw "Browser demo failed.$([Environment]::NewLine)$tail"
    }

    Write-Host "Demo completed successfully."
    Write-Host "Report: $(Join-Path $PSScriptRoot 'pilo-memory-demo-report.json')"
} finally {
    if ($serverProcess -and -not $serverProcess.HasExited) {
        Stop-Process -Id $serverProcess.Id -Force -ErrorAction SilentlyContinue
    }

    if ($null -eq $previousDb) {
        Remove-Item Env:COGNITIVE_DB -ErrorAction SilentlyContinue
    } else {
        $env:COGNITIVE_DB = $previousDb
    }
    if ($null -eq $previousDisableLlm) {
        Remove-Item Env:DISABLE_LLM -ErrorAction SilentlyContinue
    } else {
        $env:DISABLE_LLM = $previousDisableLlm
    }

    if (-not $KeepData) {
        foreach ($file in @($demoDb, "$demoDb-wal", "$demoDb-shm")) {
            if (Test-Path -LiteralPath $file) {
                Remove-Item -LiteralPath $file -Force
            }
        }
    }
}
