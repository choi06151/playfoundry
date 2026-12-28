# 어느 스튜디오의 명령이든 여기서 실행한다. 예: .\studio.ps1 development starterkit list
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { Write-Host "먼저 .\setup.ps1을 실행하세요."; exit 4 }
$env:ECOSYSTEM_HOME = $PSScriptRoot
& $python -X utf8 -m ecosystem.studio @args
exit $LASTEXITCODE
