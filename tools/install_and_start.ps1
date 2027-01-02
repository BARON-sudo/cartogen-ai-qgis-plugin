# Installs a computer-use test package on this PC and starts the run: the whole set-up in one step (owner's ask, 2026-12-28: "fully automated live smoke test").
# Put this file, the package zip and its .sha256 file in one folder (Downloads is fine), then right-click this file > Run with PowerShell. Or, in a terminal:
#   powershell -NoProfile -ExecutionPolicy Bypass -File install_and_start.ps1 [-Zip <package zip>] [-Model "Codex CLI"] [-Into C:\RCTest] [-NoStart]
# It: checks the zip's SHA256 against the .sha256 file; unzips it into a NEW folder under -Into (an older copy of the same name is moved aside, never mixed in);
# checks BUILD.txt; writes FIRST_MESSAGE_FILLED.txt with the real package folder and the model, and puts it on the clipboard; starts RUN_EVERYTHING.bat -Fresh once
# (the kit empties its own work folder C:\rc21test itself). What is left for a person: paste the first message into a new Haiku chat and click Allow on its prompts.
param([string]$Zip = "", [string]$Model = "Codex CLI", [string]$Into = "C:\RCTest", [switch]$NoStart)
$ErrorActionPreference = "Stop"
function Say($m) { Write-Host $m }
function Done($code) { if ($Host.Name -eq "ConsoleHost" -and -not $env:CARTOGEN_NO_PAUSE) { Read-Host "Press Enter to close this window" | Out-Null }; exit $code }

try {
    if (-not $Zip) {
        # Right-click > Run with PowerShell passes no arguments: take the newest package zip next to this script, else in Downloads.
        $places = @($PSScriptRoot, (Join-Path $env:USERPROFILE "Downloads"))
        $found = $places | Where-Object { $_ -and (Test-Path $_) } | ForEach-Object { Get-ChildItem $_ -Filter "cartogen_ai_*.zip" -File } |
            Where-Object { $_.Name -notmatch "^cartogen_ai_v\d" } | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if (-not $found) { throw "no cartogen_ai_*.zip package next to this script or in Downloads; pass -Zip <path>" }
        $Zip = $found.FullName
    }
    if (-not (Test-Path $Zip)) { throw "no such file: $Zip" }
    $Zip = (Resolve-Path $Zip).Path
    Say "package zip: $Zip"
    $actual = (Get-FileHash -Algorithm SHA256 $Zip).Hash.ToLower()
    $shaFile = "$Zip.sha256"
    if (Test-Path $shaFile) {
        $want = ((Get-Content $shaFile -Raw).Trim() -split "\s+")[0].ToLower()
        if ($want -ne $actual) { throw "the SHA256 does not match $([IO.Path]::GetFileName($shaFile)): the download is incomplete or another file. Download it again." }
        Say "SHA256 checked: $actual"
    } else { Say "WARNING: no .sha256 file next to the zip; its SHA256 is $actual (compare it with the one in the project files)" }
    Unblock-File -Path $Zip                     # a downloaded zip passes its 'from the internet' mark to every file in it; RUN_EVERYTHING.bat would then ask Run or Cancel

    $name = [IO.Path]::GetFileNameWithoutExtension($Zip)
    New-Item -ItemType Directory -Force -Path $Into | Out-Null
    $target = Join-Path $Into $name
    if (Test-Path $target) {
        $old = "{0}_old_{1}" -f $target, (Get-Date -Format yyyyMMdd_HHmmss)
        Rename-Item -Path $target -NewName (Split-Path $old -Leaf)
        Say "an earlier copy of this package was moved aside to $old"
    }
    Expand-Archive -Path $Zip -DestinationPath $target
    $pkg = Get-ChildItem $target -Directory | Where-Object { Test-Path (Join-Path $_.FullName "RUN_EVERYTHING.bat") } | Select-Object -First 1
    if (-not $pkg) { throw "the zip holds no package folder with RUN_EVERYTHING.bat" }
    $pkg = $pkg.FullName
    $build = (Get-Content (Join-Path $pkg "BUILD.txt") -Raw).Trim()
    Say "package folder: $pkg"
    Say "BUILD.txt: $build"

    $msg = Get-Content (Join-Path $pkg "FIRST_MESSAGE.txt") -Raw
    $placeholder = "<PASTE THE FULL PATH OF THE NEW, FRESHLY UNZIPPED cartogen_ai_computer_use FOLDER HERE>"
    if (-not $msg.Contains($placeholder)) { throw "FIRST_MESSAGE.txt has no package-folder placeholder: this is not a package made for this script" }
    $msg = $msg.Replace($placeholder, "$pkg`r`nRESULTS FOLDER: $pkg\results  (every results\ path below means this folder; the report, the result lines and the evidence for each row are saved here)")
    $msg = $msg.Replace("<NAME OF THE MODEL OR CLI CONNECTION ALREADY SET UP IN CARTOGEN AI>", $Model)
    $filled = Join-Path $pkg "FIRST_MESSAGE_FILLED.txt"
    Set-Content -Path $filled -Value $msg -Encoding UTF8
    try { Set-Clipboard -Value $msg; Say "the filled first message is on the clipboard (also in $filled)" } catch { Say "could not use the clipboard: open $filled and copy it from there" }

    if ($NoStart) { Say "not started (-NoStart): double-click RUN_EVERYTHING.bat in $pkg when you are ready"; Done 0 }
    if (Get-Process -Name "qgis-bin" -ErrorAction SilentlyContinue) {
        Say "QGIS is open. Close it (File > Exit), then double-click RUN_EVERYTHING.bat in $pkg. Nothing was started."
        Done 3
    }
    Start-Process -FilePath (Join-Path $pkg "RUN_EVERYTHING.bat") -ArgumentList "-Fresh" -WorkingDirectory $pkg
    Say ""
    Say "RUN_EVERYTHING started in its own window. Leave it open."
    Say "Next: open a new Haiku chat and paste (Ctrl+V) the first message. Stay a few minutes to click Allow on its app prompts."
    Done 0
} catch {
    Say ""
    Say "STOPPED: $($_.Exception.Message)"
    Done 1
}
