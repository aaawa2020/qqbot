param([string]$Venv = ".venv")
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path "$Venv/Scripts/python.exe")) { throw 'Run install.cmd first.' }
& "$Venv/Scripts/python.exe" -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw 'Tests failed' }
& "$Venv/Scripts/python.exe" -m PyInstaller --noconfirm --clean --windowed --onedir --name QunBan --icon "$PSScriptRoot/qunban.ico" --distpath release --workpath .build --specpath .build main.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
# Python's runtime DLL may be older than the one required by the Qt wheel.
# Put Qt's matching redistributables at the root before Python loads them.
Get-ChildItem "$Venv/Lib/site-packages/PySide6" -File |
    Where-Object { $_.Name -match '^(MSVCP140|VCRUNTIME140).*\.dll$' } |
    Copy-Item -Destination 'release/QunBan/_internal' -Force
# Qt uses the unversioned Windows ICU API. A vendor ICU found on PATH may
# export only versioned symbols; don't let it shadow Windows' icuuc.dll.
foreach ($taskDll in @('icuuc.dll', 'icudt78.dll')) {
    $taskDllPath = Join-Path 'release/QunBan/_internal' $taskDll
    if (Test-Path $taskDllPath) { Remove-Item -LiteralPath $taskDllPath }
}
$taskSmokeDir = Join-Path (Resolve-Path '.build').Path ('smoke-' + [guid]::NewGuid().ToString('N'))
$taskExe = (Resolve-Path 'release/QunBan/QunBan.exe').Path
$taskOldPlatform = $env:QT_QPA_PLATFORM
try {
    $env:QT_QPA_PLATFORM = 'offscreen'
    $taskProcess = Start-Process -FilePath $taskExe -ArgumentList @('--smoke-test', '--data-dir', ('"' + $taskSmokeDir + '"')) -WindowStyle Hidden -PassThru
    if (-not $taskProcess.WaitForExit(30000)) {
        Stop-Process -Id $taskProcess.Id
        throw 'Executable startup check timed out'
    }
    if ($taskProcess.ExitCode -ne 0 -or -not (Test-Path (Join-Path $taskSmokeDir 'smoke-ok.txt'))) {
        throw "Executable startup check failed. Inspect $taskSmokeDir"
    }
} finally {
    $env:QT_QPA_PLATFORM = $taskOldPlatform
}
$taskLicenseDir = 'release/QunBan/licenses'
New-Item -ItemType Directory -Force $taskLicenseDir | Out-Null
foreach ($taskDist in (Get-ChildItem "$Venv/Lib/site-packages" -Directory -Filter '*.dist-info')) {
    $taskSource = Join-Path $taskDist.FullName 'licenses'
    if (Test-Path $taskSource) {
        Copy-Item -LiteralPath $taskSource -Destination (Join-Path $taskLicenseDir $taskDist.Name) -Recurse -Force
    }
}
Copy-Item README.md,VALIDATION.md,requirements-lock.txt -Destination 'release/QunBan' -Force
Write-Host 'Ready: release/QunBan/QunBan.exe. Distribute the entire QunBan folder.'

