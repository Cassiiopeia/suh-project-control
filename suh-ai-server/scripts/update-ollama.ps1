#Requires -Version 5.1
<#
.SYNOPSIS
    Ollama 정식 버전 자동 업데이트 (실패 시 직전 버전 복원)
.DESCRIPTION
    최신 확인 > 요청 없을 때 대기 > 내려받기·sha256 > 교체 > 짧은 확인 > 실패하면 복원 > 기록 한 줄
    환경 변수·서비스 등록·nginx 는 바꾸지 않음. 등록·해제: register-ollama-update.ps1
.PARAMETER Force
    같은 버전도 다시 설치 (교체 경로 확인용)
.PARAMETER SimulateCheckFailure
    새 버전 확인을 일부러 실패시켜 복원 경로 확인
#>
[CmdletBinding()]
param([switch]$Force, [switch]$SimulateCheckFailure)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Root = 'C:\AI\ollama-update'
$Programs = 'C:\Users\chan4\AppData\Local\Programs'
$LiveDir = Join-Path $Programs 'Ollama'
$PreviousDir = Join-Path $Programs 'Ollama.prev'
$StageDir = Join-Path $Programs 'Ollama.new'
$FailedDir = Join-Path $Programs 'Ollama.failed'
$ServiceName = 'OllamaService'
$ApiUrl = 'http://127.0.0.1:11434/api'
# 서비스가 실제로 쓰는 생성·임베딩 모델 1개씩
$GenerationModel = 'gemma4:e4b'
$EmbeddingModel = 'qwen3-embedding:0.6b'
$LogFile = Join-Path $Root 'update.log'
# 확인에 실패한 버전 (같은 버전 재시도 방지)
$FailedVersionFile = Join-Path $Root 'failed_version.txt'
$RetryTaskName = 'OllamaAutoUpdate-Retry'
$IdleWaitMinutes = 10
$MinimumFreeGigabytes = 15

function Write-Log([string]$Message) {
    $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
    Write-Output $line
}

function Get-RunningVersion([int]$WaitSeconds) {
    $until = (Get-Date).AddSeconds($WaitSeconds)
    do {
        try { return (Invoke-RestMethod "$ApiUrl/version" -TimeoutSec 5).version } catch { Start-Sleep -Seconds 2 }
    } while ((Get-Date) -lt $until)
    return $null
}

# 최신 정식 release (prerelease·draft 제외)
function Get-LatestRelease {
    $release = Invoke-RestMethod 'https://api.github.com/repos/ollama/ollama/releases/latest' -Headers @{ 'User-Agent' = 'ollama-auto-update' } -TimeoutSec 60
    if ($release.prerelease -or $release.draft) { throw 'latest release is not a stable release' }
    $asset = $release.assets | Where-Object { $_.name -eq 'ollama-windows-amd64.zip' } | Select-Object -First 1
    if (-not $asset -or $asset.digest -notmatch '^sha256:([0-9a-f]{64})$') { throw 'windows asset or sha256 digest missing' }
    return @{ Version = $release.tag_name.TrimStart('v'); Url = $asset.browser_download_url; Sha256 = $Matches[1] }
}

# llama-server slot 이 처리 중이면 생성·임베딩 요청이 도는 중
function Test-IsOllamaBusy {
    foreach ($runner in @(Get-Process llama-server -ErrorAction SilentlyContinue)) {
        $port = (Get-NetTCPConnection -OwningProcess $runner.Id -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1).LocalPort
        if (-not $port) { continue }
        try {
            $slots = Invoke-RestMethod "http://127.0.0.1:$port/slots" -TimeoutSec 5
            if (@($slots | Where-Object { $_.is_processing }).Count -gt 0) { return $true }
        } catch { return $true }  # 상태를 모르면 바쁜 것으로
    }
    return $false
}

# 30초 연속 조용하면 진행, 제한 시간까지 못 찾으면 $false
function Wait-ForIdle {
    $until = (Get-Date).AddMinutes($IdleWaitMinutes)
    $idleCount = 0
    while ((Get-Date) -lt $until) {
        if (Test-IsOllamaBusy) { $idleCount = 0 } else { $idleCount++ }
        if ($idleCount -ge 6) { return $true }
        Start-Sleep -Seconds 5
    }
    return $false
}

function Register-RetryTomorrow {
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddDays(1).AddHours(5)
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable
    Register-ScheduledTask -TaskName $RetryTaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
}

# 확인 3가지: 버전, 생성 모델 응답, 임베딩 모델 응답
function Test-OllamaHealth([string]$ExpectedVersion) {
    try {
        $version = Get-RunningVersion 90
        if ($version -ne $ExpectedVersion) { Write-Log "check: version $version, expected $ExpectedVersion"; return $false }
        $generateBody = @{ model = $GenerationModel; prompt = 'Say OK'; stream = $false; think = $false; options = @{ num_predict = 8 } } | ConvertTo-Json
        $generated = Invoke-RestMethod "$ApiUrl/generate" -Method Post -Body $generateBody -ContentType 'application/json' -TimeoutSec 180
        if (-not ($generated.done -and $generated.eval_count -gt 0)) { Write-Log "check: $GenerationModel gave no answer"; return $false }
        $embedBody = @{ model = $EmbeddingModel; input = 'ping' } | ConvertTo-Json
        $embedded = Invoke-RestMethod "$ApiUrl/embed" -Method Post -Body $embedBody -ContentType 'application/json' -TimeoutSec 120
        if (@($embedded.embeddings[0]).Count -eq 0) { Write-Log "check: $EmbeddingModel gave no vector"; return $false }
        return $true
    } catch { Write-Log "check: $($_.Exception.Message)"; return $false }
}

# 서비스 정지 후 ollama 프로세스가 사라질 때까지 대기
function Stop-OllamaService {
    Stop-Service $ServiceName -Force
    $until = (Get-Date).AddSeconds(30)
    while ((Get-Process ollama, llama-server -ErrorAction SilentlyContinue) -and (Get-Date) -lt $until) { Start-Sleep -Seconds 2 }
    if (Get-Process ollama, llama-server -ErrorAction SilentlyContinue) { throw 'ollama processes remain after stopping the service' }
}

# 내려받기 > sha256 확인 > 압축 해제 > 교체 대기 폴더
function Install-StageFolder($release) {
    $zip = Join-Path $Root 'download.zip'
    $extract = Join-Path $Root 'extract'
    & curl.exe -sSL --retry 3 --max-time 1800 -o $zip $release.Url
    if ($LASTEXITCODE -ne 0) { throw "download failed: curl exit $LASTEXITCODE" }
    $hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
    if ($hash -ne $release.Sha256) { throw 'sha256 mismatch' }
    foreach ($dir in $extract, $StageDir) { if (Test-Path $dir) { Remove-Item $dir -Recurse -Force } }
    New-Item -ItemType Directory -Path $extract | Out-Null
    & tar.exe -xf $zip -C $extract
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $extract 'ollama.exe'))) { throw 'extract failed' }
    Move-Item $extract $StageDir
    Remove-Item $zip -Force
}

# 직전 버전 복원 (백업 폴더는 남김)
function Restore-PreviousVersion([string]$PreviousVersion) {
    Stop-OllamaService
    if (Test-Path $FailedDir) { Remove-Item $FailedDir -Recurse -Force }
    if (Test-Path $LiveDir) { Rename-Item $LiveDir (Split-Path $FailedDir -Leaf) }
    & robocopy.exe $PreviousDir $LiveDir /E /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "restore copy failed: robocopy exit $LASTEXITCODE" }
    Start-Service $ServiceName
    $isHealthy = Test-OllamaHealth $PreviousVersion
    if ($isHealthy -and (Test-Path $FailedDir)) { Remove-Item $FailedDir -Recurse -Force }
    return $isHealthy
}

# ── 실행 ─────────────────────────────────────────────
New-Item -ItemType Directory -Path $Root -Force | Out-Null
# 동시 실행 방지 (주간 작업과 재시도 작업)
$mutex = New-Object System.Threading.Mutex($false, 'Global\OllamaAutoUpdate')
if (-not $mutex.WaitOne(0)) { Write-Log 'skip: another run in progress'; exit 0 }
try {
    $current = Get-RunningVersion 30
    if (-not $current) { Write-Log 'ALERT fail: ollama api not answering before update, nothing changed'; exit 1 }
    $release = Get-LatestRelease
    $target = $release.Version
    if (-not $Force) {
        if ([version]$target -le [version]$current) { Write-Log "ok: up to date ($current)"; exit 0 }
        if ((Test-Path $FailedVersionFile) -and (Get-Content $FailedVersionFile) -eq $target) { Write-Log "skip: $target failed before, staying on $current"; exit 0 }
    }
    $freeGigabytes = (Get-PSDrive C).Free / 1GB
    if ($freeGigabytes -lt $MinimumFreeGigabytes) { Write-Log "ALERT fail: only $([int]$freeGigabytes)GB free, nothing changed"; exit 1 }
    Install-StageFolder $release
    if (-not (Wait-ForIdle)) {
        Register-RetryTomorrow
        Remove-Item $StageDir -Recurse -Force
        Write-Log "deferred: requests still running after $IdleWaitMinutes min, retry tomorrow 05:00"
        exit 0
    }
    $startedAt = Get-Date
    $isSwapped = $false
    try {
        Stop-OllamaService
        if (Test-Path $PreviousDir) { Remove-Item $PreviousDir -Recurse -Force }
        Rename-Item $LiveDir (Split-Path $PreviousDir -Leaf)
        $isSwapped = $true
        Rename-Item $StageDir (Split-Path $LiveDir -Leaf)
        Start-Service $ServiceName
        $isHealthy = (Test-OllamaHealth $target) -and -not $SimulateCheckFailure
    } catch {
        Write-Log "error: $($_.Exception.Message)"
        $isHealthy = $false
    }
    $seconds = [int]((Get-Date) - $startedAt).TotalSeconds
    if ($isHealthy) { Write-Log "ok: updated $current -> $target (swap+check ${seconds}s)"; exit 0 }
    if ($SimulateCheckFailure) { Write-Log 'check: failure simulated' } elseif ($isSwapped) { Set-Content $FailedVersionFile $target }
    if (-not $isSwapped) {
        # 교체 전 실패: 그대로 다시 시작
        Start-Service $ServiceName
        Write-Log "ALERT fail: update to $target not applied, service restarted on $current"
        exit 1
    }
    if (Restore-PreviousVersion $current) { Write-Log "ALERT fail: $target rejected, restored $current (check passed)"; exit 1 }
    Write-Log "ALERT fail: $target rejected and restore of $current did not pass the check"
    exit 2
} catch {
    Write-Log "ALERT fail: $($_.Exception.Message)"
    exit 1
} finally {
    if ((Get-Service $ServiceName).Status -ne 'Running') { Start-Service $ServiceName }
    $mutex.ReleaseMutex()
}
