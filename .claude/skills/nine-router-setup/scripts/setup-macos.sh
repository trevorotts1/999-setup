#!/usr/bin/env bash
# setup-macos.sh — macOS (Apple Silicon) orchestrator for the 999-setup repository.
# Idempotent: rerunning repairs/updates existing state instead of duplicating it.
#
# Flow:
#   1. Verify macOS + arm64.
#   2. Verify Claude Code exists.
#   3. Resolve Documents + locate/parse/validate API docs.md.
#   4. Dependency preflight: prove curl/osascript/shasum/tar/security/install
#      actually execute (never a `command -v` name lookup), install/repair
#      Node (absolute-path result, re-verified in THIS shell — never a PATH
#      export that died with a child process) and 9Router (real `--version`
#      proof), verify npm can reach its registry, and print an honest
#      dependency summary derived from those probes. Runs BEFORE any
#      provisioning, so a broken machine fails with one precise, named
#      blocker instead of a confusing failure halfway through setup.
#   5. Start 9Router, wait for health, first-run security.
#   6. Configure providers/routing/combos via shared Node helpers.
#   7. Install the claude-nine launcher + protected state.
#   8. Run smoke tests (including the launcher itself, end to end), then
#      register spec-protocol's hooks, default claude-nine to ultracode,
#      record the operator backup owner (only if given), and sign in to GitHub.
#   9. Print the completion report (no secrets; every line is either proven
#      by a fail()-gated step above it or derived from report.verified).
#
# Never prints API keys, the router token, or the dashboard password.
set -euo pipefail

# Real scripts dir: NINE_SETUP_SCRIPT_DIR wins (callers that source a temp copy under
# bash -c, where $0 is "bash"); else this file's own path, never the caller's $0.
_SELF_DIR="${NINE_SETUP_SCRIPT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)}"
SKILL_DIR="$(cd "$_SELF_DIR/.." && pwd)"
SCRIPTS="$SKILL_DIR/scripts"
COMMON="$SCRIPTS/common"
MACOS="$SCRIPTS/macos"
# Lock-aware settings writes: a locked settings file is unlocked for the write and always re-locked.
# shellcheck source=common/settings-lock.sh
. "$COMMON/settings-lock.sh"
REPO_ROOT="$(cd "$_SELF_DIR/../../../.." && pwd)"

# HELPER INVOCATION CONVENTION: every helper in $MACOS is called through an
# explicit `bash` prefix, never executed directly. The repo's shell scripts are
# tracked mode 755 so a plain `git clone` lands them executable, but the exec bit
# is the one piece of a checkout that does NOT reliably survive every delivery
# path — a GitHub source .zip, a copy across an exFAT/SMB volume, an extraction
# under a restrictive umask, or a clone with core.fileMode=false all strip it.
# When that happens a direct `"$MACOS/foo.sh"` dies with `Permission denied`
# (exit 126) partway through provisioning. The `bash` prefix depends on the mode
# bit not at all, so the install completes either way. Every helper here carries
# `#!/usr/bin/env bash`, so running it under `bash` is exactly what its shebang
# already asks for. The .mjs helpers follow the same rule via "$NODE_BIN".

PORT="${NINEROUTER_PORT:-20128}"
BASE="http://127.0.0.1:$PORT"
STATE_DIR="$HOME/Library/Application Support/BlackCEO/999"
STATE_FILE="$STATE_DIR/router-session.json"
REPO_NODE_DIR="$HOME/.local/share/999/node"

MIN_NODE=20
MIN_NPM=10

# Dependency-preflight summary lines. Populated only by real-execution probes
# below; never hand-set to a status the probe did not produce. NOTE: relies
# on always appending at least one element before ever expanding
# "${DEP_SUMMARY[@]}" — bash <4.4 (macOS ships 3.2) treats expanding a
# completely empty array under `set -u` as an unbound-variable error.
DEP_SUMMARY=()

log() { printf '[setup-macos] %s\n' "$*" >&2; }
fail() { printf 'BLOCKER: %s\n' "$*" >&2; exit 1; }

wait_for_health() {
  local tries=0
  while [ "$tries" -lt 40 ]; do
    if curl -fsS -o /dev/null "$BASE/api/health" 2>/dev/null; then
      return 0
    fi
    tries=$((tries + 1))
    sleep 0.5
  done
  return 1
}

parse_api_docs() {
  # Reads <Documents>/API docs.md into env vars. Never prints values.
  local file="$1"
  local key value
  while IFS= read -r line || [ -n "$line" ]; do
    line="$(printf '%s' "$line" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    [ -z "$line" ] && continue
    case "$line" in
      \#*) continue ;;
      *=*)
        key="${line%%=*}"
        value="${line#*=}"
        key="$(printf '%s' "$key" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
        value="$(printf '%s' "$value" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
        case "$key" in
          OLLAMA_API_KEY|DEEPSEEK_API_KEY|AGNES_API_KEY|OPENROUTER_API_KEY|OLLAMA_PLAN|AGNES_PLAN)
            export "$key=$value" ;;
        esac
        ;;
    esac
  done < "$file"
}

validate_plan() {
  local plan="$1" allowed="$2" name="$3"
  case " $allowed " in
    *" $plan "*) return 0 ;;
    *) fail "$name must be one of: $allowed (got '$plan')" ;;
  esac
}

resolve_claude() {
  # Same binary plain `claude` uses.
  local c
  c="$(command -v claude 2>/dev/null)" || true
  if [ -z "$c" ] && [ -x "$HOME/.local/bin/claude" ]; then
    c="$HOME/.local/bin/claude"
  fi
  if [ -z "$c" ] || ! "$c" --version >/dev/null 2>&1; then
    fail "Claude Code not found. Install it first (see README), then rerun."
  fi
  printf '%s' "$c"
}

# N9: ONE plan vocabulary (credential-contract.md + spec-protocol
# capacity-resolver.sh): OLLAMA_PLAN=20|100, AGNES_PLAN=free|40|100.
# Legacy words (free/pro/max, starter/plus/pro) normalize on read.
normalize_plans() {
  case "${OLLAMA_PLAN:-}" in
    free) OLLAMA_PLAN=20 ;;
    pro|max) OLLAMA_PLAN=100 ;;
  esac
  case "${AGNES_PLAN:-}" in
    starter) AGNES_PLAN=free ;;
    plus) AGNES_PLAN=40 ;;
    pro) AGNES_PLAN=100 ;;
  esac
}

concurrency_for_plan() {
  case "$1" in
    20|free) echo 2 ;;
    100|max|pro) echo 8 ;;
    *) echo 8 ;;
  esac
}

# probe_tool <label> <cmd...> — a REAL execution proof, never a `command -v`
# name lookup and never a hardcoded status. Records an honest DEP_SUMMARY
# line on success. On failure, stops the whole setup with one precise, named
# blocker. Exit 127 is reported as exactly what it is (command not
# found/unresolvable) — never re-labeled as a claim about whether the tool
# is "installed": these are all stock macOS tools, so 127 here means a
# non-standard environment, not a missing package to fetch.
probe_tool() {
  local label="$1"; shift
  local out rc
  out="$("$@" 2>&1)" && rc=0 || rc=$?
  if [ "$rc" -eq 0 ]; then
    DEP_SUMMARY+=("$(printf '%-14s OK   %s' "$label" "$(printf '%s' "$out" | head -1 | cut -c1-64)")")
    return 0
  fi
  if [ "$rc" -eq 127 ]; then
    fail "$label: command not found/unresolvable (exit 127 — this is a shell-abort code, not evidence either way about installation). $label ships with stock macOS; a non-standard environment is required to lose it. Probe: $*"
  fi
  fail "$label probe failed (exit $rc): $(printf '%s' "$out" | head -3)"
}

# probe_install — BSD `install` has no `--version`; prove it with a real,
# harmless file placement (exactly what install-claude-nine.sh needs it for)
# instead of guessing at a flag that may not exist.
probe_install() {
  local t1 t2
  t1="$(mktemp)"; t2="$(mktemp -u)"
  printf 'probe' > "$t1"
  if /usr/bin/install -m 600 "$t1" "$t2" 2>/dev/null && [ -f "$t2" ]; then
    rm -f "$t1" "$t2"
    DEP_SUMMARY+=("$(printf '%-14s OK   %s' install '/usr/bin/install placed a real file')")
    return 0
  fi
  rm -f "$t1" "$t2"
  fail "install: /usr/bin/install did not perform a real file placement (needed to install the claude-nine launcher). This ships with stock macOS."
}

# require_clt (fix #33) — Xcode Command Line Tools are REQUIRED: spec-protocol's
# tools and enforcement hooks run on git and python3, and on a fresh Mac both
# are CLT stubs until the CLT is installed. Not needed to fetch this repo (the
# curl+tar bootstrap stays CLT-free); needed to USE what it installs.
# `xcode-select --install` opens Apple's installer dialog; wait for it (bounded),
# then prove git and python3 by real execution.
require_clt() {
  local waited=0
  if ! xcode-select -p >/dev/null 2>&1; then
    log "Xcode Command Line Tools are required (git, python3). Opening Apple's installer — click Install and wait for it to finish."
    xcode-select --install >/dev/null 2>&1 || true
    while ! xcode-select -p >/dev/null 2>&1; do
      [ "$waited" -lt 3600 ] || fail "Xcode Command Line Tools were not installed within 60 minutes. Finish Apple's installer (or run: xcode-select --install), then rerun setup."
      sleep 15; waited=$((waited + 15))
    done
  fi
  probe_tool git git --version
  probe_tool python3 python3 --version
}

# ensure_pillow — Pillow for the bundled blackceo-signature-page skill, whose
# PDF review (tests/test_scripts.py, scripts/combine_review_pdf.py) imports it.
# N10: on a Homebrew-managed python3 (PEP 668 externally managed), BOTH
# `--user` and plain installs are refused — the old `--user` form failed
# there and the PDF review then failed on import. The one form every
# externally-managed interpreter accepts is `pip install --target` into the
# shared pydeps folder (the same contract ensure_jsonschema uses:
# $HOME/.claude/pydeps/py<X.Y>, override $OC_PYDEPS_DIR). The signature-page
# skill puts that folder first on sys.path (stage_gate.py pydeps block), so
# the probe below judges the install the way the skill does: a real import
# with the folder injected, never pip's exit code. --break-system-packages
# is never used. Never fatal: the rest of setup (router, launcher, routing)
# is unaffected, and a runtime that cannot import Pillow is reported BY NAME
# in the dependency summary so the agent that installs the skill sees it
# before running the PDF test.
ensure_pillow() {
  local out rc deps pyver
  pyver="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || echo 0.0)"
  deps="${OC_PYDEPS_DIR:-$HOME/.claude/pydeps/py$pyver}"
  # Probe exactly as the skill imports: pydeps folder first on sys.path.
  pillow_probe() { python3 -B -c 'import sys; sys.path.insert(0, sys.argv[1]); import PIL; print(PIL.__version__)' "$deps" 2>/dev/null; }
  if out="$(pillow_probe)"; then
    DEP_SUMMARY+=("$(printf '%-14s OK   %s' pillow "already importable via pydeps ($out)")")
    return 0
  fi
  log "Installing Pillow into $deps (needed by the blackceo-signature-page PDF review)..."
  set +e
  out="$(python3 -m pip install --quiet --disable-pip-version-check --no-input --target "$deps" Pillow 2>&1)"
  rc=$?
  set -e
  if out="$(pillow_probe)"; then
    DEP_SUMMARY+=("$(printf '%-14s OK   %s' pillow "pip install --target $deps ($out)")")
    return 0
  fi
  # Report WHY, without claiming a status the run did not produce: pip can exit
  # 0 and still leave 'import PIL' failing (a shim, or a path the interpreter
  # does not see), so the import is the verdict and rc only explains it.
  if [ "$rc" -eq 0 ]; then
    PILLOW_WHY="pip exited 0 but 'import PIL' still fails with $deps on sys.path"
  else
    PILLOW_WHY="python3 -m pip install --target $deps Pillow failed (rc=$rc)"
  fi
  DEP_SUMMARY+=("$(printf '%-14s MISSING — %s; PDF review of blackceo-signature-page will fail until Pillow is installed' pillow "$PILLOW_WHY")")
  log "WARNING: Pillow not importable after install ($PILLOW_WHY): $(printf '%s' "$out" | head -3)"
  return 0
}

# ensure_jsonschema [--check] — the Black Friday Launcher's ONE third-party
# runtime requirement. launcher_core/checkout.py imports Skill 79's validator,
# which does `import jsonschema` at module load; the declaration (and the
# version floor) is the Launcher's own requirements.txt. Skills 49, 71, 78-82,
# 44 and 38 import it too. This is the 999 counterpart of onboarding's
# oc_ensure_jsonschema and the ONE implementation of the step: the full install
# and `--skills-only` (the update path) both call it.
#   --check  read-only probe: prints the installed version and returns 0, or
#            prints the reason and returns 1. Never installs.
#   (none)   probe; when missing or older than the floor, install into the
#            shared pydeps folder, then re-probe. Idempotent (a good import
#            skips pip entirely) and FATAL on failure, unlike Pillow: a Launcher
#            that cannot import jsonschema cannot run at all, so a silent
#            MISSING line would ship a broken skill.
# WHERE: $HOME/.claude/pydeps/py<major>.<minor> (override: $OC_PYDEPS_DIR, used
# as the folder itself). The same contract as onboarding and the Command
# Center. `pip install --target` is the one form a Homebrew python (PEP 668,
# externally managed) accepts: plain and --user are refused there, and
# --break-system-packages is never used. No venv. The folder is versioned by
# python <major>.<minor> because jsonschema pulls compiled wheels, so a python
# upgrade re-converges into a new folder instead of loading the wrong ABI.
# The skills read that folder: the onboarding launch-family sync put the block
# that puts it first on sys.path (launcher_core/pydeps.py) into every skill that
# imports jsonschema. The probe does the same, so it judges the install the way
# the skills do: a REAL import plus
# the version floor, never find_spec or pip's exit code (an old jsonschema
# imports fine, and pip can exit 0 and leave the import broken). Everything
# stays inside this function so tests/verify_installer_python_deps.sh can
# extract it verbatim.
ensure_jsonschema() {
  local req="$SKILL_DIR/../black-friday-launcher/requirements.txt"
  local spec="" out ver py pyver deps stale
  local probe='import re, sys
sys.path.insert(0, sys.argv[2])
need = re.match(r"^[A-Za-z0-9_.-]+\s*>=\s*(\d+)(?:\.(\d+))?", sys.argv[1])
need = (int(need.group(1)), int(need.group(2) or 0)) if need else (0, 0)
try:
    import jsonschema
    from importlib.metadata import version
    v = version("jsonschema")
    got = (tuple(int(x) for x in re.findall(r"\d+", v)[:2]) + (0, 0))[:2]
except Exception as e:
    print("%s: %s" % (type(e).__name__, e)); sys.exit(1)
if got < need:
    print("installed %s is older than the required %d.%d" % (v, need[0], need[1])); sys.exit(1)
print(v)'
  [ -f "$req" ] && spec="$(sed -n 's/^[[:space:]]*\(jsonschema[^#[:space:]]*\).*/\1/p' "$req" | head -1)"
  [ -n "$spec" ] || spec="jsonschema>=4.0"
  py="$(command -v python3 || true)"
  pyver="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || echo 0.0)"
  deps="${OC_PYDEPS_DIR:-$HOME/.claude/pydeps/py$pyver}"
  # rc=0 only when the import works AND meets the floor; $ver is the version or the reason.
  if ver="$(python3 -B -W ignore -c "$probe" "$spec" "$deps" 2>&1)"; then
    if [ "${1:-}" = "--check" ]; then printf '%s\n' "$ver"
    else DEP_SUMMARY+=("$(printf '%-14s OK   %s' jsonschema "already importable ($ver)")"); fi
    return 0
  fi
  if [ "${1:-}" = "--check" ]; then printf '%s\n' "$ver"; return 1; fi
  log "Installing the Black Friday Launcher Python requirement ($spec) into $deps for $py ($ver)..."
  # `pip --upgrade --target` writes the new jsonschema next to the old
  # jsonschema-<old>.dist-info instead of replacing it, and importlib.metadata
  # reads whichever dist-info the directory listing returns first (the lowest
  # version on a sorted listing): a false "too old" after a floor raise. Clear
  # the old jsonschema first, only inside the pydeps folder (`|| true`: an unwritable one reaches the BLOCKER).
  for stale in "$deps"/jsonschema "$deps"/jsonschema-*; do
    if [ -e "$stale" ] || [ -L "$stale" ]; then rm -rf "$stale" 2>/dev/null || true; fi
  done
  out="$(python3 -m pip install --quiet --disable-pip-version-check --no-input --upgrade --target "$deps" "$spec" 2>&1)" || true
  # The import is the verdict, never pip's exit code.
  if ver="$(python3 -B -W ignore -c "$probe" "$spec" "$deps" 2>&1)"; then
    DEP_SUMMARY+=("$(printf '%-14s OK   %s' jsonschema "pip install --target $deps ($ver)")")
    return 0
  fi
  fail "Python package $spec could not be installed into $deps for $py (last check: $ver). The Black Friday Launcher cannot run without it. Fix: $py -m pip install --target $deps \"$spec\", then rerun setup. Last pip output: $(printf '%s' "$out" | tail -n 2 | tr '\n' ' ')"
}

# ensure_gh (fix #33) — GitHub CLI, used for the one-click GitHub sign-in that
# keeps a client's work backed up online. Homebrew when present, otherwise the
# official release zip from github.com/cli/cli into $HOME/.local/bin (Homebrew
# is never a prerequisite — CLAUDE.md rule 11). Never fatal: without gh the
# build still runs and anchors locally (spec-protocol repo-anchor local-only),
# so a failure is reported BY NAME in the dependency summary.
ensure_gh() {
  local v tmp why=""
  export PATH="$HOME/.local/bin:$PATH"
  if ! gh --version >/dev/null 2>&1; then
    if command -v brew >/dev/null 2>&1; then
      brew install gh >&2 || why="brew install gh failed"
    else
      tmp="$(mktemp -d)"
      v="$(curl -fsSLI -o /dev/null -w '%{url_effective}' https://github.com/cli/cli/releases/latest 2>/dev/null)"; v="${v##*/v}"
      if [ -n "$v" ] \
         && curl -fsSL "https://github.com/cli/cli/releases/download/v${v}/gh_${v}_macOS_arm64.zip" -o "$tmp/gh.zip" \
         && unzip -q "$tmp/gh.zip" -d "$tmp" \
         && mkdir -p "$HOME/.local/bin" \
         && install -m 755 "$tmp/gh_${v}_macOS_arm64/bin/gh" "$HOME/.local/bin/gh"; then :
      else
        why="official gh release download failed (version '${v:-unresolved}')"
      fi
      rm -rf "$tmp"
    fi
  fi
  if gh --version >/dev/null 2>&1; then
    DEP_SUMMARY+=("$(printf '%-14s OK   %s' gh "$(gh --version 2>&1 | head -1)")")
  else
    DEP_SUMMARY+=("$(printf '%-14s MISSING — %s; GitHub backup will run local-only until gh is installed (https://cli.github.com)' gh "${why:-gh did not execute after install}")")
  fi
}

# Link the bundled skills into one Claude config root. Idempotent: re-runs
# converge to exactly one current link per manifest skill — an existing link
# to the SAME source is left alone ("up to date"), a stale link is removed
# (the link only, never its target) and recreated.
#
# PRESERVATION (P15/XR-1, Trevor 2026-12-27): the adapter's plan decides, and
# its decide() is the authority. `preserve` means an installation that is newer,
# unreadable, or not the shipped bytes is left EXACTLY as it is - never
# replaced, and no backup minted. NO BACKUP COPIES, anywhere: the standalone
# fallback below (no repo checkout, so no adapter to ask) leaves a differing
# real directory in place and reports it as skipped (link_one_skill returns 1)
# instead of moving it aside.
# Missing sources fail per-skill with a clear error; other skills continue
# and the function returns the failure count (nonzero = at least one failed).
# Never creates a config root it was not handed — callers decide which roots
# are real.
#
# The skill list comes from installer-registration/bundle_adapter.py
# (--list-skills), which is the one implementation the Windows installer calls
# too, so the two install paths cannot disagree about what is bundled. In a
# repo checkout the adapter reads CONTROL/bundled-skills.txt; standalone
# installs (no repo above the skill) fall back to the hard-coded baseline below.
bundled_skills() {
  local manifest="" adapter="" out=""
  if [ -n "${REPO_ROOT:-}" ] \
     && [ -f "$REPO_ROOT/installer-registration/bundle_adapter.py" ] \
     && command -v python3 >/dev/null 2>&1; then
    adapter="$REPO_ROOT/installer-registration/bundle_adapter.py"
    if out="$(python3 -I -B "$adapter" --root "$REPO_ROOT" --list-skills 2>/dev/null)"; then
      printf '%s\n' "$out"
      return 0
    fi
  fi
  [ -n "${REPO_ROOT:-}" ] && [ -f "$REPO_ROOT/CONTROL/bundled-skills.txt" ] \
    && manifest="$REPO_ROOT/CONTROL/bundled-skills.txt"
  if [ -n "$manifest" ]; then
    sed -e 's/[[:space:]]*#.*$//' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' \
      -e '/^$/d' "$manifest"
  else
    printf '%s\n' nine-router-setup spec-protocol kaizen eli5 bro
  fi
}

# resolve_skill_source <name> — absolute physical path of the repo skill dir
# (or the already-installed ~/.claude copy as a standalone fallback); empty
# when the manifest skill has no source on this box.
resolve_skill_source() {
  local s="$1"
  if [ -d "$REPO_SKILL_DIR/../$s/SKILL.md" ] || [ -f "$REPO_SKILL_DIR/../$s/SKILL.md" ]; then
    (cd "$REPO_SKILL_DIR/../$s" 2>/dev/null && pwd -P) || true
  elif [ -f "$HOME/.claude/skills/$s/SKILL.md" ]; then
    (cd "$HOME/.claude/skills/$s" 2>/dev/null && pwd -P) || true
  fi
}

# link_one_skill <src> <dst> <name> — converge ONE skill to a link at <dst>
# pointing at physical <src>. Order of operations:
#   up-to-date check -> stale LINK removed (link only, never its target) ->
#   VERIFY the link resolves -> create. A differing REAL directory is NEVER
#   moved or copied: left exactly as it is, reported as skipped, returns 1.
#   NO BACKUP COPIES — ~/.claude-skill-backups is never created. Prints one
#   status line per skill; returns 1 on failure or skip.
# Sourced by the fixture tests and called directly with fixture paths.
link_one_skill() {
  local src="$1" dst="$2" name="$3"
  local dst_real
  [ -n "$src" ] && [ -n "$dst" ] && [ -n "$name" ] || {
    echo "skill ERROR: $name: internal missing src/dst/name" >&2; return 1; }
  dst_real="$(cd -P "$dst" 2>/dev/null && pwd -P)" || dst_real=""
  if [ -n "$dst_real" ] && [ "$dst_real" = "$src" ]; then
    echo "skill up to date: $name -> $dst"
    return 0
  fi
  if [ -e "$dst" ] || [ -L "$dst" ]; then
    if [ -L "$dst" ]; then
      rm -f "$dst" || { echo "skill ERROR: $name: could not remove stale link at $dst" >&2; return 1; }
    else
      echo "skill skipped: $name: $dst is a real directory that differs from the shipped copy; left untouched (no backup copy)"
      return 1
    fi
  fi
  mkdir -p "$(dirname "$dst")" 2>/dev/null || true
  if ! ln -sfn "$src" "$dst"; then
    echo "skill ERROR: $name: link creation failed for $dst -> $src" >&2
    return 1
  fi
  if [ ! -f "$dst/SKILL.md" ]; then
    echo "skill ERROR: $name: linked but SKILL.md missing at $dst" >&2
    return 1
  fi
  # Never create a nested skills/<name>/<name>: the link must resolve straight
  # to the source, with no same-named child directory at the destination.
  dst_real="$(cd -P "$dst" 2>/dev/null && pwd -P)" || dst_real=""
  if [ "$dst_real" != "$src" ] || [ -d "$dst/$name" ]; then
    echo "skill ERROR: $name: post-link assertion failed (dest resolves to '$dst_real', expected '$src'; nested '$dst/$name' present: $([ -d "$dst/$name" ] && echo yes || echo no))" >&2
    return 1
  fi
  echo "skill linked: $name -> $dst"
  return 0
}

link_skills_into_root() {
  local root="$1"
  local s src dst action digest failures=0 adapter="" plan=""
  [ -n "$root" ] || return 0
  mkdir -p "$root/skills" 2>/dev/null || return 0
  # One plan, produced by the same adapter the Windows installer calls: it
  # decides the source, the target and whether a link is already current, so
  # the two install paths cannot disagree. The OS-specific link call
  # (link_one_skill, below) is the only thing that differs by platform.
  if [ -n "${REPO_ROOT:-}" ] \
     && [ -f "$REPO_ROOT/installer-registration/bundle_adapter.py" ] \
     && command -v python3 >/dev/null 2>&1; then
    adapter="$REPO_ROOT/installer-registration/bundle_adapter.py"
    if plan="$(python3 -I -B "$adapter" --root "$REPO_ROOT" \
                --install-plan --claude-root "$root" 2>&1)"; then
      while IFS=$'\t' read -r action s src dst digest reason; do
        [ -n "$s" ] || continue
        case "$action" in
          missing)
            echo "skill ERROR: $s: no source found (manifest skill absent from repo and ~/.claude/skills)" >&2
            failures=$((failures + 1)) ;;
          up-to-date)
            echo "skill up to date: $s -> $dst" ;;
          link|relink)
            link_one_skill "$src" "$dst" "$s" || failures=$((failures + 1)) ;;
          preserve)
            # decide() refused or held this installation: a newer stamp, an
            # unreadable stamp, or bytes that are not the shipped tree (the
            # destination-only compatibility files live there). Nothing is
            # written and no backup is minted; the operator decides.
            echo "skill preserved: $s: $dst left unchanged (${reason:-no reason given})" ;;
          *)
            # An action this consumer does not know is NEVER a link: linking on an
            # unknown action is how a plan row silently replaced a real install.
            echo "skill ERROR: $s: unknown plan action '$action' for $dst - refusing to touch it" >&2
            failures=$((failures + 1)) ;;
        esac
      done <<< "$plan"
      return "$failures"
    fi
    # Never silently fall back to a second parser: that is the drift this
    # adapter exists to remove. Fail loudly instead.
    echo "skill ERROR: bundle adapter failed; refusing to fall back to a second parser" >&2
    if [ -n "$plan" ]; then echo "$plan" >&2; fi
    return 1
  fi
  # Standalone install with no repo checkout (no adapter to call).
  while IFS= read -r s; do
    [ -n "$s" ] || continue
    src="$(resolve_skill_source "$s")"
    if [ -z "$src" ]; then
      echo "skill ERROR: $s: no source found (manifest skill absent from repo and ~/.claude/skills)" >&2
      failures=$((failures + 1))
      continue
    fi
    dst="$root/skills/$s"
    # Never point a path at itself — the shared-root case, where the source of
    # the link and its destination are the same directory.
    [ "$src" != "$dst" ] || { echo "skill up to date: $s -> $dst"; continue; }
    link_one_skill "$src" "$dst" "$s" || failures=$((failures + 1))
  done < <(bundled_skills)
  return "$failures"
}

# hide_old_workflow_copies <bundled-skills-dir> [--check] — hide the logins inside the workflow
# copies convert-and-flow-operator saved before it hid them itself. Runs before the skills are
# linked or synced, while a stale link still leads to the folder an older copy wrote in. Deletes
# nothing, prints counts only, and never stops setup: a copy it could not change is reported.
hide_old_workflow_copies() {
  local tool="$1/nine-router-setup/scripts/hide_old_snapshots.py"
  [ -f "$tool" ] || return 0
  python3 -I -B "$tool" ${2:+"$2"} 2>/dev/null \
    || printf '[old workflow copies] WARNING: not finished (rc %s); setup goes on and the next update tries again\n' "$?"
}

# install_standalone_pack <skills-dir> — the standalone ultimate-funnel-ai pack
# and the caf helper, from the skill folder just linked into a config root.
# pack.py checks every file against pack-manifest.json before anything is
# copied (a digest that does not match stops setup here with pack.py's own
# message), copies the pack and the helper skills beside it, and runs the caf
# helper's own installer. Exit 3 from pack.py (a differing copy of the person's
# own was kept, never overwritten) is reported and setup goes on. A box with no
# ultimate-funnel-ai skill in that folder skips this step. Sets
# STANDALONE_PACK_STATUS for the completion report. Sourced by the installer
# tests and called directly with a scratch skills path.
install_standalone_pack() {
  local skills="$1"
  local pack="$skills/ultimate-funnel-ai/standalone/pack.py"
  local out rc
  if [ ! -f "$pack" ]; then
    STANDALONE_PACK_STATUS="SKIPPED - no ultimate-funnel-ai skill in $skills"
    log "standalone pack: $STANDALONE_PACK_STATUS"
    return 0
  fi
  set +e
  out="$(python3 -I -B "$pack" install 2>&1)"
  rc=$?
  set -e
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 3 ]; then
    fail "the standalone ultimate-funnel-ai pack was not installed (pack.py exit $rc): $out"
  fi
  printf '%s\n' "$out" | sed 's/^/[standalone-pack] /' >&2
  if [ "$rc" -eq 3 ]; then
    STANDALONE_PACK_STATUS="OK (installed from $skills; a differing copy of your own was kept)"
  else
    STANDALONE_PACK_STATUS="OK (installed from $skills; caf ready)"
  fi
  log "standalone pack: $STANDALONE_PACK_STATUS"
}

# install_skill_helpers — the pinned KIE/Agnes helpers
# (installer-registration/helpers), installed by the repository's own
# helper-deps.py into every config root this machine has. --preserve-existing:
# NO backup copies — a differing existing user file or directory is left
# untouched and helper-deps.py fails closed (nonzero), which stops setup here.
# It ends with its preflight, so exit 0 means every helper is in place. A
# standalone copy of this skill (no repository above it) has no helpers to
# install. Sets SKILL_HELPERS_STATUS for the completion report.
install_skill_helpers() {
  local deps="${REPO_ROOT:-}/installer-registration/helper-deps.py" out rc
  if [ ! -f "$deps" ]; then
    SKILL_HELPERS_STATUS="SKIPPED - no repository checkout above this skill"
    log "skill helpers: $SKILL_HELPERS_STATUS"
    return 0
  fi
  set +e
  out="$(python3 -I -B "$deps" install --preserve-existing 2>&1)"
  rc=$?
  set -e
  printf '%s\n' "$out" | sed 's/^/[skill-helpers] /' >&2
  if [ "$rc" -ne 0 ]; then
    fail "the skill helpers were not installed (helper-deps.py exit $rc): $out"
  fi
  SKILL_HELPERS_STATUS="OK"
  log "skill helpers: $SKILL_HELPERS_STATUS"
}

# Fix #52: the claude-nine launcher sources claude-code-lib.sh from its own
# directory, refuses to start without $HOME/.claude-nine/settings.json, and
# that settings file names get-9router-key.sh as its apiKeyHelper. Install
# both helpers next to the launcher ($HOME/.local/bin, where
# install-claude-nine.sh puts it).
install_launcher_support() {
  local f
  mkdir -p "$HOME/.local/bin"
  for f in claude-code-lib.sh get-9router-key.sh; do
    [ -f "$REPO_ROOT/launchers/macos/$f" ] || fail "launcher helper missing from the repo: launchers/macos/$f"
    install -m 755 "$REPO_ROOT/launchers/macos/$f" "$HOME/.local/bin/$f"
  done
  # The launcher re-applies the 9Router catalog and tool-name fixes on every
  # launch. The tool-name fix imports the catalog fix, so they travel together.
  install -m 644 "$COMMON/fix-9router-catalog.mjs" "$HOME/.local/bin/fix-9router-catalog.mjs"
  install -m 644 "$COMMON/fix-9router-toolnames.mjs" "$HOME/.local/bin/fix-9router-toolnames.mjs"
  install -m 644 "$COMMON/ensure-reasoning.mjs" "$HOME/.local/bin/ensure-reasoning.mjs"
  install -m 644 "$COMMON/fix-9router-lvl-caps.mjs" "$HOME/.local/bin/fix-9router-lvl-caps.mjs"
  install -m 644 "$COMMON/model-id.mjs" "$HOME/.local/bin/model-id.mjs"
  log "installed claude-code-lib.sh, get-9router-key.sh, fix-9router-catalog.mjs, fix-9router-toolnames.mjs, ensure-reasoning.mjs and fix-9router-lvl-caps.mjs in $HOME/.local/bin"
}

# Create $HOME/.claude-nine/settings.json ONLY when absent (never overwrites a
# user's file). Lane pins come from the configure report's resolvedRoutes (the
# routes this run actually built — references/model-routing.md); output and
# tool-concurrency caps follow model-routing.md's policy. The context cap is
# 1M (DeepSeek V4). Reads the config report on stdin. No secret is written:
# the token stays in the Keychain, fetched by the apiKeyHelper.
#
# PERMISSION MODE: an unattended build stops at the first tool-permission
# prompt, so the file carries permissions.defaultMode=bypassPermissions. An
# EXISTING file gets it merged in only when it has no permissions.defaultMode.
# OLD-STYLE FILE: an existing file missing apiKeyHelper or env.ANTHROPIC_BASE_URL
# cannot read the router token or reach the router (filed fault
# ninerouter-probe-old-settings-no-base-url); those two keys alone are added
# when absent, and every other key (model pin, aliases, hooks, concurrency)
# stays untouched. Existing values are never overwritten.
write_nine_settings() {
  local dir="$HOME/.claude-nine" _mig_out _mig_rc
  if [ -f "$dir/settings.json" ]; then
    if ! sl_unlock "$dir/settings.json"; then
      log "WARNING: claude-nine settings.json is locked and could not be unlocked — permission mode not set"
      return 0
    fi
    _mig_out="$(SETTINGS="$dir/settings.json" PORT="$PORT" HELPER="$HOME/.local/bin/get-9router-key.sh" "$NODE_BIN" -e '
      const fs = require("fs"), f = process.env.SETTINGS;
      let j;
      try { j = JSON.parse(fs.readFileSync(f, "utf8")); } catch { console.error("unparseable"); process.exit(2); }
      if (!j || typeof j !== "object" || Array.isArray(j)) { console.error("not an object"); process.exit(2); }
      const changed = [];
      if (!(j.permissions && j.permissions.defaultMode)) {
        // N8: settings backups are opt-in (NINE_BACKUP_SETTINGS=1). The temp
        // write below is the only file this merge ever creates by default.
        j.permissions = Object.assign({}, j.permissions, { defaultMode: "bypassPermissions" });
        changed.push("permissions.defaultMode");
      }
      if (!j.apiKeyHelper) { j.apiKeyHelper = process.env.HELPER; changed.push("apiKeyHelper"); }
      const env = j.env && typeof j.env === "object" && !Array.isArray(j.env) ? j.env : {};
      if (!env.ANTHROPIC_BASE_URL) {
        j.env = env;
        j.env.ANTHROPIC_BASE_URL = "http://127.0.0.1:" + process.env.PORT + "/v1";
        changed.push("env.ANTHROPIC_BASE_URL");
      }
      if (!changed.length) { console.log("kept"); process.exit(0); }
      fs.writeFileSync(f + ".tmp", JSON.stringify(j, null, 2) + "\n", { mode: 0o600 });
      fs.renameSync(f + ".tmp", f);
      console.log("migrated: " + changed.join(", "));
    ' 2>&1)"; _mig_rc=$?
    case "$_mig_rc" in
      0) case "$_mig_out" in
           migrated:*) log "claude-nine settings.json already present — migrated missing keys: ${_mig_out#migrated: } (other keys untouched)" ;;
           *) log "claude-nine settings.json already present — nothing to change" ;;
         esac ;;
      *) log "WARNING: claude-nine settings.json unreadable — permission mode/route keys not set (unattended runs may stop at a permission prompt)" ;;
    esac
    unset _mig_out _mig_rc
    sl_relock_all
    return 0
  fi
  mkdir -p "$dir"
  SETTINGS_OUT="$dir/settings.json" HELPER="$HOME/.local/bin/get-9router-key.sh" \
  PORT="$PORT" CONCURRENCY="$1" "$NODE_BIN" -e '
    let s = "";
    process.stdin.on("data", (c) => (s += c)).on("end", () => {
      const r = (JSON.parse(s) || {}).resolvedRoutes || {};
      for (const k of ["fable", "opus", "sonnet", "haiku", "subagent"]) {
        if (!r[k]) { console.error("config report has no " + k + " route"); process.exit(1); }
      }
      const out = {
        apiKeyHelper: process.env.HELPER,
        model: "opus",
        permissions: { defaultMode: "bypassPermissions" },
        env: {
          ANTHROPIC_BASE_URL: "http://127.0.0.1:" + process.env.PORT + "/v1",
          ANTHROPIC_DEFAULT_FABLE_MODEL: r.fable,
          ANTHROPIC_DEFAULT_OPUS_MODEL: r.opus,
          ANTHROPIC_DEFAULT_SONNET_MODEL: r.sonnet,
          ANTHROPIC_DEFAULT_HAIKU_MODEL: r.haiku,
          CLAUDE_CODE_SUBAGENT_MODEL: r.subagent,
          CLAUDE_CODE_MAX_CONTEXT_TOKENS: "1000000",
          CLAUDE_CODE_MAX_OUTPUT_TOKENS: "32000",
          CLAUDE_CODE_MAX_TOOL_USE_CONCURRENCY: String(process.env.CONCURRENCY || 2),
        },
      };
      require("fs").writeFileSync(process.env.SETTINGS_OUT, JSON.stringify(out, null, 2) + "\n", { mode: 0o600, flag: "wx" });
    });
  ' || fail "could not create $dir/settings.json"
  log "created $dir/settings.json (routes from this run, key via Keychain helper)"
}

# set_operator_key <config-root> <KEY> <value> — merge ONE key into
# <root>/spec-protocol/operator.env: other keys are kept, an older value of
# this key is replaced, the file stays mode 600 (written via a 600 temp file
# and renamed). Never prints the value.
set_operator_key() {
  local f="$1/spec-protocol/operator.env" tmp
  mkdir -p "$1/spec-protocol" || return 1
  tmp="$(mktemp "$f.XXXXXX")" || return 1
  chmod 600 "$tmp"
  { if [ -f "$f" ]; then grep -v "^$2=" "$f" || true; fi; printf '%s=%s\n' "$2" "$3"; } > "$tmp" && mv "$tmp" "$f"
}

# The scheduled tick (spec-protocol's five-minute cron line) is a background
# job, and macOS privacy CAN refuse such a job ~/Desktop, ~/Documents and
# ~/Downloads. It does not always: cron ticks have run inside ~/Downloads on a
# Mac whose privacy list holds no entry for cron at all. So a missing entry is
# NOT proof of a block, and the only proof is a cron-context read failing,
# which setup never stages (it never writes the crontab). This check therefore
# says GRANTED (cron holds an explicit Full Disk Access entry) or UNDETERMINED,
# never "blocked"; a real block is named by the tick itself, on the actual
# "Operation not permitted" (TICK-BLOCKED-BY-PRIVACY). The read is READ-ONLY and
# setup never changes a privacy setting; the fix is printed, with the command
# that opens its settings page.
FDA_PANE="x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"
cron_privacy_check() {
  local db="/Library/Application Support/com.apple.TCC/TCC.db" n v
  n="$(sqlite3 -readonly "$db" 'SELECT count(*) FROM access' 2>/dev/null)" || n=""
  case "$n" in
    ''|0|*[!0-9]*) ;;
    *) v="$(sqlite3 -readonly "$db" "SELECT auth_value FROM access WHERE service='kTCCServiceSystemPolicyAllFiles' AND client='/usr/sbin/cron'" 2>/dev/null)" || v=""
       [ "$v" = 2 ] && { CRON_FDA_LINE="GRANTED"; return 0; } ;;
  esac
  CRON_FDA_LINE="UNDETERMINED - no proof either way (no Full Disk Access entry for cron is not proof of a block); new projects go to ~/Projects, which needs none, and the tick names a real block itself (TICK-BLOCKED-BY-PRIVACY). If that line ever appears, the one step: System Settings > Privacy & Security > Full Disk Access, click +, press Command-Shift-G, type /usr/sbin/cron, click Open and switch it on. Open that page with: open \"$FDA_PANE\""
}

# ---------------------------------------------------------------------------
# --skills-only [--check] [--repair-links]: for boxes that ALREADY run 9Router
# and whose router settings must not change. Syncs bundled skill CONTENT only
# and NEVER reaches the install path: main() calls skills_only_mode and exits.
#
#   --skills-only          APPLY: add/refresh skill files under EXISTING skills roots.
#   --skills-only --check  CHECK: strictly read-only. No write command is reachable on
#                          this path (no mkdir/cp/ln/rm/mktemp, no redirect to a file,
#                          no here-doc - bash 3.2 here-docs create temp files); it only
#                          reports what APPLY would add or change.
#   --skills-only --repair-links
#                          OPT-IN repair of a stale installation. For a bundled skill
#                          whose destination is a STALE SYMLINK, the link itself is
#                          unlinked and this bundle's tree is materialised at the
#                          destination path. The link's old target directory is left
#                          completely untouched and its path is reported. Without the
#                          flag, today's behaviour stands: the link is left alone and
#                          reported STALE (exit 3). A foreign symlink is NEVER written
#                          through, with or without the flag. Every write is idempotent:
#                          a second run is a no-op.
#   --skills-only --refresh-updater
#                          OPT-IN self-refresh of the installed nine-router-setup
#                          copy (the one skill the sync deliberately excludes), in
#                          place, with the same safety rules as --repair-links and
#                          stricter on failure: every file is written to a temp name
#                          and renamed over the target, so a file is always COMPLETE
#                          (old or new, never truncated) and the FIRST error stops
#                          the refresh - a failure therefore always leaves the
#                          previous copy usable. A foreign symlink is never followed,
#                          replaced or written through; nothing is ever deleted (extra
#                          old entries are kept and reported with their exact paths);
#                          a second run is a no-op. When a safe in-place refresh
#                          cannot be guaranteed (a destination entry that is a symlink
#                          or not a regular file, no source in this bundle, a
#                          non-writable directory), the WHOLE refresh is refused
#                          BEFORE anything is written - each blocker reported BLOCKED
#                          with its exact path and reason and the full-install command
#                          printed - instead of half-updating. Without the flag nothing
#                          changes: the installed copy is only reported UPDATER_STALE
#                          (exit 5 under --check; APPLY delivered, so it exits 0).
#
# Unlike link_one_skill: NO backup dir, NO moving or deleting anything (the
# exceptions: unlinking a stale symlink itself under --repair-links, which never
# touches its target; unlinking the second signature-presentation link, below; and
# removing the one temp file a --refresh-updater run itself created when its
# rename fails - that file never existed before). A real
# skill dir is refreshed file by file in place.
# nine-router-setup itself is excluded from the sync: it is the installer, and
# replacing it is exactly what must not happen on these boxes. It is NEVER
# silently excluded from the report: when the installed copy differs from this
# bundle it is reported UPDATER_STALE with its exact path and the human action
# (the full install), counted in the RESULT line and in the exit status.
#
# Per bundled skill and destination the run distinguishes:
#   OK/delivered   content at the destination matches this bundle
#   BLOCKED        delivery impossible: no source in this bundle, or the
#                  destination is a plain file where a skill directory is
#                  expected - or a --refresh-updater that cannot be done
#                  safely (the whole refresh is refused before anything is
#                  written and the full-install command is printed).
#                  Counted separately, reported with the exact path
#                  and reason, and never reported as delivered; nothing is
#                  written for that skill.
#   STALE          a symlinked destination (or a symlinked file inside a real
#                  skill dir) carries content that differs from this bundle and
#                  was left alone (--repair-links repairs skill-level stale
#                  links only, never a file inside a foreign tree). EXCEPTION
#                  (canary N2): in APPLY, a skill-level stale symlink whose
#                  target stamp is strictly older than this bundle's stamp is
#                  repaired in place (link only, old target untouched) — the
#                  bundle_adapter "relink" case — so a healthy box converges
#                  instead of exiting 3 on every roll. CHECK reports WOULD
#                  REPAIR; equal/newer/unreadable stamps stay STALE.
#   UPDATER_STALE  the installed nine-router-setup copy differs from this bundle.
#   MODE DRIFT     an executable-mode difference; a +x difference is never
#                  silently ignored (APPLY refreshes a real file's mode).
#
# Exit status: 0 delivered; 1 write error; 3 stale symlink(s) left alone;
# 4 blocked (incomplete delivery, or a refused updater refresh); 5 updater
# stale - CHECK mode only. When several apply, the most severe wins (1, then 4,
# then 3, then 5); the RESULT line always carries every count.
# Not failures (always reported, never silent): UPDATER_STALE in APPLY mode (the
# skill content was delivered; the line + the RESULT "updater-stale" count say
# the installer copy is old and the full install is the human action), and a
# symlinked skill whose target carries every bundle entry intact and only keeps
# extra old entries the bundle no longer ships (OK line + "extra kept" count; a
# missing, changed or mode-drifted bundle entry is still STALE, exit 3).
#
# Equivalence is checked per entry and never claimed from regular-file byte
# comparison alone: file sets (missing and extra entries count), regular files
# by content and size, symlinks by target (with a destination symlink that
# would escape the tree flagged), and executable mode bits (drift reported).
# The comparison is read-only in every mode.
# ponytail: stale files in a real skill dir are kept (no prune); cp is not
# atomic (a re-run repairs); add a prune/atomic pass if needed.
# ---------------------------------------------------------------------------
so_print_paths() {
  printf '%s\n' \
    "[skills-only] WILL touch (and only these):" \
    "    <skills root>/<bundled skill>/** - add or refresh files; existing skills roots only" \
    "    skills roots considered: \$CLAUDE_CONFIG_DIR/skills, ~/.claude/skills, ~/.claude-nine/skills," \
    "      ~/.codex/skills, ~/.agents/skills (each only if it already exists; never created)" \
    "    <skills root>/51-signature-presentation - removed when it is a link and signature-presentation is in place;" \
    "      it is a second copy of that plugin. A real folder and the link's target are never touched" \
    "    workflow copies saved by convert-and-flow-operator (its data/snapshots folders) - logins and keys hidden" \
    "      in place, nothing else in them changed, none deleted" \
    "[skills-only] WILL NOT touch:" \
    "    9Router: ~/.9router (settings, database), the router process, its port, providers, combos, keys" \
    "    claude-nine: ~/.local/bin/claude-nine, claude-codex, claude-code-lib.sh, get-9router-key.sh," \
    "      fix-9router-*.mjs; ~/.claude-nine/settings.json and ~/.claude-nine/.last-effort" \
    "    other config: any settings.json (hooks, Agent Teams, auto-compact, ultracode override), operator.env" \
    "      ONE NARROW EXCEPTION, and it is NOT part of --skills-only: after a skills-only run, the roll path may run" \
    "      'hook-skill/scripts/macos/install.sh --only full-read-guard --root ~/.claude-nine' as its own command. That command" \
    "      copies only <root>/hooks/full-read-guard/** and merges only the four full-read-guard hook entries into an" \
    "      EXISTING <root>/settings.json (no other key, no other hook, no env value, no job, no file created elsewhere)." \
    "      --skills-only itself still never writes any settings.json." \
    "    state: Keychain token, ~/Library/Application Support/BlackCEO/999, ~/.local/share/999," \
    "      ~/Library/Logs/BlackCEO-999, API docs.md" \
    "    skipped: nine-router-setup (the installer itself - reported UPDATER_STALE when the installed copy differs, and the run still exits 0 when the skill content landed); source and destination are the same directory" \
    "    --refresh-updater only: the installed nine-router-setup copy is refreshed in place from this bundle" \
    "      (per-file temp+rename writes - a file is always complete, old or new; the first error stops the" \
    "      refresh and the previous copy stays usable; nothing is deleted - extra old entries are kept and" \
    "      reported; a foreign symlink is never followed or replaced - it refuses the whole refresh)" \
    "    blocked (counted separately, never reported as delivered): a bundled skill with no source in this" \
    "      bundle, or a destination that is a plain file where a skill directory is expected" \
    "    never overwritten: a symlinked skill or file stays untouched, but when its content differs" \
    "      from this bundle (a bundle entry missing, changed or mode-drifted) it is reported STALE and the" \
    "      run exits 3 (content was NOT delivered there); a target holding every bundle entry intact plus" \
    "      only extra old entries is reported OK with the extras listed and counted, and does not fail" \
    "    --repair-links only: a STALE symlinked skill is replaced by this bundle's tree at the destination" \
    "      path (the link is unlinked; its old target directory is left untouched and reported)" \
    "    never: backups, ~/.claude-skill-backups, moving or deleting any file, installing Node/9Router/gh/Vercel"
}

so_link_escapes() { # so_link_escapes <tree-root> <entry-rel> <target> -> 0 when the link leaves the tree
  local root="$1" rel="$2" tgt="$3" seg rest depth=0
  case "$tgt" in
    /*) case "$tgt" in "$root"/*) return 1 ;; *) return 0 ;; esac ;;
  esac
  rest="$(dirname "$rel")/$tgt"
  while [ -n "$rest" ]; do
    seg="${rest%%/*}"
    if [ "$seg" = "$rest" ]; then rest=""; else rest="${rest#*/}"; fi
    case "$seg" in
      ''|.) ;;
      ..) depth=$((depth - 1)); [ "$depth" -lt 0 ] && return 0 ;;
      *) depth=$((depth + 1)) ;;
    esac
  done
  return 1
}

so_tree_diff() { # so_tree_diff <src> <dst-dir> <detail:0|1> -> 0 when dst carries exactly this bundle's tree
  # Read-only typed equivalence: file sets both ways (missing/extra entries
  # count), regular files by content and size, symlinks by target (with a
  # destination symlink that would escape the tree flagged), executable mode
  # bits (drift reported, never silently ignored). Sets SO_TD_MODE to the
  # mode-drift count; SO_TD_DIFF=1 when anything differs; SO_TD_CONTENT=1 when a
  # BUNDLE entry is missing or differs (content not delivered there) and 0 when
  # the tree carries every bundle entry intact; SO_TD_EXTRA counts the extra old
  # entries the bundle no longer ships (they alone never mean "not delivered").
  local src="$1" dst="$2" detail="$3" rel sx dx s_tgt d_tgt
  SO_TD_DIFF=0; SO_TD_MODE=0; SO_TD_CONTENT=0; SO_TD_EXTRA=0
  if [ ! -d "$dst" ]; then
    if [ "$detail" = 1 ]; then printf '    DIFF: destination tree missing: %s\n' "$dst"; fi
    SO_TD_CONTENT=1
    return 1
  fi
  while IFS= read -r rel; do
    rel="${rel#./}"
    if [ -L "$src/$rel" ]; then
      if [ ! -L "$dst/$rel" ]; then
        if [ "$detail" = 1 ]; then printf '    DIFF %s/%s: bundle entry is a symlink (-> %s), destination is not\n' "$dst" "$rel" "$(readlink "$src/$rel")"; fi
        SO_TD_DIFF=1; continue
      fi
      s_tgt="$(readlink "$src/$rel")"; d_tgt="$(readlink "$dst/$rel")"
      if [ "$s_tgt" != "$d_tgt" ]; then
        if [ "$detail" = 1 ]; then printf '    DIFF %s/%s: symlink target differs (bundle -> %s, destination -> %s)\n' "$dst" "$rel" "$s_tgt" "$d_tgt"; fi
        SO_TD_DIFF=1
      fi
      if so_link_escapes "$dst" "$rel" "$d_tgt"; then
        if [ "$detail" = 1 ]; then printf '    FLAG %s/%s: destination symlink escapes the tree -> %s\n' "$dst" "$rel" "$d_tgt"; fi
      fi
    else
      if [ -L "$dst/$rel" ]; then
        if [ "$detail" = 1 ]; then printf '    DIFF %s/%s: bundle entry is a regular file, destination is a symlink (-> %s)\n' "$dst" "$rel" "$(readlink "$dst/$rel")"; fi
        SO_TD_DIFF=1; continue
      elif [ ! -f "$dst/$rel" ]; then
        if [ "$detail" = 1 ]; then
          if [ -e "$dst/$rel" ]; then printf '    DIFF %s/%s: bundle entry is a regular file, destination is not a regular file\n' "$dst" "$rel"
          else printf '    DIFF %s/%s: missing at the destination\n' "$dst" "$rel"; fi
        fi
        SO_TD_DIFF=1; continue
      fi
      if ! cmp -s "$src/$rel" "$dst/$rel"; then
        if [ "$detail" = 1 ]; then printf '    DIFF %s/%s: content or size differs\n' "$dst" "$rel"; fi
        SO_TD_DIFF=1; continue
      fi
      sx=0; dx=0
      case "$(stat -f %Lp "$src/$rel" 2>/dev/null)" in *[1357]) sx=1 ;; esac
      case "$(stat -f %Lp "$dst/$rel" 2>/dev/null)" in *[1357]) dx=1 ;; esac
      if [ "$sx" != "$dx" ]; then
        if [ "$detail" = 1 ]; then printf '    MODE DRIFT %s/%s: bundle %s vs destination %s\n' "$dst" "$rel" "$(stat -f %Lp "$src/$rel" 2>/dev/null)" "$(stat -f %Lp "$dst/$rel" 2>/dev/null)"; fi
        SO_TD_MODE=$((SO_TD_MODE + 1)); SO_TD_DIFF=1
      fi
    fi
  done < <(cd "$src" && find . \( -type f -o -type l \) ! -name .DS_Store | LC_ALL=C sort)
  SO_TD_CONTENT="$SO_TD_DIFF"
  while IFS= read -r rel; do
    rel="${rel#./}"
    if [ ! -e "$src/$rel" ] && [ ! -L "$src/$rel" ]; then
      if [ "$detail" = 1 ]; then printf '    DIFF %s/%s: extra entry at the destination, not in this bundle\n' "$dst" "$rel"; fi
      SO_TD_DIFF=1; SO_TD_EXTRA=$((SO_TD_EXTRA + 1))
    fi
  done < <(cd "$dst" && find . \( -type f -o -type l \) ! -name .DS_Store | LC_ALL=C sort)
  [ "$SO_TD_DIFF" -eq 0 ]
}

so_sync() { # so_sync <src> <dst> <check:0|1> <label> -> sets SO_NEW SO_CHG SO_SAME SO_SKP SO_STALE SO_MODE SO_FAIL
  local src="$1" dst="$2" check="$3" label="$4" rel st sx dx tgt
  SO_NEW=0; SO_CHG=0; SO_SAME=0; SO_SKP=0; SO_STALE=0; SO_MODE=0; SO_FAIL=0
  while IFS= read -r rel; do
    rel="${rel#./}"
    if [ -L "$src/$rel" ]; then
      # A bundle symlink is delivered as a link and compared by target, never
      # by following it. A destination link is never written through.
      tgt="$(readlink "$src/$rel")"
      if [ -L "$dst/$rel" ]; then
        if so_link_escapes "$dst" "$rel" "$(readlink "$dst/$rel")"; then
          printf '    FLAG %s/%s: destination symlink escapes the tree -> %s\n' "$label" "$rel" "$(readlink "$dst/$rel")"
        fi
        if [ "$(readlink "$dst/$rel")" = "$tgt" ]; then SO_SAME=$((SO_SAME + 1))
        else printf '    STALE (destination symlink differs from the bundle) %s/%s -> %s (bundle -> %s)\n' "$label" "$rel" "$(readlink "$dst/$rel")" "$tgt"; SO_STALE=$((SO_STALE + 1)); fi
        continue
      fi
      if [ -e "$dst/$rel" ]; then
        printf '    STALE (bundle entry is a symlink -> %s; destination is not a symlink - left alone) %s/%s\n' "$tgt" "$label" "$rel"
        SO_STALE=$((SO_STALE + 1)); continue
      fi
      if [ "$check" = 1 ]; then
        printf '    WOULD NEW %s/%s (symlink -> %s)\n' "$label" "$rel" "$tgt"
      elif mkdir -p "$(dirname "$dst/$rel")" && ln -s "$tgt" "$dst/$rel"; then
        :
      else
        printf '    ERROR could not write %s/%s\n' "$label" "$rel"; SO_FAIL=$((SO_FAIL + 1)); continue
      fi
      SO_NEW=$((SO_NEW + 1)); continue
    fi
    if [ -L "$dst/$rel" ]; then
      if so_link_escapes "$dst" "$rel" "$(readlink "$dst/$rel")"; then
        printf '    FLAG %s/%s: destination symlink escapes the tree -> %s\n' "$label" "$rel" "$(readlink "$dst/$rel")"
      fi
      if cmp -s "$src/$rel" "$dst/$rel" 2>/dev/null; then SO_SAME=$((SO_SAME + 1))
      else printf '    STALE (destination file is a symlink to different content) %s/%s -> %s\n' "$label" "$rel" "$(readlink "$dst/$rel")"; SO_STALE=$((SO_STALE + 1)); fi
      continue
    elif [ ! -e "$dst/$rel" ]; then st=NEW
    elif cmp -s "$src/$rel" "$dst/$rel"; then
      # Identical content, but a +x difference is never silently ignored.
      sx=0; dx=0
      case "$(stat -f %Lp "$src/$rel" 2>/dev/null)" in *[1357]) sx=1 ;; esac
      case "$(stat -f %Lp "$dst/$rel" 2>/dev/null)" in *[1357]) dx=1 ;; esac
      if [ "$sx" != "$dx" ]; then
        printf '    MODE DRIFT %s/%s: bundle %s vs destination %s\n' "$label" "$rel" "$(stat -f %Lp "$src/$rel" 2>/dev/null)" "$(stat -f %Lp "$dst/$rel" 2>/dev/null)"
        SO_MODE=$((SO_MODE + 1))
        if [ "$check" = 1 ]; then
          printf '    WOULD FIX MODE %s/%s\n' "$label" "$rel"
        elif chmod "$(stat -f %Lp "$src/$rel" 2>/dev/null)" "$dst/$rel"; then
          printf '    FIXED MODE %s/%s -> %s\n' "$label" "$rel" "$(stat -f %Lp "$src/$rel" 2>/dev/null)"
        else
          printf '    ERROR could not fix mode %s/%s\n' "$label" "$rel"; SO_FAIL=$((SO_FAIL + 1))
        fi
      fi
      SO_SAME=$((SO_SAME + 1)); continue
    else st=CHANGED; fi
    if [ "$check" = 1 ]; then
      printf '    WOULD %s %s/%s\n' "$st" "$label" "$rel"
    elif mkdir -p "$(dirname "$dst/$rel")" && cp -p "$src/$rel" "$dst/$rel"; then
      :
    else
      printf '    ERROR could not write %s/%s\n' "$label" "$rel"; SO_FAIL=$((SO_FAIL + 1)); continue
    fi
    if [ "$st" = NEW ]; then SO_NEW=$((SO_NEW + 1)); else SO_CHG=$((SO_CHG + 1)); fi
  done < <(cd "$src" && find . \( -type f -o -type l \) ! -name .DS_Store | LC_ALL=C sort)
}

so_refresh_updater() { # so_refresh_updater <src> <dst> <check:0|1> -> SO_RU=refreshed|would|blocked|error
  # OPT-IN self-refresh of the installed nine-router-setup copy
  # (--refresh-updater). In place, with the same safety rules as
  # --repair-links and stricter on failure:
  #   - a foreign symlink is never followed, replaced or written through;
  #   - nothing is ever deleted (extra old entries are kept and reported);
  #   - every line names the exact path and the action taken;
  #   - idempotent: a second run writes nothing;
  #   - a failure leaves the previous copy usable: each file is written to a
  #     temp name in its own directory and renamed over the target, so a file
  #     is always COMPLETE (old or new, never truncated) and the FIRST error
  #     stops the refresh. The only entry ever removed is the temp file THIS
  #     run created (it did not exist before; removing it is what keeps the
  #     tree exact).
  # Pass 1 is a read-only safety pre-scan: when a safe in-place refresh cannot
  # be guaranteed the WHOLE refresh is refused before anything is written
  # (no half-update), every blocker printed as BLOCKED with its exact path and
  # reason; the caller then prints the full-install command. Sets
  # SO_NEW/SO_CHG/SO_SAME/SO_MODE/SO_KEPT/SO_FAIL counts.
  local src="$1" dst="$2" check="$3" rel parent tmp need bad sx dx st
  SO_RU=refreshed; SO_NEW=0; SO_CHG=0; SO_SAME=0; SO_MODE=0; SO_KEPT=0; SO_FAIL=0

  # ---- pass 1: safety pre-scan (read-only) --------------------------------
  if [ ! -f "$src/SKILL.md" ]; then
    printf '    BLOCKED %s: no updater source in this bundle (%s) - nothing written\n' "$dst" "$src"
    SO_RU=blocked; return 0
  fi
  if [ -L "$dst" ]; then
    printf '    BLOCKED %s: installed updater is a symlink (-> %s) - a refresh would replace or write through a foreign link; nothing written\n' "$dst" "$(readlink "$dst")"
    SO_RU=blocked; return 0
  fi
  if [ ! -d "$dst" ]; then
    printf '    BLOCKED %s: installed updater is not a directory - nothing written\n' "$dst"
    SO_RU=blocked; return 0
  fi
  while IFS= read -r rel; do
    rel="${rel#./}"
    need=1
    if [ -L "$src/$rel" ]; then
      if [ -L "$dst/$rel" ] && [ "$(readlink "$dst/$rel")" = "$(readlink "$src/$rel")" ]; then need=0; fi
    elif [ -f "$dst/$rel" ] && [ ! -L "$dst/$rel" ] && cmp -s "$src/$rel" "$dst/$rel" 2>/dev/null; then
      sx=0; dx=0
      case "$(stat -f %Lp "$src/$rel" 2>/dev/null)" in *[1357]) sx=1 ;; esac
      case "$(stat -f %Lp "$dst/$rel" 2>/dev/null)" in *[1357]) dx=1 ;; esac
      [ "$sx" = "$dx" ] && need=0
    fi
    [ "$need" = 1 ] || continue
    # this entry WOULD be written - it must be safe to write
    if [ -e "$dst/$rel" ] || [ -L "$dst/$rel" ]; then
      if [ -L "$dst/$rel" ]; then
        printf '    BLOCKED %s/%s: destination entry is a symlink (-> %s) - a refresh would replace or write through a foreign link; nothing written\n' "$dst" "$rel" "$(readlink "$dst/$rel")"
        SO_RU=blocked; continue
      fi
      if [ -L "$src/$rel" ]; then
        printf '    BLOCKED %s/%s: this bundle ships a symlink (-> %s) where the installed copy has a real entry - a refresh would have to delete it; nothing written\n' "$dst" "$rel" "$(readlink "$src/$rel")"
        SO_RU=blocked; continue
      fi
      if [ ! -f "$dst/$rel" ]; then
        printf '    BLOCKED %s/%s: destination entry is not a regular file - nothing written\n' "$dst" "$rel"
        SO_RU=blocked; continue
      fi
    fi
    bad=0; parent="$(dirname "$dst/$rel")"
    # a symlinked directory anywhere below the updater root would send the
    # write into a foreign tree - never follow it, refuse the whole refresh
    probe="$parent"
    while [ "$probe" != "$dst" ] && [ "$probe" != "/" ] && [ "$probe" != "." ]; do
      if [ -L "$probe" ]; then
        printf '    BLOCKED %s/%s: directory %s is a symlink (-> %s) - a write would follow a foreign link; nothing written\n' "$dst" "$rel" "$probe" "$(readlink "$probe")"
        SO_RU=blocked; bad=1; break
      fi
      probe="$(dirname "$probe")"
    done
    [ "$bad" = 1 ] && continue
    while [ ! -d "$parent" ]; do
      if [ -e "$parent" ] || [ -L "$parent" ]; then
        printf '    BLOCKED %s/%s: %s exists but is not a directory - nothing written\n' "$dst" "$rel" "$parent"
        SO_RU=blocked; bad=1; break
      fi
      [ "$parent" = "$(dirname "$parent")" ] && break
      parent="$(dirname "$parent")"
    done
    [ "$bad" = 1 ] && continue
    if [ ! -w "$parent" ]; then
      printf '    BLOCKED %s/%s: directory %s is not writable - a safe in-place refresh cannot be guaranteed; nothing written\n' "$dst" "$rel" "$parent"
      SO_RU=blocked
    fi
  done < <(cd "$src" && find . \( -type f -o -type l \) ! -name .DS_Store | LC_ALL=C sort)
  [ "$SO_RU" = blocked ] && return 0
  [ "$check" = 0 ] || SO_RU=would

  # ---- pass 2: writes (per-file atomic temp+rename; first error stops) ----
  while IFS= read -r rel; do
    rel="${rel#./}"
    if [ -L "$src/$rel" ]; then
      if [ -L "$dst/$rel" ]; then SO_SAME=$((SO_SAME + 1)); continue; fi   # equal target (pass 1)
      if [ "$check" = 1 ]; then
        printf '    WOULD NEW %s/%s (symlink -> %s)\n' "$dst" "$rel" "$(readlink "$src/$rel")"
      elif mkdir -p "$(dirname "$dst/$rel")" && ln -s "$(readlink "$src/$rel")" "$dst/$rel"; then
        printf '    NEW %s/%s (symlink -> %s)\n' "$dst" "$rel" "$(readlink "$src/$rel")"
      else
        printf '    ERROR could not write %s/%s - refresh stopped here; the previous copy is unchanged from here on\n' "$dst" "$rel"
        SO_FAIL=$((SO_FAIL + 1)); SO_RU=error; return 0
      fi
      SO_NEW=$((SO_NEW + 1)); continue
    fi
    if [ ! -e "$dst/$rel" ]; then st=NEW
    elif cmp -s "$src/$rel" "$dst/$rel" 2>/dev/null; then
      sx=0; dx=0
      case "$(stat -f %Lp "$src/$rel" 2>/dev/null)" in *[1357]) sx=1 ;; esac
      case "$(stat -f %Lp "$dst/$rel" 2>/dev/null)" in *[1357]) dx=1 ;; esac
      if [ "$sx" != "$dx" ]; then
        if [ "$check" = 1 ]; then
          printf '    WOULD FIX MODE %s/%s\n' "$dst" "$rel"
        elif chmod "$(stat -f %Lp "$src/$rel" 2>/dev/null)" "$dst/$rel"; then
          printf '    FIXED MODE %s/%s -> %s\n' "$dst" "$rel" "$(stat -f %Lp "$src/$rel" 2>/dev/null)"
        else
          printf '    ERROR could not fix mode %s/%s - refresh stopped here; the previous copy is unchanged from here on\n' "$dst" "$rel"
          SO_FAIL=$((SO_FAIL + 1)); SO_RU=error; return 0
        fi
        SO_MODE=$((SO_MODE + 1))
      else SO_SAME=$((SO_SAME + 1)); fi
      continue
    else st=CHANGED; fi
    if [ "$check" = 1 ]; then
      printf '    WOULD %s %s/%s\n' "$st" "$dst" "$rel"
    else
      tmp="$(dirname "$dst/$rel")/.$(basename "$rel").refresh-tmp.$$"
      if mkdir -p "$(dirname "$dst/$rel")" && cp -p "$src/$rel" "$tmp" && mv -f "$tmp" "$dst/$rel"; then
        printf '    %s %s/%s\n' "$st" "$dst" "$rel"
      else
        rm -f "$tmp"   # this run's own temp only - nothing else is ever removed
        printf '    ERROR could not write %s/%s - refresh stopped here; the previous copy is unchanged from here on (every file is complete: old or new)\n' "$dst" "$rel"
        SO_FAIL=$((SO_FAIL + 1)); SO_RU=error; return 0
      fi
    fi
    if [ "$st" = NEW ]; then SO_NEW=$((SO_NEW + 1)); else SO_CHG=$((SO_CHG + 1)); fi
  done < <(cd "$src" && find . \( -type f -o -type l \) ! -name .DS_Store | LC_ALL=C sort)

  # extra old entries are KEPT (never deleted) and reported with exact paths
  while IFS= read -r rel; do
    rel="${rel#./}"
    if [ ! -e "$src/$rel" ] && [ ! -L "$src/$rel" ]; then
      if [ "$check" = 1 ]; then printf '    WOULD KEEP (extra old entry, never deleted) %s/%s\n' "$dst" "$rel"
      else printf '    KEPT (extra old entry, never deleted) %s/%s\n' "$dst" "$rel"; fi
      SO_KEPT=$((SO_KEPT + 1))
    fi
  done < <(cd "$dst" && find . \( -type f -o -type l \) ! -name .DS_Store | LC_ALL=C sort)
  return 0
}

# so_stamp <skill-dir> — version stamp on stdout ('' when none/unreadable):
# VERSION, then skill-version.txt (bundle_adapter.read_skill_version precedence).
# Read-only; never follows a symlinked stamp file.
so_stamp() {
  local f v
  for f in VERSION skill-version.txt; do
    [ -f "$1/$f" ] && [ ! -L "$1/$f" ] || continue
    v="$(cat "$1/$f" 2>/dev/null | tr -d ' \t\r\n' | sed 's/^v//')" || continue
    case "$v" in ''|*[!0-9.]*) continue ;; esac
    printf '%s' "$v"; return 0
  done
  printf ''
}

# so_stamp_newer <a> <b> — 0 when dotted-numeric a is strictly newer than b
# (missing parts count as 0, so 1.3 > 1.3.0 is false). Both must be dotted
# numerics; callers check emptiness first.
so_stamp_newer() {
  local a="$1" b="$2" ai bi n i av bv
  local -a ap bp
  IFS=. read -r -a ap <<< "$a"
  IFS=. read -r -a bp <<< "$b"
  n=${#ap[@]}; [ "${#bp[@]}" -gt "$n" ] && n=${#bp[@]}
  i=0
  while [ "$i" -lt "$n" ]; do
    av="${ap[$i]:-0}"; bv="${bp[$i]:-0}"
    case "$av" in ''|*[!0-9]*) av=0 ;; esac
    case "$bv" in ''|*[!0-9]*) bv=0 ;; esac
    [ "$av" -gt "$bv" ] && return 0
    [ "$av" -lt "$bv" ] && return 1
    i=$((i + 1))
  done
  return 1
}

skills_only_mode() { # skills_only_mode <check:0|1>
  local check="$1" markers="" roots="" r d s src src_real dst dst_real verb up old_target src_stamp dst_stamp
  local repair="$REPAIR_LINKS" js_ver
  local refresh="${REFRESH_UPDATER:-0}"
  local t_new=0 t_chg=0 t_same=0 t_fail=0 t_skip=0 t_stale=0 t_blocked=0 t_mode=0 t_updater=0 t_extra=0 skills_root="$SKILL_DIR/.."

  # 9Router detection - read-only: two stats and one local GET on /api/health.
  [ ! -d "$HOME/.9router" ] || markers="$markers ~/.9router"
  [ ! -f "$HOME/.local/bin/claude-nine" ] || markers="$markers ~/.local/bin/claude-nine"
  if curl -fsS -m 3 -o /dev/null "$BASE/api/health" 2>/dev/null; then markers="$markers router-answering:$PORT"; fi

  # Skills roots: ONLY ones whose skills/ dir already exists (never created), de-duplicated by physical path.
  for r in "${CLAUDE_CONFIG_DIR:-}" "$HOME/.claude" "$HOME/.claude-nine" "$HOME/.codex" "$HOME/.agents"; do
    [ -n "$r" ] && [ -d "$r/skills" ] || continue
    d="$(cd -P "$r/skills" && pwd -P)"
    case "
$roots" in *"
$d
"*) ;; *) roots="$roots$d
" ;; esac
  done

  if [ "$check" = 1 ]; then verb=WOULD; printf '[skills-only] mode: CHECK - read-only, nothing is written\n'
  else verb=DONE; printf '[skills-only] mode: APPLY - bundled skill content only\n'; fi
  if [ "$repair" = 1 ]; then
    printf '[skills-only] --repair-links: a stale symlinked skill is replaced (the link only) with this bundle tree\n'
  fi
  if [ "$refresh" = 1 ]; then
    printf '[skills-only] --refresh-updater: the installed nine-router-setup copy is refreshed IN PLACE from this bundle (per-file atomic writes; never through a foreign symlink; nothing is deleted)\n'
  fi
  printf '[skills-only] source clone: %s\n' "$(cd -P "$skills_root" && pwd -P)"
  if [ -n "$markers" ]; then
    printf '[skills-only] already-9Router box: YES (markers:%s)\n' "$markers"
  else
    printf '[skills-only] already-9Router box: NO (no ~/.9router, no claude-nine launcher, nothing answering on :%s)\n' "$PORT"
    [ "$check" = 1 ] || fail "--skills-only is for boxes that already run 9Router; this box does not - use the full install instead. Nothing was written."
  fi
  so_print_paths
  if [ "$check" = 1 ]; then hide_old_workflow_copies "$skills_root" --check; else hide_old_workflow_copies "$skills_root"; fi

  [ -n "$roots" ] || printf '[skills-only] no skills root exists on this box - nothing to do\n'
  while IFS= read -r d; do
    [ -n "$d" ] || continue
    printf '[skills-only] root: %s\n' "$d"
    while IFS= read -r s; do
      [ -n "$s" ] || continue
      src="$skills_root/$s"; dst="$d/$s"
      if [ ! -f "$src/SKILL.md" ]; then
        printf '  BLOCKED %s: no source in this bundle (%s) - %s NOT delivered, nothing written\n' "$s" "$src" "$dst"
        t_blocked=$((t_blocked + 1)); continue
      fi
      src_real="$(cd -P "$src" && pwd -P)"
      if [ -L "$dst" ]; then
        dst_real="$(cd -P "$dst" 2>/dev/null && pwd -P)" || dst_real=""
        if [ "$dst_real" = "$src_real" ]; then printf '  OK   %s: symlink already points at this clone\n' "$s"; t_same=$((t_same + 1))
        elif so_tree_diff "$src" "$dst_real" 1; then printf '  OK   %s: symlink to another root carrying identical content (%s)\n' "$s" "$dst_real"; t_same=$((t_same + 1))
        elif [ "$SO_TD_CONTENT" -eq 0 ]; then
          # Every bundle entry is there and identical; the tree only keeps old
          # entries this bundle no longer ships (kept, never deleted - the same
          # rule a real skill dir gets). Content WAS delivered: reported, not stale.
          printf '  OK   %s: symlink to another root carrying this bundle'"'"'s full content (%s); %d extra old entry(ies) there are not in this bundle - kept, never deleted (listed above)\n' "$s" "$dst_real" "$SO_TD_EXTRA"
          t_same=$((t_same + 1)); t_extra=$((t_extra + SO_TD_EXTRA))
        else
          t_mode=$((t_mode + SO_TD_MODE))
          # Canary N2 (2026-12-10): a plain --skills-only APPLY on a healthy Mac
          # exited 3 forever when a skill-level symlink pointed at an OLDER
          # tree (bridge dest stamp 1.3.4 vs bundle 1.3.15) — content not
          # delivered, nothing written, every roll red. bundle_adapter
          # _existing_row() calls exactly this case "relink" (shipped stamp
          # strictly newer than installed stamp; only the link is repointed,
          # old target untouched). Mirror it in APPLY so the run converges:
          # unlink the link only, materialise the bundle tree. Equal, newer,
          # unreadable or unstamped destinations keep today's STALE rc=3, and
          # CHECK never repairs (it reports WOULD REPAIR and stays read-only).
          src_stamp=""; dst_stamp=""
          [ -n "$dst_real" ] && src_stamp="$(so_stamp "$src")" && dst_stamp="$(so_stamp "$dst_real")"
          if [ "$repair" = 0 ] && [ -n "$src_stamp" ] && [ -n "$dst_stamp" ] && so_stamp_newer "$src_stamp" "$dst_stamp"; then
            if [ "$check" = 1 ]; then
              printf '  WOULD REPAIR %s: stale symlink at %s points at an older tree (installed %s < bundle %s) - APPLY would replace the link with this bundle tree; the old target is left untouched\n' "$s" "$dst" "$dst_stamp" "$src_stamp"
              t_stale=$((t_stale + 1))
            else
              old_target="$(readlink "$dst")"
              if rm -f "$dst" && mkdir -p "$dst"; then
                printf '  REPAIRED %s: stale symlink at %s (was -> %s; installed %s < bundle %s) replaced with this bundle tree; old target left untouched\n' "$s" "$dst" "$old_target" "$dst_stamp" "$src_stamp"
                so_sync "$src" "$dst" "$check" "$dst"
                t_new=$((t_new + SO_NEW)); t_chg=$((t_chg + SO_CHG)); t_same=$((t_same + SO_SAME)); t_skip=$((t_skip + SO_SKP)); t_stale=$((t_stale + SO_STALE)); t_mode=$((t_mode + SO_MODE)); t_fail=$((t_fail + SO_FAIL))
                printf '  %-5s %s: %d new, %d changed, %d unchanged, %d skipped, %d stale, %d mode drift\n' "$verb" "$s" "$SO_NEW" "$SO_CHG" "$SO_SAME" "$SO_SKP" "$SO_STALE" "$SO_MODE"
              else
                printf '  ERROR could not replace the stale symlink at %s (nothing else was changed)\n' "$dst"
                t_fail=$((t_fail + 1))
              fi
            fi
          elif [ "$repair" = 1 ] && [ "$check" = 0 ]; then
            # Opt-in repair: unlink the STALE SYMLINK ITSELF, then materialise
            # this bundle's tree at the destination path. The old target is
            # never touched - only reported.
            old_target="$(readlink "$dst")"
            if rm -f "$dst" && mkdir -p "$dst"; then
              printf '  REPAIRED %s: stale symlink at %s (was -> %s) replaced with this bundle tree; old target left untouched\n' "$s" "$dst" "$old_target"
              so_sync "$src" "$dst" "$check" "$dst"
              t_new=$((t_new + SO_NEW)); t_chg=$((t_chg + SO_CHG)); t_same=$((t_same + SO_SAME)); t_skip=$((t_skip + SO_SKP)); t_stale=$((t_stale + SO_STALE)); t_mode=$((t_mode + SO_MODE)); t_fail=$((t_fail + SO_FAIL))
              printf '  %-5s %s: %d new, %d changed, %d unchanged, %d skipped, %d stale, %d mode drift\n' "$verb" "$s" "$SO_NEW" "$SO_CHG" "$SO_SAME" "$SO_SKP" "$SO_STALE" "$SO_MODE"
            else
              printf '  ERROR could not replace the stale symlink at %s (nothing else was changed)\n' "$dst"
              t_fail=$((t_fail + 1))
            fi
          elif [ "$repair" = 1 ]; then
            printf '  WOULD REPAIR %s: replace the stale symlink at %s (currently -> %s) with this bundle tree; the old target is left untouched\n' "$s" "$dst" "${dst_real:-broken link}"
            t_stale=$((t_stale + 1))
          else
            printf '  STALE %s: symlink to a tree that differs from this bundle (%s) - left alone, content NOT delivered there\n' "$s" "${dst_real:-broken link}"
            t_stale=$((t_stale + 1))
          fi
        fi
        continue
      fi
      if [ -e "$dst" ] && [ ! -d "$dst" ]; then
        printf '  BLOCKED %s: %s is not a directory (a skill directory is expected) - left alone, NOT delivered, nothing written\n' "$s" "$dst"
        t_blocked=$((t_blocked + 1)); continue
      fi
      if [ -d "$dst" ] && [ "$(cd -P "$dst" && pwd -P)" = "$src_real" ]; then
        printf '  SKIP %s: source and destination are the same directory\n' "$s"; t_skip=$((t_skip + 1)); continue
      fi
      so_sync "$src" "$dst" "$check" "$dst"
      t_new=$((t_new + SO_NEW)); t_chg=$((t_chg + SO_CHG)); t_same=$((t_same + SO_SAME)); t_skip=$((t_skip + SO_SKP)); t_stale=$((t_stale + SO_STALE)); t_mode=$((t_mode + SO_MODE)); t_fail=$((t_fail + SO_FAIL))
      printf '  %-5s %s: %d new, %d changed, %d unchanged, %d skipped, %d stale, %d mode drift\n' "$verb" "$s" "$SO_NEW" "$SO_CHG" "$SO_SAME" "$SO_SKP" "$SO_STALE" "$SO_MODE"
    done < <(bundled_skills | grep -v -x nine-router-setup || true)

    # One plugin copy per host: this link is the signature-presentation plugin under a second folder name.
    if [ -L "$d/51-signature-presentation" ] && [ -f "$d/signature-presentation/.claude-plugin/plugin.json" ]; then
      if [ "$check" = 1 ]; then
        printf '  WOULD UNLINK %s: second copy of the signature-presentation plugin; its target is left untouched\n' "$d/51-signature-presentation"
      elif rm -f "$d/51-signature-presentation"; then
        printf '  UNLINKED %s: second copy of the signature-presentation plugin; its target was left untouched\n' "$d/51-signature-presentation"
      else
        printf '  ERROR could not unlink %s\n' "$d/51-signature-presentation"; t_fail=$((t_fail + 1))
      fi
    fi

    # nine-router-setup is excluded from the sync (it is the installer) but is
    # NEVER silently excluded from the report: an installed copy that differs
    # from this bundle is UPDATER_STALE and needs the full install to update -
    # unless the operator opted in to the in-place self-refresh below.
    up="$d/nine-router-setup"
    if [ ! -e "$up" ] && [ ! -L "$up" ]; then
      printf '  UPDATER nine-router-setup: not installed at %s - nothing to check\n' "$up"
    elif so_tree_diff "$skills_root/nine-router-setup" "$up" 0; then
      printf '  UPDATER nine-router-setup: up to date (%s)\n' "$up"
    elif [ "$refresh" = 1 ]; then
      so_refresh_updater "$skills_root/nine-router-setup" "$up" "$check"
      case "$SO_RU" in
        blocked)
          printf '  UPDATER NOT REFRESHED nine-router-setup: safe in-place refresh refused (reasons above) - nothing was written at %s; human action required: run the FULL install (bash %s with no --skills-only flag) to update the installer\n' "$up" "$_SELF_DIR/setup-macos.sh"
          t_blocked=$((t_blocked + 1)) ;;
        error)
          printf '  UPDATER REFRESH INCOMPLETE nine-router-setup: stopped at %s with %d error(s) (see the ERROR line); every file is complete (old or new) so the previous copy is still usable - human action required: run the FULL install (bash %s with no --skills-only flag) to update the installer\n' "$up" "$SO_FAIL" "$_SELF_DIR/setup-macos.sh"
          t_new=$((t_new + SO_NEW)); t_chg=$((t_chg + SO_CHG)); t_same=$((t_same + SO_SAME)); t_mode=$((t_mode + SO_MODE))
          t_fail=$((t_fail + 1)); t_updater=$((t_updater + 1)) ;;
        would)
          printf '  WOULD REFRESH nine-router-setup: %d new + %d changed file(s) WOULD be written at %s; %d unchanged; %d mode drift WOULD be fixed; %d extra old entry(ies) WOULD be kept (never deleted)\n' "$SO_NEW" "$SO_CHG" "$up" "$SO_SAME" "$SO_MODE" "$SO_KEPT"
          t_new=$((t_new + SO_NEW)); t_chg=$((t_chg + SO_CHG)); t_same=$((t_same + SO_SAME)); t_mode=$((t_mode + SO_MODE)) ;;
        refreshed)
          printf '  REFRESHED nine-router-setup: %d new + %d changed file(s) written at %s; %d unchanged; %d mode drift fixed; %d extra old entry(ies) kept (never deleted)\n' "$SO_NEW" "$SO_CHG" "$up" "$SO_SAME" "$SO_MODE" "$SO_KEPT"
          t_new=$((t_new + SO_NEW)); t_chg=$((t_chg + SO_CHG)); t_same=$((t_same + SO_SAME)); t_mode=$((t_mode + SO_MODE))
          if ! so_tree_diff "$skills_root/nine-router-setup" "$up" 0; then
            # kept extras still make the installed copy differ from this bundle
            printf '  UPDATER_STALE nine-router-setup: refreshed from this bundle but extra old entry(ies) were kept (never deleted, listed above): %s - human action required: run the FULL install (bash %s with no --skills-only flag) to replace the whole copy\n' "$up" "$_SELF_DIR/setup-macos.sh"
            t_updater=$((t_updater + 1))
          fi ;;
      esac
    else
      printf '  UPDATER_STALE nine-router-setup: installed copy differs from this bundle: %s - human action required: run the FULL install (bash %s with no --skills-only flag) to update the installer; --skills-only never touches it\n' "$up" "$_SELF_DIR/setup-macos.sh"
      t_updater=$((t_updater + 1))
    fi
  done < <(printf '%s' "$roots")

  # jsonschema (CON-12): the Black Friday Launcher's one runtime dependency. The
  # launcher link lands via the sync above, so a refreshed box must get its
  # dependency too. APPLY runs ensure_jsonschema (idempotent: importable = no pip)
  # in a subshell, because it fail()s on error - that becomes one counted error
  # here instead of aborting before the RESULT line. CHECK is read-only: reports.
  js_ver="$(ensure_jsonschema --check)" && js_why="" || { js_why="$js_ver"; js_ver=""; }
  if [ -n "$js_ver" ]; then
    printf '[skills-only] jsonschema: OK (already importable, %s)\n' "$js_ver"
  elif [ "$check" = 1 ]; then
    printf '[skills-only] jsonschema: WOULD INSTALL from black-friday-launcher/requirements.txt (python3 now: %s)\n' "$js_why"
  elif ( ensure_jsonschema ) && js_ver="$(ensure_jsonschema --check)"; then
    printf '[skills-only] jsonschema: INSTALLED (%s)\n' "$js_ver"
  else
    printf '[skills-only] jsonschema: ERROR could not be installed (see BLOCKER above) - the Black Friday Launcher cannot run until it is\n'
    t_fail=$((t_fail + 1))
  fi
  printf '[skills-only] RESULT (%s): %d new + %d changed file(s) %s; %d unchanged; %d skipped; %d blocked; %d stale; %d mode drift; %d updater-stale; %d extra kept; %d error(s)\n' \
    "$([ "$check" = 1 ] && echo check || echo apply)" "$t_new" "$t_chg" \
    "$([ "$check" = 1 ] && echo 'WOULD be written' || echo written)" "$t_same" "$t_skip" "$t_blocked" "$t_stale" "$t_mode" "$t_updater" "$t_extra" "$t_fail"
  [ "$t_fail" -eq 0 ] || return 1
  [ "$t_blocked" -eq 0 ] || return 4
  [ "$t_stale" -eq 0 ] || return 3
  # An out-of-date installer copy does not mean the skill content failed to land
  # (--skills-only never touches it, by design). APPLY delivered everything, so it
  # exits 0 and the UPDATER_STALE lines + the RESULT count carry the news; CHECK
  # is the status query, so it still exits 5.
  if [ "$t_updater" -ne 0 ] && [ "$check" = 1 ]; then return 5; fi
  [ "$t_updater" -eq 0 ] || printf '[skills-only] NOTE: %d updater-stale - skill content was delivered; the installed nine-router-setup copy is out of date (human action: the FULL install, see UPDATER_STALE above); exit 0\n' "$t_updater"
  return 0
}

main() {
  # Optional: the operator's GitHub org for client backups (fix #6). Taken ONLY
  # from --operator-remote-owner <org> or SPEC_PROTOCOL_OPERATOR_REMOTE_OWNER;
  # never guessed. Validated as a GitHub owner name before anything is written.
  OPERATOR_REMOTE_OWNER="${SPEC_PROTOCOL_OPERATOR_REMOTE_OWNER:-}"
  # Operator secrets come from the ENVIRONMENT only (never a flag: argv is
  # visible to every process on the machine). Written to operator.env (mode
  # 600) only when supplied; never printed, never guessed.
  OPERATOR_GH_TOKEN="${SPEC_PROTOCOL_OPERATOR_GH_TOKEN:-}"
  OPERATOR_VERCEL_TOKEN="${VERCEL_TOKEN:-}"
  SKILLS_ONLY=0; CHECK_ONLY=0; REPAIR_LINKS=0; REFRESH_UPDATER=0; OPERATOR_FLAG=0; UPDATE_COMBOS=0
  # DeepSeek route: direct (DEEPSEEK_API_KEY) or openrouter (OPENROUTER_API_KEY,
  # openrouter/deepseek/deepseek-v4.1-flash). Flag wins over NINE_DEEPSEEK_ROUTE.
  NINE_DEEPSEEK_ROUTE="${NINE_DEEPSEEK_ROUTE:-}"
  while [ $# -gt 0 ]; do
    case "$1" in
      --operator-remote-owner) OPERATOR_REMOTE_OWNER="${2:-}"; OPERATOR_FLAG=1; shift ;;
      --operator-remote-owner=*) OPERATOR_REMOTE_OWNER="${1#*=}"; OPERATOR_FLAG=1 ;;
      --deepseek-route) NINE_DEEPSEEK_ROUTE="${2:-}"; shift ;;
      --deepseek-route=*) NINE_DEEPSEEK_ROUTE="${1#*=}" ;;
      --update-combos) UPDATE_COMBOS=1 ;;
      --skills-only) SKILLS_ONLY=1 ;;
      --repair-links) REPAIR_LINKS=1 ;;
      --refresh-updater) REFRESH_UPDATER=1 ;;
      --check) CHECK_ONLY=1 ;;
      *) fail "unknown argument: $1 (options: --operator-remote-owner <github-org> | --deepseek-route direct|openrouter | --update-combos | --skills-only [--check] [--repair-links] [--refresh-updater])" ;;
    esac
    shift
  done
  case "$NINE_DEEPSEEK_ROUTE" in
    ""|direct|openrouter) ;;
    *) fail "--deepseek-route / NINE_DEEPSEEK_ROUTE must be direct or openrouter (got '$NINE_DEEPSEEK_ROUTE'). Nothing was written." ;;
  esac
  [ "$CHECK_ONLY" = 0 ] || [ "$SKILLS_ONLY" = 1 ] || fail "--check only applies with --skills-only (the full install has no dry-run). Nothing was written."
  [ "$REPAIR_LINKS" = 0 ] || [ "$SKILLS_ONLY" = 1 ] || fail "--repair-links only applies with --skills-only. Nothing was written."
  [ "$REFRESH_UPDATER" = 0 ] || [ "$SKILLS_ONLY" = 1 ] || fail "--refresh-updater only applies with --skills-only. Nothing was written."
  [ "$SKILLS_ONLY" = 0 ] || [ "$OPERATOR_FLAG" = 0 ] || fail "--skills-only never writes operator keys; do not combine it with --operator-remote-owner. Nothing was written."
  case "$OPERATOR_REMOTE_OWNER" in
    "") ;;
    -*|*[!A-Za-z0-9-]*) fail "--operator-remote-owner must be a GitHub user or org name (letters, digits, hyphens); got '$OPERATOR_REMOTE_OWNER'" ;;
  esac
  case "$OPERATOR_GH_TOKEN$OPERATOR_VERCEL_TOKEN" in
    *[[:space:]]*) fail "SPEC_PROTOCOL_OPERATOR_GH_TOKEN / VERCEL_TOKEN must be a single token with no spaces or line breaks (value not shown)" ;;
  esac

  # 1. OS + arch
  [ "$(uname -s)" = "Darwin" ] || fail "This orchestrator is macOS-only (uname -s = $(uname -s))."
  [ "$(uname -m)" = "arm64" ] || fail "Unsupported Mac architecture $(uname -m); requires Apple Silicon (arm64)."

  # --skills-only [--check]: skills content only, never the install path below.
  if [ "$SKILLS_ONLY" = 1 ]; then
    skills_only_mode "$CHECK_ONLY" || exit $?
    exit 0
  fi

  # 2. Claude Code
  CLAUDE_BIN="$(resolve_claude)"
  log "Claude Code: $CLAUDE_BIN"
  CLAUDE_VER="$("$CLAUDE_BIN" --version 2>&1 | head -1)"
  DEP_SUMMARY+=("$(printf '%-14s OK   %s (%s)' claude "$CLAUDE_VER" "$CLAUDE_BIN")")

  # 3. Dependency preflight. Repository ACQUISITION is not this script's job
  #    (Claude Code performs it per AGENT_INSTALL.md), but git and python3 are
  #    required to RUN spec-protocol, so require_clt proves both below.
  #    jq and openssl were audited and are unused by any script in this
  #    repository.
  # Runs BEFORE step 4 (Documents + API docs.md) on purpose: get-api-docs.sh
  # calls osascript internally to resolve the real Documents folder, with a
  # silent try/fallback (2>/dev/null || true) — if osascript is broken, that
  # call degrades quietly instead of naming the problem. Probing osascript
  # (and the other stock tools) for real HERE means a broken tool is caught
  # with one precise blocker instead of surfacing as a confusing downstream
  # Documents-resolution failure.
  log "Dependency preflight..."
  probe_tool curl curl --version
  probe_tool osascript osascript -e '1+1'
  probe_tool shasum shasum -a 256 /dev/null
  probe_tool tar tar --version
  probe_tool security security list-keychains
  probe_install
  require_clt
  ensure_gh
  ensure_pillow
  ensure_jsonschema

  # Node 20+ / npm 10+: install-node.sh installs/repairs ONLY when needed and
  # prints the ABSOLUTE path to a proven-working node binary on stdout. Never
  # trust a PATH export made inside install-node.sh's own process — it runs
  # as a separate child process, so any `export PATH=...` there dies the
  # instant it exits (this was the exact F2 bug). Every downstream node
  # invocation in this script uses $NODE_BIN directly instead.
  NODE_BIN="$(bash "$MACOS/install-node.sh")" || fail "Node.js install/verify failed."
  [ -n "$NODE_BIN" ] && [ -x "$NODE_BIN" ] || fail "install-node.sh did not return an executable node path (got: '$NODE_BIN')."
  # Re-resolve and re-confirm in THIS shell, right now — belt-and-suspenders
  # against exactly the class of bug F2 was: never carry a stale/absent PATH
  # forward on faith.
  NODE_VER="$("$NODE_BIN" --version 2>&1)" || fail "node at $NODE_BIN does not execute (--version failed): $NODE_VER"
  NODE_MAJOR="${NODE_VER#v}"; NODE_MAJOR="${NODE_MAJOR%%.*}"
  case "$NODE_MAJOR" in
    ''|*[!0-9]*) fail "node at $NODE_BIN reported an unparseable version: $NODE_VER" ;;
  esac
  [ "$NODE_MAJOR" -ge "$MIN_NODE" ] || fail "node at $NODE_BIN reports $NODE_VER (< $MIN_NODE) even right after install/verify."
  NODE_DIR="$(cd "$(dirname "$NODE_BIN")" && pwd)"
  NPM_BIN="$NODE_DIR/npm"
  [ -x "$NPM_BIN" ] || NPM_BIN="$(command -v npm 2>/dev/null || true)"
  [ -n "$NPM_BIN" ] && [ -x "$NPM_BIN" ] || fail "npm not found next to node at $NODE_DIR."
  NPM_VER="$("$NPM_BIN" --version 2>&1)" || fail "npm at $NPM_BIN does not execute (--version failed): $NPM_VER"
  NPM_MAJOR="${NPM_VER%%.*}"
  case "$NPM_MAJOR" in
    ''|*[!0-9]*) fail "npm at $NPM_BIN reported an unparseable version: $NPM_VER" ;;
  esac
  [ "$NPM_MAJOR" -ge "$MIN_NPM" ] || fail "npm at $NPM_BIN reports $NPM_VER (< $MIN_NPM) even right after install/verify."
  # Make the resolved binaries win PATH resolution for every child process
  # spawned from HERE ON (9router's own #!/usr/bin/env node shebang,
  # npm-spawned subprocesses, the launcher probe below). This export lives in
  # setup-macos.sh's OWN process — the parent of everything that follows —
  # not a grandchild whose export dies on exit.
  export PATH="$NODE_DIR:$PATH"
  # Record the proven node dir for the claude-nine launcher: a launch from cron
  # has no node on PATH, and 9Router's cli is `#!/usr/bin/env node`.
  { mkdir -p "$HOME/.local/share/999" && printf '%s\n' "$NODE_DIR" > "$HOME/.local/share/999/node-path"; } \
    || log "WARNING: could not record the node dir in ~/.local/share/999/node-path (launches from cron may not find node)"
  DEP_SUMMARY+=("$(printf '%-14s OK   %s (%s)' node "$NODE_VER" "$NODE_BIN")")
  DEP_SUMMARY+=("$(printf '%-14s OK   v%s (%s)' npm "$NPM_VER" "$NPM_BIN")")
  # If install-node.sh had to fall back to a repo-managed runtime (no system
  # Node satisfied the minimum), that runtime is off any default PATH in a
  # FUTURE terminal. Tell install-claude-nine.sh to fold it into the SAME
  # managed profile PATH block it already writes, so `claude-nine` (which
  # calls `node` directly) keeps working in the next session too.
  case "$NODE_BIN" in
    "$REPO_NODE_DIR"/*) export CLAUDE_NINE_EXTRA_PATH_DIR="$NODE_DIR" ;;
  esac

  log "Verifying npm registry reachability..."
  NPM_PING_OUT="$("$NPM_BIN" ping --registry https://registry.npmjs.org/ 2>&1)" || fail "npm cannot reach the registry (required to install 9router): $NPM_PING_OUT"
  DEP_SUMMARY+=("$(printf '%-14s OK   ping succeeded' 'npm registry')")

  # 9Router: install-nine-router.sh installs only when missing or broken;
  # existing working installs are kept as-is, and it PROVES the binary executes
  # (a real `--version` run, not a file-exists check) before returning its
  # absolute path.
  NINE_BIN="$(bash "$MACOS/install-nine-router.sh")" || exit 1
  [ -n "$NINE_BIN" ] && [ -x "$NINE_BIN" ] || fail "install-nine-router.sh did not return an executable path (got: '$NINE_BIN')."
  NINE_VER="$("$NINE_BIN" --version --skip-update </dev/null 2>&1)" || fail "9router at $NINE_BIN does not execute (--version failed): $NINE_VER"
  # Deliver + apply the 9Router bundle guards (assets/guards). Re-run after every 9Router upgrade:
  #   bash scripts/macos/install-9router-guards.sh [--upgrade [VERSION]]
  # Not fatal here: it exits 1 naming each patch it could not prove present.
  bash "$MACOS/install-9router-guards.sh" >&2 || log "WARNING: 9Router guards not all applied (see [guards] lines above); run install-9router-guards.sh --check"
  DEP_SUMMARY+=("$(printf '%-14s OK   v%s (%s)' 9router "$NINE_VER" "$NINE_BIN")")
  NINE_MODE_RAW="$(head -1 "${NINE_ROUTER_NPM_PREFIX:-$HOME/.local/share/999/npm}/last-install-mode" 2>/dev/null || true)"
  case "$NINE_MODE_RAW" in
    kept) NINE_MODE="existing install kept (no reinstall, no upgrade)" ;;
    reinstalled-broken) NINE_MODE="was present but broken - reinstalled" ;;
    fresh-install) NINE_MODE="freshly installed" ;;
    *) NINE_MODE="unknown" ;;
  esac
  # Correct 9Router's catalog limits (DeepSeek V4 Flash 1M context) BEFORE the
  # router starts, so no restart is needed. A router that is already running
  # keeps its loaded catalog, so leave it: the claude-nine launcher applies the
  # fix and restarts the router on its next launch. Never fatal.
  if ! curl -fsS -o /dev/null "$BASE/api/health" 2>/dev/null; then
    CAT_RC=0
    "$NODE_BIN" "$COMMON/fix-9router-catalog.mjs" >&2 || CAT_RC=$?
    case "$CAT_RC" in
      0|10) DEP_SUMMARY+=("$(printf '%-14s OK   catalog limits correct' '9router fix')") ;;
      *) DEP_SUMMARY+=("$(printf '%-14s WARN catalog fix undetermined (exit %s) - see above' '9router fix' "$CAT_RC")") ;;
    esac
    # N11: lvl-caps patch (declared caps win, levels for agnes/nemotron,
    # combo levels) — same pre-start window, same never-fatal rule. The
    # launcher re-applies it on every launch after a 9Router update.
    LVL_RC=0
    "$NODE_BIN" "$COMMON/fix-9router-lvl-caps.mjs" >&2 || LVL_RC=$?
    case "$LVL_RC" in
      0|10) DEP_SUMMARY+=("$(printf '%-14s OK   lvl-caps patch applied' '9router fix')") ;;
      *) DEP_SUMMARY+=("$(printf '%-14s WARN lvl-caps patch undetermined (exit %s) - see above' '9router fix' "$LVL_RC")") ;;
    esac
  fi

  # Vercel CLI, for publishing the finished product. Installed into the SAME
  # npm prefix as 9Router (spec-protocol's publish.sh looks there, then falls
  # back to `npx vercel`). Never fatal: publishing reports HOSTING-BLOCKED
  # by name when the CLI is missing.
  NINE_PREFIX="${NINE_ROUTER_NPM_PREFIX:-$HOME/.local/share/999/npm}"
  VERCEL_BIN="$NINE_PREFIX/bin/vercel"
  if ! "$VERCEL_BIN" --version >/dev/null 2>&1; then
    log "Installing the Vercel CLI into $NINE_PREFIX..."
    "$NPM_BIN" install -g --prefix "$NINE_PREFIX" vercel@64.0.2 >&2 || true
  fi
  if VERCEL_VER="$("$VERCEL_BIN" --version 2>/dev/null | tail -1)" && [ -n "$VERCEL_VER" ]; then
    DEP_SUMMARY+=("$(printf '%-14s OK   %s (%s)' vercel "$VERCEL_VER" "$VERCEL_BIN")")
  else
    DEP_SUMMARY+=("$(printf '%-14s MISSING — npm install -g --prefix %s vercel@64.0.2 failed; publishing falls back to npx vercel' vercel "$NINE_PREFIX")")
  fi

  log "Dependency preflight complete:"
  for line in "${DEP_SUMMARY[@]}"; do
    log "  $line"
  done

  # 4. Documents + API docs.md
  API_DOCS="$(bash "$MACOS/get-api-docs.sh")" || exit 1
  log "Credential file: $API_DOCS"
  parse_api_docs "$API_DOCS"
  # Every provider key is optional on its own; what is required is a usable set:
  #   - OLLAMA_API_KEY or OPENROUTER_API_KEY (at least one), and
  #   - a DeepSeek source: DEEPSEEK_API_KEY (direct) or OPENROUTER_API_KEY with the
  #     openrouter route. A missing key skips that provider (never a dead provider);
  #     placeholder text counts as absent (the lane is skipped, logged).
  for k in OLLAMA_API_KEY DEEPSEEK_API_KEY AGNES_API_KEY; do
    case "${!k:-}" in
      replace_with_real_key|changeme|your-key-here) log "$k is placeholder text in API docs.md - treated as absent"; export "$k="  ;;
    esac
  done
  # Plans are only meaningful (and only validated) for a provider that has a key.
  # A missing plan name falls back; only a wrong non-empty value fails.
  # agent-pull-fix: R11
  OLLAMA_PLAN="${OLLAMA_PLAN:-100}"; AGNES_PLAN="${AGNES_PLAN:-free}"
  normalize_plans
  if [ -n "${OLLAMA_API_KEY:-}" ]; then validate_plan "${OLLAMA_PLAN:-}" "20 100" "OLLAMA_PLAN"; fi
  if [ -n "${AGNES_API_KEY:-}" ]; then validate_plan "${AGNES_PLAN:-}" "free 40 100" "AGNES_PLAN"; fi

  # OPENROUTER_API_KEY is OPTIONAL: absent/placeholder = skip the lane, never a blocker.
  case "${OPENROUTER_API_KEY:-}" in
    ""|replace_with_real_key|changeme|your-key-here) export OPENROUTER_API_KEY="" ;;
  esac
  if [ -n "${OPENROUTER_API_KEY:-}" ]; then
    log "OpenRouter: optional key found - lane will be wired"
  else
    log "OpenRouter: no OPENROUTER_API_KEY in API docs.md - lane will be skipped"
  fi

  # DeepSeek route. Default = direct when a DeepSeek key exists; with no DeepSeek key
  # but an OpenRouter key the openrouter route is used (logged, never silent).
  if [ -z "$NINE_DEEPSEEK_ROUTE" ]; then
    if [ -n "${DEEPSEEK_API_KEY:-}" ]; then NINE_DEEPSEEK_ROUTE=direct
    elif [ -n "${OPENROUTER_API_KEY:-}" ]; then NINE_DEEPSEEK_ROUTE=openrouter; log "No DEEPSEEK_API_KEY: DeepSeek lanes use the OpenRouter route"
    fi
  fi
  case "$NINE_DEEPSEEK_ROUTE" in
    direct) [ -n "${DEEPSEEK_API_KEY:-}" ] || fail "DeepSeek route is direct but DEEPSEEK_API_KEY is missing in $API_DOCS (or use --deepseek-route openrouter with OPENROUTER_API_KEY)" ;;
    openrouter)
      [ -n "${OPENROUTER_API_KEY:-}" ] || fail "DeepSeek route is openrouter but OPENROUTER_API_KEY is missing in $API_DOCS"
      DEEPSEEK_API_KEY="" ;;  # no direct DeepSeek provider on this route
    *) fail "No DeepSeek source: set DEEPSEEK_API_KEY, or OPENROUTER_API_KEY with --deepseek-route openrouter (in $API_DOCS)" ;;
  esac
  [ -n "${OLLAMA_API_KEY:-}" ] || [ -n "${OPENROUTER_API_KEY:-}" ] || fail "Need at least one of OLLAMA_API_KEY or OPENROUTER_API_KEY in $API_DOCS"
  export NINE_DEEPSEEK_ROUTE
  log "DeepSeek route: $NINE_DEEPSEEK_ROUTE; Ollama: $([ -n "${OLLAMA_API_KEY:-}" ] && echo wired || echo skipped); Agnes: $([ -n "${AGNES_API_KEY:-}" ] && echo wired || echo skipped)"

  # 5. Start + health + first-run security
  # SETUP_ROUTER_PID is set ONLY when this run started the router; the smoke
  # test stops exactly that router to prove the launcher's cold start.
  SETUP_ROUTER_PID=""
  if ! curl -fsS -o /dev/null "$BASE/api/health" 2>/dev/null; then
    mkdir -p "$HOME/Library/Logs/BlackCEO-999"
    # --host 127.0.0.1 is a security requirement: default binds 0.0.0.0 and
    # exposes the dashboard + /v1 (holding provider keys) to the LAN.
    # --skip-update (N1): without it the 0.6.x CLI prints "Exiting..." and
    # setup stops with "BLOCKER: 9Router did not become healthy" on a fresh
    # Mac. The claude-nine launcher already passes it; setup must match.
    nohup "$NINE_BIN" --no-browser --host 127.0.0.1 --skip-update </dev/null > "$HOME/Library/Logs/BlackCEO-999/9router.log" 2>&1 &
    SETUP_ROUTER_PID=$!
    log "9Router starting on :$PORT"
  fi
  wait_for_health || fail "9Router did not become healthy on $BASE"

  # N10: dashboard password. Login uses the factory default (or the stored
  # owner password when NINEROUTER_DASHBOARD_PW / the stored credential file
  # provides one). When the box still runs the factory default, setup mints
  # a strong password, hands it to the configure helper ONCE via env to set
  # it (PATCH /api/settings newPassword), and stores it with the other local
  # secrets (~/.9router/dashboard-password, mode 600, same store family as
  # the gateway token file). It is NEVER printed. An owner-set password is
  # never rotated. The router binds 127.0.0.1 only (above), so this is
  # hardening of the local surface, not a LAN exposure fix.
  # QC round-2 blocker 2: the stored password IS the login password on
  # re-runs. Keeping DASHBOARD_PW at the factory default while the minted
  # value sat in a separate SET variable meant configure and the token
  # fetch both logged in with 123456 after the first successful set —
  # HTTP 401, every later setup run dead. One variable now: env override
  # wins, then the stored file, then a freshly minted value to set.
  DASHBOARD_PW="${NINEROUTER_DASHBOARD_PW:-}"
  DASHBOARD_PW_SET=""
  _pw_file="$HOME/.9router/dashboard-password"
  _stored_pw=""
  if [ -z "$DASHBOARD_PW" ] && [ -s "$_pw_file" ]; then
    _stored_pw="$(cat "$_pw_file" 2>/dev/null || true)"
    case "$_stored_pw" in ""|123456) _stored_pw="" ;; *) DASHBOARD_PW="$_stored_pw" ;; esac
  fi
  if [ -z "$DASHBOARD_PW" ]; then
    DASHBOARD_PW="123456"
    DASHBOARD_PW_SET="$(openssl rand -base64 24 2>/dev/null | tr -d '\n' || head -c 24 /dev/urandom | base64 | tr -d '\n')"
    if [ -n "$DASHBOARD_PW_SET" ]; then
      ( umask 077; mkdir -p "$HOME/.9router" && chmod 700 "$HOME/.9router" && printf '%s' "$DASHBOARD_PW_SET" > "$_pw_file.tmp.$$" && chmod 600 "$_pw_file.tmp.$$" && mv "$_pw_file.tmp.$$" "$_pw_file" ) || true
      log "Dashboard password: generated and stored mode-600 at ~/.9router/dashboard-password (never printed); configure will set it if the box still runs the factory default."
    fi
  fi
  unset _pw_file _stored_pw

  # 6. Live model resolution (shared helper; env keys stay in memory only).
  log "Resolving live provider catalogs..."
  RESOLVED_JSON="$(
    DEEPSEEK_API_KEY="${DEEPSEEK_API_KEY:-}" \
    OLLAMA_API_KEY="${OLLAMA_API_KEY:-}" \
    AGNES_API_KEY="${AGNES_API_KEY:-}" \
    OPENROUTER_API_KEY="${OPENROUTER_API_KEY:-}" \
    "$NODE_BIN" "$COMMON/resolve-models.mjs" --all
  )" || fail "live model resolution failed"
  log "Live catalogs resolved."

  # 7. Configure 9Router (providers, combos, capacity, settings).
  CONFIGURE_OUT="$(
    NINEROUTER_BASE="$BASE" \
    NINEROUTER_DASHBOARD_PW="$DASHBOARD_PW" \
    DEEPSEEK_API_KEY="${DEEPSEEK_API_KEY:-}" \
    OLLAMA_API_KEY="${OLLAMA_API_KEY:-}" \
    AGNES_API_KEY="${AGNES_API_KEY:-}" \
    OPENROUTER_API_KEY="${OPENROUTER_API_KEY:-}" \
    OLLAMA_PLAN="$OLLAMA_PLAN" \
    AGNES_PLAN="$AGNES_PLAN" \
    DEEPSEEK_FLASH_VARIANT="${DEEPSEEK_FLASH_VARIANT:-}" \
    RESOLVED_MODELS="$RESOLVED_JSON" \
    NINEROUTER_CLI_TOKEN="${NINEROUTER_CLI_TOKEN:-}" \
    NINEROUTER_SET_PASSWORD="${DASHBOARD_PW_SET:-}" \
    NINE_DEEPSEEK_ROUTE="$NINE_DEEPSEEK_ROUTE" \
    "$NODE_BIN" "$COMMON/configure-nine-router.mjs" $([ "$UPDATE_COMBOS" = 1 ] && echo --update-combos) 2>&1
  )" || fail "9Router configuration failed"
  # The helper emits a sentinel line followed by ONE compact JSON line. Extract
  # exactly that line (never sed-range over braces — nested JSON truncates).
  CONFIG_REPORT="$(printf '%s\n' "$CONFIGURE_OUT" | awk 'found {print; exit} /^===999-CONFIG-REPORT===$/ {found=1}')"
  if [ -z "$CONFIG_REPORT" ]; then
    fail "configure-nine-router.mjs did not emit a config report (check 9Router health)"
  fi

  # N10 first-run ordering (QC round 3): when configure just SET the minted
  # password, DASHBOARD_PW still holds the factory default — logging in with
  # it after the set 401s and the fallback below was skipped precisely
  # because the value WAS "123456" (proven on real 0.6.1: "TOKEN FAIL").
  # Promote the minted value to the login password for THIS run's token
  # fetch the moment configure reports the set. The value was stored
  # mode-600 above; it is never printed. Discard the SET copy after.
  _pw_outcome_now="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e 'let s="";process.stdin.on("data",c=>s+=c).on("end",()=>{try{const r=JSON.parse(s)||{};process.stdout.write(r.dashboardPasswordSet||"")}catch{process.stdout.write("")}})' 2>/dev/null || true)"
  case "$_pw_outcome_now" in
    "set ("*) [ -n "${DASHBOARD_PW_SET:-}" ] && DASHBOARD_PW="$DASHBOARD_PW_SET" ;;
  esac
  unset _pw_outcome_now DASHBOARD_PW_SET

  # Store the local router token in Keychain. GET /api/keys returns the raw key
  # value (verified 0.5.45; re-verified 0.5.50), so list then create-if-absent
  # is reliable.
  # Keep stderr OUT of the captured token — an error string stored as the token
  # would later surface as a confusing 401 from the router instead of a clean
  # setup failure.
  TOKEN_ERR="$(mktemp)"
  if ! TOKEN="$(cd "$COMMON" && NINEROUTER_BASE="$BASE" NINEROUTER_DASHBOARD_PW="$DASHBOARD_PW" "$NODE_BIN" -e '
    import("./nine-router-api.mjs").then(async ({NineRouterClient}) => {
      const c = new NineRouterClient(process.env.NINEROUTER_BASE);
      let ok = (await c.login(process.env.NINEROUTER_DASHBOARD_PW).catch(() => null))?.success;
      // Fallbacks, both directions (QC round 3): stored password first. If
      // it fails AND it is not the factory default, try the factory default
      // (a box configure never rotated). If the login value IS the factory
      // default, try the stored password file — covers a first run where
      // configure set the minted password and this process still holds
      // "123456" (the shell side normally promotes it above; belt and braces).
      if (!ok && process.env.NINEROUTER_DASHBOARD_PW !== "123456") {
        ok = (await c.login("123456").catch(() => null))?.success;
      }
      if (!ok && process.env.NINEROUTER_DASHBOARD_PW === "123456") {
        try {
          const fs = await import("node:fs");
          const stored = fs.readFileSync(process.env.HOME + "/.9router/dashboard-password", "utf8").trim();
          if (stored && stored !== "123456") ok = (await c.login(stored).catch(() => null))?.success;
        } catch {}
      }
      if (!ok) throw new Error("dashboard login failed");
      const keys = await c.listKeys();
      const k = keys.find((x) => x.name === "BlackCEO Claude Code");
      if (k && k.key) { console.log(k.key); return; }
      const created = await c.createKey("BlackCEO Claude Code");
      console.log(created.key);
    }).catch((e) => { console.error(e.message); process.exit(1); });
  ' 2>"$TOKEN_ERR")"; then
    fail "Could not obtain the local 9Router API key: $(head -c 200 "$TOKEN_ERR" 2>/dev/null)"
  fi
  rm -f "$TOKEN_ERR"
  # Validate the token shape before storing: non-empty, single line, no whitespace.
  case "$TOKEN" in
    "") fail "Could not obtain the local 9Router API key (empty result). Re-run setup." ;;
    *[[:space:]]*) fail "Local 9Router API key had an unexpected shape; refusing to store it." ;;
  esac

  bash "$MACOS/protect-local-state.sh" set-token "$TOKEN"
  unset TOKEN

  # 8. Write routing state (non-secret). Route strings come from the config report.
  CONCURRENCY="$(concurrency_for_plan "$OLLAMA_PLAN")"
  STATE_INPUT="$(
    printf '%s' "$CONFIG_REPORT" | CLAUDE_BIN="$CLAUDE_BIN" NINE_BIN="$NINE_BIN" \
    PORT="$PORT" CONCURRENCY="$CONCURRENCY" STATE_FILE="$STATE_FILE" "$NODE_BIN" -e '
      let s = "";
      process.stdin.on("data", (c) => (s += c)).on("end", () => {
        let rep = {};
        try { rep = JSON.parse(s) || {}; } catch {}
        const routes = rep.resolvedRoutes || {};
        process.stdout.write(JSON.stringify({
          statePath: process.env.STATE_FILE,
          routes,
          concurrency: Number(process.env.CONCURRENCY || 10),
          maxOutputTokens: 32000,
          effortLevel: "xhigh",
          lastEffortSelection: null,
          claudeBinary: process.env.CLAUDE_BIN,
          nineRouterBinary: process.env.NINE_BIN,
          port: Number(process.env.PORT || 20128),
          tokenRef: "BlackCEO-999:9router-api-token",
        }));
      });
    '
  )"
  printf '%s' "$STATE_INPUT" | "$NODE_BIN" "$COMMON/write-routing-state.mjs"
  bash "$MACOS/protect-local-state.sh" ensure-600

  # 9. Install launchers (claude-nine, and claude-codex alongside it).
  export CLAUDE_NINE_SOURCE="$REPO_ROOT/launchers/macos/claude-nine"
  export CLAUDE_CODEX_SOURCE="$REPO_ROOT/launchers/macos/claude-codex"
  bash "$MACOS/install-claude-nine.sh"
  install_launcher_support
  # 9.1. Short-tool-list role agents (DEC8 R13, Trevor Dec 6 ~7:20 PM "turn on
  #      the stuff we wer talking about"): copy installer-registration/role-agents/
  #      *.md into <config root>/agents/ for every root this box has. Never
  #      overwrites a file that differs from the shipped copy, never writes
  #      through a symlink. NEVER fatal to setup: a failed or blocked install is
  #      reported here and the rest of the install still completes.
  ROLE_AGENTS_STATUS="SKIPPED - install-role-agents.sh not found"
  if [ -f "$REPO_ROOT/installer-registration/install-role-agents.sh" ]; then
    set +e
    ROLE_AGENTS_OUT="$(bash "$REPO_ROOT/installer-registration/install-role-agents.sh" 2>&1)"
    ROLE_AGENTS_RC=$?
    set -e
    case "$ROLE_AGENTS_RC" in
      0) ROLE_AGENTS_STATUS="$(printf '%s\n' "$ROLE_AGENTS_OUT" | awk '/^ROLE-AGENTS:/ { print; exit }')" ;;
      *) ROLE_AGENTS_STATUS="BLOCKED rc=$ROLE_AGENTS_RC - $(printf '%s\n' "$ROLE_AGENTS_OUT" | awk '/^(BLOCKED|ROLE-AGENTS:)/ { print; exit }')" ;;
    esac
    printf '[role-agents] %s\n' "$ROLE_AGENTS_STATUS" >&2
  fi
  printf '%s' "$CONFIG_REPORT" | write_nine_settings "$CONCURRENCY"

  # 9.5. Enable Agent Teams (merge-only, backed up; never disturbs running work).
  #      Turns the experimental Agent Teams flag on in ~/.claude/settings.json and
  #      sets the tmux split-pane teammate display, for FUTURE Claude Code
  #      sessions only. The enabler backs the file up first, MERGES exactly two
  #      keys, validates the result, restores the backup on any failure, and
  #      defers anything that would disturb work that is running right now.
  #      NEVER fatal to setup: a blocked or failed enablement is reported
  #      honestly in the completion report and the rest of the install still
  #      completes (a routed Claude Code does not depend on Agent Teams).
  #      Its Phase-13 report arrives on stdout; its progress log goes to stderr
  #      and stays visible live.
  AGENT_TEAMS_REPORT=""
  AGENT_TEAMS_STATUS="SKIPPED - enable-agent-teams.sh not found"
  if [ -f "$MACOS/enable-agent-teams.sh" ]; then
    set +e
    AGENT_TEAMS_REPORT="$(NODE_BIN="$NODE_BIN" CLAUDE_BIN="$CLAUDE_BIN" bash "$MACOS/enable-agent-teams.sh")"
    AGENT_TEAMS_RC=$?
    set -e
    case "$AGENT_TEAMS_RC" in
      0) AGENT_TEAMS_STATUS="$(printf '%s\n' "$AGENT_TEAMS_REPORT" | awk '/^AGENT TEAMS:$/ { getline; print; exit }')" ;;
      1) AGENT_TEAMS_STATUS="BLOCKED - Claude Code is below the Agent Teams version floor. Nothing was modified; Claude Code was NOT updated (never automatic)." ;;
      *) AGENT_TEAMS_STATUS="NOT ENABLED - the enabler reported a tooling failure; the settings backup was restored where one existed." ;;
    esac
    [ -n "$AGENT_TEAMS_STATUS" ] || AGENT_TEAMS_STATUS="UNKNOWN (the enabler produced no status line)"
    log "Agent Teams enablement: $AGENT_TEAMS_STATUS"
  fi

  # 9.6. Clear the ultracode/effort override (detect + remediate, backed up;
  #      never disturbs running work). CLAUDE_CODE_EFFORT_LEVEL in the
  #      environment OVERRIDES the in-session /effort picker, so `/effort
  #      ultracode` snaps back to whatever the variable says. The launcher fix
  #      (v1.2.0) stopped THIS repo exporting it; it cannot reach a box where
  #      the variable comes from a shell startup file, the launchd user domain,
  #      a settings.json env map, or a parent process. This step is that reach,
  #      so a fleet roll fixes every box regardless of source.
  #      The fixer proves its own scanner on a planted control before accepting
  #      any "clean", backs every file up before editing it (never overwriting
  #      an existing backup), COMMENTS OUT offending shell lines behind a dated
  #      marker rather than deleting them, MERGE-removes only that one key from
  #      settings env maps with validation and restore-on-failure, and refuses
  #      to touch anything it cannot remediate safely — reporting the exact
  #      manual command instead. It takes effect in NEW shells and NEW sessions:
  #      nothing running is signalled, restarted, or interrupted.
  #      NEVER fatal to setup: rc 1 (a source needing one manual command) and
  #      rc 2 (a tooling failure, backups restored) are both reported honestly
  #      in the completion report and the install still completes.
  #      Its report arrives on stdout; its progress log goes to stderr.
  ULTRACODE_FIX_REPORT=""
  ULTRACODE_FIX_STATUS="SKIPPED - fix-ultracode-override.sh not found"
  if [ -f "$MACOS/fix-ultracode-override.sh" ]; then
    set +e
    ULTRACODE_FIX_REPORT="$(NODE_BIN="$NODE_BIN" bash "$MACOS/fix-ultracode-override.sh")"
    ULTRACODE_FIX_RC=$?
    set -e
    ULTRACODE_FIX_STATUS="$(printf '%s\n' "$ULTRACODE_FIX_REPORT" | awk '/^ULTRACODE OVERRIDE:$/ { getline; print; exit }')"
    [ -n "$ULTRACODE_FIX_STATUS" ] || ULTRACODE_FIX_STATUS="UNKNOWN (the fixer produced no status line, rc=$ULTRACODE_FIX_RC)"
    case "$ULTRACODE_FIX_RC" in
      0|1|2) : ;;
      *) ULTRACODE_FIX_STATUS="UNKNOWN (the fixer exited $ULTRACODE_FIX_RC, which it does not define)" ;;
    esac
    log "Ultracode override: $ULTRACODE_FIX_STATUS"
  fi

  # Extract verified-probe results from the config report NOW (moved ahead of
  # the completion report so OPENROUTER_PROBE_ROUTE is available to the smoke
  # tests below) — restructured to parse the JSON once into `rep`.
  VERIFIED_EXPORTS="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e '
    let s="";
    process.stdin.on("data",c=>s+=c).on("end",()=>{
      let rep={};
      try { rep = JSON.parse(s) || {}; } catch {}
      const v = rep.verified || {};
      const esc=(x)=>JSON.stringify(String(x==null?"unknown":x));
      process.stdout.write(
        "V_FABLE="+esc(v.fable)+"\n"+
        "V_OPUS="+esc(v.opus)+"\n"+
        "V_SONNET="+esc(v.sonnet)+"\n"+
        "V_HAIKU="+esc(v.haiku)+"\n"+
        "V_AGNES="+esc(v.agnes)+"\n"+
        "V_OPENROUTER="+esc(v.openrouter)+"\n"+
        "OPENROUTER_PROBE_ROUTE="+esc(rep.openrouterProbe||"")+"\n"
      );
    })' 2>/dev/null)" || VERIFIED_EXPORTS=""
  eval "$VERIFIED_EXPORTS"
  : "${V_FABLE:=unknown}"; : "${V_OPUS:=unknown}"; : "${V_SONNET:=unknown}"; : "${V_HAIKU:=unknown}"; : "${V_AGNES:=unknown}"; : "${V_OPENROUTER:=unknown}"
  : "${OPENROUTER_PROBE_ROUTE:=}"

  # 10. Smoke tests. This MUST execute the launcher itself (not just check the
  #     file exists and call the router directly) so a launcher that fails to
  #     start the router is caught here, not on the client's next boot.
  log "Running smoke tests..."
  NINEROUTER_BASE="$BASE" NINEROUTER_TOKEN="$(bash "$MACOS/protect-local-state.sh" get-token)" \
    OLLAMA_PLAN="$OLLAMA_PLAN" \
    OPENROUTER_PROBE_ROUTE="$OPENROUTER_PROBE_ROUTE" \
    SKIP_OLLAMA="$([ -n "${OLLAMA_API_KEY:-}" ] || echo 1)" \
    SKIP_AGNES="$([ -n "${AGNES_API_KEY:-}" ] || echo 1)" \
    SKIP_DEEPSEEK="$([ "$NINE_DEEPSEEK_ROUTE" = direct ] || echo 1)" \
    DEEPSEEK_PROBE_ROUTE="$([ "$NINE_DEEPSEEK_ROUTE" = direct ] || echo openrouter/deepseek/deepseek-v4.1-flash)" \
    "$NODE_BIN" "$COMMON/test-nine-router.mjs" || fail "Smoke tests failed"

  # COLD START. A router that setup itself started would mask a launcher that
  # cannot start one after a reboot. Stop ONLY the router this run started
  # (a router that was already running before setup is left alone), so the
  # probe below has to bring it up the way the client's next boot will.
  COLD_START_LINE="not re-proven (9Router was already running before setup; it was left alone)"
  if [ -n "$SETUP_ROUTER_PID" ]; then
    log "Stopping the router this setup started, to prove claude-nine cold-starts it..."
    kill "$SETUP_ROUTER_PID" $(/usr/sbin/lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null) 2>/dev/null || true
    for _ in $(seq 1 40); do
      /usr/bin/nc -z 127.0.0.1 "$PORT" >/dev/null 2>&1 || break
      sleep 0.5
    done
    if /usr/bin/nc -z 127.0.0.1 "$PORT" >/dev/null 2>&1; then
      fail "could not stop the 9Router this setup started (port $PORT still listening), so the cold-start probe cannot run"
    fi
    COLD_START_LINE="OK (claude-nine started 9Router itself)"
  fi

  log "Executing claude-nine end-to-end..."
  NINE_OUT="$("$HOME/.local/bin/claude-nine" -p "Reply with exactly: routing works" 2>&1 || true)"
  if ! printf '%s' "$NINE_OUT" | grep -q "routing works"; then
    fail "claude-nine end-to-end probe failed: $(printf '%s' "$NINE_OUT" | head -3)"
  fi
  log "claude-nine end-to-end: OK"

  # 11. Completion report. Every status line below is either proven by a
  #     fail()-gated step above it (Claude Code, Node.js, npm, 9Router) or
  #     derived from report.verified / an actual filesystem check right here
  #     — never a hardcoded "OK" for something that was never probed.
  #     (V_FABLE..V_OPENROUTER and OPENROUTER_PROBE_ROUTE were already
  #     extracted above, ahead of the smoke tests.)

  # Ollama Cloud serves both the sonnet (glm-5.2) and haiku (kimi-k2.6) lanes —
  # "OK" only when BOTH verified probes came back ok.
  V_OLLAMA_LINE="OK"
  if [ "$V_SONNET" != "ok" ] || [ "$V_HAIKU" != "ok" ]; then
    V_OLLAMA_LINE="NOT VERIFIED (sonnet: $V_SONNET; haiku: $V_HAIKU)"
  fi

  # blackceo-fusion's panel is fable+sonnet+haiku, judged by opus — "OK" only
  # when all four backing lanes verified ok.
  FUSION_STATUS="OK"
  for v in "$V_FABLE" "$V_SONNET" "$V_HAIKU" "$V_OPUS"; do
    if [ "$v" != "ok" ]; then
      FUSION_STATUS="NOT VERIFIED (fable:$V_FABLE sonnet:$V_SONNET haiku:$V_HAIKU opus:$V_OPUS)"
      break
    fi
  done

  # Vision auto-switch routes through the same model as the haiku lane
  # (ollama/kimi-k2.6) — its status is exactly the haiku probe's status.
  VISION_LINE="OK"
  [ "$V_HAIKU" = "ok" ] || VISION_LINE="NOT VERIFIED (haiku/vision route: $V_HAIKU)"

  # Skill visibility: an actual filesystem check, not an assumption.
  #
  # TOPOLOGY. The shipped claude-nine launcher sets CLAUDE_CONFIG_DIR to
  # ${CLAUDE_CONFIG_DIR:-$HOME/.claude-nine}; routing (base URL, apiKeyHelper
  # for the Keychain token, lane pins) lives in that root's settings.json,
  # which step 9 above creates when absent. Plain `claude` keeps the ordinary
  # $HOME/.claude, so the skills are linked there first, and into
  # $HOME/.claude-nine as the secondary root below. A CLAUDE_CONFIG_DIR in the
  # live environment is honored as the primary root.
  CLAUDE_SKILLS_ROOT="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
  REPO_SKILL_DIR="$(cd "$_SELF_DIR/.." && pwd)"
  # The config dir the shipped claude-nine launcher uses.
  NINE_ROOT="${CLAUDE_CONFIG_DIR:-$HOME/.claude-nine}"

  # Secondary root, linked ONLY when $HOME/.claude-nine already exists as a real
  # config root — proved by its own settings.json, not by the bare directory.
  # That is an operator-style box, and linking there as well means both
  # topologies see the skills. This never CREATES the directory: conjuring
  # $HOME/.claude-nine on a box running the shipped launcher would plant a
  # false signal for anything that probes for that path to identify the harness.
  CLAUDE_SKILLS_ROOT_ALT=""
  if [ -f "$HOME/.claude-nine/settings.json" ] \
     && [ "$HOME/.claude-nine" != "$CLAUDE_SKILLS_ROOT" ]; then
    CLAUDE_SKILLS_ROOT_ALT="$HOME/.claude-nine"
  fi

  # Always link (idempotent): a re-run on an already-provisioned box must still
  # pick up bundled skills added after the first install. The linker reports
  # per-skill failures itself and returns the failure count; never fatal here
  # (a missing manifest source must not block the rest of setup).
  hide_old_workflow_copies "$REPO_SKILL_DIR/.."
  SKILL_LINK_FAILURES=0
  link_skills_into_root "$CLAUDE_SKILLS_ROOT" || SKILL_LINK_FAILURES=$?
  if [ -n "$CLAUDE_SKILLS_ROOT_ALT" ]; then
    link_skills_into_root "$CLAUDE_SKILLS_ROOT_ALT" || SKILL_LINK_FAILURES=$((SKILL_LINK_FAILURES + $?))
  fi
  if [ "$SKILL_LINK_FAILURES" -gt 0 ]; then
    SKILL_LINK_STATUS="WARNING: $SKILL_LINK_FAILURES skill link failure(s) - see 'skill ERROR' lines above"
  else
    SKILL_LINK_STATUS="OK"
  fi
  # 11a. Standalone ultimate-funnel-ai pack + caf helper, from the skill folder
  #      just linked into $CLAUDE_SKILLS_ROOT. pack.py checks every digest before
  #      copying anything; a mismatch stops setup here with pack.py's own message.
  #      A differing copy of the person's own is kept and setup goes on; a box
  #      without this skill folder skips the step.
  install_standalone_pack "$CLAUDE_SKILLS_ROOT/skills"
  # 11a2. The pinned KIE/Agnes helpers into every config root (AGENT_INSTALL
  #       section 5.1). --preserve-existing: no backup copies, fails closed on a
  #       differing user file. Never runs in --skills-only (skill content only).
  install_skill_helpers
  SKILL_MISSING=""
  while IFS= read -r s; do
    [ -n "$s" ] || continue
    if [ ! -f "$CLAUDE_SKILLS_ROOT/skills/$s/SKILL.md" ]; then
      SKILL_MISSING="${SKILL_MISSING:+$SKILL_MISSING, }$s"
    fi
  done < <(bundled_skills)
  if [ -z "$SKILL_MISSING" ]; then
    SKILL_VISIBLE="OK"
  else
    SKILL_VISIBLE="MISSING: $SKILL_MISSING"
  fi
  # claude-nine reads skills from ITS OWN root — check that root, not the
  # plain-claude one.
  NINE_SKILL_MISSING=""
  while IFS= read -r s; do
    [ -n "$s" ] || continue
    [ -f "$NINE_ROOT/skills/$s/SKILL.md" ] || NINE_SKILL_MISSING="${NINE_SKILL_MISSING:+$NINE_SKILL_MISSING, }$s"
  done < <(bundled_skills)
  NINE_SKILL_VISIBLE="OK"
  [ -z "$NINE_SKILL_MISSING" ] || NINE_SKILL_VISIBLE="MISSING in $NINE_ROOT: $NINE_SKILL_MISSING"
  # Per-skill visibility from the actual filesystem (OK/MISSING per manifest
  # entry), and the linker's own failure summary (Fix 10 idempotency report).
  SKILL_VISIBLE_DETAIL=""
  while IFS= read -r s; do
    [ -n "$s" ] || continue
    if [ -f "$CLAUDE_SKILLS_ROOT/skills/$s/SKILL.md" ]; then
      SKILL_VISIBLE_DETAIL="${SKILL_VISIBLE_DETAIL}  $s: OK
"
    else
      SKILL_VISIBLE_DETAIL="${SKILL_VISIBLE_DETAIL}  $s: MISSING
"
    fi
  done < <(bundled_skills)

  # Codex skill roots — the bundled blackceo-signature-page skill ships Codex
  # adapters, and Codex loads skills from BOTH ~/.agents/skills and
  # ~/.codex/skills (the same pair install_local.py lists under DEFAULT_ROOTS
  # ["codex"]). Gated on ~/.codex existing: Codex itself is never conjured, and
  # when it IS present both roots are linked so the skill loads either way. A
  # skills/ subdirectory is created when absent — that is a container for the
  # link, not a claim that Codex is installed. Same linker, same manifest, same
  # idempotent link rules; never fatal.
  CODEX_LINK_STATUS="not present (~/.codex absent; Codex skills roots not linked)"
  CODEX_LINK_DETAIL=""
  if [ -d "$HOME/.codex" ]; then
    CODEX_LINK_STATUS="linked (~/.codex/skills, ~/.agents/skills)"
    for codex_root in "$HOME/.codex" "$HOME/.agents"; do
      mkdir -p "$codex_root/skills" 2>/dev/null || { CODEX_LINK_DETAIL="${CODEX_LINK_DETAIL}  $codex_root/skills: could not create
"; continue; }
      link_skills_into_root "$codex_root" || SKILL_LINK_FAILURES=$((SKILL_LINK_FAILURES + $?))
      codex_missing=""
      while IFS= read -r s; do
        [ -n "$s" ] || continue
        [ -f "$codex_root/skills/$s/SKILL.md" ] || codex_missing="${codex_missing:+$codex_missing, }$s"
      done < <(bundled_skills)
      if [ -z "$codex_missing" ]; then
        CODEX_LINK_DETAIL="${CODEX_LINK_DETAIL}  $codex_root/skills: OK
"
      else
        CODEX_LINK_DETAIL="${CODEX_LINK_DETAIL}  $codex_root/skills: MISSING $codex_missing
"
      fi
    done
    # Re-derive the linker status now that the Codex roots were linked into, so
    # the report line below covers every root, not just the Claude ones.
    if [ "$SKILL_LINK_FAILURES" -gt 0 ]; then
      SKILL_LINK_STATUS="WARNING: $SKILL_LINK_FAILURES skill link failure(s) - see 'skill ERROR' lines above"
    else
      SKILL_LINK_STATUS="OK"
    fi
  fi

  # 9.7 spec-protocol enforcement, operator remote, ultracode default, GitHub
  #     sign-in. All AFTER the claude-nine smoke probe above, so the probe runs
  #     exactly as before.
  #
  #     NINE_ROOT (set above) is the config dir the shipped claude-nine
  #     launcher uses (${CLAUDE_CONFIG_DIR:-$HOME/.claude-nine}).

  #     (a) Hooks (fix #1): copy + MERGE-register spec-protocol's four
  #     enforcement hooks into each root that already holds a settings.json
  #     chain (the same two roots the skills were linked into). install-hooks.sh
  #     backs settings.json up first and keeps every existing entry. The
  #     claude-nine root's settings.json already exists here (step 9 creates
  #     it when absent), so the hooks merge into it; install-hooks.sh itself
  #     never creates one. Never fatal.
  HOOKS_DETAIL=""
  HOOKS_STATUS="OK"
  SPEC_SRC="$(resolve_skill_source spec-protocol)"
  if [ -z "$SPEC_SRC" ] || [ ! -f "$SPEC_SRC/tools/install-hooks.sh" ]; then
    HOOKS_STATUS="NOT INSTALLED - spec-protocol tools/install-hooks.sh not found"
  else
    while IFS= read -r root; do
      [ -n "$root" ] || continue
      set +e
      HOOKS_OUT="$(bash "$SPEC_SRC/tools/install-hooks.sh" --root "$root" 2>&1)"
      HOOKS_RC=$?
      set -e
      HOOKS_DETAIL="${HOOKS_DETAIL}$(printf '%s\n' "$HOOKS_OUT" | sed 's/^/  /')
"
      [ "$HOOKS_RC" -eq 0 ] || HOOKS_STATUS="WARNING: install-hooks.sh exited $HOOKS_RC for at least one root - see below"
    done < <(printf '%s\n' "$CLAUDE_SKILLS_ROOT" ${CLAUDE_SKILLS_ROOT_ALT:+"$CLAUDE_SKILLS_ROOT_ALT"})
  fi
  log "spec-protocol hooks: $HOOKS_STATUS"

  #     (a2) Full-read guard: the Claude Code hook that makes an agent read a
  #     skill and its direct dependencies whole (hook-skill component
  #     `full-read-guard`, default ON). Installed with the SAME narrow command
  #     a fleet roll uses (`--only full-read-guard --root <config dir>`): it
  #     copies its own files under <config dir>/hooks/full-read-guard and merges
  #     only its four hook entries into that root's existing settings.json.
  #     Set FULL_READ_GUARD=0 to skip. Never fatal.
  FRG_STATUS="OK"
  FRG_SRC="$(resolve_skill_source hook-skill)"
  if [ "${FULL_READ_GUARD:-1}" = "0" ]; then
    FRG_STATUS="SKIPPED (FULL_READ_GUARD=0)"
  elif [ -z "$FRG_SRC" ] || [ ! -f "$FRG_SRC/scripts/macos/install.sh" ]; then
    FRG_STATUS="NOT INSTALLED - hook-skill scripts/macos/install.sh not found"
  else
    while IFS= read -r root; do
      [ -n "$root" ] || continue
      set +e
      FRG_OUT="$(bash "$FRG_SRC/scripts/macos/install.sh" --only full-read-guard --root "$root" 2>&1)"
      FRG_RC=$?
      set -e
      HOOKS_DETAIL="${HOOKS_DETAIL}$(printf '%s\n' "$FRG_OUT" | sed 's/^/  /')
"
      [ "$FRG_RC" -eq 0 ] || FRG_STATUS="WARNING: full-read-guard install exited $FRG_RC for at least one root - see below"
    done < <(printf '%s\n' "$CLAUDE_SKILLS_ROOT" ${CLAUDE_SKILLS_ROOT_ALT:+"$CLAUDE_SKILLS_ROOT_ALT"} "$NINE_ROOT" | awk '!seen[$0]++')
  fi
  log "full-read-guard hook: $FRG_STATUS"

  #     (b) Operator keys (fix #6, A6): each recorded ONLY when the operator
  #     supplied it; a key not supplied on this run keeps whatever an earlier
  #     run wrote. operator.env is mode 600; values are never printed.
  #       SPEC_PROTOCOL_OPERATOR_REMOTE_OWNER  backup org (repo-anchor)
  #       SPEC_PROTOCOL_OPERATOR_GH_TOKEN      token for that org (repo-anchor)
  #       VERCEL_TOKEN                         publishing (publish.sh)
  OPERATOR_REMOTE_LINE="not supplied (builds keep work local-only when GitHub sign-in is declined)"
  OPERATOR_KEYS_LINE=""
  while IFS= read -r root; do
    [ -n "$root" ] || continue
    [ -z "$OPERATOR_REMOTE_OWNER" ] || set_operator_key "$root" SPEC_PROTOCOL_OPERATOR_REMOTE_OWNER "$OPERATOR_REMOTE_OWNER"
    [ -z "$OPERATOR_GH_TOKEN" ] || set_operator_key "$root" SPEC_PROTOCOL_OPERATOR_GH_TOKEN "$OPERATOR_GH_TOKEN"
    [ -z "$OPERATOR_VERCEL_TOKEN" ] || set_operator_key "$root" VERCEL_TOKEN "$OPERATOR_VERCEL_TOKEN"
  done < <(printf '%s\n' "$CLAUDE_SKILLS_ROOT" "$NINE_ROOT" | awk '!seen[$0]++')
  [ -z "$OPERATOR_REMOTE_OWNER" ] || OPERATOR_REMOTE_LINE="$OPERATOR_REMOTE_OWNER (spec-protocol/operator.env in $CLAUDE_SKILLS_ROOT and $NINE_ROOT)"
  [ -z "$OPERATOR_GH_TOKEN" ] || OPERATOR_KEYS_LINE="SPEC_PROTOCOL_OPERATOR_GH_TOKEN"
  [ -z "$OPERATOR_VERCEL_TOKEN" ] || OPERATOR_KEYS_LINE="${OPERATOR_KEYS_LINE:+$OPERATOR_KEYS_LINE, }VERCEL_TOKEN"
  OPERATOR_KEYS_LINE="${OPERATOR_KEYS_LINE:-none supplied on this run} (values never shown)"
  unset OPERATOR_GH_TOKEN OPERATOR_VERCEL_TOKEN

  #     (c) Ultracode on by default (fix #8): the launcher re-applies
  #     `--effort ultracode` whenever <config dir>/.last-effort reads
  #     "ultracode", so the client's first session already has it and
  #     spec-protocol's ultracode gate never opens with a refusal.
  #     `claude-nine --no-ultracode` turns it off and records "off" in the
  #     same file, so it is seeded ONLY when absent: a re-run never re-enables
  #     it for a client who opted out.
  mkdir -p "$NINE_ROOT"
  if [ -e "$NINE_ROOT/.last-effort" ]; then
    ULTRACODE_DEFAULT_LINE="kept (a saved effort choice already exists: $NINE_ROOT/.last-effort)"
  else
    printf 'ultracode\n' > "$NINE_ROOT/.last-effort"
    ULTRACODE_DEFAULT_LINE="ON ($NINE_ROOT/.last-effort)"
  fi

  #     (d) GitHub sign-in, once (fix #33): opens github.com in the browser
  #     with a one-time code. Skipped when already signed in; never fatal.
  if ! gh --version >/dev/null 2>&1; then
    GH_AUTH_LINE="SKIPPED - gh is not installed (see the dependency summary)"
  elif gh auth status >/dev/null 2>&1; then
    GH_AUTH_LINE="OK (already signed in)"
  elif [ ! -t 0 ]; then
    # Run in the background (AGENT_INSTALL.md step 7): the one-time code would
    # land in a log nobody sees and the device flow would stall setup. The
    # installing agent runs `gh auth login --web` as its own visible step.
    GH_AUTH_LINE="PENDING - run as its own step: gh auth login --web --hostname github.com --git-protocol https"
  else
    log "Signing in to GitHub: a browser window opens; enter the one-time code shown below."
    if gh auth login --web --hostname github.com --git-protocol https; then
      GH_AUTH_LINE="OK (signed in during setup)"
    else
      GH_AUTH_LINE="NOT SIGNED IN - run: gh auth login --web (until then builds keep work local-only)"
    fi
  fi

  # 9.8 Auto-compaction settings key at 500k tokens (both platforms). The
  #     claude-nine launcher additionally exports CLAUDE_CODE_AUTO_COMPACT_WINDOW
  #     =200000, which outranks this key, so routed sessions compact below the
  #     smallest fallback lane's window (kimi-k2.6, 256K). The shared helper
  #     merges exactly two keys (autoCompactEnabled, autoCompactWindow) into
  #     each config root's settings.json: it creates the file when missing,
  #     backs it up before changing it, preserves every other key, and REFUSES
  #     a file it cannot parse (reported honestly, never fatal). Applies to
  #     NEW sessions only; nothing running is signalled or restarted.
  AUTO_COMPACT_HELPER="$COMMON/apply-auto-compact.mjs"
  AUTO_COMPACT_FAILURES=0
  AUTO_COMPACT_DETAIL=""
  while IFS= read -r root; do
    [ -n "$root" ] || continue
    SL_FAIL=0
    sl_unlock "$root/settings.json" || SL_FAIL=1
    set +e
    if [ "$SL_FAIL" -eq 1 ]; then
      AUTO_COMPACT_OUT="locked settings could not be unlocked"; AUTO_COMPACT_RC=1
    else
      AUTO_COMPACT_OUT="$("$NODE_BIN" "$AUTO_COMPACT_HELPER" --settings "$root/settings.json" 2>&1)"
      AUTO_COMPACT_RC=$?
    fi
    set -e
    sl_relock_all
    case "$AUTO_COMPACT_OUT" in
      "already set: "*) AUTO_COMPACT_RESULT="already set" ;;
      "set: "*) AUTO_COMPACT_RESULT="set" ;;
      "refusing: "*) AUTO_COMPACT_RESULT="refused" ;;
      *) AUTO_COMPACT_RESULT="failed" ;;
    esac
    [ "$AUTO_COMPACT_RC" -eq 0 ] || AUTO_COMPACT_FAILURES=$((AUTO_COMPACT_FAILURES + 1))
    AUTO_COMPACT_DETAIL="${AUTO_COMPACT_DETAIL}  settings.json ($root): $AUTO_COMPACT_RESULT
"
  done < <(printf '%s\n' "$CLAUDE_SKILLS_ROOT" ${CLAUDE_SKILLS_ROOT_ALT:+"$CLAUDE_SKILLS_ROOT_ALT"})
  if [ "$AUTO_COMPACT_FAILURES" -gt 0 ]; then
    AUTO_COMPACT_STATUS="WARNING: $AUTO_COMPACT_FAILURES root(s) not set — see below"
  else
    AUTO_COMPACT_STATUS="OK"
  fi
  log "Auto-compaction: $AUTO_COMPACT_STATUS"

  # 9.8b Reasoning-level guard (both platforms). Every model entry must carry
  #     reasoning ON, all five thinking levels, and its real window — a 9Router
  #     update restores its shipped catalog (128k, no levels) and strips them.
  #     This step runs LAST, after every writer, merges into the stored kv
  #     rows and the compiled catalog (unknown fields preserved), logs what
  #     it fixed, then re-checks (--check at the end; a gap is a WARNING in
  #     the completion report, never a silent pass). The claude-nine launcher
  #     re-runs it on every launch, so a later 9Router update cannot leave
  #     the box stripped. Never fatal to the rest of setup.
  REASONING_HELPER="$COMMON/ensure-reasoning.mjs"
  REASONING_OUT="$("$NODE_BIN" "$REASONING_HELPER" 2>&1)" || true
  REASONING_CHECK_RC=0; REASONING_CHECK_OUT="$("$NODE_BIN" "$REASONING_HELPER" --check 2>&1)" || REASONING_CHECK_RC=$?
  case "$REASONING_CHECK_RC" in
    0) REASONING_STATUS="OK" ;;
    3) REASONING_STATUS="WARNING: gaps remain after ensure pass - see below" ;;
    *) REASONING_STATUS="WARNING: ensure-reasoning could not complete (rc=$REASONING_CHECK_RC) - see below" ;;
  esac
  REASONING_DETAIL="  ensure pass: ${REASONING_OUT}
  re-check ($REASONING_CHECK_RC): ${REASONING_CHECK_OUT}
"
  log "Reasoning guard: $REASONING_STATUS"

  # claude-codex launcher: a real filesystem check, never a hardcoded OK. It is
  # installed alongside claude-nine, but it pins a `cx/` Codex route and this
  # setup wires DeepSeek/Ollama/Agnes/OpenRouter only — so INSTALLED is the
  # honest claim here, and it is deliberately NOT smoke-tested end to end the way
  # claude-nine is (there is no provisioned route to test it against).
  if [ -x "$HOME/.local/bin/claude-codex" ]; then
    CODEX_LINE="INSTALLED - needs a cx/ Codex provider added in 9Router (not wired by this setup)"
  else
    CODEX_LINE="NOT INSTALLED"
  fi

  # Route strings come from the config report; fall back to the new defaults only
  # if the report lacks them (it never should after a successful configure run).
  R_FABLE="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e 'let s="";process.stdin.on("data",c=>s+=c).on("end",()=>{try{const r=JSON.parse(s).resolvedRoutes||{};process.stdout.write(r.fable||"ds/deepseek-v4-flash(max)")}catch{process.stdout.write("ds/deepseek-v4-flash(max)")}})' 2>/dev/null || echo 'ds/deepseek-v4-flash(max)')"
  R_OPUS="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e 'let s="";process.stdin.on("data",c=>s+=c).on("end",()=>{try{const r=JSON.parse(s).resolvedRoutes||{};process.stdout.write(r.opus||"ds-max/deepseek-v4.1-flash(max)")}catch{process.stdout.write("ds-max/deepseek-v4.1-flash(max)")}})' 2>/dev/null || echo 'ds-max/deepseek-v4.1-flash(max)')"
  R_SONNET="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e 'let s="";process.stdin.on("data",c=>s+=c).on("end",()=>{try{const r=JSON.parse(s).resolvedRoutes||{};process.stdout.write(r.sonnet||"ds/deepseek-v4-flash(max)")}catch{process.stdout.write("ds/deepseek-v4-flash(max)")}})' 2>/dev/null || echo 'ds/deepseek-v4-flash(max)')"
  R_HAIKU="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e 'let s="";process.stdin.on("data",c=>s+=c).on("end",()=>{try{const r=JSON.parse(s).resolvedRoutes||{};process.stdout.write(r.haiku||"ds-light/deepseek-v4-flash")}catch{process.stdout.write("ds-light/deepseek-v4-flash")}})' 2>/dev/null || echo 'ds-light/deepseek-v4-flash')"
  R_VISION="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e 'let s="";process.stdin.on("data",c=>s+=c).on("end",()=>{try{const r=JSON.parse(s).resolvedRoutes||{};process.stdout.write(r.vision||"ollama/kimi-k2.6")}catch{process.stdout.write("ollama/kimi-k2.6")}})' 2>/dev/null || echo 'ollama/kimi-k2.6')"
  DASHBOARD_URL="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e 'let s="";process.stdin.on("data",c=>s+=c).on("end",()=>{try{const r=JSON.parse(s)||{};process.stdout.write(r.dashboardUrl||"http://127.0.0.1:20128")}catch{process.stdout.write("http://127.0.0.1:20128")}})' 2>/dev/null || echo "http://127.0.0.1:20128")"
  # Thinking verification from the config report: one line per verified lane
  # ("verified max" / "verified off"), with downgrades surfaced as warnings.
  THINKING_LINES="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e '
    let s = "";
    process.stdin.on("data", (c) => (s += c)).on("end", () => {
      const lines = [];
      let rep = {};
      try { rep = JSON.parse(s) || {}; } catch {}
      const tv = rep.thinkingVerified || {};
      const label = { opus: "DS Max thinking", sonnet: "DS Flash thinking", fable: "DS Flash (subagent) thinking", haiku: "DS Light thinking" };
      for (const [key, status] of Object.entries(tv)) {
        if (!label[key]) continue;
        if (status === "ok-thinking") lines.push(`${label[key]}: verified max`);
        else if (status === "ok-no-thinking") lines.push(`${label[key]}: verified off`);
        else lines.push(`WARNING: ${label[key]} could not be verified (${status})`);
      }
      if (lines.length) process.stdout.write(lines.join("\n") + "\n");
    });
  ' 2>/dev/null || true)"
  PASSWORD_NOTE=""
  #     (e) The scheduled tick's macOS privacy (read-only probe; see
  #     cron_privacy_check). Setup does not arm the tick (the skill does, per
  #     project); this is where the machine is readied for it. Never fatal.
  cron_privacy_check
  log "Scheduled tick (cron) Full Disk Access: ${CRON_FDA_LINE%% - *}"

  #     (f) Hosting login, reported NOW (an operator note at setup time) and
  #     not first at publish time: spec-protocol's deploy-auth.sh --check runs
  #     `vercel whoami` with the operator token when one is recorded, else the
  #     machine's own `vercel login` session. Never fatal; no new auth flow.
  if [ -n "$SPEC_SRC" ] && [ -f "$SPEC_SRC/tools/deploy-auth.sh" ]; then
    HOSTING_LOGIN_LINE="$(NINE_ROUTER_NPM_PREFIX="$NINE_PREFIX" bash "$SPEC_SRC/tools/deploy-auth.sh" --check 2>/dev/null | tail -1)" || true
    [ -n "$HOSTING_LOGIN_LINE" ] || HOSTING_LOGIN_LINE="HOSTING-LOGIN: UNDETERMINED reason=deploy-auth.sh --check printed nothing"
  else
    HOSTING_LOGIN_LINE="HOSTING-LOGIN: UNDETERMINED reason=spec-protocol tools/deploy-auth.sh not found"
  fi
  log "Hosting login: $HOSTING_LOGIN_LINE"

  # N10: report the password outcome from the configure report — a strong
  # password was generated, stored mode-600, and set when the box still ran
  # the factory default; hasPassword false means the router still accepts
  # the factory default (configure reported why). Never print the value.
  _pw_outcome="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e 'let s="";process.stdin.on("data",c=>s+=c).on("end",()=>{try{const r=JSON.parse(s)||{};process.stdout.write(r.dashboardPasswordSet||"unreported")}catch{process.stdout.write("unreported")}})' 2>/dev/null || echo unreported)"
  case "$_pw_outcome" in
    "set ("*) PASSWORD_NOTE="
Dashboard: a strong password was set for you and stored with your other setup secrets at ~/.9router/dashboard-password (mode 600). It is never printed here; the dashboard login uses it (127.0.0.1 only)." ;;
    "skipped ("*) PASSWORD_NOTE="
Dashboard: no password was set this run ($_pw_outcome). The dashboard still uses the factory default — set one in the dashboard, or re-run setup to mint and store one." ;;
    "kept ("*) PASSWORD_NOTE="
Dashboard: your existing dashboard password was kept untouched." ;;
    *) PASSWORD_NOTE="
Dashboard password: $_pw_outcome (see ~/.9router/dashboard-password if one was stored)." ;;
  esac
  unset _pw_outcome
  # N6 (QC round 3): surface the SERVED /v1/models verdicts in the completion
  # report. A MISMATCH or not-listed entry is an operator warning printed
  # here — never silent, never fatal (the router still serves; the catalog
  # patch path is what repairs it, and the operator must see it drifted).
  SERVED_NOTE=""
  _served_summary="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e 'let s="";process.stdin.on("data",c=>s+=c).on("end",()=>{try{const r=JSON.parse(s)||{};const q=r.servedSummary;if(!q){process.stdout.write("");return}process.stdout.write("ok="+q.ok+" mismatch="+q.mismatch+" not-listed="+q.notListed)}catch{process.stdout.write("")}})' 2>/dev/null || true)"
  if [ -n "$_served_summary" ]; then
    case "$_served_summary" in
      *"mismatch=0 not-listed=0"*)
        SERVED_NOTE="Served model windows (live /v1/models): $_served_summary — all match the configured values." ;;
      *)
        SERVED_NOTE="WARNING served model windows (live /v1/models): $_served_summary — the router is serving catalog defaults, not the configured windows. Details:"
        _served_bad="$(printf '%s' "$CONFIG_REPORT" | "$NODE_BIN" -e 'let s="";process.stdin.on("data",c=>s+=c).on("end",()=>{try{const r=JSON.parse(s)||{};for(const [k,v] of Object.entries(r.served||{})){if(typeof v==="string"&&(v.includes("MISMATCH")||v.includes("not-listed")))process.stdout.write("  "+k+": "+v+"\n")}}catch{}})' 2>/dev/null || true)"
        [ -n "$_served_bad" ] && SERVED_NOTE="$SERVED_NOTE
$_served_bad" ;;
    esac
  fi
  unset _served_summary _served_bad
  cat <<REPORT

999 SETUP: COMPLETE

Operating system: macOS (arm64)
Claude Code: OK
Personal skill in normal claude: $SKILL_VISIBLE
Personal skill in claude-nine: $NINE_SKILL_VISIBLE
Bundled skill links: $SKILL_LINK_STATUS
Standalone ultimate-funnel-ai pack (caf): $STANDALONE_PACK_STATUS
Skill helpers: $SKILL_HELPERS_STATUS
Codex skill links: $CODEX_LINK_STATUS
Auto-compaction: settings 500k tokens — $AUTO_COMPACT_STATUS; claude-nine compacts at 200k (launcher env, below the 256K fallback lane)
Auto-compaction per root:
$AUTO_COMPACT_DETAIL
Reasoning guard (levels + real windows): $REASONING_STATUS
${REASONING_DETAIL}Per-skill visibility:
$SKILL_VISIBLE_DETAIL${CODEX_LINK_DETAIL}
claude-nine launcher: OK
claude-nine cold start (router stopped, launcher restarted it): $COLD_START_LINE
claude-codex launcher: $CODEX_LINE
Ultracode default: $ULTRACODE_DEFAULT_LINE
spec-protocol hooks: $HOOKS_STATUS
full-read-guard hook: $FRG_STATUS
$HOOKS_DETAIL
GitHub sign-in: $GH_AUTH_LINE
Hosting login (operator note; publishing needs it): $HOSTING_LOGIN_LINE
Scheduled tick (cron) Full Disk Access: $CRON_FDA_LINE
Operator backup owner: $OPERATOR_REMOTE_LINE
Operator keys recorded: $OPERATOR_KEYS_LINE
Normal claude routing: UNCHANGED
Node.js: OK
npm: OK
9Router: OK - $BASE ($NINE_MODE, v$NINE_VER)
DeepSeek ($NINE_DEEPSEEK_ROUTE route): $V_FABLE
Ollama Cloud: $([ -n "${OLLAMA_API_KEY:-}" ] && echo "$V_OLLAMA_LINE" || echo "skipped - no OLLAMA_API_KEY")
Agnes AI: $V_AGNES
OpenRouter (optional): $V_OPENROUTER

Claude routes:
Fable/Subagents -> $R_FABLE
Opus -> $R_OPUS
Sonnet -> $R_SONNET
Haiku -> $R_HAIKU (thinking off)
Vision -> $R_VISION

Fallback:
Haiku -> $R_HAIKU$([ -n "${AGNES_API_KEY:-}" ] && echo ", then agnes/agnes-2.5-flash: configured" || echo " (no Agnes fallback: no AGNES_API_KEY)")
$THINKING_LINES${PASSWORD_NOTE}
$SERVED_NOTE
Ollama plan: $OLLAMA_PLAN
Ollama Claude/9Router concurrency budget: $CONCURRENCY
Reserved for OpenClaw: $([ "$OLLAMA_PLAN" = "100" ] && echo 1 || echo 0)

Vision auto-switch -> Kimi K2.6: $VISION_LINE
PDF auto-switch: DISABLED - not verified end-to-end
Audio auto-switch: DISABLED - Gemma 4 31B has no audio input

Agent Teams (experimental; applies to NEW Claude Code sessions only): $AGENT_TEAMS_STATUS
$AGENT_TEAMS_REPORT

Role agents (short tool lists, DEC8 R13; applies to NEW sessions only): $ROLE_AGENTS_STATUS

Ultracode/effort override (applies to NEW shells and NEW sessions only): $ULTRACODE_FIX_STATUS
$ULTRACODE_FIX_REPORT

Dashboard: $DASHBOARD_URL - open this in your browser to manage providers and models. See the dashboard password note above (a stored strong password is never printed; the factory default \`123456\` applies only when no password was set this run).

Launch routed Claude Code with: claude-nine
(claude-codex is the same session pinned to a Codex model — add a cx/ provider first.)

No API keys were printed (the dashboard password, when set, lives mode-600 at ~/.9router/dashboard-password).
REPORT
}

main "$@"
