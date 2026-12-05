param([string]$Python = "", [string]$MakeNSIS = "", [switch]$SignUpdate, [switch]$UpdateOnly)
$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectRoot
try {
    if (-not $Python) { $Python = Join-Path $projectRoot "venv\Scripts\python.exe" }
    if (-not $MakeNSIS) { $MakeNSIS = Join-Path $projectRoot ".build_tools\nsis-3.11\makensis.exe" }
    if (-not (Test-Path -LiteralPath $Python)) { throw "Python build environment was not found: $Python" }
    if (-not (Test-Path -LiteralPath $MakeNSIS)) { throw "NSIS compiler was not found. Supply -MakeNSIS with its path." }
    if (-not (Test-Path -LiteralPath core\publisher_key.py)) { throw "Run scripts/publisher.py init before building." }
    $version = & $Python -c "from core.product import VERSION; print(VERSION)"
    if ($LASTEXITCODE -ne 0) { throw "Invalid product version" }
    & $Python scripts\write_version_info.py
    if ($LASTEXITCODE -ne 0) { throw "Version metadata generation failed" }
    New-Item -ItemType Directory -Force -Path (Join-Path $projectRoot "release") | Out-Null
    & $Python scripts\make_icon.py
    if ($LASTEXITCODE -ne 0) { throw "Icon rendering failed" }
    & $Python scripts\collect_licenses.py
    if ($LASTEXITCODE -ne 0) { throw "Dependency notice collection failed" }
    & $Python -m PyInstaller --noconfirm --distpath dist --workpath .build_tools\pyinstaller packaging\Amval.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
    # Ensure that no personal database has accidentally entered the payload.
    $databases = @(Get-ChildItem -LiteralPath dist\Amval -Recurse -File | Where-Object Extension -In ".db", ".sqlite", ".sqlite3", ".dpapi", ".pem", ".amval-license")
    if ($databases.Count) { throw "Personal database found in package payload" }
    $setupFolder = Join-Path $projectRoot "release"
    if ($UpdateOnly) {
        $setupFolder = Join-Path $projectRoot ".build_tools\update-payload-$version"
        New-Item -ItemType Directory -Force -Path $setupFolder | Out-Null
    }
    $setup = Join-Path $setupFolder "Amval-Setup-$version-x64.exe"
    & $MakeNSIS /INPUTCHARSET UTF8 "/DPROJECT_DIR=$projectRoot" "/DOUTPUT_FILE=$setup" packaging\installer.nsi
    if ($LASTEXITCODE -ne 0) { throw "NSIS failed" }
    $hash = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $([IO.Path]::GetFileName($setup))" | Set-Content -LiteralPath "$setup.sha256" -Encoding ASCII
    if ($UpdateOnly) { Write-Output "Internal update payload ready: $setup" }
    else { Write-Output "Installer ready: $setup" }
    if ($SignUpdate -or $UpdateOnly) {
        & $Python scripts\publisher.py update --setup $setup --output "release\Amval-Update-$version.amval-update"
        if ($LASTEXITCODE -ne 0) { throw "Update package signing failed" }
    }
} finally { Pop-Location }
