$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $projectRoot 'backend\.env'
$weedPath = Join-Path $projectRoot 'tools\seaweedfs\weed.exe'
$dataPath = Join-Path $projectRoot 'data\seaweedfs'
$s3ConfigPath = Join-Path $dataPath 's3.json'

if (-not (Test-Path -LiteralPath $envPath)) { throw 'backend/.env is missing.' }
if (-not (Test-Path -LiteralPath $weedPath)) { throw 'SeaweedFS executable is missing.' }

$envValues = @{}
foreach ($line in Get-Content -LiteralPath $envPath) {
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
        $envValues[$Matches[1]] = $Matches[2].Trim().Trim('"').Trim("'")
    }
}

$accessKey = $envValues['AWS_ACCESS_KEY_ID']
$secretKey = $envValues['AWS_SECRET_ACCESS_KEY']
$bucket = $envValues['S3_BUCKET']
if (-not $accessKey -or -not $secretKey -or -not $bucket) {
    throw 'AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, and S3_BUCKET must be set in backend/.env.'
}

New-Item -ItemType Directory -Force -Path $dataPath | Out-Null
$identity = @{
    identities = @(@{
        name = 'cognee-local'
        credentials = @(@{ accessKey = $accessKey; secretKey = $secretKey })
        actions = @("Read:$bucket", "List:$bucket", "Write:$bucket", "Tagging:$bucket")
    })
}
$json = $identity | ConvertTo-Json -Depth 6
[System.IO.File]::WriteAllText($s3ConfigPath, $json, [System.Text.UTF8Encoding]::new($false))

function Test-S3Port {
    $client = [System.Net.Sockets.TcpClient]::new()
    try { $client.Connect('127.0.0.1', 8333); return $client.Connected }
    catch { return $false }
    finally { $client.Dispose() }
}

$running = Test-S3Port
if ($running) {
    Write-Output 'SeaweedFS S3 is already listening on 127.0.0.1:8333.'
    exit 0
}

$debugValue = $env:DEBUG
Remove-Item Env:DEBUG -ErrorAction SilentlyContinue
Start-Process -FilePath $weedPath -ArgumentList @(
    'mini',
    "-dir=$dataPath",
    "-bucket=$bucket",
    "-s3.config=$s3ConfigPath",
    '-ip=127.0.0.1',
    '-ip.bind=127.0.0.1'
) -WorkingDirectory $projectRoot -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $dataPath 'seaweedfs.log') `
    -RedirectStandardError (Join-Path $dataPath 'seaweedfs-error.log') | Out-Null
if ($null -ne $debugValue) { $env:DEBUG = $debugValue }

$deadline = (Get-Date).AddSeconds(25)
do {
    Start-Sleep -Milliseconds 500
    $listening = Test-S3Port
} until ($listening -or (Get-Date) -ge $deadline)

if (-not $listening) { throw 'SeaweedFS did not start listening on port 8333.' }
Write-Output "SeaweedFS S3 is listening on http://127.0.0.1:8333 with bucket '$bucket'."
