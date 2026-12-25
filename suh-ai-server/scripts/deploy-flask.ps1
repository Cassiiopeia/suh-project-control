#Requires -Version 5.1

<#
.SYNOPSIS
    Flask server deployment and restart script

.DESCRIPTION
    Manages Flask OCR API server using NSSM (Non-Sucking Service Manager).
    Stops existing service, validates Python/dependencies, and restarts the service.

.NOTES
    Author: GitHub Actions
    Version: 1.0.0
#>

param()

$ErrorActionPreference = "Stop"

try {
    Write-Host "[INFO] Starting Flask server deployment..."

    # Configuration
    $flaskPath = "C:\AI\suh-ai-server\flask"
    $serviceName = "FlaskOCRService"
    $runScript = "run.py"

    # Verify Flask directory exists
    if (-not (Test-Path $flaskPath)) {
        Write-Host "[ERROR] Flask directory not found: $flaskPath"
        exit 1
    }

    Write-Host "[SUCCESS] Flask path: $flaskPath"

    # Find Python installation
    Write-Host "[INFO] Locating Python installation..."

    $pythonExe = Get-ChildItem "C:\Users\*\AppData\Local\Programs\Python\Python*\python.exe" -ErrorAction SilentlyContinue |
                 Sort-Object Name -Descending |
                 Select-Object -First 1 -ExpandProperty FullName

    if (-not $pythonExe) {
        Write-Host "[ERROR] Python not found in C:\Users\*\AppData\Local\Programs\Python\"
        exit 1
    }

    Write-Host "[INFO] Using Python: $pythonExe"

    # Verify Python works
    try {
        $pythonVersion = & $pythonExe --version 2>&1
        Write-Host "[SUCCESS] Python verified: $pythonVersion"
    }
    catch {
        Write-Host "[ERROR] Python failed to execute"
        exit 1
    }

    # Check if run.py exists
    $runScriptPath = Join-Path $flaskPath $runScript
    if (-not (Test-Path $runScriptPath)) {
        Write-Host "[ERROR] Flask run script not found: $runScriptPath"
        exit 1
    }

    Write-Host "[SUCCESS] Flask run script found"

    # Install/update Python dependencies
    Write-Host "[INFO] Installing Python dependencies..."
    $requirementsPath = Join-Path $flaskPath "requirements.txt"
    
    if (-not (Test-Path $requirementsPath)) {
        Write-Host "[ERROR] requirements.txt not found: $requirementsPath"
        exit 1
    }

    # pip 실패는 예외가 아니라 종료 코드로만 옴 (서비스 중지 전에 끝내 기존 서버는 계속 동작)
    & $pythonExe -m pip install -r $requirementsPath --quiet --upgrade
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERROR] Failed to install dependencies (pip exit $LASTEXITCODE)"
        exit 1
    }
    Write-Host "[SUCCESS] Python dependencies installed/updated"

    # Claude 로그인 코드 조회용 Chromium (경로는 config/claude_login_config.py PLAYWRIGHT_BROWSERS_DIRECTORY 와 동일)
    # 실패해도 배포는 계속 (해당 화면만 browser_error)
    Write-Host "[INFO] Installing Playwright Chromium..."
    $env:PLAYWRIGHT_BROWSERS_PATH = "C:\AI\playwright-browsers"
    & $pythonExe -m playwright install chromium
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[SUCCESS] Playwright Chromium ready: $env:PLAYWRIGHT_BROWSERS_PATH"
    }
    else {
        Write-Host "[WARN] Playwright Chromium install failed (exit $LASTEXITCODE) - Claude login code page will not work"
    }

    # Check if NSSM is installed
    Write-Host "[INFO] Checking NSSM installation..."
    $nssmPath = (Get-Command nssm -ErrorAction SilentlyContinue).Source
    if (-not $nssmPath) {
        Write-Host "[ERROR] NSSM not found. Please install NSSM using: choco install nssm"
        exit 1
    }

    Write-Host "[SUCCESS] NSSM found: $nssmPath"

    # Ensure logs directory exists
    $logsPath = Join-Path $flaskPath "logs"
    if (-not (Test-Path $logsPath)) {
        Write-Host "[INFO] Creating logs directory..."
        New-Item -Path $logsPath -ItemType Directory -Force | Out-Null
        Write-Host "[SUCCESS] Logs directory created"
    }

    # NSSM 로그 로테이션: stdout/stderr 가 10MB 넘으면 회전 (기존·신규 서비스 공통, config/logging_config.py LOG_FILE_MAX_BYTES 와 같은 값)
    function Set-FlaskLogRotation {
        & nssm set $serviceName AppRotateFiles 1
        & nssm set $serviceName AppRotateOnline 1
        & nssm set $serviceName AppRotateBytes 10485760
    }

    # Check if service exists
    $serviceExists = Get-Service -Name $serviceName -ErrorAction SilentlyContinue

    if ($serviceExists) {
        Write-Host "[INFO] Stopping existing Flask service..."

        # Stop the service
        Stop-Service -Name $serviceName -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2

        # Verify service stopped
        $service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
        if ($service.Status -eq 'Running') {
            Write-Host "[WARN] Service still running, forcing stop..."
            & nssm stop $serviceName
            Start-Sleep -Seconds 3
        }

        Write-Host "[SUCCESS] Flask service stopped"

        # 기존 서비스에도 로그 로테이션 적용 (정지 상태에서 설정, 재시작 때 반영)
        Set-FlaskLogRotation

        # Restart the service
        Write-Host "[INFO] Starting Flask service..."
        Start-Service -Name $serviceName
        Start-Sleep -Seconds 2

        # Verify service started
        $service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
        if ($service.Status -eq 'Running') {
            Write-Host "[SUCCESS] Flask service started successfully"
        }
        else {
            Write-Host "[ERROR] Flask service failed to start"
            Write-Host "[INFO] Service status: $($service.Status)"
            exit 1
        }
    }
    else {
        Write-Host "[INFO] Service not found, creating new service..."

        # Create new NSSM service
        & nssm install $serviceName $pythonExe "$runScriptPath"
        & nssm set $serviceName AppDirectory $flaskPath
        & nssm set $serviceName DisplayName "Flask OCR API Service"
        & nssm set $serviceName Description "Ollama OCR API with Waitress WSGI Server"
        & nssm set $serviceName Start SERVICE_AUTO_START
        & nssm set $serviceName AppStdout "$flaskPath\logs\nssm-stdout.log"
        & nssm set $serviceName AppStderr "$flaskPath\logs\nssm-stderr.log"
        Set-FlaskLogRotation

        Write-Host "[SUCCESS] Service created"

        # Start the service
        Write-Host "[INFO] Starting Flask service..."
        Start-Service -Name $serviceName
        Start-Sleep -Seconds 2

        $service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
        if ($service.Status -eq 'Running') {
            Write-Host "[SUCCESS] Flask service started successfully"
        }
        else {
            Write-Host "[ERROR] Flask service failed to start"
            exit 1
        }
    }

    # Verify Flask is responding (기동 때 DB 마이그레이션이 있어 시간을 두고 재시도, 끝까지 실패하면 배포 실패)
    Write-Host "[INFO] Verifying Flask health endpoint..."
    $healthAttemptLimit = 20
    $healthDelaySeconds = 3
    $isHealthy = $false

    for ($attempt = 1; $attempt -le $healthAttemptLimit; $attempt++) {
        Start-Sleep -Seconds $healthDelaySeconds
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:5000/health" -UseBasicParsing -TimeoutSec 5
            if ($response.StatusCode -eq 200) {
                Write-Host "[SUCCESS] Flask health check passed (attempt $attempt)"
                Write-Host "[INFO] Response: $($response.Content)"
                $isHealthy = $true
                break
            }
            Write-Host "[WARN] Flask health check returned status: $($response.StatusCode)"
        }
        catch {
            Write-Host "[WARN] Flask health check attempt ${attempt}/${healthAttemptLimit}: $($_.Exception.Message)"
        }
    }

    if (-not $isHealthy) {
        Write-Host "[ERROR] Flask health check failed after $healthAttemptLimit attempts"
        exit 1
    }

    Write-Host "[SUCCESS] Flask deployment completed"
    exit 0
}
catch {
    Write-Host "[ERROR] Unexpected error: $($_.Exception.Message)"
    exit 1
}
