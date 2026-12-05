param([string]$Python = "")
$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectRoot
try {
    if (-not $Python) { $Python = Join-Path $projectRoot "venv\Scripts\python.exe" }
    if (-not (Test-Path -LiteralPath core\publisher_key.py)) { throw "Publisher public key is missing" }
    & $Python -m PyInstaller --noconfirm --distpath $projectRoot --workpath .build_tools\publisher packaging\Publisher.spec
    if ($LASTEXITCODE -ne 0) { throw "Publisher executable build failed" }
    $manifest = Get-Content -LiteralPath .build_tools\publisher\Publisher\Analysis-00.toc -Raw
    if ($manifest -match 'signing-key\.dpapi|owner\.amval-license|customer\.amval-license') {
        throw "Private material unexpectedly included in publisher payload"
    }
    $executable = Join-Path $projectRoot "Amval-License-Manager.exe"
    $hash = (Get-FileHash -LiteralPath $executable -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  Amval-License-Manager.exe" | Set-Content -LiteralPath "$executable.sha256" -Encoding ASCII
    Write-Output "Publisher executable ready: $executable"
} finally { Pop-Location }
