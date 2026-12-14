# Install-NineRouter.ps1 - install only when absent or broken; an existing working install is kept as-is (no reinstall, no upgrade) 9Router globally on Windows via npm.
# Idempotent. Resolves and outputs the actual executable path.
#Requires -Version 5.1
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

function Refresh-Path {
    $env:Path = [System.Environment]::GetEnvironmentVariable('Path','Machine') + ';' +
                [System.Environment]::GetEnvironmentVariable('Path','User')
}

try {
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
        throw 'node not available; run Install-Node.ps1 first.'
    }
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw 'npm not available; run Install-Node.ps1 first.'
    }
    node --version | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'node is on PATH but does not execute (--version failed).' }

    # Reinstall guard: a 9Router that already RUNS is kept exactly as-is --
    # no reinstall, no upgrade. Real-execution proof, never Get-Command alone.
    $StateDir999 = Join-Path $env:LOCALAPPDATA 'BlackCEO\999'
    $ModeFile = Join-Path $StateDir999 'last-install-mode.txt'
    $installMode = 'fresh-install'
    $existing = Get-Command 9router -ErrorAction SilentlyContinue
    if ($existing) {
        $exVer = & $existing.Source --version 2>&1
        if ($LASTEXITCODE -eq 0) {
            Write-Host "9Router $exVer already installed -- kept as-is (no reinstall, no upgrade): $($existing.Source)"
            New-Item -ItemType Directory -Force -Path $StateDir999 | Out-Null
            Set-Content -Path $ModeFile -Value 'kept'
            Write-Output $existing.Source
            exit 0
        }
        Write-Host "9router resolved to $($existing.Source) but '--version' failed (exit $LASTEXITCODE): $exVer -- broken install; reinstalling."
        $installMode = 'reinstalled-broken'
    }

    # Prove npm can actually reach the registry before attempting the install
    # — a registry-unreachable failure buried inside `npm install -g` output
    # is a confusing way to learn there is no network.
    npm ping --registry https://registry.npmjs.org/ | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw 'npm cannot reach the npm registry (https://registry.npmjs.org/); check network connectivity, then re-run.'
    }

    Write-Host 'Installing 9router@latest (npm global)...'
    # Out-Host keeps npm's stdout off the pipeline so only the binary path is
    # returned to the caller (a String[], not an array of npm log lines).
    npm install -g 9router@latest | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "npm install 9router failed (exit $LASTEXITCODE)."
    }
    Refresh-Path

    $bin = Get-Command 9router -ErrorAction SilentlyContinue
    if (-not $bin) {
        throw '9router executable not found on PATH after install.'
    }
    # Real-execution proof, never a file/PATH-resolution check alone: a
    # binary Get-Command can locate but that does not run is not "installed"
    # in any sense that matters downstream.
    $nineVer = & $bin.Source --version 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "9router resolved to $($bin.Source) but '--version' failed (exit $LASTEXITCODE): $nineVer"
    }
    Write-Host "9router: $($bin.Source) (version $nineVer)"
    New-Item -ItemType Directory -Force -Path $StateDir999 | Out-Null
    Set-Content -Path $ModeFile -Value $installMode
    # N11: a fresh install/update restores pristine chunks — re-apply the
    # marker-tagged lvl-caps patch now (idempotent; undetermined is logged
    # loudly but never fails the install: setup/launcher re-apply).
    $lvlHelper = Join-Path $PSScriptRoot '..\common\fix-9router-lvl-caps.mjs'
    if (Test-Path -LiteralPath $lvlHelper) {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        & node $lvlHelper --quiet 2>&1 | Out-Host
        $lvlRc = $LASTEXITCODE
        $ErrorActionPreference = $prevEap
        if ($lvlRc -eq 0) { Write-Host 'lvl-caps patch already present.' }
        elseif ($lvlRc -eq 10) { Write-Host 'lvl-caps patch applied (restart 9Router to load it).' }
        else { Write-Host "WARNING: lvl-caps patch undetermined (exit $lvlRc) - setup/launcher will re-apply." }
    }
    Write-Output $bin.Source
    exit 0
} catch {
    Write-Error $_.Exception.Message
    exit 1
}
