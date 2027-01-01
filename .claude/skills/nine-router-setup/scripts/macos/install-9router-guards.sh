#!/usr/bin/env bash
# install-9router-guards.sh — deliver the 9Router bundle guards and (re)apply them.
#
# 9Router ships as a prebuilt Next bundle. The guards in ../../assets/guards fix defects in it
# (doubled tool-call JSON, DeepSeek effort mapping + parallel-tool 400, GLM 5.3 thinking, Ollama
# stream end, Anthropic keepalive, unscoped next-server kill, dashboard usage-stream freeze, ...). Any `npm i -g 9router`
# replaces the bundle and silently reverts every one of them, so this script is the one command to
# run after setup AND after every 9Router upgrade.
#
# Supported 9Router: 0.5.116 through 0.5.128, 0.6.0 through 0.6.3, and 0.6.5 (proven on 0.6.3 and 0.6.5; 0.5.128 and 0.6.2 before that).
# On 0.6.x: deepseek-effort reports "not needed (fixed upstream)" (the stock tier mapping is already the patched one);
# ollama-done, upstream-shape and the opencode-toolargs "ollama stream error" part carry 0.6.3 anchors (converter header gained
# `,x="message_stop"`, `onTerminal` is called after the emit; the non-stream handler's locals were renamed).
#
# Usage: install-9router-guards.sh [--check] [--no-restart] [--root DIR]
#                                  [--upgrade [VERSION]] [guard-name ...]
#   (no guard names)  all guards, in the order they must run
#   --check           copy nothing, patch nothing: print what the bundle has and has not
#   --root DIR        9Router package dir, or an npm prefix / node_modules dir containing it. Omit it, or pass
#                     ~/.9router (the data folder), to auto-detect: first the install the 9Router launchd job
#                     (com.blackceo.999.9router, else com.blackceo.9router-localhost) actually executes (its
#                     ProgramArguments), then the install of a running 9Router process, then the first of
#                     ~/.npm-global, /opt/homebrew, /usr/local, /usr/lib, ~/.local/share/999/npm, then `npm root -g`.
#                     Any other DIR that is not a 9Router package is an error (exit 2).
#   NR_GUARDS_ROOT=DIR (environment variable)  same as --root DIR, same checks. --root wins when both are given; empty = not
#                     set. Use it instead of --root with --upgrade: at every start 9Router kill -9's each process whose
#                     command line holds "node" and "/9router", and a --root path puts both on this script's own command line.
#   --upgrade [VER]   npm-install 9router@VER (default latest) into the same prefix first, then re-apply
#   --no-restart      do not kickstart the launchd job after a change
#
# Exit 0 = every selected guard's patch is PROVEN present by content marker (not by exit code: a
# guard's --check exits 0 even when it would patch, and a guard that cannot find its anchor must
# never read as success). 1 = something is not applied. 2 = tooling/usage.
# 3 = --upgrade verification failed, previous version restored and re-proven.
# 4 = --upgrade verification failed and the rollback could not be completed.
#                                                        # agent-pull-fix: R13
# Every run that carries --upgrade ends, on stdout, with ONE machine line (any exit code; the exit code
# itself is unchanged), so a tool reads the verdict from it instead of parsing `npm ls`:
#     9ROUTER-RESULT rc=<exit code> from=<version before> to=<version on disk at exit>
# (a version that could not be read is empty). Headless+unreadable key: routed probe skipped, line ends routed=not-run:key-unreadable-headless. Reader regex: ^9ROUTER-RESULT rc=([0-9]+) from=(\S*) to=(\S*)( routed=\S+)?$
# Routed probe model: an explicit --model combo, never the bare box default — NINEROUTER_UPGRADE_PROBE_MODEL, else
# the settings.json model pin, else opus-chain. Old-style settings.json (env present, no ANTHROPIC_BASE_URL, no
# apiKeyHelper): a failed probe is the skip case, line ends routed=not-run:settings-old-style-no-routing.
#
# Never touches keys, providers, combos, models or the database. Guards keep the
# pristine text in memory for rollback and write a sibling `<file>.pre-*` /
# `.bak-*` copy inside the 9Router install dir ONLY when NINE_BACKUP_ORIG=1
# (N8 round 2: no backups without asking — Trevor's standing rule).
set -uo pipefail

# BFX-011 (C14): the 9ROUTER-RESULT line is printed by an EXIT trap so it is last on EVERY exit path, including
# usage errors that happen before the option loop reaches --upgrade (hence the pre-scan; the value after --root is
# not an option). Without --upgrade no trap is set and nothing extra is printed.
UPGRADE_REQ=0; _skip=0
for _a in "$@"; do
  [ "$_skip" = 1 ] && { _skip=0; continue; }
  case "$_a" in --root) _skip=1 ;; --upgrade) UPGRADE_REQ=1 ;; esac
done
nr_result_line() {
  local rc=$? from to
  trap - EXIT
  # `to` is whatever package.json says NOW (after a rollback that is the restored version); `from` is the version
  # recorded before the install, or, when nothing was recorded (an early exit), the same live read: nothing changed.
  to="$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "${ROOT:-/nonexistent}/package.json" 2>/dev/null | head -1 | tr -d '[:space:]')"
  from="$(printf '%s' "${UP_FROM:-$to}" | tr -d '[:space:]')"
  printf '9ROUTER-RESULT rc=%s from=%s to=%s%s\n' "$rc" "$from" "$to" "${UP_ROUTED:+ routed=$UP_ROUTED}"
}
if [ "$UPGRADE_REQ" = 1 ]; then trap nr_result_line EXIT; fi

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/../../assets/guards"
# NINEROUTER_BIN_DIR / NINEROUTER_PATCH_DIR: where the guard scripts and their patch assets are installed (test seams; the
# defaults are the real ones). The patch dir is exported so the guards that read their assets from it use the same place.
BIN_DIR="${NINEROUTER_BIN_DIR:-$HOME/.local/bin}"
PATCH_DIR="${NINEROUTER_PATCH_DIR:-$HOME/.9router/patches}"
export NINEROUTER_PATCH_DIR="$PATCH_DIR"
# launchd job labels a 9Router can run under: the 999 setup uses com.blackceo.999.9router, older installs
# com.blackceo.9router-localhost. LABEL is resolved (below) to the one that actually exists on this Mac.
LABELS=(com.blackceo.999.9router com.blackceo.9router-localhost)
LABEL="${LABELS[0]}"
# Test seams: NINEROUTER_LAUNCHCTL / NINEROUTER_PS replace launchctl / ps, NINEROUTER_LAUNCHD_DIR replaces
# ~/Library/LaunchAgents (where the job's plist is read when launchctl cannot print it).
LAUNCHCTL="${NINEROUTER_LAUNCHCTL:-launchctl}"
PSBIN="${NINEROUTER_PS:-ps}"
LAUNCHD_DIR="${NINEROUTER_LAUNCHD_DIR:-$HOME/Library/LaunchAgents}"
# agent-pull-fix: R13
PORT="${NINEROUTER_PORT:-20128}"
BASE="http://127.0.0.1:$PORT"
SELF="$HERE/$(basename "$0")"
# Order matters: dupfix first, codex-terminal after it (it converts dupfix's flag), ollama-done
# before toolargs, ping last (it wraps the handler export).
ALL=(dupfix codex-terminal nextserver cachecontrol glm53-thinking deepseek-effort deepseek-openai-route \
     ollama-done opencode-poll opencode-toolargs ping-keepalive upstream-shape usage-stream ergo-caps)

# agent-pull-fix: R13 (UP_FROM/UP_TO: version recorded before and after --upgrade)
CHECK=0; RESTART=1; ROOT="${NR_GUARDS_ROOT:-}"; ROOT_OPT="--root"; UPGRADE=0; VER="latest"; SEL=(); UP_FROM=""; UP_TO=""; UP_ROUTED=""
[ -z "$ROOT" ] || ROOT_OPT="NR_GUARDS_ROOT"   # ROOT_OPT: which of the two named the root, for the error texts
unset NR_GUARDS_ROOT                          # read once, here: no guard, key helper or probe inherits it
while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK=1 ;;
    --no-restart) RESTART=0 ;;
    --root) [ -z "${2:-}" ] || { ROOT="$2"; ROOT_OPT="--root"; }; shift ;;
    --upgrade) UPGRADE=1; case "${2:-}" in ""|--*) ;; *) VER="$2"; shift ;; esac ;;
    -h|--help) sed -n 2,48p "$0"; exit 0 ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) SEL+=("$1") ;;
  esac; shift
done
[ ${#SEL[@]} -gt 0 ] || SEL=("${ALL[@]}")
for g in "${SEL[@]}"; do
  case " ${ALL[*]} " in *" $g "*) ;; *) echo "unknown guard: $g (known: ${ALL[*]})" >&2; exit 2 ;; esac
done
[ -d "$SRC" ] || { echo "guard assets not found at $SRC" >&2; exit 2; }

# Resolve the 9Router package dir. --root may be the package itself, an npm prefix or node_modules dir
# that holds it, or something that is not the package at all (~/.9router is DATA, not the install);
# in that last case fall through to auto-detect instead of failing with "no 9Router install found".
is_pkg() { [ -f "$1/package.json" ] && grep -q '"name": *"9router"' "$1/package.json" 2>/dev/null; }
find_pkg() {  # $1 = user-supplied path, echoes the package dir it names (if any)
  local c; for c in "$1" "$1/lib/node_modules/9router" "$1/node_modules/9router" "$1/9router"; do
    is_pkg "$c" && { (cd "$c" && pwd); return 0; }; done; return 1
}
# Package dirs named by one line of text (a launchd argument, a plist string, a ps command): every path in it that
# resolves, through symlinks, into a .../node_modules/9router/ tree.
pkg_from_line() {
  local line="$1" p real
  p="${line#"${line%%[![:space:]]*}"}"; p="${p%"${p##*[![:space:]]}"}"          # trim
  p="$(printf '%s' "$p" | sed 's#^[^/]*##; s#[<"].*$##')"                       # "0 => \"/x\"" / "<string>/x</string>" -> /x
  [ -n "$p" ] || return 1
  for real in "$p" "$(/usr/bin/python3 -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "$p" 2>/dev/null)"; do
    case "$real" in
      */node_modules/9router/*) is_pkg "${real%%/node_modules/9router/*}/node_modules/9router" \
                                  && { echo "${real%%/node_modules/9router/*}/node_modules/9router"; return 0; } ;;
    esac
  done; return 1
}
# The 9Router launchd job label that exists on this Mac (first of LABELS), else the default.
job_label() {
  local l; for l in "${LABELS[@]}"; do
    "$LAUNCHCTL" print "gui/$(id -u)/$l" >/dev/null 2>&1 && { echo "$l"; return 0; }
  done; echo "${LABELS[0]}"; return 1
}
# The install the launchd job executes: ProgramArguments from `launchctl print`, else the job's plist.
launchd_pkg() {
  local l line d txt
  for l in "${LABELS[@]}"; do
    txt="$("$LAUNCHCTL" print "gui/$(id -u)/$l" 2>/dev/null | sed -n '/arguments = {/,/}/p')"
    if [ -z "$txt" ] && [ -f "$LAUNCHD_DIR/$l.plist" ]; then
      txt="$(plutil -p "$LAUNCHD_DIR/$l.plist" 2>/dev/null || sed 's#<#\n<#g' "$LAUNCHD_DIR/$l.plist" 2>/dev/null)"   # raw XML: one tag per line
    fi
    [ -n "$txt" ] || continue
    while IFS= read -r line; do
      d="$(pkg_from_line "$line")" && { echo "$d"; return 0; }
    done <<<"$txt"
  done; return 1
}
autodetect_pkg() {
  local d npmbin line
  d="$(launchd_pkg || true)"; [ -n "$d" ] && { echo "$d"; return 0; }
  # A running process: the text before the first /node_modules/9router/ holds the package's parent path, possibly after
  # other words (node binary, flags) and possibly with spaces in it, so try each space-separated suffix until one is a package.
  local pre
  while IFS= read -r line; do
    case "$line" in *"/node_modules/9router/"*) ;; *) continue ;; esac
    pre="${line%%/node_modules/9router/*}"
    while :; do
      case "$pre" in /*) is_pkg "$pre/node_modules/9router" && { echo "$pre/node_modules/9router"; return 0; } ;; esac
      case "$pre" in *" "*) pre="${pre#* }" ;; *) break ;; esac
    done
  done < <("$PSBIN" -axo command= 2>/dev/null)
  # Last resorts, in the old fixed order. NINEROUTER_KNOWN_PKGS (colon-separated package dirs) replaces the list (test seam).
  local known IFS=:
  if [ -n "${NINEROUTER_KNOWN_PKGS:-}" ]; then known=($NINEROUTER_KNOWN_PKGS)
  else known=("$HOME/.npm-global/lib/node_modules/9router" /opt/homebrew/lib/node_modules/9router \
              /usr/local/lib/node_modules/9router /usr/lib/node_modules/9router \
              "$HOME/.local/share/999/npm/lib/node_modules/9router"); fi
  IFS=$' \t\n'
  for d in "${known[@]}"; do
    is_pkg "$d" && { echo "$d"; return 0; }; done
  for npmbin in /opt/homebrew/bin/npm /usr/local/bin/npm "$(command -v npm 2>/dev/null)"; do
    [ -x "$npmbin" ] || continue
    d="$("$npmbin" root -g 2>/dev/null)/9router"; is_pkg "$d" && { echo "$d"; return 0; }; done
  return 1
}
if [ -n "$ROOT" ]; then
  want="$ROOT"; [ -d "$want" ] || { echo "$ROOT_OPT $want does not exist" >&2; exit 2; }
  ROOT="$(find_pkg "$want" || true)"
  if [ -z "$ROOT" ]; then
    # Only the 9Router DATA folder (~/.9router) falls back to auto-detect; any other folder that is not the
    # package is an error, so a mistyped scratch-copy root can never patch the live install.
    wantp="$(cd "$want" && pwd -P)"; datap="$(cd "$HOME/.9router" 2>/dev/null && pwd -P || echo "$HOME/.9router")"
    [ "$wantp" = "$datap" ] || { echo "no 9Router package at/under $want (use $ROOT_OPT DIR)" >&2; exit 2; }
    echo "[guards] $ROOT_OPT $want is the 9Router data folder, not the package; auto-detecting" >&2
  fi
fi
[ -n "$ROOT" ] || ROOT="$(autodetect_pkg || true)"
[ -n "$ROOT" ] && [ -f "$ROOT/package.json" ] || { echo "no 9Router install found (use --root DIR)" >&2; exit 2; }
LABEL="$(job_label || true)"
# The guards' regression suites load the router's own modules, which require its dependencies (undici, ...). Those
# live in the target install (app/node_modules), not beside the suite in ~/.9router/patches: resolve them there.
export NODE_PATH="$ROOT/app/node_modules:$ROOT/node_modules${NODE_PATH:+:$NODE_PATH}"
CHUNKS="$ROOT/app/.next-cli-build/server/chunks"
STREAM="$ROOT/app/.next-cli-build/server/app/api/usage/stream/route.js"  # usage-stream guard patches the route, not a chunk

# Resolve node. On a Mac whose Node came from the 999-managed prefix (setup's
# ~/.local/share/999/node/current), a narrow PATH — cron, launchd, a new terminal that never sourced
# setup — leaves `node` unresolvable even though it is installed and working, which used to abort
# with a bare "no node binary resolvable". Order: the 999-managed prefix first, then PATH, then the
# known Homebrew and system locations. Total failure names every path tried so the cause is visible.
# NINEROUTER_NODE_SYSTEM_DIRS is a test seam: it replaces the fixed Homebrew/system directory list.
NODE=""; NODE_TRIED=()
try_node_dir() {  # $1 = dir holding node; records it and sets NODE on a hit
  [ -n "$1" ] || return 1
  NODE_TRIED+=("$1/node")
  [ -x "$1/node" ] && { NODE="$1/node"; return 0; }
  return 1
}
# node-path (written by setup-macos.sh) is the dir it put on PATH; tolerate the binary itself being recorded.
RECORDED_NODE="$(head -1 "$HOME/.local/share/999/node-path" 2>/dev/null || true)"
[ -n "$RECORDED_NODE" ] && [ -f "$RECORDED_NODE" ] && RECORDED_NODE="$(dirname "$RECORDED_NODE")"
for _d in "$RECORDED_NODE" "$HOME/.local/share/999/node/current/bin" \
          "${NINE_ROUTER_NPM_PREFIX:-$HOME/.local/share/999/npm}/bin"; do
  try_node_dir "$_d" && break
done
if [ -z "$NODE" ]; then
  _p="$(command -v node 2>/dev/null || true)"
  if [ -n "$_p" ]; then NODE_TRIED+=("$_p (PATH)"); [ -x "$_p" ] && NODE="$_p"
  else NODE_TRIED+=("PATH (no node on it)"); fi
fi
if [ -z "$NODE" ]; then
  for _d in ${NINEROUTER_NODE_SYSTEM_DIRS:-/opt/homebrew/bin /usr/local/bin /usr/bin /bin}; do
    try_node_dir "$_d" && break
  done
fi
if [ -z "$NODE" ]; then
  echo "no node binary resolvable; tried:" >&2
  for _d in "${NODE_TRIED[@]}"; do echo "  $_d" >&2; done
  echo "install Node, or put it on PATH, then re-run" >&2
  exit 2
fi
# Run one guard with the node resolved above APPENDED to PATH. Guards find node by absolute Homebrew path or by
# PATH only, so under a narrow PATH they would otherwise fail with their own "no node binary resolvable".
# Appended, not prepended: anything the guard already resolved (node, python3) still resolves the same way.
# NINEROUTER_NO_RESTART=1, always: a guard never restarts the router during a run, because the starting router kills every guard
# still running (see NR_GUARDS_ROOT above). This script restarts it once, after the last guard, unless --no-restart was given.
run_guard() { NINEROUTER_NO_RESTART=1 PATH="$PATH:$(dirname "$NODE")" "$BIN_DIR/9router-$1-guard.sh" "$ROOT"; }
NPM="$(dirname "$NODE")/npm"; [ -x "$NPM" ] || NPM="$(command -v npm 2>/dev/null || true)"
[ -z "${NINEROUTER_NPM:-}" ] || NPM="$NINEROUTER_NPM"   # test seam: point at a fake/scratch npm

pkg_version() { sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$ROOT/package.json" 2>/dev/null | head -1; }
# npm global prefix that owns ROOT. ROOT is <prefix>/lib/node_modules/9router (macOS/Linux, incl. the
# custom ~/.local/share/999/npm) or <prefix>/node_modules/9router (Windows layout); anything else is
# refused rather than guessed, because a wrong --prefix installs a second copy and leaves ROOT stale.
prefix_of_root() {
  local nm; nm="$(dirname "${ROOT%/}")"
  [ "$(basename "$nm")" = node_modules ] || return 1
  nm="$(dirname "$nm")"
  [ "$(basename "$nm")" = lib ] && nm="$(dirname "$nm")"
  printf '%s\n' "$nm"
}

# stdin = the routed probe's reply -> its last 300 characters on one line, for the log. Control characters are dropped and
# everything key-like is masked BEFORE the cut, so a key can never be cut into a half that is not recognised. A run of 16+
# characters counts as a secret unless each of its pieces reads as words (model ids, paths and error names stay readable).
# shortcut: a bare secret under 16 characters with no known prefix or label is not recognised; add its shape here if one turns up.
reply_tail() {
  /usr/bin/python3 -I -c '
import re, sys
s = sys.stdin.buffer.read().decode("utf-8", "replace")
s = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", s)
s = "".join(c if c.isprintable() else " " if c.isspace() else "" for c in s)
M, VAL = "[masked]", r"[^\s\\\x22\x27,;]+"
s = re.sub(r"(?i)\b(bearer[\s:=\\\x22\x27]+)" + VAL, r"\1" + M, s)
s = re.sub(r"(?i)((?:api[-_ ]?key|authorization|token|secret|password)[\\\x22\x27]*\s*[:=]\s*[\\\x22\x27]*(?:(?:basic|bearer)\s+)?)" + VAL, r"\1" + M, s)
s = re.sub(r"(?i)\b(?:sk|pk|rk|pit|hf|gh\w|github_pat|glpat|xox\w)[-_]" + VAL, M, s)
words = re.compile(r"(?a)\d{0,3}[A-Za-z]{0,2}\d{0,8}|\d{0,3}(?:[A-Z]{1,15}|[A-Z]{0,6}[a-z]{2,15}(?:[A-Z]{1,6}[a-z]{2,15}){0,4})\d{0,4}")
s = re.sub(r"(?a)[\w.+/=~-]{16,}", lambda m: m[0] if all(words.fullmatch(p) for p in re.split(r"[-_.+/=~]", m[0])) else M, s)
sys.stdout.buffer.write((s.strip()[-300:] or "(empty)").encode("utf-8"))
'
}

# Reinstall the recorded previous version, re-apply the guards, re-prove them. Always exits: 3 = rolled back and
# proven, 4 = rollback impossible or incomplete.
rollback_upgrade() {
  if [ -z "$UP_FROM" ]; then
    echo "[guards] cannot roll back: previous 9Router version was not recorded" >&2
    exit 4
  fi
  echo "[guards] rolling back to 9router@$UP_FROM" >&2
  PATH="$(dirname "$NODE"):$PATH" "$NPM" install -g --prefix "$PREFIX" "9router@$UP_FROM" --no-audit --no-fund >&2 \
    || { echo "[guards] ROLLBACK FAILED: npm install 9router@$UP_FROM failed; guards NOT re-applied" >&2; exit 4; }
  [ "$(pkg_version)" = "$UP_FROM" ] \
    || { echo "[guards] ROLLBACK FAILED: package at $ROOT reports $(pkg_version), expected $UP_FROM; guards NOT re-applied" >&2; exit 4; }
  up_rb=1
  for g in "${SEL[@]}"; do
    rb_out="$(run_guard "$g" 2>&1)"; rb_rc=$?
    echo "[guards] rollback re-apply $g: rc=$rb_rc" >&2
    [ "$rb_rc" -eq 0 ] || printf '%s\n' "$rb_out" | tail -8 | sed 's/^/    /' >&2
  done
  # Checked and reported BEFORE the restart: the check reads files on disk only, and the starting router may kill this
  # script (see NR_GUARDS_ROOT above), so the verdict must already be in the log.
  rb_chk="$(NR_GUARDS_ROOT="$ROOT" bash "$SELF" --check "${SEL[@]}" 2>&1)"; rb_chk_rc=$?
  printf '%s\n' "$rb_chk" | sed 's/^/    [rollback check] /' >&2
  if [ "$rb_chk_rc" -eq 0 ]; then
    echo "[guards] rollback OK: 9router@$UP_FROM reinstalled, patches re-proven present" >&2
  else
    echo "[guards] ROLLBACK INCOMPLETE: 9router@$UP_FROM reinstalled but patches are NOT proven present (check rc=$rb_chk_rc, output above)" >&2
    up_rb=0
  fi
  if [ "$RESTART" = 1 ] && "$LAUNCHCTL" print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
    "$LAUNCHCTL" kickstart -k "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || echo "[guards] kickstart of $LABEL failed" >&2
  fi
  [ "$up_rb" = 1 ] && exit 3
  exit 4
}

if [ "$UPGRADE" = 1 ] && [ "$CHECK" = 0 ]; then
  [ -x "$NPM" ] || { echo "npm not found for --upgrade" >&2; exit 2; }
  PREFIX="$(prefix_of_root)" || { echo "cannot derive npm prefix from $ROOT_OPT $ROOT (expected <prefix>/lib/node_modules/9router or <prefix>/node_modules/9router)" >&2; exit 2; }
  # agent-pull-fix: R13 — record the installed version before touching anything.
  UP_FROM="$(pkg_version)"
  # Version the install must land on. Only an exact version or a plain dist-tag is accepted: a semver range makes
  # `npm view` print several lines and install a version we cannot name ahead of time, so it could not be verified.
  if printf '%s' "$VER" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.+-]+)?$'; then WANT="$VER"
  elif printf '%s' "$VER" | grep -Eq '^[A-Za-z][A-Za-z0-9._-]*$'; then
    WANT="$(PATH="$(dirname "$NODE"):$PATH" "$NPM" view "9router@$VER" version 2>/dev/null | tail -1)"
    [ -n "$WANT" ] || { echo "cannot resolve 9router@$VER on the registry; guards not touched" >&2; exit 2; }
  else echo "--upgrade VERSION must be an exact version (0.5.104) or a dist-tag (latest), not '$VER'; nothing installed" >&2; exit 2
  fi
  echo "[guards] upgrading 9router@$VER in prefix $PREFIX (from ${UP_FROM:-unknown})"
  PATH="$(dirname "$NODE"):$PATH" "$NPM" install -g --prefix "$PREFIX" "9router@$VER" --no-audit --no-fund >&2 \
    || { echo "npm install failed; guards not touched" >&2; exit 2; }
  UP_TO="$(pkg_version)"
  if [ "$UP_TO" != "$WANT" ]; then
    if [ "$UP_TO" = "$UP_FROM" ]; then   # nothing changed at ROOT (the CAN008 symptom): no rollback needed
      echo "npm install into $PREFIX succeeded but the package at $ROOT reports ${UP_TO:-no version}, expected $WANT: the live 9Router was NOT upgraded; guards not touched" >&2; exit 2
    fi
    # ROOT changed, but not to the target (dist-tag moved mid-run, odd package): it is replaced and unguarded.
    echo "[guards] upgrade FAILED: package at $ROOT now reports ${UP_TO:-no version}, expected $WANT (was ${UP_FROM:-unknown}); the live 9Router WAS replaced" >&2
    rollback_upgrade
  fi
fi
[ -d "$CHUNKS" ] || { echo "9Router chunks dir not found at $CHUNKS" >&2; exit 2; }
echo "[guards] 9Router $(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$ROOT/package.json" | head -1) at $ROOT"

fingerprint() { cat "$CHUNKS"/*.js "$ROOT/cli.js" "$STREAM" 2>/dev/null | /usr/bin/shasum | cut -d' ' -f1; }

if [ "$CHECK" = 0 ]; then
  mkdir -p "$BIN_DIR" "$PATCH_DIR"
  for f in "$SRC"/9router-*.sh; do
    cmp -s "$f" "$BIN_DIR/$(basename "$f")" || cp "$f" "$BIN_DIR/$(basename "$f")"
    chmod 755 "$BIN_DIR/$(basename "$f")"
  done
  for d in "$SRC"/patches/*/; do
    n="$(basename "$d")"; mkdir -p "$PATCH_DIR/$n"
    for f in "$d"*; do cmp -s "$f" "$PATCH_DIR/$n/$(basename "$f")" || cp "$f" "$PATCH_DIR/$n/$(basename "$f")"; done
  done
  before="$(fingerprint)"
  for g in "${SEL[@]}"; do
    # Guards that take a root get it; the four older ones (dupfix, codex-terminal, nextserver, cachecontrol) search the standard list (same order as above).
    out="$(run_guard "$g" 2>&1)"; rc=$?
    echo "[guards] $g: rc=$rc"
    [ "$rc" -eq 0 ] || printf '%s\n' "$out" | tail -5 | sed 's/^/    /'
  done
  after="$(fingerprint)"
  # node --check every file a guard may have touched, by absolute node path.
  bad=0
  for f in "$CHUNKS"/*.js "$ROOT/cli.js" "$STREAM"; do [ -f "$f" ] || continue; "$NODE" --check "$f" >/dev/null 2>&1 || { echo "[guards] SYNTAX FAIL: $f"; bad=1; }; done
  [ "$bad" = 0 ] || { echo "[guards] a patched file does not parse; NOT restarting" >&2; exit 1; }
fi

# Proof by content. Marker -> file glob -> minimum occurrences, one row per patch.
CHUNKS="$CHUNKS" ROOT="$ROOT" SELECTED="${SEL[*]}" /usr/bin/python3 - <<'PY'
import glob, os, re, sys
chunks, root, sel = os.environ["CHUNKS"], os.environ["ROOT"], os.environ["SELECTED"].split()
stream = os.path.join(root, "app/.next-cli-build/server/app/api/usage/stream/route.js")
C = lambda s: s  # readability
T = {  # guard -> [(label, marker, scope, min)]
 # codex-terminal rewrites dupfix's `!b.finishReason` flag to `!b.__cxTerm`; either spelling is the fix.
 "dupfix": [("translator idempotency", "re:finish_reason&&!b\\.(?:finishReason|__cxTerm)\\)", "chunks", 2)],
 "codex-terminal": [("codex terminal", "__cxTerm", "chunks", 1)],
 "nextserver": [("scoped kill", "__r9OwnNextServerPids", "cli", 2)],
 "cachecontrol": [("cache_control passthrough", "preserveCacheControl:!0/*cc-guard*/", "chunks", 1)],
 "glm53-thinking": [("GLM 5.3 behaviour", None, "regression", 1)],
 # Patched form, or the 0.5.109+ stock form (the guard reports "not needed (fixed upstream)" and writes nothing): either proves the tier mapping.
 "deepseek-effort": [("DeepSeek effort tiers", r're:"low"===a\|\|"minimal"===a\?"low":"max"===a\|\|"ultra"===a\?"max":"high"|(?P<up>[\w$]+="xhigh"===([\w$]+)\|\|"max"===\2\?"max":\("low"===\2\|\|"minimal"===\2\)&&[\w$]+\?\.includes\("low"\)\?"low":"high";)', "chunks", 1)],
 "deepseek-openai-route": [("DeepSeek OpenAI route", "/*deepseek-openai-route-v1*/", "chunks", 1)],
 "ollama-done": [("Ollama [DONE] capture", 'let __done="data: [DONE]', "chunks", 1)],
 # the aggregator's `usage:{...e}` local is renamed between builds; the guard locates it by content signature, so the proof does too.
 # EDIT2 (aggregator) alone is not proof: EDIT6/EDIT7 (non-stream outcomes) are checked too so a bundle missing them cannot read OK.
 "opencode-poll": [("oc non-stream poll", r're:status:"in_progress",usage:\{\.\.\.[\w$]+\},items:new Map,deltaText:""\}', "chunks", 1),
                   ("oc non-stream length", r're:"incomplete"===[\w$]+\.status&&"max_output_tokens"===[\w$]+\.incomplete_details\?\.reason\?"length"', "chunks", 1),
                   ("oc non-stream MAX_TOKENS", r're:finishReason:"incomplete"===[\w$]+\.status\?"MAX_TOKENS":"STOP"', "chunks", 1)],
 "opencode-toolargs": [("toolargs recovery", "/*toolargs-recovery-v1*/", "chunks", 1),
                       ("failover guard", "/*failover-guard-v2*/", "chunks", 1),
                       ("ollama overload", "/*ollama-overload-guard-v1*/", "chunks", 1),
                       ("ollama nonstream claude", "/*ollama-nonstream-claude-v1*/", "chunks", 1),
                       ("ollama stream error", "/*ollama-stream-error-v1*/", "chunks", 1),
                       ("tool id sanitize", "/*tool-id-sanitize-v1*/", "chunks", 1)],
 "ping-keepalive": [("anthropic keepalive", "/*ping-keepalive-v3*/", "chunks", 1)],
 "upstream-shape": [("malformed upstream 502", "Malformed upstream completion", "chunks", 1)],
 "ergo-caps": [("Ergo reasoning + 1M window", "/*ergo-caps-v1*/", "chunks", 2)],
 "usage-stream": [("usage stream stats debounce", "__nrUsageStats", "stream", 1)],
}
txt = {}
def text(scope):
    if scope not in txt:
        fs = sorted(glob.glob(os.path.join(chunks, "*.js"))) if scope == "chunks" else [stream] if scope == "stream" else [os.path.join(root, "cli.js")]
        txt[scope] = "".join(open(f, encoding="utf-8", errors="replace").read() for f in fs)
    return txt[scope]
bad = 0
for g in sel:
    for label, marker, scope, mn in T[g]:
        if marker is None: continue
        ms = list(re.finditer(marker[3:], text(scope))) if marker.startswith("re:") else []
        n = len(ms) if marker.startswith("re:") else text(scope).count(marker)
        ok = n >= mn
        bad += not ok
        # a row whose only hits are the upstream's own fixed form needs no patch: say so instead of implying the guard wrote it
        note = " - not needed (fixed upstream)" if ok and ms and all(m.groupdict().get("up") for m in ms) else ""
        print(f"[guards] {'OK  ' if ok else 'MISSING'} {g}: {label} ({n} hit, need {mn}){note}")
sys.exit(1 if bad else 0)
PY
rc=$?

if [ "$rc" = 0 ] && case " ${SEL[*]} " in *" glm53-thinking "*) true ;; *) false ;; esac; then
  if [ -f "$PATCH_DIR/glm-5.3-thinking/regression-v2.cjs" ] || [ "$CHECK" = 1 ]; then
    if [ "$CHECK" = 1 ]; then s="$SRC/patches/glm-5.3-thinking/regression-v2.cjs"; else s="$PATCH_DIR/glm-5.3-thinking/regression-v2.cjs"; fi
    # Keep the suite's verdict THREE-WAY. A stale fixture (exit 2: the build renumbered its modules)
    # and a real behavioural regression (exit 1) are different facts; collapsing every non-zero exit
    # into one line is what made a correct box read as off-target. Name the fixture identity either way.
    suite_out="$("$NODE" "$s" "$ROOT" 2>&1)"; suite_rc=$?
    fixture="$(printf '%s\n' "$suite_out" | sed -n 's/^fixture *: \([^ ]*\).*/\1/p' | head -1)"
    fatal="$(printf '%s\n' "$suite_out" | sed -n 's/^FATAL: //p' | head -1)"
    case "$suite_rc" in
      0) echo "[guards] OK   glm53-thinking: behavioural regression suite passes (fixture ${fixture:-unknown})" ;;
      2) echo "[guards] STALE glm53-thinking: regression fixture ${fixture:-unknown} cannot run against 9Router $(pkg_version) - NOT a behavioural regression${fatal:+; $fatal}"
         rc=1 ;;
      *) echo "[guards] MISSING glm53-thinking: behavioural regression suite FAILED (fixture ${fixture:-unknown}, rc=$suite_rc)"
         rc=1 ;;
    esac
  fi
fi

if [ "$CHECK" = 0 ] && [ "$rc" = 0 ] && [ "$RESTART" = 1 ] && [ "$before" != "$after" ] \
   && "$LAUNCHCTL" print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
  echo "[guards] bundle changed; restarting $LABEL"
  "$LAUNCHCTL" kickstart -k "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || echo "[guards] kickstart of $LABEL failed" >&2
fi
[ "$CHECK" = 0 ] && [ "$before" = "$after" ] && echo "[guards] bundle unchanged (already applied)"

# ---- agent-pull-fix: R13 — after --upgrade, prove or roll back. ------------------
# Required proof for a successful upgrade: every selected patch marker is present
# (rc above), /api/health answers, and one routed claude-nine request succeeds.
# Headless boxes (no ~/.9router/gateway-key and no keychain answer): the key helper
# exits non-zero, so the routed request cannot run; the upgrade is accepted on the
# two proofs that did run (patches, health) and the machine line carries
# routed=not-run:key-unreadable-headless.
# Any failure: reinstall the recorded previous version, re-apply the guards, prove
# the markers again, then exit 3 (rollback complete) or 4 (rollback incomplete).
if [ "$UPGRADE" = 1 ] && [ "$CHECK" = 0 ]; then
  up_fail=""
  [ "$rc" -eq 0 ] || up_fail="patch markers (run the guards and re-check the MISSING rows above)"

  if [ -z "$up_fail" ]; then
    up_health=0
    for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
      curl -fsS -m 5 -o /dev/null "$BASE/api/health" 2>/dev/null && { up_health=1; break; }
      sleep 1
    done
    [ "$up_health" = 1 ] || up_fail="router health ($BASE/api/health did not answer)"
  fi

  if [ -z "$up_fail" ]; then
    # Headless proof: the routed probe needs the local token, read by the helper claude-nine
    # actually runs. That is the apiKeyHelper named in ${CLAUDE_CONFIG_DIR:-~/.claude-nine}/settings.json
    # (default ~/.local/bin/get-9router-key.sh); the repo's copy is only a fallback. #601 tested
    # the repo copy while boxes ran a stale installed helper that reads only the Keychain. When
    # the helper exits non-zero (no ~/.9router/gateway-key and the login Keychain will not answer
    # in this session), skip the probe and do not roll back (patches and health already passed).
    # A stale installed helper is first refreshed from the repo copy, so the probe can run with
    # the file-first helper. Never touches keys, providers, combos, models or the database; the
    # helper's stdout is the token and is always discarded.
    up_repo_helper="$HERE/../../../../../launchers/macos/get-9router-key.sh"
    up_nine_settings="${CLAUDE_CONFIG_DIR:-$HOME/.claude-nine}/settings.json"
    # The apiKeyHelper value is a command line (Claude Code runs it through a shell). Read it with
    # python so a missing or unparseable file reads as empty, never as a script error. Only its
    # first field is taken: the path, not any flags; quotes are stripped; ~ expands to $HOME.
    up_named_helper=""
    if [ -f "$up_nine_settings" ]; then
      up_named_helper="$(/usr/bin/python3 -c '
import json, os, shlex, sys
try:
    v = json.load(open(sys.argv[1])).get("apiKeyHelper") or ""
except Exception:
    v = ""
v = str(v).strip()
try:
    toks = shlex.split(v)
except Exception:
    toks = v.split()
if toks:
    p = os.path.expanduser(toks[0])
    if not os.path.isabs(p):
        p = os.path.join(os.environ.get("HOME", ""), p)
    print(p)
' "$up_nine_settings" 2>/dev/null || true)"
    fi
    # The helper claude-nine really runs: the path apiKeyHelper names when it resolves to an
    # executable, else the default install path ~/.local/bin/get-9router-key.sh, else the repo
    # copy. Test that helper (never the repo copy while an installed one exists): an installed
    # helper that exits non-zero is the headless case #601 pins, so the probe is skipped and the
    # upgrade accepted. A stale installed copy (e.g. a July helper that reads only the Keychain)
    # is then refreshed from the repo's file-first copy BEFORE the routed probe, so the probe can
    # run with it; only a differing regular file is replaced (idempotent, mode 755).
    up_installed_helper=""
    for _h in "$up_named_helper" "$HOME/.local/bin/get-9router-key.sh"; do
      [ -n "$_h" ] && [ -x "$_h" ] && { up_installed_helper="$_h"; break; }
    done
    if [ -n "$up_installed_helper" ]; then
      up_key_helper="$up_installed_helper"
    elif [ -x "$up_repo_helper" ]; then
      # Neither names an existing executable: fall back to the repo copy (no launchers/ in a
      # scratch checkout means no helper at all, and the probe decides as before).
      up_key_helper="$up_repo_helper"
    else
      up_key_helper="$up_named_helper"
    fi
    up_key_unreadable=0
    if [ -x "$up_key_helper" ] && ! "$up_key_helper" >/dev/null 2>&1; then up_key_unreadable=1; fi
    if [ -n "$up_installed_helper" ] && [ -x "$up_repo_helper" ] && [ -f "$up_installed_helper" ] \
       && ! cmp -s "$up_repo_helper" "$up_installed_helper"; then
      install -m 755 "$up_repo_helper" "$up_installed_helper" 2>/dev/null || true
    fi
    # Refresh a stale installed claude-nine launcher and its library from the repo copy,
    # like the helper above: an old launcher reading the token from the login Keychain
    # only fails headless (rc 36 "Keychain token missing") although the file-first helper
    # is present, and the guard then rolled a good 0.6.5 back to 0.5.112 (filed fault
    # ninerouter-guard-stale-launcher-keychain). Only differing regular files are replaced.
    up_cli="$(command -v claude-nine 2>/dev/null || true)"
    if [ -z "$up_cli" ] && [ -x "$HOME/.local/bin/claude-nine" ]; then up_cli="$HOME/.local/bin/claude-nine"; fi
    up_repo_launcher="$HERE/../../../../../launchers/macos/claude-nine"
    up_repo_lib="$HERE/../../../../../launchers/macos/claude-code-lib.sh"
    if [ -n "$up_cli" ] && [ -f "$up_cli" ] && [ -f "$up_repo_launcher" ] && ! cmp -s "$up_repo_launcher" "$up_cli"; then
      install -m 755 "$up_repo_launcher" "$up_cli" 2>/dev/null \
        && echo "[guards] refreshed stale claude-nine launcher from the repo copy: $up_cli" >&2 || true
    fi
    if [ -n "$up_cli" ] && [ -f "$up_repo_lib" ] && [ -d "$(dirname "$up_cli")" ]; then
      up_lib="$(dirname "$up_cli")/claude-code-lib.sh"
      if { [ -f "$up_lib" ] && ! cmp -s "$up_repo_lib" "$up_lib"; } || [ ! -e "$up_lib" ]; then
        install -m 755 "$up_repo_lib" "$up_lib" 2>/dev/null \
          && echo "[guards] refreshed claude-code-lib.sh from the repo copy: $up_lib" >&2 || true
      fi
    fi
    # Old-style settings (an env object with no ANTHROPIC_BASE_URL and no apiKeyHelper):
    # the new launcher then exports no router base URL and the probe cannot authenticate
    # (filed fault ninerouter-probe-old-settings-no-base-url). Detected so a probe
    # failure caused by it is the headless skip case, never a rollback.
    up_settings_oldstyle=0
    if [ -f "$up_nine_settings" ]; then
      if /usr/bin/python3 -c '
import json, sys
try:
    j = json.load(open(sys.argv[1]))
except Exception:
    raise SystemExit(1)
env = j.get("env") if isinstance(j, dict) else None
if not isinstance(j, dict) or not isinstance(env, dict) or not env:
    raise SystemExit(1)
has_base = bool(str(env.get("ANTHROPIC_BASE_URL") or "").strip())
has_helper = bool(str(j.get("apiKeyHelper") or "").strip())
raise SystemExit(0 if (not has_base and not has_helper) else 1)
' "$up_nine_settings" 2>/dev/null; then up_settings_oldstyle=1; fi
    fi
    # The probe must not depend on the box default route: settings with no model pin and
    # no MODEL alias env send Claude Code's default model id (claude-opus-5-5) to the
    # router, which 9Router does not serve although routing works (filed fault
    # ninerouter-guard-bare-probe-no-model-pin). Probe an explicit box combo:
    # NINEROUTER_UPGRADE_PROBE_MODEL, else the settings model pin, else opus-chain.
    up_probe_model="${NINEROUTER_UPGRADE_PROBE_MODEL:-}"
    if [ -z "$up_probe_model" ] && [ -f "$up_nine_settings" ]; then
      up_probe_model="$(/usr/bin/python3 -c '
import json, sys
try:
    v = json.load(open(sys.argv[1])).get("model")
except Exception:
    v = ""
print(v.strip() if isinstance(v, str) else "")
' "$up_nine_settings" 2>/dev/null || true)"
    fi
    [ -n "$up_probe_model" ] || up_probe_model="opus-chain"
    if [ "$up_key_unreadable" = 0 ]; then
      # The launcher resolved (and refreshed) above: it may live on PATH or in ~/.local/bin.
      if [ -z "$up_cli" ]; then
        up_fail="routed claude-nine request (binary not found)"
      else
        # Bound the probe: claude-nine execs the CLI, and perl's alarm survives exec, so a hung
        # request is killed (macOS has no timeout(1)). A passing reply is never echoed; a failed one reaches the
        # log only as its exit code and the masked end of the reply (reply_tail).
        up_out="$(perl -e 'alarm shift; exec @ARGV' "${NINEROUTER_UPGRADE_PROBE_TIMEOUT:-120}" \
                   "$up_cli" --model "$up_probe_model" -p "Reply with exactly: routing works" 2>&1)"
        up_rc=$?
        if [ "$up_rc" -eq 142 ]; then
          up_fail="routed claude-nine request (timed out after ${NINEROUTER_UPGRADE_PROBE_TIMEOUT:-120}s)"
        elif [ "$up_rc" -ne 0 ] || ! printf '%s' "$up_out" | grep -q "routing works"; then
          up_fail="routed claude-nine request (no expected reply)"
        fi
        if [ -n "$up_fail" ] && [ "$up_settings_oldstyle" = 1 ]; then
          # The exact cause is the old settings shape, not the upgrade: skip like the
          # headless key case and log what is missing.
          up_fail=""
          UP_ROUTED="not-run:settings-old-style-no-routing"
          up_out=""
          echo "[guards] routed probe skipped: $up_nine_settings has env but no ANTHROPIC_BASE_URL and no apiKeyHelper (old-style settings); run setup-macos.sh to migrate them" >&2
        fi
        if [ -n "$up_fail" ]; then
          up_out="$(printf '%s' "$up_out" | reply_tail)" || up_out="(not shown: it could not be masked)"
          echo "[guards] routed probe failed: exit code $up_rc, end of its reply: $up_out" >&2
        fi
        up_out=""
      fi
    else
      UP_ROUTED="not-run:key-unreadable-headless"
    fi
  fi

  if [ -z "$up_fail" ]; then
    if [ -n "$UP_ROUTED" ]; then
      case "$UP_ROUTED" in
        *settings-old-style*) _why="old-style settings.json has no routing config (ANTHROPIC_BASE_URL / apiKeyHelper)" ;;
        *key-unreadable-headless) _why="key unreadable headless" ;;
        *) _why="$UP_ROUTED" ;;
      esac
      echo "[guards] upgrade verified: 9router ${UP_FROM:-unknown} -> ${UP_TO:-$VER} (patches, health; routed request not run: $_why)"
      unset _why
    else
      echo "[guards] upgrade verified: 9router ${UP_FROM:-unknown} -> ${UP_TO:-$VER} (patches, health, routed request)"
    fi
    exit 0
  fi

  echo "[guards] upgrade FAILED: $up_fail" >&2
  rollback_upgrade
fi

exit "$rc"
