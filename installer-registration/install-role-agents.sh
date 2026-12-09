#!/usr/bin/env bash
# install-role-agents.sh — install the short-tool-list role agents (DEC8 R13).
#
# Trevor, December 6 about 7:20 PM: "turn on the stuff we wer talking about"
# (control/ORDER-SHORT-TOOLS-20261206.md). Fable's cache rule: about 115,000 of
# every turn's ~125,000 tokens are tool definitions, so a role agent carries only
# the tools its role needs. The four files are lost in the Dec 7 wipe; this
# installs them from installer-registration/role-agents/.
#
# Targets: every config root this machine has, <root>/agents/<name>.md for
#   ~/.claude (plain claude) and ~/.claude-nine (claude-nine), or the single
#   root CLAUDE_CONFIG_DIR names. Windows reads the single default root
#   %USERPROFILE%\.claude, so the same two candidates cover both platforms when
#   run under Git Bash.
#
# Rules:
#   - A destination that is a foreign SYMLINK is never written through; it is
#     reported BLOCKED. A real file is only replaced when it is byte-identical
#     in meaning (this tool's own earlier install) or carries no `name:` line;
#     a hand-edited agent file is reported KEPT, never overwritten.
#   - Every write is temp+rename, so a file is always complete (old or new).
#   - A second run is a no-op.
#
# Usage: install-role-agents.sh [--check] [--root DIR]...
#   --check      read-only: print what WOULD be installed/changed, write nothing
#   --root DIR   install into DIR/agents (repeatable); default every root above
# Exit: 0 delivered, 1 write error, 2 usage, 3 blocked (nothing written for that
# file), 4 kept (a hand-edited file was left alone).
set -uo pipefail

CHECK=0
ROOTS=()
ROLE_DIR="$(cd "$(dirname "$0")" && pwd)/role-agents"

while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK=1; shift ;;
    --root) ROOTS+=("${2:-}"); shift 2 ;;
    --root=*) ROOTS+=("${1#*=}"); shift ;;
    -h|--help) sed -n '2,32p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "install-role-agents: unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [ "${#ROOTS[@]}" -eq 0 ]; then
  if [ -n "${CLAUDE_CONFIG_DIR:-}" ]; then
    ROOTS=("$CLAUDE_CONFIG_DIR")
  else
    [ -d "$HOME/.claude" ] && ROOTS+=("$HOME/.claude")
    [ -d "$HOME/.claude-nine" ] && ROOTS+=("$HOME/.claude-nine")
    [ "${#ROOTS[@]}" -eq 0 ] && ROOTS=("$HOME/.claude")
  fi
fi

[ -d "$ROLE_DIR" ] || { echo "install-role-agents: no role-agents source at $ROLE_DIR" >&2; exit 2; }

delivered=0 blocked=0 kept=0 errors=0
for root in "${ROOTS[@]}"; do
  dst_dir="$root/agents"
  [ "$CHECK" = 1 ] || mkdir -p "$dst_dir" || { echo "BLOCKED $dst_dir (cannot create)"; errors=$((errors+1)); continue; }
  for src in "$ROLE_DIR"/*.md; do
    [ -f "$src" ] || continue
    name="$(basename "$src")"
    dst="$dst_dir/$name"
    if [ -L "$dst" ]; then
      echo "BLOCKED $dst (a foreign symlink; never written through)"
      blocked=$((blocked+1)); continue
    fi
    if [ -f "$dst" ]; then
      if cmp -s "$src" "$dst"; then
        echo "OK $dst (identical)"
        continue
      fi
      # A real file that differs from the shipped bytes is the owner's: the
      # same preservation rule the bundled-skill installer uses. Never replaced.
      echo "KEPT $dst (differs from the shipped copy; left untouched)"
      kept=$((kept+1)); continue
    fi
    if [ "$CHECK" = 1 ]; then
      echo "WOULD INSTALL $dst"
      continue
    fi
    tmp="$dst_dir/.$name.tmp.$$"
    if cp "$src" "$tmp" && chmod 644 "$tmp" && mv -f "$tmp" "$dst"; then
      echo "INSTALLED $dst"
      delivered=$((delivered+1))
    else
      rm -f "$tmp" 2>/dev/null || true
      echo "BLOCKED $dst (write failed)"
      errors=$((errors+1))
    fi
  done
done

[ "$CHECK" = 1 ] && { echo "ROLE-AGENTS: CHECK only, nothing written"; exit 0; }
echo "ROLE-AGENTS: delivered=$delivered kept=$kept blocked=$blocked errors=$errors roots=${#ROOTS[@]}"
rc=0
[ "$errors" -gt 0 ] && rc=1
[ "$rc" -eq 0 ] && [ "$blocked" -gt 0 ] && rc=3
[ "$rc" -eq 0 ] && [ "$kept" -gt 0 ] && rc=4
exit "$rc"
