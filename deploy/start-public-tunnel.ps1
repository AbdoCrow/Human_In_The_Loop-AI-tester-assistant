<#
.SYNOPSIS
    Starts the Web Testing Assistant online via Cloudflare Quick Tunnel using a cloud LLM API only.

.DESCRIPTION
    - Loads environment variables from `.env` at the project root (if present).
    - Enforces cloud-only LLM providers (`qwen`, `groq`, `gemini`, `openrouter`, `openai_compatible` with HTTPS cloud URL).
      Explicitly blocks local Ollama and localhost model URLs.
    - Builds the React frontend (`frontend/dist`) unless `-SkipBuild` is specified.
    - Launches the unified server (`deploy.cloudrun_app:app`) + Cloudflare Quick Tunnel.
    - Prints the live public HTTPS URL and cleanly stops both processes when you press Ctrl+C.

.EXAMPLE
    .\deploy\start-public-tunnel.ps1

.EXAMPLE
    .\deploy\start-public-tunnel.ps1 -Provider qwen -PlannerModel qwen4-35b-a3b -CoderModel qwen4-35b-a3b -SkipBuild
#>

[CmdletBinding()]
param(
    [ValidateSet("", "qwen", "groq", "gemini", "openrouter", "openai_compatible")]
    [string]$Provider = "",
    [string]$PlannerModel = "",
    [string]$CoderModel = "",
    [int]$Port = 8000,
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

function Import-DotEnv {
    param([string]$EnvPath)
    if (-not (Test-Path $EnvPath)) { return }
    foreach ($rawLine in Get-Content -Path $EnvPath -Encoding UTF8) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#")) { continue }
        $eqIdx = $line.IndexOf("=")
        if ($eqIdx -lt 1) { continue }
        $key = $line.Substring(0, $eqIdx).Trim()
        $val = $line.Substring($eqIdx + 1).Trim()
        if (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'"))) {
            if ($val.Length -ge 2) { $val = $val.Substring(1, $val.Length - 2) }
        }
        # Preserve variables explicitly already set in the current shell session.
        if (-not [Environment]::GetEnvironmentVariable($key, "Process")) {
            [Environment]::SetEnvironmentVariable($key, $val, "Process")
        }
    }
}

function Find-Cloudflared {
    $candidates = @(
        @(
            (Get-Command cloudflared -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source),
            "C:\Program Files (x86)\cloudflared\cloudflared.exe",
            "C:\Program Files\cloudflared\cloudflared.exe"
        ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -Unique
    )
    if ($candidates.Count -gt 0) { return [string]$candidates[0] }
    return $null
}

# 1. Load optional .env and apply explicit CLI overrides.
Import-DotEnv -EnvPath (Join-Path $ProjectRoot ".env")

if ($Provider) { $env:MODEL_PROVIDER = $Provider }
elseif (-not $env:MODEL_PROVIDER) { $env:MODEL_PROVIDER = "qwen" }

$resolvedProvider = $env:MODEL_PROVIDER.Trim().ToLower()
$allowedCloudProviders = @("qwen", "groq", "gemini", "openrouter", "openai_compatible")
if ($allowedCloudProviders -notcontains $resolvedProvider) {
    Write-Host ""
    Write-Host "ERROR: Local model provider '$resolvedProvider' is disabled for public tunneling." -ForegroundColor Red
    Write-Host "Set MODEL_PROVIDER to one of: qwen, groq, gemini, openrouter, openai_compatible." -ForegroundColor Yellow
    exit 1
}

# Block localhost endpoints even under openai_compatible mode.
if ($env:MODEL_BASE_URL -and $env:MODEL_BASE_URL -match 'https?://(127\.0\.0\.1|localhost|\[::1\])') {
    Write-Host "ERROR: Localhost MODEL_BASE_URL is disabled for public tunneling. Use a cloud API URL." -ForegroundColor Red
    exit 1
}

# Clear local Ollama URL so nothing can fall back locally.
Remove-Item Env:OLLAMA_URL -ErrorAction SilentlyContinue

# Apply Qwen defaults matching your tested Model Studio setup if no models were specified.
if ($PlannerModel) { $env:PLANNER_MODEL = $PlannerModel }
if ($CoderModel) { $env:CODER_MODEL = $CoderModel }
if ($resolvedProvider -eq "qwen") {
    if (-not $env:PLANNER_MODEL) { $env:PLANNER_MODEL = "qwen4-35b-a3b" }
    if (-not $env:CODER_MODEL) { $env:CODER_MODEL = "qwen4-35b-a3b" }
}

# 2. Verify a cloud API key is configured (without ever printing the key value).
$providerKeyMap = @{
    "qwen"              = "DASHSCOPE_API_KEY"
    "groq"              = "GROQ_API_KEY"
    "gemini"            = "GEMINI_API_KEY"
    "openrouter"        = "OPENROUTER_API_KEY"
    "openai_compatible" = "MODEL_API_KEY"
}
$providerKeyName = $providerKeyMap[$resolvedProvider]
$hasKey = [bool]($env:MODEL_API_KEY -or [Environment]::GetEnvironmentVariable($providerKeyName, "Process"))
if (-not $hasKey) {
    Write-Host ""
    Write-Host "ERROR: Missing cloud API key for provider '$resolvedProvider'." -ForegroundColor Red
    Write-Host "Add MODEL_API_KEY or $providerKeyName to '$ProjectRoot\.env' (gitignored), e.g.:" -ForegroundColor Yellow
    Write-Host "  MODEL_PROVIDER=$resolvedProvider"
    Write-Host "  $providerKeyName=your-free-tier-key"
    if ($resolvedProvider -eq "qwen") {
        Write-Host "  PLANNER_MODEL=qwen4-35b-a3b"
        Write-Host "  CODER_MODEL=qwen4-35b-a3b"
    }
    exit 1
}

# 3. Verify cloudflared and port availability.
$cloudflared = Find-Cloudflared
if (-not $cloudflared) {
    Write-Host "ERROR: cloudflared is not installed. Install it with:" -ForegroundColor Red
    Write-Host "  winget install --id Cloudflare.cloudflared" -ForegroundColor Yellow
    exit 1
}

$portInUse = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
if ($portInUse.Count -gt 0) {
    Write-Host "ERROR: Port $Port is already in use by PID $($portInUse[0].OwningProcess). Stop it or pass -Port 8001." -ForegroundColor Red
    exit 1
}

# 4. Build frontend unless -SkipBuild is passed and dist already exists.
$frontendDir = Join-Path $ProjectRoot "frontend"
$distIndex = Join-Path $frontendDir "dist\index.html"
if (-not $SkipBuild -or -not (Test-Path $distIndex)) {
    Write-Host "[1/3] Building React frontend bundle..." -ForegroundColor Cyan
    Push-Location $frontendDir
    try {
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "Frontend build failed with exit code $LASTEXITCODE." }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[1/3] Skipping frontend build (using existing frontend/dist)." -ForegroundColor DarkCyan
}

# 5. Start unified FastAPI + React UI server and Cloudflare Quick Tunnel with guaranteed cleanup.
$runTag = [Guid]::NewGuid().ToString("N").Substring(0, 8)
$serverOut = Join-Path $env:TEMP "wta-server-$runTag.out.log"
$serverErr = Join-Path $env:TEMP "wta-server-$runTag.err.log"
$tunnelOut = Join-Path $env:TEMP "wta-tunnel-$runTag.out.log"
$tunnelErr = Join-Path $env:TEMP "wta-tunnel-$runTag.err.log"

$serverProc = $null
$tunnelProc = $null

try {
    Write-Host "[2/3] Starting unified app server on http://127.0.0.1:$Port (provider=$resolvedProvider)..." -ForegroundColor Cyan
    $serverProc = Start-Process `
        -FilePath "python" `
        -ArgumentList @("-m", "uvicorn", "deploy.cloudrun_app:app", "--host", "127.0.0.1", "--port", "$Port") `
        -WorkingDirectory $ProjectRoot `
        -NoNewWindow `
        -PassThru `
        -RedirectStandardOutput $serverOut `
        -RedirectStandardError $serverErr

    $healthy = $false
    for ($i = 0; $i -lt 30; $i++) {
        if ($serverProc.HasExited) {
            throw "App server exited early (code $($serverProc.ExitCode)). Check $serverErr"
        }
        try {
            $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/healthz" -TimeoutSec 2
            if ($resp.status -eq "ok") {
                $healthy = $true
                break
            }
        } catch {
            Start-Sleep -Milliseconds 700
        }
    }
    if (-not $healthy) {
        throw "App server did not become healthy on port $Port. Check $serverErr"
    }

    Write-Host "[3/3] Opening Cloudflare Quick Tunnel..." -ForegroundColor Cyan
    $tunnelProc = Start-Process `
        -FilePath $cloudflared `
        -ArgumentList @("tunnel", "--url", "http://127.0.0.1:$Port") `
        -WorkingDirectory $ProjectRoot `
        -NoNewWindow `
        -PassThru `
        -RedirectStandardOutput $tunnelOut `
        -RedirectStandardError $tunnelErr

    $publicUrl = $null
    for ($i = 0; $i -lt 45; $i++) {
        if ($tunnelProc.HasExited) {
            throw "cloudflared exited early (code $($tunnelProc.ExitCode)). Check $tunnelErr"
        }
        $logText = ""
        if (Test-Path $tunnelErr) { $logText += (Get-Content -Path $tunnelErr -Raw -ErrorAction SilentlyContinue) }
        if (Test-Path $tunnelOut) { $logText += (Get-Content -Path $tunnelOut -Raw -ErrorAction SilentlyContinue) }
        if ($logText -match '(https://[a-z0-9-]+\.trycloudflare\.com)') {
            $publicUrl = $Matches[1]
            break
        }
        Start-Sleep -Milliseconds 500
    }
    if (-not $publicUrl) {
        throw "Timed out waiting for Cloudflare tunnel URL. Check $tunnelErr"
    }

    # Wait briefly for edge DNS and confirm public /healthz is reachable.
    $publicReady = $false
    for ($i = 0; $i -lt 10; $i++) {
        try {
            $check = Invoke-RestMethod -Uri "$publicUrl/healthz" -TimeoutSec 5
            if ($check.status -eq "ok") {
                $publicReady = $true
                break
            }
        } catch {
            Start-Sleep -Seconds 1
        }
    }

    Write-Host ""
    Write-Host "==================================================================" -ForegroundColor Green
    Write-Host " Web Testing Assistant is LIVE (Cloud API only - no local Ollama)" -ForegroundColor Green
    Write-Host "==================================================================" -ForegroundColor Green
    Write-Host " Public URL   : $publicUrl" -ForegroundColor White
    Write-Host " Demo Site v1 : $publicUrl/demo/v1/"
    Write-Host " Demo Site v2 : $publicUrl/demo/v2/"
    Write-Host " Swagger Docs : $publicUrl/docs"
    Write-Host " Provider     : $resolvedProvider (Planner=$($env:PLANNER_MODEL), Coder=$($env:CODER_MODEL))"
    Write-Host " Public Check : $(if ($publicReady) { 'OK (200 /healthz)' } else { 'DNS propagating - wait ~5s and refresh' })"
    Write-Host " Server Logs  : $serverErr"
    Write-Host "==================================================================" -ForegroundColor Green
    Write-Host " Press Ctrl+C to shut down both the tunnel and local server." -ForegroundColor Yellow
    Write-Host ""

    # Keep running until Ctrl+C or either process exits unexpectedly.
    while (-not $serverProc.HasExited -and -not $tunnelProc.HasExited) {
        Start-Sleep -Seconds 1
    }
    if ($serverProc.HasExited) {
        Write-Host "App server stopped (exit code $($serverProc.ExitCode)). Check $serverErr" -ForegroundColor Red
    }
    if ($tunnelProc.HasExited) {
        Write-Host "Cloudflare tunnel stopped (exit code $($tunnelProc.ExitCode)). Check $tunnelErr" -ForegroundColor Red
    }
} finally {
    Write-Host ""
    Write-Host "Shutting down tunnel and app server..." -ForegroundColor Yellow
    if ($tunnelProc -and -not $tunnelProc.HasExited) {
        Stop-Process -Id $tunnelProc.Id -Force -ErrorAction SilentlyContinue
    }
    if ($serverProc -and -not $serverProc.HasExited) {
        Stop-Process -Id $serverProc.Id -Force -ErrorAction SilentlyContinue
    }
    Write-Host "Stopped cleanly." -ForegroundColor Green
}
