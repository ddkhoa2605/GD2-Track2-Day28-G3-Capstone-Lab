param(
    [string] $Cases = '4',
    [switch] $RestartPending
)

$ErrorActionPreference = 'Stop'
$root = Join-Path $PSScriptRoot '../..'
$id = [guid]::NewGuid().ToString('N').Substring(0,8)
$pg = "thinh-cp5-pg-$id"
$qdrant = "thinh-cp5-qdrant-$id"
$startedPg = $false
$startedQdrant = $false
$originalEnvironment = @{}
foreach ($name in 'POSTGRES_PASSWORD','CP5_PG_PORT','CP5_QDRANT_PORT','CP5_CASES','CP5_RESTART_PENDING') {
    $originalEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
Push-Location $root
try {
    $env:CP5_CASES = $Cases
    $env:CP5_RESTART_PENDING = if ($RestartPending) { '1' } else { '0' }
    $env:POSTGRES_PASSWORD = [guid]::NewGuid().ToString('N')
    docker run --rm -d --name $pg --publish 127.0.0.1::5432 --env POSTGRES_PASSWORD postgres:15-alpine | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not start test Postgres' }
    $startedPg = $true
    docker run --rm -d --name $qdrant --publish 127.0.0.1::6333 qdrant/qdrant:v1.20.3 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not start test Qdrant' }
    $startedQdrant = $true
    $env:CP5_PG_PORT = (docker port $pg 5432/tcp) -replace '^127\.0\.0\.1:', ''
    $env:CP5_QDRANT_PORT = (docker port $qdrant 6333/tcp) -replace '^127\.0\.0\.1:', ''
    .\.venv\Scripts\python.exe -X utf8 evidence/cp5-local/run.py
    if ($LASTEXITCODE -ne 0) { throw 'CP5 isolated checks failed. See .work for the detailed report.' }
} finally {
    if ($startedQdrant) { docker stop $qdrant | Out-Null }
    if ($startedPg) { docker stop $pg | Out-Null }
    foreach ($name in $originalEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $originalEnvironment[$name], 'Process')
    }
    Pop-Location
}
