#!/usr/bin/env bash
# install-nine-router.sh — install only when absent or broken; an existing working install is kept as-is (no reinstall, no upgrade) 9Router into a user-local npm prefix on
# macOS, without sudo. Resolves the exact binary path. Idempotent.
#
# Contract: on success, prints the ABSOLUTE path to a 9router binary that has
# been PROVEN to execute (real `--version` run, not just a file-exists check)
# on stdout only. All logging goes to stderr.
#
# Version: a fresh or broken install takes VERSION, the first argument or
# NINE_ROUTER_VERSION — an exact version (0.6.5) or a dist-tag (latest, the
# default when neither is given). Lets a roll pin the tested 9Router version
# instead of always taking latest (filed fault lvl-caps-anchor-gone-065).
set -euo pipefail

NPM_PREFIX="${NINE_ROUTER_NPM_PREFIX:-$HOME/.local/share/999/npm}"
BIN="$NPM_PREFIX/bin/9router"
LOG_DIR="$HOME/Library/Logs/BlackCEO-999"

log() { printf '[install-nine-router] %s\n' "$*" >&2; }

main() {
  local VER="${1:-${NINE_ROUTER_VERSION:-latest}}"
  printf '%s' "$VER" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.+-]+)?$|^[A-Za-z][A-Za-z0-9._-]*$' \
    || { echo "VERSION must be an exact version (0.6.5) or a dist-tag (latest), got: $VER" >&2; exit 2; }
  # 9Router needs Node 20+ and npm 10+ — the orchestrator guarantees this before
  # calling us (and re-verifies with an absolute path, not bare PATH), but a
  # real-execution double-check here costs nothing.
  if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
    echo "node/npm not available on PATH; run install-node.sh first (or the caller failed to export its resolved PATH)." >&2
    exit 1
  fi
  if ! node --version >/dev/null 2>&1 || ! npm --version >/dev/null 2>&1; then
    echo "node/npm are on PATH but do not execute; the caller's dependency preflight should have caught this." >&2
    exit 1
  fi

  mkdir -p "$NPM_PREFIX" "$LOG_DIR"

  # Reinstall guard: a 9Router that already RUNS is kept exactly as-is — upgrading a
  # live, patched router mid-class can renumber chunks and invalidate guard patches.
  # Real-execution proof only: never `command -v` alone, never file-existence alone.
  local existing ever erc
  existing=""
  if [ -x "$BIN" ]; then
    existing="$BIN"
  else
    existing="$(command -v 9router 2>/dev/null || true)"
  fi
  if [ -n "$existing" ]; then
    ever="$("$existing" --version 2>&1)" && erc=0 || erc=$?
    if [ "$erc" -eq 0 ]; then
      log "9Router $ever already installed — kept as-is (no reinstall, no upgrade): $existing"
      printf 'kept' > "$NPM_PREFIX/last-install-mode"
      printf '%s' "$existing"
      return 0
    fi
    log "9router found at $existing but '--version' failed (exit $erc): $ever — broken install; reinstalling."
    INSTALL_MODE="reinstalled-broken"
  else
    INSTALL_MODE="fresh-install"
  fi

  # Prove npm can actually reach the registry before attempting the install —
  # a registry-unreachable failure buried inside `npm install -g` output is a
  # confusing way to learn there is no network.
  if ! npm ping --registry https://registry.npmjs.org/ >/dev/null 2>&1; then
    echo "npm cannot reach the npm registry (https://registry.npmjs.org/); check network connectivity, then re-run." >&2
    exit 1
  fi

  log "installing 9router@$VER into $NPM_PREFIX"
  # >&2: npm's own install summary ("added N packages in Xs") prints to
  # stdout by default. This script's stdout contract is EXACTLY ONE thing —
  # the final resolved binary path — so npm's chatter must never land there;
  # redirect it to our stderr instead (still visible to the user, never
  # captured by the caller). Windows' Install-NineRouter.ps1 already does the
  # PowerShell equivalent of this via `| Out-Host`; this brings macOS to
  # parity with a real, previously-uncaught asymmetry between the two.
  if npm install -g --prefix "$NPM_PREFIX" "9router@$VER" >&2; then
    log "9router installed."
  else
    # A retry can help with transient registry hiccups.
    log "first install attempt failed; retrying once."
    npm install -g --prefix "$NPM_PREFIX" "9router@$VER" >&2
  fi

  if [ ! -x "$BIN" ]; then
    echo "Expected 9router binary not found at $BIN" >&2
    exit 1
  fi

  log "9router binary: $BIN"
  # Real-execution proof, never silently skipped: a binary that exists on disk
  # but does not run is not "installed" in any sense that matters downstream.
  local ver rc
  ver="$("$BIN" --version 2>&1)" && rc=0 || rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "9router installed at $BIN but '$BIN --version' failed (exit $rc): $ver" >&2
    exit 1
  fi
  log "9router version: $ver"
  printf '%s' "$INSTALL_MODE" > "$NPM_PREFIX/last-install-mode"
  # N11: a fresh install/update restores pristine chunks — re-apply the
  # marker-tagged lvl-caps patch now (idempotent; exit 2 undetermined is
  # logged loudly but never fails the install: setup/launcher re-apply).
  local LVL_HELPER LVL_RC
  LVL_HELPER="$(dirname "$0")/../common/fix-9router-lvl-caps.mjs"
  if [ -f "$LVL_HELPER" ]; then
    LVL_RC=0
    NINE_ROUTER_NPM_PREFIX="$NPM_PREFIX" node "$LVL_HELPER" --quiet >&2 || LVL_RC=$?
    case "$LVL_RC" in
      0) log "lvl-caps patch already present" ;;
      10) log "lvl-caps patch applied (restart 9Router to load it)" ;;
      *) log "WARNING: lvl-caps patch undetermined (exit $LVL_RC) - setup/launcher will re-apply" ;;
    esac
  fi
  printf '%s' "$BIN"
}

main "$@"
