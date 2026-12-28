# 생태계 명령. 예: .\ecosystem.ps1 doctor
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { Write-Host "먼저 이 폴더에서 'uv sync'를 실행하세요."; exit 4 }
$env:ECOSYSTEM_HOME = $PSScriptRoot
& $python -X utf8 -m ecosystem.cli @args
exit $LASTEXITCODE
