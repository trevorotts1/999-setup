#!/usr/bin/env bash
# auto-update-mac.sh - non-interactive, idempotent "update if behind" entry point
# for the 999-setup checkout on a macOS box. Called by the scheduled auto-update run.
#
#   bash scripts/auto-update-mac.sh [--checkout DIR] [--check] [--lock-wait SECONDS]
#
# What it does, in order:
#   1. Refuses on anything but macOS (uname -s != Darwin): exit 64, nothing touched.
#   2. Finds the 999 checkout (--checkout, $NINE_999_CHECKOUT, ~/999-setup,
#      ~/Documents/999-setup) and reads its installed version (VERSION file, for
#      the result line only).
#   3. Takes the shared box update lease (onboarding's scripts/box-update-lock.sh, lease file
#      /tmp/openclaw-update.lock or $OPENCLAW_UPDATE_LEASE). When the auto-update run that
#      launched this script owns the lease, this script rides it (a child never re-acquires and
#      never releases it). A live foreign owner is polled every 30 s up to --lock-wait
#      (default 1800 s), then exit 75 DEFERRED with nothing changed.
#   4. Reads the latest commit: git fetch origin main, then rev-parse origin/main
#      (and its VERSION, for the result line). BEHIND is decided on COMMITS, not on
#      VERSION: VERSION has not moved while commits have, so comparing versions said
#      CURRENT on a checkout many commits old (I-40).
#   5. HEAD == origin/main, or origin/main is already an ancestor of HEAD (local
#      commits on top, or a previous run's merge commit) -> result=CURRENT, exit 0,
#      checkout and skills not written. HEAD behind -> fast-forward. A DIVERGED
#      checkout (local commits + new upstream commits) is merged with origin/main,
#      preserving every local commit — never reset --hard and never discarded; a
#      merge with conflicts is aborted and reported rc 68 with nothing changed.
#      Then run setup-macos.sh --skills-only (the existing skills-only refresh path,
#      with no other flag). That path never changes 9Router settings, tokens,
#      models, providers or the claude-nine launcher. If it fails, the checkout is
#      put back to the commit it was on (local commits kept), so the next run still
#      retries. Both ways then clean up after old Drama Studio installs
#      (clean_drama_studio below).
#   6. Last stdout line is always one machine-readable result line:
#        AUTO-UPDATE-999 result=<CURRENT|UPDATED|BEHIND|DEFERRED|REFUSED|FAILED> before=v<x.y.z> after=v<x.y.z> latest=v<x.y.z> rc=<n> reason=<text>
#      The v-prefixed versions are what the beacon's versions["999"] before/after carry.
#      --check prints BEHIND or CURRENT and writes nothing (no fetch merge, no lock).
#
# Exit codes: 0 CURRENT/UPDATED/(--check) | 64 not macOS | 65 no checkout |
#   66 a VERSION unreadable | 67 fetch failed | 68 fast-forward refused |
#   69 skills-only refresh failed | 70 lock helper missing or lease filesystem error |
#   75 lock busy past the wait (DEFERRED) | 2 bad usage.
#
# Test hooks (never needed on a real box): AUTO_UPDATE_UNAME overrides `uname -s`;
# AUTO_UPDATE_LOCK_HELPER overrides the helper path; AUTO_UPDATE_LOCK_POLL overrides the 30 s
# poll; AUTO_UPDATE_ORIGIN_REF overrides origin/main.
set -uo pipefail

CHECKOUT="${NINE_999_CHECKOUT:-}"
CHECK=0
LOCK_WAIT="${AUTO_UPDATE_LOCK_WAIT:-1800}"
LEASE="${OPENCLAW_UPDATE_LEASE:-/tmp/openclaw-update.lock}"
LOCK_HELPER="${AUTO_UPDATE_LOCK_HELPER:-${OPENCLAW_ROOT:-$HOME/.openclaw}/scripts/box-update-lock.sh}"
LOCK_POLL="${AUTO_UPDATE_LOCK_POLL:-30}"
ORIGIN_REF="${AUTO_UPDATE_ORIGIN_REF:-origin/main}"

BEFORE="-"; AFTER="-"; LATEST="-"
HAVE_LOCK=0

result() { # result <RESULT> <rc> <reason>
  printf 'AUTO-UPDATE-999 result=%s before=%s after=%s latest=%s rc=%s reason=%s\n' "$1" "$BEFORE" "$AFTER" "$LATEST" "$2" "$3"
  exit "$2"
}
release_lock() {
  # Only this process's own lease is removed; a lease inherited from the launching run is left to it.
  if [ "$HAVE_LOCK" = 1 ]; then box_update_lock_release; HAVE_LOCK=0; fi
}
trap release_lock EXIT

while [ $# -gt 0 ]; do
  case "$1" in
    --checkout) [ $# -ge 2 ] || result FAILED 2 "--checkout needs a directory"; CHECKOUT="$2"; shift ;;
    --check) CHECK=1 ;;
    --lock-wait) [ $# -ge 2 ] || result FAILED 2 "--lock-wait needs seconds"; LOCK_WAIT="$2"; shift ;;
    -h|--help) sed -n '2,37p' "$0"; exit 0 ;;
    *) result FAILED 2 "unknown argument: $1 (options: --checkout DIR | --check | --lock-wait SECONDS)" ;;
  esac
  shift
done
case "$LOCK_WAIT" in ''|*[!0-9]*) result FAILED 2 "--lock-wait must be whole seconds, got: $LOCK_WAIT" ;; esac

# 1. macOS only. Nothing else runs first.
OS="${AUTO_UPDATE_UNAME:-$(uname -s)}"
[ "$OS" = "Darwin" ] || result REFUSED 64 "999-setup updates only on macOS (uname -s = $OS); nothing was touched"

# 2. Locate the checkout.
if [ -z "$CHECKOUT" ]; then
  for c in "$HOME/999-setup" "$HOME/Documents/999-setup"; do
    [ -f "$c/VERSION" ] && [ -e "$c/.git" ] && { CHECKOUT="$c"; break; }
  done
fi
[ -n "$CHECKOUT" ] && [ -f "$CHECKOUT/VERSION" ] && git -C "$CHECKOUT" rev-parse --git-dir >/dev/null 2>&1 \
  || result FAILED 65 "no 999-setup git checkout with a VERSION file found (looked at --checkout, NINE_999_CHECKOUT, ~/999-setup, ~/Documents/999-setup)"
CHECKOUT="$(cd "$CHECKOUT" && pwd -P)"

# version helper: "1.39.0" -> validated (result-line shape only; BEHIND is decided on commits).
valid_ver() { printf '%s' "$1" | /usr/bin/awk '/^[0-9]+(\.[0-9]+){1,3}$/ {ok=1} END {exit ok?0:1}'; }
read_ver() { tr -d ' \t\r\n' < "$1" 2>/dev/null; }

BEFORE="$(read_ver "$CHECKOUT/VERSION")"
valid_ver "$BEFORE" || result FAILED 66 "installed VERSION is unreadable or not a version number (found: ${BEFORE:-empty})"
BEFORE="v$BEFORE"

take_lock() { # rc 0 held, 1 busy past the wait, 2 helper missing, 3 filesystem error
  [ -f "$LOCK_HELPER" ] || return 2
  # shellcheck disable=SC1090
  . "$LOCK_HELPER" || return 2
  local waited=0 rc run_id="${BFX_LOCK_RUN_ID:-auto-update-999-$(date -u +%Y%m%dT%H%M%SZ)-$$}"
  while :; do
    box_update_lock_acquire "$LEASE" "$run_id" "999-update" "$CHECKOUT" >&2; rc=$?
    case "$rc" in
      0) HAVE_LOCK=1; return 0 ;;
      3) [ "$waited" -lt "$LOCK_WAIT" ] || return 1
         sleep "$LOCK_POLL"; waited=$((waited + LOCK_POLL)) ;;
      *) return 3 ;;
    esac
  done
}

# --check is strictly read-only: no lock, no merge. It still reads origin through a temporary fetch.
if [ "$CHECK" = 0 ]; then
  take_lock; LRC=$?
  case "$LRC" in
    0) ;;
    1) result DEFERRED 75 "the box update lease ($LEASE) stayed busy for ${LOCK_WAIT}s; nothing changed, try again at the next scheduled run" ;;
    2) result FAILED 70 "shared lock helper missing at $LOCK_HELPER (delivered by the onboarding update); refusing to update without the lock" ;;
    *) result FAILED 70 "could not take the box update lease at $LEASE (filesystem error)" ;;
  esac
fi

# 4. Latest commit and version on GitHub main.
git -C "$CHECKOUT" fetch --quiet origin main </dev/null >/dev/null 2>&1 \
  || result FAILED 67 "could not fetch origin main for the 999 checkout at $CHECKOUT"
HEAD_COMMIT="$(git -C "$CHECKOUT" rev-parse HEAD 2>/dev/null)"
LATEST_COMMIT="$(git -C "$CHECKOUT" rev-parse --verify --quiet "$ORIGIN_REF^{commit}" 2>/dev/null)"
[ -n "$HEAD_COMMIT" ] && [ -n "$LATEST_COMMIT" ] \
  || result FAILED 67 "could not resolve $ORIGIN_REF or HEAD for the 999 checkout at $CHECKOUT"
RAW_LATEST="$(git -C "$CHECKOUT" show "$ORIGIN_REF:VERSION" 2>/dev/null | tr -d ' \t\r\n')"
valid_ver "$RAW_LATEST" || result FAILED 66 "latest VERSION on $ORIGIN_REF is unreadable (found: ${RAW_LATEST:-empty})"
LATEST="v$RAW_LATEST"

# Old Drama Studio installs (R-POP-4, R-POP-6). The skills-only refresh copies files and never deletes
# one, so what the bundle stopped shipping stays on the box until it is removed here: the monitors/
# folder, the watchers it started, their temp files, and the old timers.
#   - It runs on every update, CURRENT included: the run that first delivers this function is still the
#     old copy of this script. A second run finds nothing and changes nothing.
#   - Everything is matched by a path under this HOME, so a scratch HOME never reaches the real account.
#   - Kept: the order bridge (com.blackceo.drama-studio-bridge, it carries the orders), orders, keys, runs.
DS_DID=0; DS_BAD=0; DS_NOTE=""
ds_try() { # ds_try <what> <command...>
  local what="$1"; shift
  if "$@" >/dev/null 2>&1; then DS_DID=1; else DS_BAD=1; what="FAILED: $what"; fi
  printf '[drama-studio clean-up] %s\n' "$what" >&2
}
clean_drama_studio() {
  local dirs=() d f procs pid args gui label plist job cron kept="" line
  for d in "$HOME"/.[!.]*/skills/drama-studio; do   # .claude, .claude-nine, .codex, .agents, any other profile
    [ -d "$d" ] || continue
    dirs+=("$d" "$(cd -P "$d" && pwd -P)")
    [ ! -e "$d/monitors" ] || ds_try "removed $d/monitors" rm -rf "$d/monitors"
  done

  # The watcher program itself, "<python> <installed copy>/studio_check.py --watch ...": never a shell,
  # an editor or a chat whose command line only mentions it.
  procs="$(ps -xwwo pid=,args= 2>/dev/null)" || DS_BAD=1
  while read -r pid args; do
    case "${args%% *}" in *[Pp]ython*) ;; *) continue ;; esac
    for d in ${dirs[@]+"${dirs[@]}"}; do
      case "${args#* }" in "$d/studio_check.py --watch"*) ds_try "stopped watcher $pid" kill "$pid"; break ;; esac
    done
  done <<< "$procs"
  for f in "$HOME"/.drama-studio/state.json.tmp.*; do
    [ ! -e "$f" ] || ds_try "removed $f" rm -f "$f"
  done

  gui="gui/$(id -u)"
  for label in com.blackceo.drama-studio.heartbeat com.blackceo.drama-studio.option3 com.blackceo.drama-studio.option3.claude; do
    plist="$HOME/Library/LaunchAgents/$label.plist"
    job="$(launchctl print "$gui/$label" 2>/dev/null)"
    case "$job" in *"path = $plist"*) ;; *) job="" ;; esac   # not loaded, or not loaded from this HOME
    [ -n "$job" ] || [ -e "$plist" ] || continue
    # Unloading stops a job that is running, and an Option 3 job may be in the middle of a client's run.
    case "$job" in *$'\tpid = '*)
      DS_BAD=1; printf '[drama-studio clean-up] %s is running now; left for the next update\n' "$label" >&2; continue ;;
    esac
    if [ -n "$job" ]; then
      launchctl bootout "$gui/$label" >/dev/null 2>&1
      if launchctl print "$gui/$label" >/dev/null 2>&1; then
        DS_BAD=1; printf '[drama-studio clean-up] FAILED: %s is still loaded\n' "$label" >&2; continue
      fi
    fi
    ds_try "unloaded $label and removed its file" rm -f "$plist"
  done

  cron="$(crontab -l 2>/dev/null)"
  while IFS= read -r line; do
    for d in ${dirs[@]+"${dirs[@]}"}; do
      case "$line" in "#"*) ;; *"$d/studio_check.py"*|*"$d/heartbeat.py"*|*"$d/option3_runner.py"*) continue 2 ;; esac
    done
    kept="$kept$line"$'\n'
  done <<< "$cron"
  [ "$kept" = "$cron"$'\n' ] || ds_try "removed the old crontab lines" crontab - <<< "${kept%$'\n'}"

  [ "$DS_DID" = 0 ] || DS_NOTE="; old Drama Studio watcher and timers cleaned up"
  [ "$DS_BAD" = 0 ] || DS_NOTE="$DS_NOTE; Drama Studio clean-up not finished, the next update tries again"
}

# 5. Compare COMMITS, never versions: VERSION can stand still across many commits
# (I-40), so a version compare answers CURRENT on a checkout that is commits behind.
# Order matters: equal -> CURRENT; origin/main already contained in HEAD (local
# commits on top or a previous merge commit) -> CURRENT; otherwise behind/diverged.
if [ "$HEAD_COMMIT" = "$LATEST_COMMIT" ]; then
  AFTER="$BEFORE"
  [ "$CHECK" = 1 ] || clean_drama_studio
  result CURRENT 0 "installed HEAD ${HEAD_COMMIT:0:7} equals latest $LATEST ($LATEST_COMMIT); nothing changed$DS_NOTE"
fi
if git -C "$CHECKOUT" merge-base --is-ancestor "$LATEST_COMMIT" HEAD 2>/dev/null; then
  AFTER="$BEFORE"
  [ "$CHECK" = 1 ] || clean_drama_studio
  result CURRENT 0 "installed HEAD ${HEAD_COMMIT:0:7} already contains latest $LATEST ($LATEST_COMMIT); local commits kept, nothing changed$DS_NOTE"
fi
if [ "$CHECK" = 1 ]; then
  result BEHIND 0 "installed $BEFORE is behind latest $LATEST; --check changed nothing"
fi

OLD_HEAD="$(git -C "$CHECKOUT" rev-parse HEAD)"
HOW="fast-forwarded to $ORIGIN_REF"
if ! git -C "$CHECKOUT" merge --ff-only --quiet "$ORIGIN_REF" </dev/null >/dev/null 2>&1; then
  # Not fast-forwardable. If HEAD is an ancestor of origin/main the refusal is
  # local working-tree state (same rc 68 as before). Otherwise the checkout is
  # diverged: merge origin/main in, preserving every local commit — never reset.
  if git -C "$CHECKOUT" merge-base --is-ancestor "$HEAD_COMMIT" "$LATEST_COMMIT" 2>/dev/null; then
    result FAILED 68 "could not fast-forward the checkout to $ORIGIN_REF (local changes); nothing was changed"
  fi
  if git -C "$CHECKOUT" -c user.name="999 auto-update" -c user.email="999-auto-update@localhost" \
       merge --no-edit --quiet "$ORIGIN_REF" </dev/null >/dev/null 2>&1; then
    HOW="merged $ORIGIN_REF into the diverged checkout, local commits kept"
  else
    git -C "$CHECKOUT" merge --abort </dev/null >/dev/null 2>&1 || true
    result FAILED 68 "could not merge $ORIGIN_REF into the diverged checkout (conflicts); merge aborted, local commits kept, nothing was changed"
  fi
fi

SETUP="$CHECKOUT/.claude/skills/nine-router-setup/scripts/setup-macos.sh"
if [ ! -f "$SETUP" ]; then
  git -C "$CHECKOUT" reset --keep "$OLD_HEAD" >/dev/null 2>&1
  result FAILED 69 "setup-macos.sh missing in the updated checkout; checkout put back to $BEFORE"
fi
# The existing skills-only refresh path, and nothing else: no other flag.
bash "$SETUP" --skills-only </dev/null; SRC=$?
if [ "$SRC" -ne 0 ]; then
  git -C "$CHECKOUT" reset --keep "$OLD_HEAD" >/dev/null 2>&1
  AFTER="v$(read_ver "$CHECKOUT/VERSION")"
  result FAILED 69 "setup-macos.sh --skills-only exited $SRC; checkout put back to $BEFORE so the next run retries"
fi

clean_drama_studio
AFTER="v$(read_ver "$CHECKOUT/VERSION")"
result UPDATED 0 "updated $BEFORE -> $AFTER by the skills-only refresh ($HOW); 9Router settings, tokens, models and launcher untouched$DS_NOTE"
