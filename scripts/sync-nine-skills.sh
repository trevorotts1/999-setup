#!/bin/bash
# Keep `claude-nine` seeing every skill the regular `claude` CLI has.
#
# claude-nine runs with CLAUDE_CONFIG_DIR=~/.claude-nine, so it loads skills from
# ~/.claude-nine/skills — a different dir from ~/.claude/skills. Without this,
# any skill added to the regular CLI is invisible to claude-nine. The claude-nine
# launcher already calls ~/.local/bin/sync-nine-skills.sh on every launch; this
# file is that script, and the installer places it there:
#
#   scripts/sync-nine-skills.sh --install
#
# which copies this file to $HOME/.local/bin/sync-nine-skills.sh with mode 755
# and then runs the sync. KIE gap fix item (d-sync).
#
# Rules:
#   - Symlink in anything present in the source skills root but missing in the
#     destination skills root.
#   - NEVER overwrite a real directory in the destination. Those are claude-nine's
#     own tuned copies (orchestrate, swarm, box-update, look, and its diverged
#     purpose/spec-protocol/skill-warroom/skill-warfix). They win.
#   - Prune symlinks whose target was deleted, so no broken skills are loaded.
#
# Safe to run repeatedly. Never exits non-zero in a way that blocks a launch.
set -uo pipefail

SELF="${BASH_SOURCE[0]}"
while [ -L "$SELF" ]; do
  _target="$(readlink "$SELF")"
  case "$_target" in
    /*) SELF="$_target" ;;
    *) SELF="$(dirname "$SELF")/$_target" ;;
  esac
done
SELF_DIR="$(cd "$(dirname "$SELF")" && pwd -P)"
SELF_FILE="$SELF_DIR/$(basename "$SELF")"
unset _target

# Source is always the regular CLI's skills root; destination follows
# CLAUDE_CONFIG_DIR when it is set (that is where claude-nine loads from),
# else ~/.claude-nine.
SRC="$HOME/.claude/skills"
DST="${CLAUDE_CONFIG_DIR:-$HOME/.claude-nine}/skills"
QUIET=0
INSTALL=0
MIGRATE=0

say() { [ "$QUIET" -eq 1 ] || echo "$@"; }

# True when dotted version "$1" sorts below dotted version "$2".
# Numeric per segment, missing segments count as 0 (1.2 < 1.2.1).
version_behind() {
  awk -v a="$1" -v b="$2" 'BEGIN {
    na = split(a, A, "."); nb = split(b, B, ".")
    n = (na > nb ? na : nb)
    for (i = 1; i <= n; i++) {
      x = (i <= na ? A[i] + 0 : 0)
      y = (i <= nb ? B[i] + 0 : 0)
      if (x < y) exit 0
      if (x > y) exit 1
    }
    exit 1
  }'
}

while [ $# -gt 0 ]; do
  case "$1" in
    --quiet) QUIET=1; shift ;;
    --install) INSTALL=1; shift ;;
    --migrate) MIGRATE=1; shift ;;
    -h|--help)
      say "usage: sync-nine-skills.sh [--quiet] [--install] [--migrate]"
      say "  --quiet    no output (the launcher passes this)"
      say "  --install  also place this script at \$HOME/.local/bin/sync-nine-skills.sh (mode 755)"
      say "  --migrate  replace a stale REAL destination skill directory (older skill-version.txt)"
      say "             with a symlink to the source copy, after moving the old copy to a backup."
      say "             Without this flag stale copies are only warned about and left alone."
      exit 0
      ;;
    *) say "sync-nine-skills: ignoring unknown argument: $1"; shift ;;
  esac
done

if [ "$INSTALL" -eq 1 ]; then
  bin="$HOME/.local/bin"
  dest="$bin/sync-nine-skills.sh"
  tmp="$bin/.sync-nine-skills.sh.tmp.$$"
  mkdir -p "$bin" 2>/dev/null || true
  if cp "$SELF_FILE" "$tmp" 2>/dev/null && chmod 755 "$tmp" && mv -f "$tmp" "$dest"; then
    say "sync-nine-skills: installed $dest (mode 755)"
  else
    rm -f "$tmp" 2>/dev/null || true
    say "sync-nine-skills: could not install $dest"
    exit 1
  fi
fi

[ -d "$SRC" ] || { say "sync-nine-skills: no $SRC — nothing to do."; exit 0; }
mkdir -p "$DST" || exit 0
# CLAUDE_CONFIG_DIR pointing back at the regular CLI would mirror a root onto itself.
if [ -d "$DST" ] && [ "$(cd "$SRC" && pwd -P)" = "$(cd "$DST" && pwd -P)" ]; then
  say "sync-nine-skills: source and destination are the same directory — nothing to do."
  exit 0
fi

added=0
migrated=0
for path in "$SRC"/*/; do
  [ -d "$path" ] || continue
  name="$(basename "$path")"
  target="$DST/$name"

  # A real dir already there = claude-nine's own copy. Leave it alone unless
  # --migrate is asked for AND it is provably behind the source version.
  if [ -e "$target" ] && [ ! -L "$target" ]; then
    # A stale copy would otherwise stay invisible forever (this branch exits 0).
    if [ -f "$target/skill-version.txt" ] && [ -f "$path/skill-version.txt" ]; then
      dst_ver="$(tr -d ' \t\r\n' < "$target/skill-version.txt")"
      src_ver="$(tr -d ' \t\r\n' < "$path/skill-version.txt")"
      if [ -n "$dst_ver" ] && [ -n "$src_ver" ] && version_behind "$dst_ver" "$src_ver"; then
        if [ "$MIGRATE" -eq 1 ]; then
          backup_root="${XDG_CACHE_HOME:-$HOME/.cache}/sync-nine-skills/backups"
          stamp="$(date -u +%Y%m%dT%H%M%SZ)"
          backup="$backup_root/$name-$stamp"
          if mkdir -p "$backup_root" 2>/dev/null && mv "$target" "$backup" 2>/dev/null; then
            if ln -s "$SRC/$name" "$target" 2>/dev/null; then
              say "  > migrated skill: $name ($dst_ver -> $src_ver; old copy at $backup)"
              migrated=$((migrated + 1))
            else
              mv "$backup" "$target" 2>/dev/null || true
              say "  ! WARN: could not link $name after backup; old copy restored"
            fi
          else
            say "  ! WARN: could not back up $name; left unchanged"
          fi
        else
          say "  ! WARN: skill $name is behind: destination $dst_ver < source $src_ver (not overwritten; run --migrate to replace it with a backup)"
        fi
      fi
    elif [ "$MIGRATE" -eq 1 ]; then
      say "  . skip $name: no skill-version.txt on one side, cannot prove it is stale"
    fi
    continue
  fi
  # Correct symlink already there.
  if [ -L "$target" ] && [ "$(readlink "$target")" = "$SRC/$name" ]; then
    continue
  fi
  # Missing, or a stale/wrong symlink -> (re)link.
  [ -L "$target" ] && rm -f "$target"
  if ln -s "$SRC/$name" "$target" 2>/dev/null; then
    say "  + linked skill: $name"
    added=$((added + 1))
  fi
done

# Drop symlinks pointing at skills that no longer exist.
pruned=0
for target in "$DST"/*; do
  [ -L "$target" ] || continue
  if [ ! -e "$target" ]; then
    rm -f "$target" && { say "  - pruned dead link: $(basename "$target")"; pruned=$((pruned + 1)); }
  fi
done

if [ "$added" -gt 0 ] || [ "$pruned" -gt 0 ] || [ "$migrated" -gt 0 ]; then
  say "sync-nine-skills: +$added linked, ~$migrated migrated, -$pruned pruned ($(ls "$DST" | wc -l | tr -d ' ') total)."
else
  say "sync-nine-skills: already in sync ($(ls "$DST" | wc -l | tr -d ' ') skills)."
fi
exit 0
