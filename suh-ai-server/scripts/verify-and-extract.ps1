<#
    업로드 압축 확인 > 새 nginx 설정 nginx -t > 통과하면 C:/AI 에 풀기
    nginx 설정이 틀리면 코드도 바뀌지 않음
#>
param(
    [Parameter(Mandatory = $true)][string]$ArchivePath,
    [Parameter(Mandatory = $true)][string]$Sha256
)

if ((Get-FileHash -Algorithm SHA256 $ArchivePath).Hash -ne $Sha256) {
    Write-Host '[ERROR] upload checksum mismatch'
    exit 1
}

$nginxPath = Get-ChildItem 'C:\tools' -Directory -Filter 'nginx-*' -ErrorAction SilentlyContinue |
    Where-Object { Test-Path "$($_.FullName)\nginx.exe" } |
    Select-Object -First 1 -ExpandProperty FullName
if (-not $nginxPath) {
    Write-Host '[ERROR] Nginx not found'
    exit 1
}

$stagingPath = Join-Path $env:TEMP 'suh-ai-precheck'
$candidatePath = Join-Path $nginxPath 'conf\nginx.conf.candidate'
Remove-Item -Recurse -Force $stagingPath -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $stagingPath | Out-Null

tar -xzf $ArchivePath -C $stagingPath 'suh-ai-server/config/nginx.conf'
Copy-Item (Join-Path $stagingPath 'suh-ai-server\config\nginx.conf') $candidatePath -Force

# include 상대 경로가 conf 폴더 기준이라 후보 파일을 그 안에서 검사
Set-Location $nginxPath
& .\nginx.exe -t -c 'conf/nginx.conf.candidate' 2>&1 | ForEach-Object { Write-Host $_ }
$nginxTestExitCode = $LASTEXITCODE

# 검사 결과와 관계없이 삭제 (후보에 키가 들어 있음)
Remove-Item -Force $candidatePath -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force $stagingPath -ErrorAction SilentlyContinue

if ($nginxTestExitCode -ne 0) {
    Write-Host '[ERROR] new nginx.conf failed nginx -t, nothing was extracted'
    exit 1
}

tar -xzf $ArchivePath -C 'C:/AI'
exit $LASTEXITCODE
