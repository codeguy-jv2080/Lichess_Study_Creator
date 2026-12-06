param([string]$Python = '')
$ErrorActionPreference = 'Stop'
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Set-Location -LiteralPath $projectRoot
if (-not $Python) { $Python = Join-Path $projectRoot '.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $Python)) { throw 'Set up the local Python environment first; see README.md.' }
# A failure to enumerate processes is a failure, never permission to assume closed.
$running = @(Get-CimInstance Win32_Process -Filter "Name = 'Lichess Study Creator.exe' OR Name = 'Analyze with Lichess.exe'" -ErrorAction Stop)
if ($running.Count -gt 0) { throw 'Lichess Study Creator is running. Please close it, then build again. No process was stopped.' }
New-Item -ItemType Directory -Path (Join-Path $projectRoot 'build') -Force | Out-Null
& $Python scripts/build_icon.py
if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed. Existing application files have not been updated.' }
& $Python -m pytest -q --basetemp build/test-temp
if ($LASTEXITCODE -ne 0) { throw 'Tests failed. Existing application files have not been updated.' }
& $Python -m PyInstaller --noconfirm --distpath build/compiler --workpath build/pyinstaller 'Lichess Study Creator.spec'
if ($LASTEXITCODE -ne 0) { throw 'Compilation failed.' }
# Recheck immediately before writing the canonical app folder.
$running = @(Get-CimInstance Win32_Process -Filter "Name = 'Lichess Study Creator.exe' OR Name = 'Analyze with Lichess.exe'" -ErrorAction Stop)
if ($running.Count -gt 0) { throw 'Please close Lichess Study Creator before updating it. No files were replaced.' }
& $Python scripts/verify_package.py --assemble
if ($LASTEXITCODE -ne 0) { throw 'Assembly or package validation failed. Do not distribute this build.' }
Write-Output 'Ready: dist\Lichess Study Creator\Lichess Study Creator.exe'
