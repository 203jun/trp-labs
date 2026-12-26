# DB 백업 (Windows). data\backups\trp_YYYYMMDD_HHMM.db.gz, 최근 2개 보관
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
$log = "$root\logs\backup_$(Get-Date -Format yyyyMMdd).log"
& $py -m backend.collector.cli db-backup @args *>&1 | Tee-Object -FilePath $log -Append
$rc = $LASTEXITCODE
if ($rc -ne 0) { & $py -m backend.collector.cli telegram-alert "DB 백업" --rc $rc --log $log *>&1 | Add-Content $log }   # 실패만 한 통
exit $rc
