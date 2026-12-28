# Runs the whole computer-use test and brings QGIS back after a crash. Started by RUN_EVERYTHING.bat; keep its window open.
#   1. the program-checked rows (no agent), 2. QGIS with the evidence watcher, restarted up to 40 times while rows are still unfinished, 3. the report.
# Limits so an unattended run can never loop for ever (added 2026-12-19 for the L1-L6 package; 0 = off, the old behaviour):
#   -MaxMinutes   stop the whole run after this many minutes (QGIS is closed, the report is still written)
#   -StallMinutes if nothing under the open row's output folder (project, plugin evidence, exports) changed for this long, tools\stall_check.py writes the row's result line, so the run moves on
#   -RowMaxMinutes a row still open after this long gets its line written the same way, however busy it is
#                 (a row that sent requests to the plugin is PARTIAL, one that sent none is SKIP; the 2026-12-20 run lost three rows to a SKIP written while the plugin was still answering)
#                 A row that stalled with NO request is not skipped any more (PLAN-108): the run is paused (results\PAUSED.json, a banner on CARD.md) and the row stays open, because in the
#                 rc22 re-check run of 2026-12-20 L2, L3 and L4 were written SKIP while the tester was waiting for the owner's answer. The pause ends when the row's folder changes again.
#   -GiveUpMinutes stop the run (QGIS closed, report written) when such a pause made by the supervisor has lasted this long: the tester is gone. 0 = off. A pause the TESTER wrote
#                 ('ROW | PAUSE | why' in RESULT.txt: usage limit, waiting for the owner) is never ended by this; only -MaxMinutes ends it.
#   -MaxStarts    how many times QGIS may be started (the default 40 is the old value)
#   -MinutesPerPrompt a row's own limit is at least this many minutes per numbered prompt of its card (PLAN-109: E6 has 16 prompts and was cut at 50 minutes). 0 = off
#   -MaxPausedMinutes paused time (results\PAUSED.json) does not count toward -MaxMinutes, up to this many minutes (PLAN-109: a quota pause of a few hours used to end the run)
#   -SkipModelCheck do not run tools\model_preflight.py before QGIS starts (it asks the plugin's model connection one tiny question and stops here if it cannot answer, PLAN-108)
param([Parameter(Mandatory = $true)][string]$Pkg, [int]$MaxMinutes = 0, [int]$StallMinutes = 0, [int]$RowMaxMinutes = 0, [int]$MaxStarts = 40, [int]$GiveUpMinutes = 40, [switch]$SkipModelCheck, [int]$MinutesPerPrompt = 0, [int]$MaxPausedMinutes = 480)
$ErrorActionPreference = "Continue"
$results = Join-Path $Pkg "results"
New-Item -ItemType Directory -Force -Path $results | Out-Null
$log = Join-Path $results "supervisor.log"
function Log($m) { $line = "$(Get-Date -Format s) $m"; Write-Host $line; Add-Content -Path $log -Value $line }

# One run per package (Haiku run of 2026-12-28: RUN_EVERYTHING was started twice, two QGIS windows ran the same rows and fought over the results folder). This window holds
# results\RUN.lock open, unshared, until it ends; Windows lets go of it when the window closes, even after a crash, so a leftover file never blocks the next run.
try { $script:runLock = [System.IO.File]::Open((Join-Path $results "RUN.lock"), [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None) }
catch {
    Write-Host ""
    Write-Host "ANOTHER RUN_EVERYTHING IS ALREADY RUNNING FOR THIS PACKAGE. Use its window and its QGIS. This window stops now and changes nothing."
    exit 4
}

# A new RUN_EVERYTHING carries on where the last one stopped (PLAN-108): a TESTER_GONE.txt or a pause the supervisor made belong to the run that ended, so they are moved aside
# here; otherwise the first check below would stop this run at once. A pause the TESTER wrote is kept: it ends only when the tester writes 'ROW | RESUME | ...' (CARD.md says so).
$gone = Join-Path $results "TESTER_GONE.txt"
if (Test-Path $gone) { Move-Item -Force $gone (Join-Path $results ("TESTER_GONE_{0}.txt" -f (Get-Date -Format yyyyMMdd_HHmmss))); Log "an earlier run had stopped because the tester was gone: continuing" }
$pausedFile = Join-Path $results "PAUSED.json"
if ((Test-Path $pausedFile) -and ((Get-Content $pausedFile -Raw) -match '"by":\s*"supervisor"')) { Move-Item -Force $pausedFile (Join-Path $results ("PAUSED_{0}.json" -f (Get-Date -Format yyyyMMdd_HHmmss))); Log "cleared the supervisor's pause from the earlier run" }

$qgis = @("C:\Program Files\QGIS 4.2.3") + @(Get-ChildItem "C:\Program Files" -Directory -Filter "QGIS*" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }) |
    Where-Object { Test-Path (Join-Path $_ "bin\qgis-bin.exe") } | Select-Object -First 1
if (-not $qgis) { Log "QGIS not found under C:\Program Files"; exit 2 }
Log "QGIS folder: $qgis"

# LR-16: Haiku's screenshot tool cannot save files, so the supervisor (outside QGIS) saves its own pictures: one a minute and one whenever
# a new result line appears in RESULTS_GUI.csv. A failure here must never stop the run, so every step is wrapped.
$timedDir = Join-Path $results "screens\timed"
function Capture($why) {
    try {
        Add-Type -AssemblyName System.Windows.Forms, System.Drawing
        New-Item -ItemType Directory -Force -Path $timedDir | Out-Null
        $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
        $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
        $bmp.Save((Join-Path $timedDir ("{0}_{1}.png" -f (Get-Date -Format yyyyMMdd_HHmmss), $why)))
        $g.Dispose(); $bmp.Dispose()
    } catch { Log "timed screenshot failed: $($_.Exception.Message)" }
}
function ResultLines { $c = Join-Path $results "RESULTS_GUI.csv"; if (Test-Path $c) { return @(Get-Content $c).Count } else { return 0 } }

function Unfinished {
    $cards = Get-Content (Join-Path $Pkg "cards.json") -Raw | ConvertFrom-Json
    $csv = Join-Path $results "RESULTS_GUI.csv"
    $done = @{}
    if (Test-Path $csv) { Import-Csv $csv | ForEach-Object { if ($_.evidence_error -eq "interrupted") { $done.Remove($_.row) } else { $done[$_.row] = $true } } }     # a row cut short by a crash is offered again (twice at most)
    return @($cards | Where-Object { $_.can_run -and -not $done.ContainsKey($_.id) })
}

$runStart = Get-Date
$script:pausedSeconds = 0.0
$script:lastTick = Get-Date
function CountPause {
    # Called every 2 seconds while QGIS runs: time spent paused is added up so it does not count toward -MaxMinutes (capped by -MaxPausedMinutes, so a pause nobody ends cannot run for ever).
    $t = Get-Date
    if (Test-Path (Join-Path $results "PAUSED.json")) { $script:pausedSeconds += ($t - $script:lastTick).TotalSeconds }
    $script:lastTick = $t
}
function OverTime {
    $paused = [Math]::Min($script:pausedSeconds, $MaxPausedMinutes * 60)
    return ($MaxMinutes -gt 0 -and (((Get-Date) - $runStart).TotalSeconds - $paused) -ge $MaxMinutes * 60)
}

# PLAN-108: the rc22 re-check run ran out of model quota after eight rows (Codex, then Antigravity) and every row after that was lost. Check the connection the plugin will use
# BEFORE the first row: one tiny question through the plugin's own client, the same check as Check connection in Settings > Connections. If it cannot answer, stop here and say why
# (the words also go on top of C:\rc21test\CARD.md, where the tester looks); nothing is skipped and nothing is started.
if (-not $SkipModelCheck) {
    Log "checking the model connection the plugin will use (one tiny question, up to 4 minutes, one retry)"
    $said = (& (Join-Path $qgis "bin\python-qgis.bat") (Join-Path $Pkg "tools\model_preflight.py") $Pkg 2>&1 | Out-String)
    $code = $LASTEXITCODE
    foreach ($line in ($said -split "`n" | Where-Object { $_ -match "MODEL CHECK" })) { Log $line.Trim() }
    # PLAN-109 F5: the printed marker decides, not only the exit code: whether python-qgis.bat passes exit code 3 back to PowerShell has not been seen on Windows.
    if ($code -eq 3 -or $said -match "MODEL CHECK FAILED") {
        Write-Host ""
        Write-Host "MODEL CHECK FAILED: the plugin's model connection did not answer (see results\MODEL_CHECK.txt). Nothing was run and nothing was skipped."
        Write-Host "Fix the connection (wait for the usage limit to reset, or pick a working one in Settings > Connections), then double-click RUN_EVERYTHING.bat again."
        exit 3
    }
}

if ((Test-Path (Join-Path $Pkg "docs\AGENT_RUN_ROWS.json")) -and -not (Test-Path (Join-Path $results "RESULTS.csv"))) {
    Log "running the program-checked rows"
    & (Join-Path $qgis "bin\python-qgis.bat") (Join-Path $Pkg "tools\run_smoke_headless.py") --out $results --plugin-src (Join-Path $Pkg "plugin") --rows-file (Join-Path $Pkg "docs\AGENT_RUN_ROWS.json") *> (Join-Path $results "headless.log")
    Log "program-checked rows finished, exit code $LASTEXITCODE (see results\headless.log, SUMMARY.md)"
}

if (-not (Test-Path (Join-Path $results "crisis\RESULTS.csv"))) {
    Log "running the live crisis scenarios (real data, a snapshot only where a service fails)"
    & (Join-Path $qgis "bin\python-qgis.bat") (Join-Path $Pkg "tools\crisis_scenarios.py") --out (Join-Path $results "crisis") --plugin-src (Join-Path $Pkg "plugin") *> (Join-Path $results "crisis.log")
    Log "live crisis scenarios finished, exit code $LASTEXITCODE (see results\crisis.log, results\crisis\SUMMARY.md)"
}

$env:CARTOGEN_SMOKE_DIR = $Pkg
$reported = $false
$allDoneAt = $null
function WriteReport($why) {
    Log "writing the report ($why)"
    & (Join-Path $qgis "bin\python-qgis.bat") (Join-Path $Pkg "tools\analyze_smoke_run.py") $results (Join-Path $Pkg "cards.json") *> (Join-Path $results "analyze.log")
    # LR-24: tool calls, first tool and tokens per request, read from the plugin's own evidence folders (they exist only for a SAVED project).
    & (Join-Path $qgis "bin\python-qgis.bat") (Join-Path $Pkg "tools\request_costs.py") $results --out (Join-Path $results "request_costs.md") *> (Join-Path $results "request_costs.log")
}

for ($i = 1; $i -le $MaxStarts; $i++) {
    if (OverTime) { Log "time limit of $MaxMinutes minutes reached: stopping"; break }
    if (Test-Path (Join-Path $results "TESTER_GONE.txt")) { Log "the tester has stopped working: not starting QGIS again"; break }
    $left = Unfinished
    if ($left.Count -eq 0) { Log "every runnable row has a result"; break }
    Log "starting QGIS, attempt $i, rows left: $($left.Count)"
    $startLog = Join-Path $results "watcher.log"
    $mark = 0
    if (Test-Path $startLog) { $mark = @(Get-Content $startLog).Count }
    $p = Start-Process -FilePath (Join-Path $qgis "bin\qgis-bin.exe") -ArgumentList @("--code", "`"$Pkg\tools\smoke_watch_start.py`"", "`"$Pkg\3_test_files\smoke_start.qgz`"") -PassThru -WindowStyle Maximized
    $started = Get-Date; $checked = $false; $lastShot = Get-Date; $lines = ResultLines; $script:lastTick = Get-Date
    $lastCheck = Get-Date
    while (-not $p.WaitForExit(2000)) {
        $now = Get-Date
        CountPause
        if (OverTime) { Log "time limit of $MaxMinutes minutes reached: closing QGIS"; Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue; break }
        # Once a minute, outside QGIS: has the open row stalled or run out of time? The decision (and the result line) is made by tools\stall_check.py, which is unit-tested; this only calls it.
        if (($StallMinutes -gt 0 -or $RowMaxMinutes -gt 0) -and ($now - $lastCheck).TotalSeconds -ge 60) {
            $lastCheck = $now
            try {
                $said = (& (Join-Path $qgis "bin\python-qgis.bat") (Join-Path $Pkg "tools\stall_check.py") $results --stall-minutes $StallMinutes --row-max-minutes $RowMaxMinutes --give-up-minutes $GiveUpMinutes --minutes-per-prompt $MinutesPerPrompt 2>&1 | Out-String)
                foreach ($word in @("WROTE", "PAUSED", "RESUMED")) {
                    if ($said -match $word) { Log ("STALL CHECK: " + (($said -split "`n" | Where-Object { $_ -match $word } | Select-Object -First 1).Trim())) }
                }
                if ($said -match "TESTER GONE") { Log "the tester has stopped working (see results\\TESTER_GONE.txt): closing QGIS and writing the report"; Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue; break }
            } catch { Log "stall check failed: $($_.Exception.Message)" }
        }
        if (-not $checked -and ($now - $started).TotalSeconds -ge 90) {
            $checked = $true
            $fresh = @(Get-Content $startLog -ErrorAction SilentlyContinue | Select-Object -Skip $mark)
            if (@($fresh | Where-Object { $_ -like "*watcher running*" }).Count -eq 0) { Log "WARNING: QGIS has run 90 s but the evidence watcher did not report that it was running; read results\watcher.log and results\dock_errors.txt" } else { Log "the card dock reported that it was shown" }
        }
        $now2 = ResultLines
        if ($now2 -ne $lines) {
            $lines = $now2; $lastShot = $now; Capture "row_change"
            # PLAN-108: the watcher never closes QGIS, so the report used to be written only after someone closed it, and the tester (not allowed to run ANALYZE.bat) never saw it.
            if (-not $reported -and -not $allDoneAt -and (Unfinished).Count -eq 0) { $allDoneAt = $now }
        }
        # PLAN-109 F2: wait until the watcher has taken the last row's evidence (the row driver removes ACTIVE_ROW.json when it closes the row), at most 2 minutes; a report written at
        # the moment of the last line marked that row's PASS as UNSUPPORTED because its picture and layer list did not exist yet.
        if ($allDoneAt -and -not $reported -and ((-not (Test-Path (Join-Path $results "ACTIVE_ROW.json"))) -or ($now - $allDoneAt).TotalSeconds -ge 120)) {
            $reported = $true; WriteReport "every runnable row has a result and its evidence; QGIS stays open"; Log "REPORT READY: results\REPORT.md (close QGIS when you are done; this window then finishes)"
        }
        elseif (($now - $lastShot).TotalSeconds -ge 60) { $lastShot = $now; Capture "timer" }
    }
    Log "QGIS exited, code $($p.ExitCode)"
    Get-Process -Name "qgiscrashhandler" -ErrorAction SilentlyContinue | Stop-Process -Force      # the crash window would otherwise sit there and block the next start
    Start-Sleep -Seconds 5
}

WriteReport "the run is over"
Log "done: open results\REPORT.md (and results\request_costs.md for tool calls and tokens per request)"
