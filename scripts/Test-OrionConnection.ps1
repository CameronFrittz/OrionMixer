<#
  Test-OrionConnection.ps1  --  read-only connectivity check for Orion Studio Synergy Core
  using diafebus/Antelope-Ctl on Windows.

  What it does:
    1. Uses the pinned Antelope-Ctl submodule in ..\vendor (initialises it if needed)
    2. Stops Antelope-Manager-Service and closes the Launcher (they hold the HID handle exclusively)
    3. Runs ONLY read-only commands: identity, sample-rate, status, bus-status, mix-status, matrix-status
    4. Restarts Antelope-Manager-Service no matter what happens (finally block)
    5. Writes everything to orion-smoke-test.log next to this script

  Nothing is written to the device. Audio is not affected beyond the Launcher being closed briefly.

  Run from an *elevated* PowerShell (needed to stop/start the service):
    Set-ExecutionPolicy -Scope Process Bypass
    .\scripts\Test-OrionConnection.ps1
#>

$ErrorActionPreference = 'Stop'
$here    = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo    = Join-Path $here '..\vendor\Antelope-Ctl'
$log     = Join-Path $here 'orion-smoke-test.log'
$service = 'Antelope-Manager-Service'
$profile = 'profiles\orion_studio_sc.json'

function Log($msg) { $msg | Tee-Object -FilePath $log -Append }

# --- preflight -------------------------------------------------------------
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
           ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw 'Run this from an elevated (Administrator) PowerShell.' }

$py = Get-Command py -ErrorAction SilentlyContinue
if ($py) { $pyExe = 'py'; $pyArgs = @('-3') } elseif (Get-Command python -ErrorAction SilentlyContinue) { $pyExe = 'python'; $pyArgs = @() }
else { throw 'Python 3 not found. Install it from python.org (tick "Add to PATH").' }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'git not found on PATH.' }

Remove-Item $log -ErrorAction SilentlyContinue
Log "=== Orion smoke test $(Get-Date -Format s) ==="
Log ("Python: " + (& $pyExe @pyArgs --version 2>&1))

if (-not (Test-Path (Join-Path $repo 'antelope'))) {
    git -C (Join-Path $here '..') submodule update --init --recursive 2>&1 | ForEach-Object { Log $_ }
}
Log ("Repo commit: " + (git -C $repo log -1 --format='%h %cd %s'))

$svc = Get-Service $service -ErrorAction SilentlyContinue
Log ("Service state before: " + ($(if ($svc) { $svc.Status } else { 'not installed' })))

# --- release the HID handle, run read-only commands, always restore ----------
try {
    if ($svc -and $svc.Status -eq 'Running') { Stop-Service $service -Force }
    Get-Process 'Antelope Launcher','AntelopeAudioServer' -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Seconds 2

    $readOnly = @(
        @('identity'),
        @('sample-rate'),
        @('status'),
        @('bus-status'),
        @('mix-status'),
        @('matrix-status')
    )
    $env:PYTHONPATH = (Resolve-Path (Join-Path $here '..\backend')).Path
    Push-Location $repo
    foreach ($cmd in $readOnly) {
        Log "`n--- antelope.cli $($cmd -join ' ') ---"
        # orion_backend.antelope_cli = antelope.cli plus the 64-bit Windows HID fix
        $out = & $pyExe @pyArgs -m orion_backend.antelope_cli --profile $profile @cmd 2>&1
        $out | ForEach-Object { Log "$_" }
        Log "(exit code $LASTEXITCODE)"
    }
    Pop-Location
}
finally {
    if ($svc) {
        Start-Service $service -ErrorAction SilentlyContinue
        Log ("`nService state after: " + (Get-Service $service).Status)
    }
    Log "Log written to $log  (serial number is NOT included)."
}
