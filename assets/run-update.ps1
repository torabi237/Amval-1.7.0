param([int]$ParentPid, [string]$Installer, [string]$InstallDirectory, [string]$ExpectedHash)
$ErrorActionPreference = "Stop"
try {
    $parentProcess = Get-Process -Id $ParentPid -ErrorAction SilentlyContinue
    if ($parentProcess) {
        if (-not $parentProcess.WaitForExit(60000)) { throw "Application did not close; update cancelled." }
    }
    if ((Get-FileHash -LiteralPath $Installer -Algorithm SHA256).Hash.ToLowerInvariant() -ne $ExpectedHash) {
        throw "Update payload changed after signature verification."
    }
    if (-not (Test-Path -LiteralPath (Join-Path $InstallDirectory "Amval.exe"))) {
        throw "Application installation was not found."
    }
    $setupProcess = Start-Process -FilePath $Installer -ArgumentList "/D=$InstallDirectory" -PassThru -Wait
    if ($setupProcess.ExitCode -ne 0) { throw "Installer returned $($setupProcess.ExitCode)." }
} catch {
    $_.Exception.Message | Set-Content -LiteralPath (Join-Path $PSScriptRoot "last-update-error.txt") -Encoding UTF8
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, "Amval update failed") | Out-Null
    exit 1
}
