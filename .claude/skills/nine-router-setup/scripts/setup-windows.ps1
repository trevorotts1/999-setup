# setup-windows.ps1 - Windows 10/11 orchestrator for the 999-setup repository.
# Idempotent: rerunning repairs/updates existing state instead of duplicating it.
#
# Flow:
#   1. Verify native Windows.
#   2. Verify Claude Code exists.
#   3. Resolve Documents + locate/parse/validate API docs.md.
#   4. Dependency preflight: prove DPAPI loads, install/repair Node (absolute
#      path, real-execution re-verify — never trust a cached PATH entry) and
#      9Router (real --version proof), verify npm can reach its registry, and
#      print an honest dependency summary before any provisioning starts.
#   5. Start 9Router, wait for health, first-run security.
#   6. Configure providers/routing/combos via shared Node helpers.
#   7. Install the claude-nine launcher + DPAPI-protected state.
#   8. Run smoke tests (including the launcher itself, end to end), then
#      register spec-protocol's hooks, default claude-nine to ultracode,
#      record the operator backup owner (only if given), and sign in to GitHub.
#   9. Print the completion report (no secrets).
#
# Never prints API keys, the router token, or the dashboard password.
#Requires -Version 5.1
[CmdletBinding()]
param(
    [int]$Port = 20128,
    # Optional (fix #6): the operator's GitHub org for client backups. Taken ONLY
    # from this flag or SPEC_PROTOCOL_OPERATOR_REMOTE_OWNER; never guessed.
    [string]$OperatorRemoteOwner = $env:SPEC_PROTOCOL_OPERATOR_REMOTE_OWNER
)

$ErrorActionPreference = 'Stop'

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
# $ScriptDir IS the scripts directory; do not take its parent again.
$Scripts = $ScriptDir
$Common = Join-Path $Scripts 'common'
$Win = Join-Path $Scripts 'windows'
# Repo root = four levels above scripts when running from the repo
# (scripts -> nine-router-setup -> skills -> .claude -> repo). When the skill is
# installed standalone under ~/.claude/skills there is no repo above it, so treat
# this as optional (never hard-fail on it).
$RepoRoot = $null
try {
    $RepoRoot = (Resolve-Path (Join-Path $Scripts '..\..\..\..') -ErrorAction SilentlyContinue).Path
} catch { }
$Base = "http://127.0.0.1:$Port"
$StateDir = "$env:LOCALAPPDATA\BlackCEO\999"
$StateFile = Join-Path $StateDir 'router-session.json'

function Write-Log([string]$m) { Write-Host "[setup-windows] $m" }
# Lock-aware settings writes. A read-only settings file (the opt-in Hook Skill lock) is unlocked for the write and
# ALWAYS re-locked by the caller's finally block. Returns $true when it had to unlock (so the caller re-locks).
function Unlock-SettingsFile([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    $it = Get-Item -LiteralPath $Path -Force
    if (-not $it.IsReadOnly) { return $false }
    $it.IsReadOnly = $false
    Write-Host "settings-lock: $Path was locked (read-only); unlocked for this write and re-locked after"
    return $true
}
function Restore-SettingsLock([string]$Path, [bool]$WasLocked) {
    if ($WasLocked -and (Test-Path -LiteralPath $Path)) { (Get-Item -LiteralPath $Path -Force).IsReadOnly = $true }
}

# Set-OperatorKey <root> <key> <value>: merge ONE key into
# <root>\spec-protocol\operator.env. Other keys are kept, an older value of
# this key is replaced. The file lives under the user's own profile (the
# per-user ACL is the protection on Windows). Never prints the value.
function Set-OperatorKey([string]$Root, [string]$Key, [string]$Value) {
    $dir = Join-Path $Root 'spec-protocol'
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    $f = Join-Path $dir 'operator.env'
    $lines = @()
    if (Test-Path $f) { $lines = @(Get-Content $f | Where-Object { $_ -and ($_ -notlike "$Key=*") }) }
    $lines += "$Key=$Value"
    [System.IO.File]::WriteAllText($f, (($lines -join "`n") + "`n"))
}
function Write-Blocker([string]$m) { Write-Error "BLOCKER: $m"; exit 1 }

function Mask([string]$v) {
    if ($v.Length -le 6) { return '<short>' }
    return $v.Substring(0,3) + '...' + $v.Substring($v.Length-3)
}

function Refresh-Path {
    $env:Path = [System.Environment]::GetEnvironmentVariable('Path','Machine') + ';' +
                [System.Environment]::GetEnvironmentVariable('Path','User')
}

function Wait-Health {
    for ($i = 0; $i -lt 40; $i++) {
        try {
            $r = Invoke-WebRequest -UseBasicParsing -Uri "$Base/api/health" -TimeoutSec 2
            if ($r.StatusCode -eq 200) { return $true }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Read-ApiDocs([string]$file) {
    $map = @{}
    Get-Content -Path $file -Encoding UTF8 | ForEach-Object {
        $line = $_ -replace '^\s+','' -replace '\s+$',''
        if ([string]::IsNullOrWhiteSpace($line)) { return }
        if ($line.StartsWith('#')) { return }
        if ($line -match '^([A-Za-z0-9_]+)\s*=\s*(.*)$') {
            $k = $matches[1]; $v = $matches[2].Trim()
            if ($k -in @('OLLAMA_API_KEY','DEEPSEEK_API_KEY','AGNES_API_KEY','OPENROUTER_API_KEY','OLLAMA_PLAN','AGNES_PLAN')) {
                $map[$k] = $v
            }
        }
    }
    return $map
}

function Validate-Plan([string]$plan, [string]$allowed, [string]$name) {
    if ($allowed -split ' ' -notcontains $plan) {
        Write-Blocker "$name must be one of: $allowed (got '$plan')"
    }
}

function Resolve-Claude {
    $c = Get-Command claude -ErrorAction SilentlyContinue
    if ($c) {
        # Verify the resolved binary actually runs. A broken claude on PATH must
        # block setup (spec step 3), not be carried into claude-nine.
        & $c.Source --version 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Blocker "Claude Code is on PATH but '$($c.Source) --version' failed. Reinstall Claude Code, then rerun."
        }
        return $c.Source
    }
    Write-Blocker 'Claude Code not found. Install it first (see README), then rerun.'
}

# Test-Runs <exe> <args> - real execution (exit 0), never a name lookup. The
# Microsoft Store "python" alias resolves by name and does not run.
function Test-Runs([string]$exe, [string[]]$a) {
    try { & $exe @a *> $null; return ($LASTEXITCODE -eq 0) } catch { return $false }
}

# Ensure-WingetPackage <winget id> <command> (fixes #33/#34): leave a working
# install alone; otherwise install via winget, refresh PATH, and re-prove it runs.
# Returns $true only when <command> --version executes afterwards.
function Ensure-WingetPackage([string]$id, [string]$cmd) {
    if (Test-Runs $cmd @('--version')) { return $true }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { return $false }
    winget install --id $id --exact --accept-package-agreements --accept-source-agreements | Out-Host
    Refresh-Path
    return (Test-Runs $cmd @('--version'))
}

# N9: ONE plan vocabulary (credential-contract.md + capacity-resolver.sh):
# OLLAMA_PLAN=20|100, AGNES_PLAN=free|40|100. Legacy words normalize on read.
function Normalize-Plans($creds) {
    if ($creds['OLLAMA_PLAN'] -eq 'free') { $creds['OLLAMA_PLAN'] = '20' }
    elseif ($creds['OLLAMA_PLAN'] -in @('pro','max')) { $creds['OLLAMA_PLAN'] = '100' }
    switch ($creds['AGNES_PLAN']) {
        'starter' { $creds['AGNES_PLAN'] = 'free' }
        'plus' { $creds['AGNES_PLAN'] = '40' }
        'pro' { $creds['AGNES_PLAN'] = '100' }
    }
    return $creds
}

function Get-Concurrency([string]$plan) {
    switch ($plan) { '20' { 2 } '100' { 8 } default { 8 } }
}

# Ensure-Pillow - Pillow for the bundled blackceo-signature-page skill, whose
# PDF review (scripts/combine_review_pdf.py, tests/test_scripts.py) imports it.
# N10: target the shared pydeps folder (%USERPROFILE%\.claude\pydeps\py<X.Y>,
# override $env:OC_PYDEPS_DIR) — the same contract ensure_jsonschema uses and
# the folder the signature skill puts first on sys.path. A plain/`--user`
# install into a managed interpreter is refused (PEP 668); `--target` is the
# one form every interpreter accepts. Falls back to `python` only when the
# `py` launcher is absent, and never returns a status it did not prove by a
# real import with the pydeps folder on sys.path.
# Never fatal: a runtime without Pillow is reported BY NAME in the dependency
# summary so the installing agent sees it before running the PDF test.
function Ensure-Pillow {
    $pyv = (& python -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null) -split '\.'
    if (-not $pyv -or $pyv.Count -lt 2) { $pyv = @('0','0') }
    $deps = $env:OC_PYDEPS_DIR
    if (-not $deps) { $deps = Join-Path $env:USERPROFILE ".claude\pydeps\py$($pyv[0]).$($pyv[1])" }
    $probe = "import sys; sys.path.insert(0, '$deps'); import PIL; print(PIL.__version__)"
    if (Test-Runs 'python' @('-B','-c', $probe)) { return "OK   already importable via pydeps ($deps)" }
    $pipExe = $null
    if (Test-Runs 'py' @('-m', 'pip', '--version')) { $pipExe = 'py' }
    elseif (Test-Runs 'python' @('-m', 'pip', '--version')) { $pipExe = 'python' }
    if (-not $pipExe) {
        return 'MISSING - neither py nor python has pip; PDF review of blackceo-signature-page will fail until Pillow is installed'
    }
    & $pipExe -m pip install --target $deps Pillow | Out-Host
    Refresh-Path
    # The import is the verdict, not the exit code: pip can exit 0 and still
    # leave 'import PIL' failing (a shim, or a path this interpreter does not
    # see), so say exactly that instead of reporting a status not proven.
    if (Test-Runs 'python' @('-B','-c', $probe)) { return "OK   $pipExe -m pip install --target $deps Pillow" }
    return "MISSING - still not importable after '$pipExe -m pip install --target $deps Pillow'; PDF review of blackceo-signature-page will fail until Pillow is installed"
}

# Ensure-Jsonschema - the Black Friday Launcher's ONE third-party runtime
# requirement (same rule as setup-macos.sh ensure_jsonschema; the 999 counterpart
# of onboarding's oc_ensure_jsonschema). The Launcher's checkout validator does
# `import jsonschema` at module load; the declaration and the version floor are
# the sibling skill's requirements.txt. Idempotent (an importable jsonschema at
# or above the floor skips pip) and FATAL on failure, unlike Pillow: a Launcher
# that cannot import jsonschema cannot run, so a silent MISSING line would ship a
# broken skill.
# WHERE: %USERPROFILE%\.claude\pydeps\py<major>.<minor> (override: $env:OC_PYDEPS_DIR,
# used as the folder itself), the same contract as onboarding and the Command
# Center. `pip install --target` writes there with no --user, no
# --break-system-packages and no venv; the folder is versioned by python
# <major>.<minor> because jsonschema pulls compiled wheels. The skills read that
# folder: the onboarding launch-family sync put the block that adds it first on
# sys.path (launcher_core/pydeps.py) into every skill that imports jsonschema.
# The verdict does what that block does: a REAL import
# plus the floor, run under `python` (the interpreter the skills run under),
# never pip's exit code. pip runs under that same `python`;
# `py -3` is only the fallback when `python` has no pip. Returns the summary text.
function Test-JsonschemaOk([int]$Major, [int]$Minor, [string]$Deps) {
    $code = "import re, sys; sys.path.insert(0, sys.argv[1]); import jsonschema, importlib.metadata as m; v = m.version(jsonschema.__name__); raise SystemExit(0 if (tuple(int(x) for x in re.findall(r'\d+', v)[:2]) + (0, 0))[:2] >= ($Major, $Minor) else 1)"
    return (Test-Runs 'python' @('-W', 'ignore', '-c', $code, $Deps))
}
function Ensure-Jsonschema {
    $req = Join-Path $Scripts '..\..\black-friday-launcher\requirements.txt'
    $major = 4; $minor = 0; $spec = 'jsonschema>=4.0'
    if (Test-Path -LiteralPath $req) {
        $m = [regex]::Match((Get-Content -LiteralPath $req -Raw), '(?m)^\s*(jsonschema\s*>=\s*(\d+)(?:\.(\d+))?)')
        if ($m.Success) {
            $spec = $m.Groups[1].Value -replace '\s', ''
            $major = [int]$m.Groups[2].Value
            if ($m.Groups[3].Success) { $minor = [int]$m.Groups[3].Value }
        }
    }
    $pyv = (& python -c 'import sys; print(sys.version_info[0], sys.version_info[1])') -split '\s+'
    $deps = $env:OC_PYDEPS_DIR
    if (-not $deps) { $deps = Join-Path $env:USERPROFILE ".claude\pydeps\py$($pyv[0]).$($pyv[1])" }
    if (Test-JsonschemaOk $major $minor $deps) { return 'OK   already importable' }
    $pipExes = @()
    if (Test-Runs 'python' @('-m', 'pip', '--version')) { $pipExes += 'python' }
    if (Test-Runs 'py' @('-3', '-m', 'pip', '--version')) { $pipExes += 'py -3' }
    if ($pipExes.Count -eq 0) {
        Write-Blocker "jsonschema $major.$minor or newer is required by the Black Friday Launcher and neither python nor py has pip. Install it yourself: python -m pip install --target $deps `"$spec`""
    }
    # `pip --upgrade --target` writes the new jsonschema next to the old
    # jsonschema-<old>.dist-info instead of replacing it, and importlib.metadata reads
    # whichever dist-info the directory listing returns first (the lowest version on
    # NTFS, which lists sorted): a false "too old" after a floor raise. Clear the old
    # jsonschema (package and dist-info) first, only inside the pydeps folder.
    if (Test-Path -LiteralPath $deps) {
        Get-ChildItem -LiteralPath $deps -Force | Where-Object { $_.Name -eq 'jsonschema' -or $_.Name -like 'jsonschema-*' } | ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }
    }
    foreach ($pe in $pipExes) {
        $parts = $pe -split ' '
        $exe = $parts[0]
        $a = @($parts | Select-Object -Skip 1) + @('-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '--no-input', '--upgrade', '--target', $deps, $spec)
        & $exe @a | Out-Host
        Refresh-Path
        if (Test-JsonschemaOk $major $minor $deps) { return "OK   $pe -m pip install --target $deps" }
    }
    Write-Blocker "jsonschema $major.$minor or newer is still not importable by python after installing it into $deps. The Black Friday Launcher cannot run without it. Install it yourself: python -m pip install --target $deps `"$spec`", then rerun setup."
}

# Bundled personal skills — the list and the plan come from
# installer-registration/bundle_adapter.py, the SAME implementation the macOS
# installer calls, so the two install paths cannot disagree about what is
# bundled, where a source lives or which target a skill takes. In a repo
# checkout the adapter reads CONTROL/bundled-skills.txt; standalone installs
# fall back to the hard-coded baseline below. Junction links
# (New-Item -ItemType Junction) work without admin rights or Developer Mode,
# unlike real symlinks on Windows: that is the ONE named platform difference
# from macOS, which creates a symlink.
function Get-BundleAdapter {
    if ($RepoRoot) {
        $candidate = Join-Path $RepoRoot 'installer-registration\bundle_adapter.py'
        if ((Test-Path $candidate) -and (Get-Command python -ErrorAction SilentlyContinue)) {
            return $candidate
        }
    }
    return $null
}

function Get-BundledSkills {
    $adapter = Get-BundleAdapter
    if ($adapter) {
        $out = @(& python -I -B $adapter --root $RepoRoot --list-skills 2>$null)
        if (($LASTEXITCODE -eq 0) -and ($out.Count -gt 0)) { return $out }
    }
    $list = @()
    if ($RepoRoot -and (Test-Path (Join-Path $RepoRoot 'CONTROL\bundled-skills.txt'))) {
        Get-Content (Join-Path $RepoRoot 'CONTROL\bundled-skills.txt') | ForEach-Object {
            $line = $_ -replace '\s*#.*$', ''
            $line = $line.Trim()
            if ($line) { $list += $line }
        }
    } else {
        $list = @('nine-router-setup', 'spec-protocol', 'kaizen', 'eli5', 'bro')
    }
    return $list
}

function Link-OneBundledSkill([string]$s, [string]$src, [string]$dst) {
    try {
        # Up-to-date check: a junction already pointing at the same source
        # is left alone (idempotent re-run).
        $dstItem = Get-Item $dst -ErrorAction SilentlyContinue
        if ($dstItem) {
            $isJunction = ($dstItem.LinkType -eq 'Junction')
            $dstResolved = $null
            if ($isJunction) {
                $dstResolved = $dstItem.Target
                if ($dstResolved) {
                    if (-not [System.IO.Path]::IsPathRooted($dstResolved)) {
                        $dstResolved = Join-Path (Split-Path $dst -Parent) $dstResolved
                    }
                    $dstResolved = (Resolve-Path -LiteralPath $dstResolved -ErrorAction SilentlyContinue).Path
                }
            } else {
                $dstResolved = (Resolve-Path -LiteralPath $dst -ErrorAction SilentlyContinue).Path
            }
            if ($dstResolved -and ($dstResolved.TrimEnd('\') -ieq $src.TrimEnd('\'))) {
                Write-Log "skill up to date: $s -> $dst"
                return $true
            }
            if ($isJunction) {
                # Re-point: remove the JUNCTION only (Remove-Item on a
                # junction removes the link, never the target's contents).
                Remove-Item -LiteralPath $dst -Force -ErrorAction Stop
            } else {
                # Real directory (possibly stale content): move it to an
                # EXTERNAL timestamped backup (never inside any Claude
                # config root), then VERIFY the backup exists before any
                # replacement.
                $ts = Get-Date -Format 'yyyyMMddTHHmmss'
                $backupParent = Join-Path $env:USERPROFILE '.claude-skill-backups'
                $backup = Join-Path $backupParent "$s.$ts"
                if (-not (Test-Path $backupParent)) {
                    New-Item -ItemType Directory -Path $backupParent -Force -ErrorAction Stop | Out-Null
                }
                Move-Item -LiteralPath $dst -Destination $backup -ErrorAction Stop
                if (-not (Test-Path -LiteralPath $backup)) {
                    throw "backup verification failed for $backup; leaving everything intact"
                }
                Write-Log "skill backed up: $s : $dst -> $backup"
            }
        }
        New-Item -ItemType Junction -Path $dst -Target $src -ErrorAction Stop | Out-Null
        if (-not (Test-Path (Join-Path $dst 'SKILL.md'))) {
            throw "linked but SKILL.md missing at $dst"
        }
        # Never create a nested skills\<name>\<name>: the junction must
        # resolve straight to the source, with no same-named child.
        $linkedItem = Get-Item $dst -ErrorAction Stop
        $linkedTarget = $linkedItem.Target
        if ($linkedTarget -and (-not [System.IO.Path]::IsPathRooted($linkedTarget))) {
            $linkedTarget = Join-Path (Split-Path $dst -Parent) $linkedTarget
        }
        $linkedResolved = (Resolve-Path -LiteralPath $linkedTarget -ErrorAction SilentlyContinue).Path
        if (-not $linkedResolved -or ($linkedResolved.TrimEnd('\') -ine $src.TrimEnd('\'))) {
            throw "post-link assertion failed (dest resolves to '$linkedResolved', expected '$src')"
        }
        if (Test-Path (Join-Path $dst $s)) {
            throw "post-link assertion failed (nested '$s' subdirectory present at destination)"
        }
        Write-Log "skill linked: $s -> $dst"
        return $true
    } catch {
        Write-Log "skill ERROR: $s : $($_.Exception.Message)"
        return $false
    }
}

function Link-BundledSkills([string]$Root) {
    if (-not $Root) { return }
    $skillsDir = Join-Path $Root 'skills'
    if (-not (Test-Path $skillsDir)) {
        try { New-Item -ItemType Directory -Path $skillsDir -Force | Out-Null }
        catch { return }
    }
    $failures = 0
    # One plan, produced by the same adapter the macOS installer calls: it
    # decides the source, the target, whether a link is already current and
    # whether an existing installation must be PRESERVED. Only the link
    # mechanic below (junction here, symlink on macOS) differs.
    $adapter = Get-BundleAdapter
    if ($adapter) {
        $plan = @(& python -I -B $adapter --root $RepoRoot --install-plan --claude-root $Root 2>$null)
        if ($LASTEXITCODE -ne 0) {
            Write-Log "skill ERROR: bundle adapter failed (exit $LASTEXITCODE); refusing to fall back to a second parser"
            return 1
        }
        foreach ($line in $plan) {
            if (-not $line) { continue }
            $parts = $line -split "`t"
            if ($parts.Count -lt 4) { continue }
            $action = $parts[0]; $s = $parts[1]; $src = $parts[2]; $dst = $parts[3]
            $reason = ''
            if ($parts.Count -gt 5) { $reason = $parts[5] }
            switch ($action) {
                'missing' {
                    Write-Log "skill ERROR: $s : no source found (manifest skill absent from repo and $env:USERPROFILE\.claude\skills)"
                    $failures++
                }
                'up-to-date' { Write-Log "skill up to date: $s -> $dst" }
                { $_ -in @('link', 'relink') } {
                    if (-not (Link-OneBundledSkill $s $src $dst)) { $failures++ }
                }
                'preserve' {
                    # decide() refused or held this installation: a newer stamp,
                    # an unreadable stamp, or bytes that are not the shipped tree
                    # (the destination-only compatibility files live there).
                    # Nothing is written and no backup is minted.
                    Write-Log "skill preserved: $s : $dst left unchanged ($reason)"
                }
                default {
                    # An action this consumer does not know is NEVER a link:
                    # linking on an unknown action is how a plan row silently
                    # replaced a real installation.
                    Write-Log "skill ERROR: $s : unknown plan action '$action' for $dst - refusing to touch it"
                    $failures++
                }
            }
        }
        return $failures
    }
    # Standalone install with no repo checkout (no adapter to call).
    foreach ($s in (Get-BundledSkills)) {
        $src = $null
        if ($RepoRoot) {
            $repoCandidate = Join-Path $RepoRoot ".claude\skills\$s"
            if (Test-Path (Join-Path $repoCandidate 'SKILL.md')) { $src = (Resolve-Path $repoCandidate).Path }
        }
        if (-not $src) {
            $homeCandidate = Join-Path $env:USERPROFILE ".claude\skills\$s"
            if (Test-Path (Join-Path $homeCandidate 'SKILL.md')) { $src = (Resolve-Path $homeCandidate).Path }
        }
        if (-not $src) {
            Write-Log "skill ERROR: $s : no source found (manifest skill absent from repo and $env:USERPROFILE\.claude\skills)"
            $failures++
            continue
        }
        $dst = Join-Path $skillsDir $s
        if (-not (Link-OneBundledSkill $s $src $dst)) { $failures++ }
    }
    return $failures
}

# Install-StandalonePack <SkillsDir> - the standalone ultimate-funnel-ai pack and
# the caf helper, from the skill folder just linked into a config root. pack.py
# checks every file against pack-manifest.json before anything is copied (a
# digest that does not match stops setup here with pack.py's own message), copies
# the pack and the helper skills beside it, and runs the caf helper's own
# installer. Exit 3 (a differing copy of the person's own was kept, never
# overwritten) is reported and setup goes on. A box with no ultimate-funnel-ai
# skill in that folder skips this step. Returns the status line for the report.
function Install-StandalonePack([string]$SkillsDir) {
    $pack = Join-Path $SkillsDir 'ultimate-funnel-ai\standalone\pack.py'
    if (-not (Test-Path -LiteralPath $pack)) {
        Write-Log "standalone pack: SKIPPED - no ultimate-funnel-ai skill in $SkillsDir"
        return 'SKIPPED'
    }
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $packRaw = & python -I -B $pack install 2>&1
    $packRc = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    $packOut = @($packRaw | ForEach-Object { "$_" })
    if (($packRc -ne 0) -and ($packRc -ne 3)) {
        Write-Blocker "the standalone ultimate-funnel-ai pack was not installed (pack.py exit $packRc): $($packOut -join ' ')"
    }
    foreach ($line in $packOut) { Write-Log "[standalone-pack] $line" }
    if ($packRc -eq 3) {
        Write-Log "standalone pack: OK (installed from $SkillsDir; a differing copy of your own was kept)"
        return 'OK (a differing copy of your own was kept)'
    }
    Write-Log "standalone pack: OK (installed from $SkillsDir; caf ready)"
    return 'OK (caf ready)'
}

# Dependency-preflight summary lines. Populated only by real-execution
# probes below; never hand-set to a status the probe did not produce.
$DepSummary = @()

try {
    # 0. DPAPI (System.Security) — proved here, early, rather than letting a
    #    load failure surface deep inside Protect-LocalState.ps1 or
    #    claude-nine.ps1 later as an unrelated-looking error.
    try {
        Add-Type -AssemblyName System.Security -ErrorAction Stop
        $DepSummary += 'System.Security (DPAPI) OK   assembly loaded'
    } catch {
        Write-Blocker "The .NET System.Security assembly could not be loaded (required to protect the local router token): $($_.Exception.Message)"
    }

    # 1. OS
    if ($env:OS -ne 'Windows_NT') {
        Write-Blocker "This orchestrator is Windows-only (OS=$($env:OS))."
    }

    # 2. Claude Code
    $claudeBin = Resolve-Claude
    Write-Log "Claude Code: $claudeBin"
    $DepSummary += "claude          OK   $claudeBin"

    # 3. Documents + API docs.md
    $apiDocs = & (Join-Path $Win 'Get-ApiDocs.ps1')
    if ($LASTEXITCODE -ne 0) { exit 1 }
    Write-Log "Credential file: $apiDocs"
    $creds = Read-ApiDocs $apiDocs
    foreach ($k in @('OLLAMA_API_KEY','DEEPSEEK_API_KEY','AGNES_API_KEY')) {
        if (-not $creds[$k]) { Write-Blocker "Missing $k in $apiDocs" }
        if ($creds[$k] -in @('','replace_with_real_key','changeme','your-key-here')) {
            Write-Blocker "$k is set to placeholder text in $apiDocs"
        }
    }
    $creds = Normalize-Plans $creds
    Validate-Plan $creds['OLLAMA_PLAN'] '20 100' 'OLLAMA_PLAN'
    Validate-Plan $creds['AGNES_PLAN'] 'free 40 100' 'AGNES_PLAN'

    # OPENROUTER_API_KEY is OPTIONAL: absent/placeholder = skip the lane, never a blocker.
    $openrouterKey = $creds['OPENROUTER_API_KEY']
    if (-not $openrouterKey -or $openrouterKey -in @('replace_with_real_key','changeme','your-key-here')) { $openrouterKey = '' }
    if ($openrouterKey) { Write-Log 'OpenRouter: optional key found - lane will be wired' }
    else { Write-Log 'OpenRouter: no OPENROUTER_API_KEY in API docs.md - lane will be skipped' }

    # 4. Dependency preflight. Repository ACQUISITION is not this script's job
    #    (Claude Code performs it per AGENT_INSTALL.md), but Git Bash and
    #    Python are required to RUN spec-protocol, so step 4b proves both
    #    (setup-macos.sh does the same through the Command Line Tools).

    # Node 20+ / npm 10+: Install-Node.ps1 installs/repairs ONLY when needed
    # (winget presence/execution is checked THERE, right when it is actually
    # needed) and writes the ABSOLUTE path to a proven-working node binary
    # via Write-Output. Re-verify it for real, in THIS process, right now —
    # never trust a cached PATH entry.
    $NodeBin = & (Join-Path $Win 'Install-Node.ps1')
    if ($LASTEXITCODE -ne 0) { Write-Blocker 'Node.js install/verify failed.' }
    Refresh-Path
    if (-not $NodeBin) { $NodeBin = (Get-Command node -ErrorAction SilentlyContinue).Source }
    if (-not $NodeBin -or -not (Test-Path $NodeBin)) { Write-Blocker 'Could not resolve an absolute path to node after install/verify.' }
    $nodeVerOut = & $NodeBin --version 2>&1
    if ($LASTEXITCODE -ne 0) { Write-Blocker "node at $NodeBin does not execute (--version failed): $nodeVerOut" }
    $nodeVerStr = ($nodeVerOut | Select-Object -Last 1).ToString()
    $nodeMajorParsed = 0
    if (-not [int]::TryParse((($nodeVerStr.TrimStart('v')) -split '\.')[0], [ref]$nodeMajorParsed)) {
        Write-Blocker "node at $NodeBin reported an unparseable version: $nodeVerStr"
    }
    if ($nodeMajorParsed -lt 20) {
        Write-Blocker "node at $NodeBin reports $nodeVerStr (< 20) even right after install/verify."
    }
    $NodeDir = Split-Path $NodeBin
    $NpmBin = Join-Path $NodeDir 'npm.cmd'
    if (-not (Test-Path $NpmBin)) { $NpmBin = (Get-Command npm -ErrorAction SilentlyContinue).Source }
    if (-not $NpmBin -or -not (Test-Path $NpmBin)) { Write-Blocker "npm not found next to node at $NodeDir." }
    $npmVerOut = & $NpmBin --version 2>&1
    if ($LASTEXITCODE -ne 0) { Write-Blocker "npm at $NpmBin does not execute (--version failed): $npmVerOut" }
    $npmVerStr = ($npmVerOut | Select-Object -Last 1).ToString()
    $DepSummary += "node            OK   $nodeVerStr ($NodeBin)"
    $DepSummary += "npm             OK   v$npmVerStr ($NpmBin)"

    Write-Log 'Verifying npm registry reachability...'
    $npmPingOut = & $NpmBin ping --registry https://registry.npmjs.org/ 2>&1
    if ($LASTEXITCODE -ne 0) { Write-Blocker "npm cannot reach the registry (required to install 9router): $npmPingOut" }
    $DepSummary += 'npm registry    OK   ping succeeded'

    # 4b. Git for Windows (Git Bash), Python, GitHub CLI (fixes #33, #34).
    #     spec-protocol's tools are bash scripts and its enforcement hooks are
    #     Python: both are REQUIRED. gh is the one-click GitHub sign-in; without
    #     it builds still run and keep work local-only, so it is reported by
    #     name, never fatal.
    if ($OperatorRemoteOwner -and ($OperatorRemoteOwner -notmatch '^[A-Za-z0-9][A-Za-z0-9-]*$')) {
        Write-Blocker "-OperatorRemoteOwner must be a GitHub user or org name (letters, digits, hyphens); got '$OperatorRemoteOwner'"
    }
    # Operator secrets come from the ENVIRONMENT only (never a parameter: the
    # command line is visible to other processes). Recorded in operator.env
    # only when supplied; never printed, never guessed.
    $OperatorGhToken = $env:SPEC_PROTOCOL_OPERATOR_GH_TOKEN
    $OperatorVercelToken = $env:VERCEL_TOKEN
    if (("$OperatorGhToken$OperatorVercelToken") -match '\s') {
        Write-Blocker 'SPEC_PROTOCOL_OPERATOR_GH_TOKEN / VERCEL_TOKEN must be a single token with no spaces or line breaks (value not shown)'
    }
    if (-not (Ensure-WingetPackage 'Git.Git' 'git')) {
        Write-Blocker "Git for Windows is required (spec-protocol runs on Git Bash) and could not be installed. Run: winget install --id Git.Git --exact, then re-run."
    }
    $gitExe = (Get-Command git).Source
    $DepSummary += "git             OK   $gitExe"
    # Git Bash lives at <Git>\bin\bash.exe (git.exe is in <Git>\cmd). Record it
    # in the user's CLAUDE_CODE_GIT_BASH_PATH - the variable Claude Code reads to
    # find Git Bash - so claude-nine (which inherits the environment) and plain
    # claude both use it. A value already set and working is left alone.
    $bashExe = $env:CLAUDE_CODE_GIT_BASH_PATH
    if (-not $bashExe -or -not (Test-Runs $bashExe @('--version'))) {
        $bashExe = Join-Path (Split-Path (Split-Path $gitExe)) 'bin\bash.exe'
        if (-not (Test-Runs $bashExe @('--version'))) { $bashExe = Join-Path $env:ProgramFiles 'Git\bin\bash.exe' }
        if (-not (Test-Runs $bashExe @('--version'))) {
            Write-Blocker "Git is installed but Git Bash was not found at $bashExe. Reinstall Git for Windows (winget install --id Git.Git --exact), then re-run."
        }
        [System.Environment]::SetEnvironmentVariable('CLAUDE_CODE_GIT_BASH_PATH', $bashExe, 'User')
        $env:CLAUDE_CODE_GIT_BASH_PATH = $bashExe
    }
    $DepSummary += "git bash        OK   $bashExe (CLAUDE_CODE_GIT_BASH_PATH)"
    if (-not (Ensure-WingetPackage 'Python.Python.3.12' 'python')) {
        Write-Blocker "Python is required (spec-protocol's enforcement hooks) and could not be installed. Run: winget install --id Python.Python.3.12 --exact, then re-run."
    }
    $DepSummary += "python          OK   $((Get-Command python).Source)"
    $DepSummary += "pillow          $(Ensure-Pillow)"
    $DepSummary += "jsonschema      $(Ensure-Jsonschema)"
    $ghOk = Ensure-WingetPackage 'GitHub.cli' 'gh'
    if ($ghOk) { $DepSummary += "gh              OK   $((Get-Command gh).Source)" }
    else { $DepSummary += 'gh              MISSING - winget GitHub.cli did not install; GitHub backup runs local-only until gh is installed (https://cli.github.com)' }

    # 5. 9Router. Idempotent: if the router is already healthy, do NOT reinstall
    #    (npm EBUSY on the locked node_modules otherwise) - just resolve the binary.
    #    Install-NineRouter.ps1 PROVES the binary executes (--version, not a
    #    Get-Command resolution alone) before returning its absolute path.
    if (Wait-Health) {
        Write-Log '9Router already running and healthy; skipping reinstall.'
        $nineBin = (Get-Command 9router -ErrorAction SilentlyContinue).Source
        $nineMode = 'existing install kept - router already running (no reinstall, no upgrade)'
    } else {
        $nineBin = & (Join-Path $Win 'Install-NineRouter.ps1')
        if ($LASTEXITCODE -ne 0) { Write-Blocker '9Router install failed.' }
        Refresh-Path
        $StateDir999 = Join-Path $env:LOCALAPPDATA 'BlackCEO\999'
        $ModeFile = Join-Path $StateDir999 'last-install-mode.txt'
        $nineModeRaw = Get-Content -Path $ModeFile -ErrorAction SilentlyContinue | Select-Object -First 1
        switch ($nineModeRaw) {
            'kept'                { $nineMode = 'existing install kept (no reinstall, no upgrade)' }
            'reinstalled-broken'  { $nineMode = 'was present but broken - reinstalled' }
            'fresh-install'       { $nineMode = 'freshly installed' }
            default               { $nineMode = 'unknown' }
        }
        # Correct 9Router's catalog limits (DeepSeek V4 Flash 1M context) now,
        # before the router starts, so no restart is needed. 0/10 = correct;
        # anything else is reported, never fatal. A router that was already
        # running is left alone: claude-nine applies the fix + restart on launch.
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        & $NodeBin (Join-Path $Common 'fix-9router-catalog.mjs') 2>&1 | Out-Host
        $catRc = $LASTEXITCODE
        # N11 lvl-caps patch: same pre-start window, never fatal.
        & $NodeBin (Join-Path $Common 'fix-9router-lvl-caps.mjs') 2>&1 | Out-Host
        $lvlRc = $LASTEXITCODE
        $ErrorActionPreference = $prevEap
        if ($catRc -eq 0 -or $catRc -eq 10) { $DepSummary += '9router fix     OK   catalog limits correct' }
        else { $DepSummary += "9router fix     WARN catalog fix undetermined (exit $catRc) - see above" }
        if ($lvlRc -eq 0 -or $lvlRc -eq 10) { $DepSummary += '9router fix     OK   lvl-caps patch applied' }
        else { $DepSummary += "9router fix     WARN lvl-caps patch undetermined (exit $lvlRc) - see above" }
    }
    if (-not $nineBin) { $nineBin = (Get-Command 9router -ErrorAction SilentlyContinue).Source }
    if (-not $nineBin) { Write-Blocker '9router executable could not be resolved.' }
    $nineVerOut = & $nineBin --version 2>&1
    if ($LASTEXITCODE -ne 0) { Write-Blocker "9router at $nineBin does not execute (--version failed): $nineVerOut" }
    $nineVerStr = ($nineVerOut | Select-Object -Last 1).ToString()
    $DepSummary += "9router         OK   v$nineVerStr ($nineBin)"

    # Vercel CLI, for publishing the finished product: the same npm global
    # prefix 9Router uses. Never fatal - publishing reports HOSTING-BLOCKED
    # by name, and spec-protocol falls back to `npx vercel`.
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $vercelCmd = Get-Command vercel -ErrorAction SilentlyContinue
    if (-not $vercelCmd) {
        Write-Log 'Installing the Vercel CLI (npm global)...'
        & $NpmBin install -g vercel@64.0.2 2>&1 | Out-Host
        Refresh-Path
        $vercelCmd = Get-Command vercel -ErrorAction SilentlyContinue
    }
    $vercelVer = if ($vercelCmd) { (& $vercelCmd.Source --version 2>$null | Select-Object -Last 1) } else { $null }
    $ErrorActionPreference = $prevEap
    if ($vercelVer) { $DepSummary += "vercel          OK   $vercelVer ($($vercelCmd.Source))" }
    else { $DepSummary += 'vercel          MISSING - npm install -g vercel@64.0.2 failed; publishing falls back to npx vercel' }

    Write-Log 'Dependency preflight complete:'
    foreach ($line in $DepSummary) { Write-Log "  $line" }

    # 6. Start + health + first-run security
    # $setupRouterProc is set ONLY when this run started the router; the smoke
    # test stops exactly that router to prove the launcher's cold start.
    $setupRouterProc = $null
    if (-not (Wait-Health)) {
        # The npm '9router' name resolves to a .ps1 shim, which Start-Process
        # opens with the Edit verb (nothing runs). Target the .cmd shim instead.
        $nineCmd = [System.IO.Path]::ChangeExtension($nineBin, 'cmd')
        if (-not (Test-Path $nineCmd)) { $nineCmd = $nineBin }
        # --host 127.0.0.1 is a security requirement: default binds 0.0.0.0 and
        # exposes the dashboard + /v1 (holding provider keys) to the LAN.
        $setupRouterProc = Start-Process -FilePath $nineCmd -ArgumentList @('--no-browser','--host','127.0.0.1','--skip-update') -WindowStyle Hidden -PassThru
        if (-not (Wait-Health)) { Write-Blocker "9Router did not become healthy on $Base" }
    }

    # N10 (QC round 2): ONE password variable, same rule as macOS. Env wins;
    # else the stored DPAPI password (~/.9router/dashboard-password.bin via
    # Protect-LocalState -Action get-dashboard-password) is the login
    # password; else the factory default logs in and a freshly minted
    # strong password is handed to configure ONCE via NINEROUTER_SET_PASSWORD
    # and stored DPAPI-protected. An env-supplied password is the owner's —
    # never rotated, never stored by setup. Keeping a separate SET variable
    # while login stayed at 123456 was the re-run lockout (macOS blocker 2);
    # Windows must not reintroduce it. Values are never printed.
    $dashPw = $env:NINEROUTER_DASHBOARD_PW
    $dashPwSet = ''
    if (-not $dashPw) {
        try {
            $storedPw = & (Join-Path $Win 'Protect-LocalState.ps1') -Action get-dashboard-password 2>$null
            if ($storedPw -and ($storedPw | Select-Object -Last 1).Trim() -ne '123456') { $dashPw = ($storedPw | Select-Object -Last 1).Trim() }
        } catch { }
    }
    if (-not $dashPw) {
        $dashPw = '123456'
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        $pwBytes = New-Object byte[] 24
        $rng.GetBytes($pwBytes); $rng.Dispose()
        $dashPwSet = [Convert]::ToBase64String($pwBytes)
        try {
            & (Join-Path $Win 'Protect-LocalState.ps1') -Action set-dashboard-password -Token $dashPwSet | Out-Null
        } catch { }
    }

    # 7. Live model resolution
    # Provider keys must be exported BEFORE resolve-models.mjs runs: it reads
    # process.env.*_API_KEY to hit each provider's live catalog. Exporting
    # them only at step 8 (as before) meant resolution ran with ZERO keys,
    # silently returning {} and falling through to configure-nine-router.mjs's
    # hardcoded fallback catalogs - the live-catalog validation gate was a
    # no-op. Move the exports here, ahead of the resolve call.
    $env:DEEPSEEK_API_KEY = $creds['DEEPSEEK_API_KEY']
    $env:OLLAMA_API_KEY = $creds['OLLAMA_API_KEY']
    $env:AGNES_API_KEY = $creds['AGNES_API_KEY']
    $env:OPENROUTER_API_KEY = $openrouterKey
    $env:OLLAMA_PLAN = $creds['OLLAMA_PLAN']
    $env:AGNES_PLAN = $creds['AGNES_PLAN']
    Write-Log 'Resolving live provider catalogs...'
    # Keep stderr OUT of the captured JSON (same rationale/pattern as the
    # token capture below at :279-289): 2>&1 would space-join stderr lines
    # into $resolvedJson (corrupting RESOLVED_MODELS), and under PS 5.1
    # EAP=Stop a stray stderr line (e.g. an npm/node notice) can raise a
    # terminating NativeCommandError before $LASTEXITCODE is even checked.
    $resolveStderrFile = [System.IO.Path]::GetTempFileName()
    $resolvedJson = & $NodeBin (Join-Path $Common 'resolve-models.mjs') --all 2>$resolveStderrFile
    $resolveExit = $LASTEXITCODE
    if ($resolveExit -ne 0) {
        $resolveErrText = ''
        if (Test-Path $resolveStderrFile) { $resolveErrText = (Get-Content $resolveStderrFile -Raw -ErrorAction SilentlyContinue).Trim() }
        Remove-Item $resolveStderrFile -ErrorAction SilentlyContinue
        Write-Blocker "live model resolution failed: $resolveErrText"
    }
    Remove-Item $resolveStderrFile -ErrorAction SilentlyContinue
    Write-Log 'Live catalogs resolved.'

    # 8. Configure 9Router
    $env:NINEROUTER_BASE = $Base
    $env:NINEROUTER_DASHBOARD_PW = $dashPw
    $env:NINEROUTER_SET_PASSWORD = $dashPwSet
    # DEEPSEEK_FLASH_VARIANT passes through as set by the user (default empty).
    $env:RESOLVED_MODELS = $resolvedJson

    $cfgOut = & $NodeBin (Join-Path $Common 'configure-nine-router.mjs') 2>&1
    if ($LASTEXITCODE -ne 0) { Write-Blocker "9Router configuration failed: $cfgOut" }

    # Parse the JSON report: the helper emits a sentinel line followed by ONE
    # compact JSON line. Take the line after the sentinel (never filter by '^{' -
    # that keeps only the outer brace and breaks ConvertFrom-Json).
    $cfgArr = @($cfgOut)
    $sentinelIdx = -1
    for ($i = 0; $i -lt $cfgArr.Count; $i++) {
        if ($cfgArr[$i] -match '^===999-CONFIG-REPORT===') { $sentinelIdx = $i; break }
    }
    if ($sentinelIdx -lt 0 -or ($sentinelIdx + 1) -ge $cfgArr.Count) {
        Write-Blocker "configure-nine-router.mjs did not emit a config report (check 9Router health)."
    }
    $report = $cfgArr[$sentinelIdx + 1] | ConvertFrom-Json

    # N10 first-run ordering (QC round 3, mirrors macOS): when configure
    # just SET the minted password, $dashPw still holds the factory default
    # ('123456') — the token fetch below would 401 and its fallback was
    # skipped precisely because the value WAS '123456'. Promote the minted
    # value to the login password for THIS run the moment the report says
    # "set". The value lives DPAPI-protected on disk; never printed.
    # Discard the in-process SET copy after promotion.
    if ([string]$report.dashboardPasswordSet -like 'set (*' -and $dashPwSet) { $dashPw = $dashPwSet }
    $dashPwSet = ''
    Remove-Item Env:NINEROUTER_SET_PASSWORD -ErrorAction SilentlyContinue

    # Obtain the local router token (create/reuse) and DPAPI-protect it.
    $env:NINEROUTER_DASHBOARD_PW = $dashPw
    # Stored-password fallback candidate for the token script (see below).
    # Read back the DPAPI value; never printed. Empty when none stored.
    $env:NINEROUTER_STORED_PW = ''
    try {
        $storedPwNow = & (Join-Path $Win 'Protect-LocalState.ps1') -Action get-dashboard-password 2>$null
        if ($storedPwNow) { $env:NINEROUTER_STORED_PW = ($storedPwNow | Select-Object -Last 1).Trim() }
    } catch { }
    $commonFwd = $Common -replace '\\','/'
    $tokenScript = @'
import { pathToFileURL } from 'node:url';
const { NineRouterClient } = await import(pathToFileURL(process.env.COMMON_DIR + '/nine-router-api.mjs').href);
const c = new NineRouterClient(process.env.NINEROUTER_BASE);
let ok = (await c.login(process.env.NINEROUTER_DASHBOARD_PW).catch(() => null))?.success;
// Fallbacks both directions (QC round 3): stored password first; if it
// fails and is not the factory default, try '123456' (a box configure
// never rotated). If the login value IS '123456', try the stored DPAPI
// password handed in via env — covers a first run where configure set
// the minted password and this process still holds the factory default
// (the ps1 side normally promotes it above; belt and braces).
if (!ok && process.env.NINEROUTER_DASHBOARD_PW !== '123456') {
  ok = (await c.login('123456').catch(() => null))?.success;
}
if (!ok && process.env.NINEROUTER_DASHBOARD_PW === '123456' && process.env.NINEROUTER_STORED_PW && process.env.NINEROUTER_STORED_PW !== '123456') {
  ok = (await c.login(process.env.NINEROUTER_STORED_PW).catch(() => null))?.success;
}
if (!ok) throw new Error('dashboard login failed');
const keys = await c.listKeys();
const k = keys.find(x => x.name === 'BlackCEO Claude Code');
if (k && k.key) { console.log(k.key); process.exitCode = 0; }
else {
  const created = await c.createKey('BlackCEO Claude Code');
  console.log(created.key); process.exitCode = 0;
}
'@
    $env:COMMON_DIR = $commonFwd
    # Keep stderr OUT of the captured token - an error string stored as the token
    # would later surface as a confusing 401 from the router instead of a clean
    # setup failure. Redirect node's stderr to a temp file and check its exit code.
    $stderrFile = [System.IO.Path]::GetTempFileName()
    $tokenRaw = & $NodeBin --input-type=module -e $tokenScript 2>$stderrFile
    $nodeExit = $LASTEXITCODE
    Remove-Item Env:COMMON_DIR -ErrorAction SilentlyContinue
    if ($nodeExit -ne 0) {
        $errText = ''
        if (Test-Path $stderrFile) { $errText = (Get-Content $stderrFile -Raw -ErrorAction SilentlyContinue).Trim() }
        Remove-Item $stderrFile -ErrorAction SilentlyContinue
        Write-Blocker "Could not obtain the local 9Router API key: $errText"
    }
    Remove-Item $stderrFile -ErrorAction SilentlyContinue
    $token = ($tokenRaw | Select-Object -Last 1).Trim()
    # Validate the token shape before storing: non-empty, no whitespace.
    if (-not $token) {
        Write-Blocker "Could not obtain the local 9Router API key (empty result)."
    }
    if ($token -match '\s') {
        Write-Blocker "Local 9Router API key had an unexpected shape; refusing to store it."
    }
    & (Join-Path $Win 'Protect-LocalState.ps1') -Action set-token -Token $token
    Remove-Item Env:DEEPSEEK_API_KEY,Env:OLLAMA_API_KEY,Env:AGNES_API_KEY,Env:OPENROUTER_API_KEY -ErrorAction SilentlyContinue

    # 9. Write routing state (non-secret).
    $routes = $report.resolvedRoutes
    $concurrency = Get-Concurrency $creds['OLLAMA_PLAN']
    $stateInput = @{
        statePath = $StateFile
        routes = @{
            fable    = $routes.fable
            opus     = $routes.opus
            sonnet   = $routes.sonnet
            haiku    = $routes.haiku
            subagent = $routes.subagent
            vision   = $routes.vision
        }
        concurrency = $concurrency
        maxOutputTokens = 32000
        effortLevel = 'xhigh'
        lastEffortSelection = $null
        claudeBinary = $claudeBin
        nineRouterBinary = $nineBin
        port = $Port
        tokenRef = "DPAPI:$StateDir\router-token.bin"
    } | ConvertTo-Json -Depth 4
    $stateInput | & $NodeBin (Join-Path $Common 'write-routing-state.mjs')
    if ($LASTEXITCODE -ne 0) {
        Write-Blocker 'Routing state could not be written (write-routing-state failed).'
    }

    # 10. Install launcher (Install-ClaudeNine.ps1 resolves the repo launcher path itself).
    & (Join-Path $Win 'Install-ClaudeNine.ps1')
    if ($LASTEXITCODE -ne 0) { Write-Blocker 'claude-nine launcher install failed.' }

    # 10.1 Short-tool-list role agents (DEC8 R13, Trevor Dec 6 ~7:20 PM "turn on
    #      the stuff we wer talking about"): the same four agent files the macOS
    #      install delivers, into %USERPROFILE%\.claude\agents (Windows reads the
    #      single default config root). The installer is Bash, so it runs under
    #      the Git Bash this setup just proved and recorded. NEVER fatal: a failed
    #      or blocked install is reported by name and setup still completes.
    $roleAgentsStatus = 'SKIPPED - install-role-agents.sh not found'
    $roleAgentsScript = if ($RepoRoot) { Join-Path $RepoRoot 'installer-registration\install-role-agents.sh' } else { $null }
    if ($roleAgentsScript -and (Test-Path $roleAgentsScript)) {
        $roleAgentsOut = @(& $bashExe $roleAgentsScript 2>&1)
        $roleAgentsRc = $LASTEXITCODE
        $roleAgentsLine = ($roleAgentsOut | Where-Object { $_ -match '^(ROLE-AGENTS:|BLOCKED )' } | Select-Object -First 1)
        if ($roleAgentsRc -eq 0) { $roleAgentsStatus = $roleAgentsLine }
        else { $roleAgentsStatus = "BLOCKED rc=$roleAgentsRc - $roleAgentsLine" }
        Write-Log "[role-agents] $roleAgentsStatus"
    }
    # The launcher re-applies the 9Router catalog and tool-name fixes on every
    # launch; it looks for the patchers next to itself (%LOCALAPPDATA%\BlackCEO\999\lib).
    # The tool-name fix imports the catalog fix, so they travel together.
    Copy-Item -Force (Join-Path $Common 'fix-9router-catalog.mjs') (Join-Path $StateDir 'lib\fix-9router-catalog.mjs')
    Copy-Item -Force (Join-Path $Common 'fix-9router-toolnames.mjs') (Join-Path $StateDir 'lib\fix-9router-toolnames.mjs')
    Copy-Item -Force (Join-Path $Common 'ensure-reasoning.mjs') (Join-Path $StateDir 'lib\ensure-reasoning.mjs')
    Copy-Item -Force (Join-Path $Common 'fix-9router-lvl-caps.mjs') (Join-Path $StateDir 'lib\fix-9router-lvl-caps.mjs')
    Refresh-Path

    # 10.5 Enable Agent Teams (merge-only, backed up; never disturbs running work).
    #      Turns the experimental Agent Teams flag on in
    #      %USERPROFILE%\.claude\settings.json for FUTURE Claude Code sessions
    #      only. The enabler backs the file up first, MERGES exactly one key,
    #      validates the result, and restores the backup on any failure.
    #      teammateMode is NOT written on Windows: it stays
    #      DEFERRED-UNDETERMINED because tmux is a Unix assumption and no
    #      Windows display mode has been probed - the skill's runtime probe is
    #      the authority, never this installer.
    #      NEVER fatal to setup: a blocked or failed enablement is reported
    #      honestly in the completion report and the rest of the install still
    #      completes (a routed Claude Code does not depend on Agent Teams).
    $agentTeamsReport = ''
    $agentTeamsStatus = 'SKIPPED - Enable-AgentTeams.ps1 not found'
    $enableTeams = Join-Path $Win 'Enable-AgentTeams.ps1'
    if (Test-Path $enableTeams) {
        try {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            $agentTeamsReport = (& $enableTeams -ClaudeBin $claudeBin | Out-String)
            $agentTeamsRc = $LASTEXITCODE
            $ErrorActionPreference = $prevEap
            switch ($agentTeamsRc) {
                0 {
                    $agentTeamsStatus = 'UNKNOWN (the enabler produced no status line)'
                    $lines = @($agentTeamsReport -split "`r?`n")
                    for ($i = 0; $i -lt $lines.Count - 1; $i++) {
                        if ($lines[$i].Trim() -eq 'AGENT TEAMS:') { $agentTeamsStatus = $lines[$i + 1].Trim(); break }
                    }
                }
                1 { $agentTeamsStatus = 'BLOCKED - Claude Code is below the Agent Teams version floor. Nothing was modified; Claude Code was NOT updated (never automatic).' }
                default { $agentTeamsStatus = 'NOT ENABLED - the enabler reported a tooling failure; the settings backup was restored where one existed.' }
            }
        } catch {
            $ErrorActionPreference = 'Stop'
            $agentTeamsStatus = "NOT ENABLED - the enabler could not be run: $($_.Exception.Message)"
        }
        Write-Log "Agent Teams enablement: $agentTeamsStatus"
    }

    # 10.6 Clear the ultracode/effort override (detect + remediate, backed up;
    #      never disturbs running work). CLAUDE_CODE_EFFORT_LEVEL in the
    #      environment OVERRIDES the in-session /effort picker, so
    #      `/effort ultracode` snaps back to whatever the variable says. The
    #      launcher fix (v1.2.0) stopped THIS repo exporting it; it cannot reach
    #      a box where the variable comes from the User or Machine environment
    #      scope, a PowerShell profile, a settings.json env map, or a parent
    #      process. This step is that reach, so a fleet roll fixes every box
    #      regardless of source.
    #      The fixer proves its own scanner on a planted control before
    #      accepting any "clean", backs every file up before editing it (never
    #      overwriting an existing backup), COMMENTS OUT offending profile lines
    #      behind a dated marker rather than deleting them, MERGE-removes only
    #      that one key from settings env maps with validation and
    #      restore-on-failure, and refuses to touch the Machine scope or an
    #      AllUsers profile - reporting the exact elevated command instead. It
    #      takes effect in NEW shells and NEW sessions: nothing running is
    #      signalled, restarted, or interrupted.
    #      NEVER fatal to setup: rc 1 (a source needing one manual command) and
    #      rc 2 (a tooling failure, backups restored) are both reported honestly
    #      in the completion report and the install still completes.
    $ultracodeReport = ''
    $ultracodeStatus = 'SKIPPED - Fix-UltracodeOverride.ps1 not found'
    $fixUltracode = Join-Path $Win 'Fix-UltracodeOverride.ps1'
    if (Test-Path $fixUltracode) {
        try {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            $ultracodeReport = (& $fixUltracode | Out-String)
            $ultracodeRc = $LASTEXITCODE
            $ErrorActionPreference = $prevEap
            $ultracodeStatus = "UNKNOWN (the fixer produced no status line, rc=$ultracodeRc)"
            $lines = @($ultracodeReport -split "`r?`n")
            for ($i = 0; $i -lt $lines.Count - 1; $i++) {
                if ($lines[$i].Trim() -eq 'ULTRACODE OVERRIDE:') { $ultracodeStatus = $lines[$i + 1].Trim(); break }
            }
            if ($ultracodeRc -notin @(0, 1, 2)) {
                $ultracodeStatus = "UNKNOWN (the fixer exited $ultracodeRc, which it does not define)"
            }
        } catch {
            $ErrorActionPreference = 'Stop'
            $ultracodeStatus = "NOT RUN - the fixer could not be started: $($_.Exception.Message)"
        }
        Write-Log "Ultracode override: $ultracodeStatus"
    }

    # 11. Smoke tests. This MUST execute the launcher itself (not just check the
    #     file exists and call the router directly) — that is what catches a
    #     launcher that does not parse under PowerShell 5.1.
    Write-Log 'Running smoke tests...'
    $env:NINEROUTER_BASE = $Base
    $env:NINEROUTER_TOKEN = & (Join-Path $Win 'Protect-LocalState.ps1') -Action get-token
    $env:OLLAMA_PLAN = $creds['OLLAMA_PLAN']
    $env:OPENROUTER_PROBE_ROUTE = if ($report.openrouterProbe) { $report.openrouterProbe } else { '' }
    & $NodeBin (Join-Path $Common 'test-nine-router.mjs')
    if ($LASTEXITCODE -ne 0) { Write-Blocker 'Smoke tests failed' }
    Remove-Item Env:NINEROUTER_TOKEN -ErrorAction SilentlyContinue
    Remove-Item Env:OPENROUTER_PROBE_ROUTE -ErrorAction SilentlyContinue

    # COLD START. Stop ONLY the router this run started (one that was already
    # running before setup is left alone), so the probe below must start it
    # the way the client's next boot will. The .cmd shim's node child owns the
    # listener, so stop the listener's process too.
    $coldStartLine = 'not re-proven (9Router was already running before setup; it was left alone)'
    if ($setupRouterProc) {
        Write-Log 'Stopping the router this setup started, to prove claude-nine cold-starts it...'
        Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
            ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
        Stop-Process -Id $setupRouterProc.Id -Force -ErrorAction SilentlyContinue
        for ($i = 0; $i -lt 40; $i++) {
            if (-not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) { break }
            Start-Sleep -Milliseconds 500
        }
        if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
            Write-Blocker "could not stop the 9Router this setup started (port $Port still listening), so the cold-start probe cannot run"
        }
        $coldStartLine = 'OK (claude-nine started 9Router itself)'
    }

    # Launcher end-to-end: a real routed request through claude-nine. Use the
    # absolute installed path, not a bare PATH lookup — a fresh shell's PATH
    # may not have refreshed yet even though Install-ClaudeNine.ps1 just
    # updated the User PATH (the equivalent of the macOS F7 fix).
    Write-Log 'Executing claude-nine end-to-end...'
    $claudeNineCmd = "$env:LOCALAPPDATA\BlackCEO\999\bin\claude-nine.cmd"
    if (-not (Test-Path $claudeNineCmd)) { Write-Blocker "claude-nine launcher not found at $claudeNineCmd after install." }
    $nineProbe = & $claudeNineCmd -p "Reply with exactly: routing works" 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Blocker "claude-nine end-to-end probe failed: $nineProbe"
    }
    if (($nineProbe | Out-String) -notmatch 'routing works') {
        Write-Blocker "claude-nine returned an unexpected response: $nineProbe"
    }
    Write-Log 'claude-nine end-to-end: OK'

    # 11b. Bundled personal skills: link every manifest skill into the real
    #      Claude config root (idempotent; re-runs pick up skills added after
    #      the first install), then verify each one by an actual SKILL.md check.
    $skillRoot = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $env:USERPROFILE '.claude' }
    # The linker reports per-skill failures itself and returns the failure
    # count; never fatal here (a missing manifest source must not block the
    # rest of setup).
    $skillLinkFailures = Link-BundledSkills $skillRoot
    if (-not $skillLinkFailures) { $skillLinkFailures = 0 }
    $skillLinkStatus = if ($skillLinkFailures -gt 0) { "WARNING: $skillLinkFailures skill link failure(s) - see 'skill ERROR' lines above" } else { 'OK' }
    $skillMissing = @()
    $skillVisibleDetail = @()
    foreach ($s in (Get-BundledSkills)) {
        if (-not (Test-Path (Join-Path $skillRoot "skills\$s\SKILL.md"))) {
            $skillMissing += $s
            $skillVisibleDetail += "  ${s}: MISSING"
        } else {
            $skillVisibleDetail += "  ${s}: OK"
        }
    }
    $skillVisible = if ($skillMissing.Count -eq 0) { 'OK' } else { "MISSING: $($skillMissing -join ', ')" }

    # Standalone ultimate-funnel-ai pack + caf helper, from the skill folder just
    # linked into $skillRoot. pack.py checks every digest before copying anything;
    # a mismatch stops setup here with pack.py's own message. A differing copy of
    # the person's own is kept and setup goes on; a box without this skill folder
    # skips the step.
    $standalonePackStatus = Install-StandalonePack (Join-Path $skillRoot 'skills')

    # Codex skill roots. Codex loads skills from BOTH ~/.agents/skills and
    # ~/.codex/skills (the pair install_local.py lists under its "codex"
    # runtime). Gated on ~/.codex existing: Codex itself is never conjured, and
    # when it IS present both roots are linked so the bundled
    # blackceo-signature-page skill loads either way. A skills/ subdirectory is
    # created when absent - that is a container for the link, not a claim that
    # Codex is installed. Same linker, same manifest, same idempotent rules.
    $codexLinkStatus = 'not present (~\.codex absent; Codex skills roots not linked)'
    $codexLinkDetail = @()
    $codexRoot = Join-Path $env:USERPROFILE '.codex'
    if (Test-Path $codexRoot) {
        $codexLinkStatus = 'linked (~\.codex\skills, ~\.agents\skills)'
        foreach ($cr in @($codexRoot, (Join-Path $env:USERPROFILE '.agents'))) {
            try { New-Item -ItemType Directory -Path (Join-Path $cr 'skills') -Force -ErrorAction Stop | Out-Null }
            catch { $codexLinkDetail += "  $cr\skills: could not create"; continue }
            $codexLinkFailures = Link-BundledSkills $cr
            if ($codexLinkFailures) { $skillLinkFailures += $codexLinkFailures }
            $cMissing = @()
            foreach ($s in (Get-BundledSkills)) {
                if (-not (Test-Path (Join-Path $cr "skills\$s\SKILL.md"))) { $cMissing += $s }
            }
            if ($cMissing.Count -eq 0) { $codexLinkDetail += "  $cr\skills: OK" }
            else { $codexLinkDetail += "  $cr\skills: MISSING $($cMissing -join ', ')" }
        }
        if ($skillLinkFailures -gt 0) { $skillLinkStatus = "WARNING: $skillLinkFailures skill link failure(s) - see 'skill ERROR' lines above" }
        else { $skillLinkStatus = 'OK' }
    }

    # 11b2. spec-protocol enforcement, operator remote, ultracode default,
    #       GitHub sign-in. All AFTER the claude-nine smoke probe above, so the
    #       probe runs exactly as before. None of these is fatal.
    #
    #  (a) Hooks (fix #1): copy + MERGE-register spec-protocol's four hooks
    #      (settings.json backed up first; existing entries kept). Roots: the
    #      shared config root, plus a real .claude-nine root when one exists.
    $hookRoots = @($skillRoot)
    $altNine = Join-Path $env:USERPROFILE '.claude-nine'
    if (-not $env:CLAUDE_CONFIG_DIR -and (Test-Path (Join-Path $altNine 'settings.json')) -and ($altNine -ne $skillRoot)) { $hookRoots += $altNine }
    $hooksStatus = 'OK'
    $hooksDetail = @()
    $installHooks = Join-Path $skillRoot 'skills\spec-protocol\tools\install-hooks.ps1'
    if (-not (Test-Path $installHooks)) {
        $hooksStatus = 'NOT INSTALLED - spec-protocol tools\install-hooks.ps1 not found'
    } else {
        foreach ($root in $hookRoots) {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            $hooksDetail += (& $installHooks -Root $root 2>&1 | Out-String).Trim()
            $hooksRc = $LASTEXITCODE
            $ErrorActionPreference = $prevEap
            if ($hooksRc -ne 0) { $hooksStatus = "WARNING: install-hooks exited $hooksRc for at least one root - see below" }
        }
    }
    Write-Log "spec-protocol hooks: $hooksStatus"

    #  (a2) Full-read guard (hook-skill component `full-read-guard`, default ON): the same narrow command a
    #       fleet roll uses. Copies only <root>\hooks\full-read-guard and merges only its four hook entries
    #       into that root's existing settings.json. Set FULL_READ_GUARD=0 to skip. Never fatal.
    $frgStatus = 'OK'
    $frgInstall = Join-Path $skillRoot 'skills\hook-skill\scripts\windows\Install-HookSkill.ps1'
    if ($env:FULL_READ_GUARD -eq '0') {
        $frgStatus = 'SKIPPED (FULL_READ_GUARD=0)'
    } elseif (-not (Test-Path $frgInstall)) {
        $frgStatus = 'NOT INSTALLED - hook-skill scripts\windows\Install-HookSkill.ps1 not found'
    } else {
        foreach ($root in $hookRoots) {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            $hooksDetail += (& $frgInstall -Only full-read-guard -Root $root 2>&1 | Out-String).Trim()
            $frgRc = $LASTEXITCODE
            $ErrorActionPreference = $prevEap
            if ($frgRc -ne 0) { $frgStatus = "WARNING: full-read-guard install exited $frgRc for at least one root - see below" }
        }
    }
    Write-Log "full-read-guard hook: $frgStatus"

    #  (b) Operator keys (fix #6, A6): each written ONLY when supplied; a key
    #      not supplied on this run keeps whatever an earlier run wrote.
    #        SPEC_PROTOCOL_OPERATOR_REMOTE_OWNER  backup org (repo-anchor)
    #        SPEC_PROTOCOL_OPERATOR_GH_TOKEN      token for that org (repo-anchor)
    #        VERCEL_TOKEN                         publishing (publish.sh)
    $operatorRemoteLine = 'not supplied (builds keep work local-only when GitHub sign-in is declined)'
    $opKeys = @()
    if ($OperatorRemoteOwner) {
        Set-OperatorKey $skillRoot 'SPEC_PROTOCOL_OPERATOR_REMOTE_OWNER' $OperatorRemoteOwner
        $operatorRemoteLine = "$OperatorRemoteOwner ($(Join-Path $skillRoot 'spec-protocol\operator.env'))"
    }
    if ($OperatorGhToken) { Set-OperatorKey $skillRoot 'SPEC_PROTOCOL_OPERATOR_GH_TOKEN' $OperatorGhToken; $opKeys += 'SPEC_PROTOCOL_OPERATOR_GH_TOKEN' }
    if ($OperatorVercelToken) { Set-OperatorKey $skillRoot 'VERCEL_TOKEN' $OperatorVercelToken; $opKeys += 'VERCEL_TOKEN' }
    $operatorKeysLine = if ($opKeys.Count) { "$($opKeys -join ', ') (values never shown)" } else { 'none supplied on this run (values never shown)' }
    $OperatorGhToken = $null; $OperatorVercelToken = $null

    #  (c) Ultracode on by default (fix #8): the launcher turns
    #      lastEffortSelection=ultracode into `--effort ultracode`. Seeded only
    #      when unset, through the one sanctioned writer, so a later user
    #      choice is never overwritten by a re-run.
    $ultracodeDefaultLine = 'kept (a saved effort choice already exists)'
    $st = Get-Content $StateFile -Raw | ConvertFrom-Json
    if (-not $st.lastEffortSelection) {
        & $NodeBin (Join-Path $Common 'record-effort-selection.mjs') $StateFile ultracode | Out-Host
        $ultracodeDefaultLine = if ($LASTEXITCODE -eq 0) { 'ON (lastEffortSelection=ultracode)' } else { 'NOT SET - record-effort-selection failed' }
    }

    #  (d) GitHub sign-in, once (fix #33). Skipped when already signed in.
    if (-not $ghOk) { $ghAuthLine = 'SKIPPED - gh is not installed (see the dependency summary)' }
    elseif (Test-Runs 'gh' @('auth', 'status')) { $ghAuthLine = 'OK (already signed in)' }
    elseif ([Console]::IsInputRedirected) {
        # Run in the background (AGENT_INSTALL.md step 7): the one-time code
        # would land in a log nobody sees and the device flow would stall
        # setup. The installing agent runs gh auth login as its own step.
        $ghAuthLine = 'PENDING - run as its own step: gh auth login --web --hostname github.com --git-protocol https'
    }
    else {
        Write-Log 'Signing in to GitHub: a browser window opens; enter the one-time code shown below.'
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        & gh auth login --web --hostname github.com --git-protocol https
        $ghAuthLine = if ($LASTEXITCODE -eq 0) { 'OK (signed in during setup)' } else { 'NOT SIGNED IN - run: gh auth login --web (until then builds keep work local-only)' }
        $ErrorActionPreference = $prevEap
    }

    # 11c. Auto-compaction at 500k tokens (both platforms). The shared helper
    #      merges exactly two keys (autoCompactEnabled, autoCompactWindow) into
    #      each config root's settings.json: it creates the file when missing,
    #      backs it up before changing it, preserves every other key, and
    #      REFUSES a file it cannot parse (reported honestly, never fatal).
    #      Applies to NEW sessions only; nothing running is signalled or
    #      restarted.
    $autoCompactHelper = Join-Path $Common 'apply-auto-compact.mjs'
    $autoCompactFailures = 0
    $autoCompactDetail = @()
    $autoCompactRoots = @($skillRoot)
    # Secondary root, mirrored from the macOS installer: only when
    # $env:USERPROFILE\.claude-nine is a REAL config root (proved by its own
    # settings.json) and is not the primary root. Never created here.
    if ($env:CLAUDE_CONFIG_DIR) { $autoCompactRoots = @($skillRoot) }
    else {
        $altRoot = Join-Path $env:USERPROFILE '.claude-nine'
        if ((Test-Path (Join-Path $altRoot 'settings.json')) -and ($altRoot -ne $skillRoot)) {
            $autoCompactRoots = @($skillRoot, $altRoot)
        }
    }
    foreach ($root in $autoCompactRoots) {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $acSettings = Join-Path $root 'settings.json'
        $acLocked = Unlock-SettingsFile $acSettings
        try {
            $autoCompactOut = (& $NodeBin $autoCompactHelper --settings $acSettings 2>&1 | Out-String).Trim()
            $autoCompactRc = $LASTEXITCODE
        } finally { Restore-SettingsLock $acSettings $acLocked }
        $ErrorActionPreference = $prevEap
        if ($autoCompactOut -like 'already set:*') {
            $autoCompactDetail += "  settings.json ($root): already set"
        } elseif ($autoCompactOut -like 'set:*') {
            $autoCompactDetail += "  settings.json ($root): set"
        } elseif ($autoCompactOut -like 'refusing:*') {
            $autoCompactDetail += "  settings.json ($root): refused"
        } else {
            $autoCompactDetail += "  settings.json ($root): failed"
        }
        if ($autoCompactRc -ne 0) { $autoCompactFailures++ }
    }
    $autoCompactStatus = if ($autoCompactFailures -gt 0) { "WARNING: $autoCompactFailures root(s) not set - see below" } else { 'OK' }
    Write-Log "Auto-compaction: $autoCompactStatus"

    # 11c2. Reasoning-level guard (both platforms, mirrored from macOS 9.8b).
    #       Runs LAST, after every writer: merges reasoning + five levels +
    #       real window into the stored kv rows and compiled catalog, logs
    #       fixes, then re-checks. A gap is a WARNING, never a silent pass.
    #       The launcher re-runs it every launch. Never fatal.
    try {
        $reasoningHelper = Join-Path $Common 'ensure-reasoning.mjs'
        $prevEap2 = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        $reasoningOut = (& $NodeBin $reasoningHelper 2>&1 | Out-String).Trim()
        $reasoningCheckOut = (& $NodeBin $reasoningHelper --check 2>&1 | Out-String).Trim()
        $reasoningCheckRc = $LASTEXITCODE
        $ErrorActionPreference = $prevEap2
    } catch { $reasoningOut = "failed: $($_.Exception.Message)"; $reasoningCheckRc = 1; $reasoningCheckOut = '' }
    $reasoningStatus = if ($reasoningCheckRc -eq 0) { 'OK' } elseif ($reasoningCheckRc -eq 3) { 'WARNING: gaps remain after ensure pass - see below' } else { "WARNING: ensure-reasoning could not complete (rc=$reasoningCheckRc) - see below" }
    $reasoningDetail = "  ensure pass: $reasoningOut`n  re-check ($reasoningCheckRc): $reasoningCheckOut`n"
    Write-Log "Reasoning guard: $reasoningStatus"

    # 11d. Permission mode: an unattended build stops at the first
    #      tool-permission prompt, so each root claude-nine reads gets
    #      permissions.defaultMode=bypassPermissions - created when the file is
    #      missing, merged in only when no defaultMode exists (an existing value
    #      is never overwritten; the file is backed up first). NOTE: on Windows
    #      claude-nine shares its config root with plain claude, so plain
    #      claude gets the same default. Never fatal.
    # Single quotes only inside the JS: Windows PowerShell 5.1 strips embedded
    # double quotes from arguments passed to a native command.
    $permJs = @'
const fs = require('fs'), f = process.argv[1];
let j = {};
if (fs.existsSync(f)) {
  try { j = JSON.parse(fs.readFileSync(f, 'utf8')); } catch { console.log('refused'); process.exit(2); }
  if (!j || typeof j !== 'object' || Array.isArray(j)) { console.log('refused'); process.exit(2); }
  if (j.permissions && j.permissions.defaultMode) { console.log('kept'); process.exit(0); }
  fs.copyFileSync(f, f + '.bak-' + Date.now());
}
j.permissions = Object.assign({}, j.permissions, { defaultMode: 'bypassPermissions' });
fs.mkdirSync(require('path').dirname(f), { recursive: true });
fs.writeFileSync(f + '.tmp', JSON.stringify(j, null, 2) + '\n');
fs.renameSync(f + '.tmp', f);
console.log('set');
'@
    $permDetail = @()
    foreach ($root in $autoCompactRoots) {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $permSettings = Join-Path $root 'settings.json'
        $permLocked = Unlock-SettingsFile $permSettings
        try {
            $permOut = (& $NodeBin -e $permJs $permSettings 2>&1 | Out-String).Trim()
        } finally { Restore-SettingsLock $permSettings $permLocked }
        $ErrorActionPreference = $prevEap
        $permDetail += "  settings.json ($root): $permOut"
    }
    Write-Log "Permission mode (bypassPermissions default):`n$($permDetail -join "`n")"

    # 12. Completion report. Provider lines derive from the live post-config probes
    #     (report.verified) - never hardcoded "OK". The dashboard link is surfaced
    #     so the client can favorite it.
    $reserved = if ($creds['OLLAMA_PLAN'] -eq '100') { 1 } else { 0 }
    $vFable = if ($report.verified.fable) { $report.verified.fable } else { 'unknown' }
    $vAgnes = if ($report.verified.agnes) { $report.verified.agnes } else { 'unknown' }
    $vOpus = if ($report.verified.opus) { $report.verified.opus } else { 'unknown' }
    $vSonnet = if ($report.verified.sonnet) { $report.verified.sonnet } else { 'unknown' }
    $vHaiku = if ($report.verified.haiku) { $report.verified.haiku } else { 'unknown' }
    $vOpenRouter = if ($report.verified.openrouter) { $report.verified.openrouter } else { 'unknown' }

    # Route strings come from the config report; fall back to the new defaults
    # only if the report lacks them (it never should after a successful configure run).
    $r = $report.resolvedRoutes
    $rFable   = if ($r.fable)   { $r.fable }   else { 'ds/deepseek-v4-flash(max)' }
    $rOpus    = if ($r.opus)    { $r.opus }    else { 'ds-max/deepseek-v4.1-flash(max)' }
    $rSonnet  = if ($r.sonnet)  { $r.sonnet }  else { 'ds/deepseek-v4-flash(max)' }
    $rHaiku   = if ($r.haiku)   { $r.haiku }   else { 'ds-light/deepseek-v4-flash' }
    $rVision  = if ($r.vision)  { $r.vision }  else { 'ollama/kimi-k2.6' }
    $dashUrl  = if ($report.dashboardUrl) { $report.dashboardUrl } else { "http://127.0.0.1:$Port" }

    # Thinking verification from the config report: one line per verified lane
    # ("verified max" / "verified off"), with downgrades surfaced as warnings.
    $thinkingLines = @()
    $labelMap = @{ opus = 'DS Max thinking'; sonnet = 'DS Flash thinking'; fable = 'DS Flash (subagent) thinking'; haiku = 'DS Light thinking' }
    foreach ($key in $labelMap.Keys) {
        if (-not $report.thinkingVerified) { break }
        $status = $report.thinkingVerified.$key
        if (-not $status) { continue }
        if ($status -eq 'ok-thinking')      { $thinkingLines += "$($labelMap[$key]): verified max" }
        elseif ($status -eq 'ok-no-thinking') { $thinkingLines += "$($labelMap[$key]): verified off" }
        else                                { $thinkingLines += "WARNING: $($labelMap[$key]) could not be verified ($status)" }
    }

    $passwordNote = ''
    # N10: report the configure outcome honestly — never claim the factory
    # default after a set. Values are never printed.
    $pwOutcome = if ($report.dashboardPasswordSet) { [string]$report.dashboardPasswordSet } else { 'unreported' }
    if ($pwOutcome -like 'set (*') {
        $passwordNote = "Dashboard: a strong password was set for you and stored DPAPI-protected at ~/.9router/dashboard-password.bin (current-user only). It is never printed here.`n"
    } elseif ($pwOutcome -like 'skipped (*') {
        $passwordNote = "Dashboard: no password was set this run ($pwOutcome).`n"
    } elseif ($pwOutcome -like 'kept (*') {
        $passwordNote = "Dashboard: your existing dashboard password was kept untouched.`n"
    } elseif ($report.mustChangePassword -eq $true) {
        $passwordNote = "Dashboard: the router still uses its initial password ($pwOutcome).`n"
    } else {
        $passwordNote = "Dashboard password: $pwOutcome.`n"
    }

    # N6 (QC round 3): surface the SERVED /v1/models verdicts in the
    # completion report (mirrors macOS). MISMATCH / not-listed is an
    # operator warning — never silent, never fatal.
    $servedNote = ''
    if ($report.servedSummary) {
        $sq = $report.servedSummary
        $servedLine = "ok=$($sq.ok) mismatch=$($sq.mismatch) not-listed=$($sq.notListed)"
        if (($sq.mismatch -eq 0) -and ($sq.notListed -eq 0)) {
            $servedNote = "Served model windows (live /v1/models): $servedLine - all match the configured values.`n"
        } else {
            $servedNote = "WARNING served model windows (live /v1/models): $servedLine - the router is serving catalog defaults, not the configured windows. Details:`n"
            if ($report.served) {
                foreach ($prop in $report.served.PSObject.Properties) {
                    $v = [string]$prop.Value
                    if ($v.Contains('MISMATCH') -or $v.Contains('not-listed')) { $servedNote += "  $($prop.Name): $v`n" }
                }
            }
        }
    }
    @"

999 SETUP: COMPLETE

Operating system: Windows
Claude Code: OK
Personal skills (normal claude and claude-nine share one config root): $skillVisible
Bundled skill links: $skillLinkStatus
Standalone ultimate-funnel-ai pack (caf): $standalonePackStatus
Codex skill links: $codexLinkStatus
Auto-compaction: settings 500k tokens - $autoCompactStatus; claude-nine compacts at 200k (launcher env, below the 256K fallback lane)
Auto-compaction per root:
Reasoning guard (levels + real windows): $reasoningStatus
$reasoningDetail
$($autoCompactDetail -join "`n")
Per-skill visibility:
$((@($skillVisibleDetail) + @($codexLinkDetail)) -join "`n")
claude-nine launcher: OK
claude-nine cold start (router stopped, launcher restarted it): $coldStartLine
Ultracode default: $ultracodeDefaultLine
spec-protocol hooks: $hooksStatus
full-read-guard hook: $frgStatus
$($hooksDetail -join "`n")
GitHub sign-in: $ghAuthLine
Operator backup owner: $operatorRemoteLine
Operator keys recorded: $operatorKeysLine
Normal claude routing: UNCHANGED
Node.js: OK
npm: OK
9Router: OK - $Base ($nineMode, v$nineVerStr)
DeepSeek Direct: $vFable
Ollama Cloud: OK
Agnes AI: $vAgnes
OpenRouter (optional): $vOpenRouter

Claude routes:
Fable/Subagents -> $rFable
Opus -> $rOpus
Sonnet -> $rSonnet
Haiku -> $rHaiku (thinking off)
Vision -> $rVision

Fallback:
Haiku -> $rHaiku, then agnes/agnes-2.5-flash: configured
$(if ($thinkingLines.Count) { $thinkingLines -join "`n" })
$passwordNote
$servedNote
Ollama plan: $($creds['OLLAMA_PLAN'])
Ollama Claude/9Router concurrency budget: $concurrency
Reserved for OpenClaw: $reserved

PDF auto-switch: DISABLED - not verified end-to-end
Audio auto-switch: DISABLED - Gemma 4 31B has no audio input

Agent Teams (experimental; applies to NEW Claude Code sessions only): $agentTeamsStatus
Role agents (short tool lists, DEC8 R13; applies to NEW sessions only): $roleAgentsStatus
$agentTeamsReport

Ultracode/effort override (applies to NEW shells and NEW sessions only): $ultracodeStatus
$ultracodeReport

Dashboard: $dashUrl - open this in your browser to manage providers and models. See the dashboard password note above (a stored strong password is never printed).

Launch routed Claude Code with: claude-nine

No API keys or passwords were printed.
"@ | Write-Host
    exit 0
} catch {
    Write-Error "setup-windows failed: $($_.Exception.Message)"
    exit 1
}
