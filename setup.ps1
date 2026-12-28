# 새 컴퓨터에서 전체 스튜디오를 설치한다. 여러 번 실행해도 된다: 끝난 것은 건너뛴다.
#   .\setup.ps1              설치 (빠진 프로그램은 물어보고 설치)
#   .\setup.ps1 --check      무엇이 빠졌는지만 본다
#   .\setup.ps1 --help       나머지 옵션
$ErrorActionPreference = 'Stop'
function Update-SessionPath { $env:Path = (@($env:Path) + [Environment]::GetEnvironmentVariable('Path', 'Machine') + [Environment]::GetEnvironmentVariable('Path', 'User')) -join ';' }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { Update-SessionPath }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "설치에 uv(Python 설치 도구)가 필요합니다. https://docs.astral.sh/uv/"
    $yes = ($args -contains '--install-tools') -or ((Read-Host "winget으로 지금 설치할까요? (y/n)") -eq 'y')
    if (-not $yes) { exit 4 }
    winget install -e --id astral-sh.uv --accept-source-agreements --accept-package-agreements
    Update-SessionPath
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { Write-Host "uv를 설치했지만 아직 보이지 않습니다. PowerShell을 새로 열고 다시 실행하세요."; exit 4 }
}
if (($args -contains '--update') -and (git -C $PSScriptRoot remote)) {
    git -C $PSScriptRoot pull --ff-only
    if ($LASTEXITCODE -ne 0) { Write-Host "이 저장소(master)의 새 버전을 받지 못했습니다. 위의 이유를 확인하세요. 스튜디오는 계속 갱신합니다." }
}
$env:ECOSYSTEM_HOME = $PSScriptRoot
& uv sync --frozen --inexact --quiet --project $PSScriptRoot
if ($LASTEXITCODE -ne 0) { Write-Host "이 저장소의 Python 환경을 만들지 못했습니다."; exit 1 }
& (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') -X utf8 -m ecosystem.cli setup @args
exit $LASTEXITCODE
