# Build the Windows release artifact into dist\:
#   shrk-windows-x86_64.zip   standalone shrk.exe (no Python needed) + README.md + LICENSE
#
# Usage (Windows PowerShell 5.1 or PowerShell 7, 64-bit Python 3.10+ on PATH):
#   .\packaging\build.ps1
#   .\packaging\build.ps1 -Python C:\Python312\python.exe
# Wheel/sdist are built on Linux (packaging/build.sh); they are the same on every OS.
[CmdletBinding()]
param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    # tools log to stderr; don't let Windows PowerShell 5.1 turn that into a terminating error
    $ErrorActionPreference = "Continue"
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "'$Exe $($Arguments -join ' ')' failed with exit code $LASTEXITCODE"
    }
}

function Say([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }

$Venv = Join-Path $Root "build\venv-win"
$VPy = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $VPy)) {
    Say "creating build venv in $Venv"
    Invoke-Checked $Python @("-m", "venv", $Venv)
}
Invoke-Checked $VPy @("-m", "pip", "install", "--quiet", "--upgrade", "pip")
# keyring -> API keys go to Windows Credential Manager instead of a file
Invoke-Checked $VPy @("-m", "pip", "install", "--quiet", ".[keyring]", "pyinstaller")

Say "building shrk.exe with PyInstaller"
$Work = Join-Path $Root "build\pyinstaller"
if (Test-Path $Work) { Remove-Item -Recurse -Force $Work }
Invoke-Checked $VPy @(
    "-m", "PyInstaller", "--noconfirm", "--clean",
    "--distpath", (Join-Path $Work "dist"),
    "--workpath", (Join-Path $Work "work"),
    (Join-Path $Root "packaging\shrk.spec")
)

$Exe = Join-Path $Work "dist\shrk.exe"
Invoke-Checked $Exe @("--version")
Invoke-Checked $Exe @("--write-icon", (Join-Path $Work "icon-check.ico"))

$Name = "shrk-windows-x86_64"
Say "packaging $Name.zip"
$StageRoot = Join-Path $Root "build\stage"
$Stage = Join-Path $StageRoot $Name
$Dist = Join-Path $Root "dist"
if (Test-Path $StageRoot) { Remove-Item -Recurse -Force $StageRoot }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null
New-Item -ItemType Directory -Force -Path $Dist | Out-Null
Copy-Item -Path $Exe, (Join-Path $Root "README.md"), (Join-Path $Root "LICENSE") -Destination $Stage

$Zip = Join-Path $Dist "$Name.zip"
if (Test-Path $Zip) { Remove-Item -Force $Zip }
Compress-Archive -Path (Join-Path $Stage "*") -DestinationPath $Zip
$Hash = (Get-FileHash -Path $Zip -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -Path "$Zip.sha256" -Value "$Hash  $Name.zip" -Encoding Ascii

Say "done"
Get-ChildItem $Dist | Format-Table Name, Length
