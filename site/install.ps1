# shrk installer for Windows (PowerShell 5.1 or 7).
#
#   irm https://www.shrk.online/install.ps1 | iex
#
# Installs the standalone shrk.exe (no Python needed) for the current user:
#   - %LOCALAPPDATA%\Programs\shrk\shrk.exe
#   - adds that folder to your *user* PATH (no admin rights needed)
#   - a Start Menu shortcut (opens in Windows Terminal when it's installed)
# Run it again to update.
#
# Options (set before running):
#   $env:SHRK_VERSION = "v0.1.0"     a specific release (default: latest)
#   $env:SHRK_ZIP_URL = "<url>"      download the zip from this URL instead

function Install-Shrk {
    # Everything lives in this function so `iex` doesn't leak settings into
    # your session, and errors stop the install without closing the window.
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"  # Invoke-WebRequest is very slow with the progress bar
    Set-StrictMode -Version 2.0

    $Repo = "w7llywonka/shrk"
    $Asset = "shrk-windows-x86_64.zip"
    $InstallDir = Join-Path $env:LOCALAPPDATA "Programs\shrk"
    $Exe = Join-Path $InstallDir "shrk.exe"

    function Ok([string]$Text) { Write-Host "  * " -ForegroundColor Green -NoNewline; Write-Host $Text }
    function Warn([string]$Text) { Write-Host "  o " -ForegroundColor Yellow -NoNewline; Write-Host $Text }

    Write-Host ""
    Write-Host "shrk installer" -ForegroundColor Cyan

    if (-not [Environment]::Is64BitOperatingSystem) {
        throw "shrk needs 64-bit Windows."
    }

    # GitHub needs TLS 1.2; older Windows PowerShell 5.1 setups don't enable it by default.
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

    $ZipUrl = [Environment]::GetEnvironmentVariable("SHRK_ZIP_URL")
    $WantVersion = [Environment]::GetEnvironmentVariable("SHRK_VERSION")
    if ($ZipUrl) {
        $Url = $ZipUrl
    } elseif ($WantVersion) {
        $Url = "https://github.com/$Repo/releases/download/$WantVersion/$Asset"
    } else {
        $Url = "https://github.com/$Repo/releases/latest/download/$Asset"
    }

    $Tmp = Join-Path ([IO.Path]::GetTempPath()) ("shrk-install-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $Tmp | Out-Null
    try {
        # --- download + verify -------------------------------------------
        $Zip = Join-Path $Tmp $Asset
        Write-Host "  Downloading $Url"
        Invoke-WebRequest -Uri $Url -OutFile $Zip -UseBasicParsing

        $SumFile = Join-Path $Tmp "$Asset.sha256"
        $HaveSum = $true
        try {
            Invoke-WebRequest -Uri "$Url.sha256" -OutFile $SumFile -UseBasicParsing
        } catch {
            $HaveSum = $false
        }
        if ($HaveSum) {
            $Want = ((Get-Content -Path $SumFile -Raw).Trim() -split '\s+')[0].ToLowerInvariant()
            $Got = (Get-FileHash -Path $Zip -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($Want -ne $Got) { throw "Checksum mismatch for $Asset (expected $Want, got $Got)." }
            Ok "checksum verified"
        } else {
            Warn "no checksum published for this download; skipping verification"
        }

        $Extract = Join-Path $Tmp "x"
        Expand-Archive -Path $Zip -DestinationPath $Extract -Force
        $NewExe = Get-ChildItem -Path $Extract -Recurse -Filter "shrk.exe" | Select-Object -First 1
        if (-not $NewExe) { throw "The download doesn't contain shrk.exe." }

        # --- install (works while an old shrk.exe is still running) ------
        New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
        # leftovers from earlier updates (deletable once those shrk.exe processes have exited)
        Get-ChildItem -Path $InstallDir -Filter "shrk.exe.*.old" -ErrorAction SilentlyContinue |
            Remove-Item -Force -ErrorAction SilentlyContinue
        if (Test-Path $Exe) {
            # a running exe can be renamed but not overwritten
            $Old = "$Exe." + [Guid]::NewGuid().ToString("N") + ".old"
            Move-Item -Path $Exe -Destination $Old
            Remove-Item -Force $Old -ErrorAction SilentlyContinue
        }
        Copy-Item -Force -Path $NewExe.FullName -Destination $Exe
        foreach ($Doc in @("README.md", "LICENSE")) {
            $Src = Join-Path $NewExe.DirectoryName $Doc
            if (Test-Path $Src) { Copy-Item -Force -Path $Src -Destination (Join-Path $InstallDir $Doc) }
        }
        $Version = (& $Exe --version) -join " "
        Ok "installed $Version -> $Exe"
    } finally {
        Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
    }

    # --- user PATH (registry value kept as REG_EXPAND_SZ, %VARS% intact) ----
    $Key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment", $true)
    try {
        $UserPath = [string]$Key.GetValue("Path", "", [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
        $Entries = @($UserPath -split ";" | Where-Object { $_ -ne "" })
        $Present = $Entries | Where-Object {
            [Environment]::ExpandEnvironmentVariables($_).TrimEnd("\") -ieq $InstallDir.TrimEnd("\")
        }
        if (-not $Present) {
            $Kind = [Microsoft.Win32.RegistryValueKind]::ExpandString
            if ($Key.GetValueNames() -contains "Path") { $Kind = $Key.GetValueKind("Path") }
            $Key.SetValue("Path", (($Entries + $InstallDir) -join ";"), $Kind)
            # tell Explorer and new terminals that the environment changed (broadcasts WM_SETTINGCHANGE)
            [Environment]::SetEnvironmentVariable("SHRK_INSTALL_REFRESH", "1", "User")
            [Environment]::SetEnvironmentVariable("SHRK_INSTALL_REFRESH", $null, "User")
            Ok "added $InstallDir to your user PATH"
        } else {
            Ok "$InstallDir is already on your user PATH"
        }
    } finally {
        $Key.Close()
    }
    if (-not (($env:Path -split ";") -contains $InstallDir)) {
        $env:Path = "$InstallDir;$env:Path"  # this window too
    }

    # --- icon + Start Menu shortcut ----------------------------------------
    $Icon = Join-Path $InstallDir "shrk.ico"
    try {
        & $Exe --write-icon $Icon | Out-Null
    } catch {
        Warn "couldn't write shrk.ico; using the exe's icon"
    }
    if (-not (Test-Path $Icon)) { $Icon = $Exe }
    $Programs = [Environment]::GetFolderPath("Programs")  # %APPDATA%\Microsoft\Windows\Start Menu\Programs
    $Lnk = Join-Path $Programs "shrk.lnk"
    $Wt = Get-Command "wt.exe" -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $Shell = New-Object -ComObject WScript.Shell
    $Shortcut = $Shell.CreateShortcut($Lnk)
    if ($Wt) {
        $Shortcut.TargetPath = $Wt.Path
        $Shortcut.Arguments = "--title shrk -d `"$env:USERPROFILE`" `"$Exe`""
        $Where = "Windows Terminal"
    } else {
        $Shortcut.TargetPath = $Exe
        $Shortcut.Arguments = ""
        $Where = "a console window"
    }
    $Shortcut.WorkingDirectory = $env:USERPROFILE
    $Shortcut.IconLocation = "$Icon,0"
    $Shortcut.Description = "Claude, ChatGPT, Gemini, OpenRouter and local models in one terminal"
    $Shortcut.Save()
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($Shell)
    Ok "added shrk to the Start Menu (opens in $Where)"

    # --- subscription engines ------------------------------------------------
    Write-Host ""
    Write-Host "Subscription engines " -NoNewline
    Write-Host "(the official CLIs; shrk runs them in the background)" -ForegroundColor DarkGray

    function Have([string]$Name) {
        return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
    }

    $ClaudeExe = Join-Path $env:USERPROFILE ".local\bin\claude.exe"
    if ((Have "claude") -or (Test-Path $ClaudeExe)) {
        Ok "Claude Code      -> Claude Pro/Max  (sign in: /login claude)"
    } else {
        Warn "Claude Code      -> irm https://claude.ai/install.ps1 | iex   (needs Git for Windows)"
    }

    $NodeMajor = 0
    if (Have "node") {
        try { $NodeMajor = [int](& node -p "process.versions.node.split('.')[0]") } catch { $NodeMajor = 0 }
    }
    if ($NodeMajor -lt 20) {
        Warn "Node 20+         -> needed for the ChatGPT and Gemini engines: winget install OpenJS.NodeJS.LTS"
    } else {
        Ok "node $(& node -v)"
    }
    if (Have "codex") {
        Ok "Codex CLI        -> ChatGPT Plus/Pro  (sign in: /login chatgpt)"
    } else {
        Warn "Codex CLI        -> npm install -g @openai/codex"
    }
    if (Have "gemini") {
        Ok "Gemini CLI       -> Google account / AI Pro  (sign in: /login gemini)"
    } else {
        Warn "Gemini CLI       -> npm install -g @google/gemini-cli"
    }
    if (Have "ollama") {
        Ok "Ollama           -> local models"
    } else {
        Write-Host "  o Ollama (optional) -> https://ollama.com/download/windows" -ForegroundColor DarkGray
    }

    Write-Host ""
    Write-Host "Run " -NoNewline
    Write-Host "shrk" -ForegroundColor Cyan -NoNewline
    Write-Host " in a new terminal, or open shrk from the Start Menu."
}

Install-Shrk
