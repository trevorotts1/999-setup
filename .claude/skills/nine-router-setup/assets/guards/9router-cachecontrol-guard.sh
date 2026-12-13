#!/bin/bash
# 9router-cachecontrol-guard.sh — keeps the cache_control passthrough fix applied.
#
# THE BUG (found and measured 2026-08-31): Claude Code marks its cacheable prompt
# prefix with `cache_control:{type:"ephemeral"}` blocks. 9Router's CLAUDE->OPENAI
# translator strips every one of them before the request reaches the provider.
# Proven with 9Router's own translator logs:
#     1_req_client.json  cache_control x3   (what Claude Code sent)
#     2_req_source.json  cache_control x3
#     3_req_openai.json  cache_control x0   <-- stripped here
#     4_req_target.json  cache_control x0   (what the provider received)
#
# 9Router already has the switch. The stripper reads a PER-PROVIDER quirk:
#     }(v,{preserveCacheControl:!!n.xq[q]?.quirks?.preserveCacheControl})
# and `quirks:{preserveCacheControl:!0}` is set ONLY on Alibaba's own direct
# endpoints (dashscope / bailian / token-plan). Every node of type
# `openai-compatible` — which is how OpenRouter, DeepSeek, Ollama Cloud and
# everything else is reached — has no such quirk, so the flag is false and the
# markers are discarded.
#
# WHO THIS COSTS: providers that require an explicit breakpoint and therefore
# cache NOTHING without it — Alibaba Qwen, Google Gemini, Anthropic (all via
# OpenRouter). Cache miss is ~31x the price of a cache hit on DeepSeek-class
# pricing, so this is a straight multiple on the bill for those providers.
# Providers that cache automatically (DeepSeek, Z.AI/GLM, Grok, Moonshot) are
# unaffected either way — they ignore the field.
#
# THE FIX: force the flag on. Verified safe by direct probe 2026-08-31 —
# api.deepseek.com returned HTTP 200 and ollama.com/v1 returned HTTP 200 with a
# cache_control block present in message content, i.e. both ignore the extra
# field harmlessly. OpenRouter documents it as the supported way to set a
# breakpoint.
#
# The site is located BY CONTENT with a shape-tolerant regex, never by chunk
# number — the 0.5.40->0.5.45 update renumbered chunks and silently broke an
# earlier guard that hardcoded one.
#
# Exit codes: 0 = patch present (already, or re-applied). 1 = could not apply.
set -uo pipefail

QUIET=""; ROOT_ARG=""
for a in "$@"; do case "$a" in --quiet) QUIET="--quiet" ;; -*) ;; *) ROOT_ARG="$a" ;; esac; done
say() { [ "$QUIET" = "--quiet" ] || echo "$@" >&2; }

NPM_BIN=""
for p in /opt/homebrew/bin/npm /usr/local/bin/npm /usr/bin/npm; do
  if [ -x "$p" ]; then NPM_BIN="$p"; break; fi
done
if [ -z "$NPM_BIN" ]; then NPM_BIN="$(command -v npm 2>/dev/null || true)"; fi
NPM_ROOT=""
if [ -n "$NPM_BIN" ]; then NPM_ROOT="$("$NPM_BIN" root -g 2>/dev/null || true)"; fi

SEARCH_DIRS="$HOME/.npm-global/lib/node_modules/9router /opt/homebrew/lib/node_modules/9router /usr/local/lib/node_modules/9router /usr/lib/node_modules/9router $HOME/.local/share/999/npm/lib/node_modules/9router"
[ -n "$NPM_ROOT" ] && SEARCH_DIRS="$SEARCH_DIRS $NPM_ROOT/9router"
# A 9Router package dir given on the command line (install-9router-guards.sh passes it) is THE install: the fixed
# prefixes above are never consulted, so a scratch copy can not patch another install and one under any prefix is found.
if [ -n "$ROOT_ARG" ]; then SEARCH_DIRS="$ROOT_ARG"; CANDS=("$ROOT_ARG"); else CANDS=($SEARCH_DIRS); fi   # array: a path with spaces stays one word

CHUNK_DIR=""
for d in "${CANDS[@]}"; do
  if [ -d "$d/app/.next-cli-build/server/chunks" ]; then
    CHUNK_DIR="$d/app/.next-cli-build/server/chunks"; break
  fi
done

if [ -z "$CHUNK_DIR" ]; then
  say "9router-cachecontrol-guard: no 9router install found in: $SEARCH_DIRS"
  exit 1
fi

PY_OUT="$(CHUNK_DIR="$CHUNK_DIR" python3 - <<'PY'
import glob, os, pathlib, re, shutil, sys, time

chunk_dir = os.environ["CHUNK_DIR"]
# N8 round 2: a sibling backup copy is opt-in (NINE_BACKUP_ORIG=1), same gate
# as fix-9router-catalog/ensure-reasoning. The pristine text in memory is the
# rollback source either way; nothing is printed claiming a backup that was
# not taken.
BACKUP = os.environ.get("NINE_BACKUP_ORIG") == "1"
def _bk_msg(bak):
    return "backup: " + os.path.basename(bak) if BACKUP else "no backup taken"
# Shape-tolerant: minified identifiers (n, xq, q) may be renamed by any rebuild.
# Up to 0.5.112 the flag is the bare per-provider quirk; from 0.5.116 upstream also gates it on the target format
# (`<target>===<enum>.OPENAI&&<quirk>`). Both shapes are forced on; the newer one keeps its OPENAI-target gate so the
# guard never widens what upstream decided (the gate expression is captured and re-emitted after the forced flag).
CALLSITE = re.compile(r'preserveCacheControl:(?:(?P<gate>\w+===\w+\.\w+\.OPENAI)&&)?!!\w+\.\w+\[\w+\]\?\.quirks\?\.preserveCacheControl')
PATCHED  = 'preserveCacheControl:!0/*cc-guard*/'

already = 0
patched = 0
for f in sorted(glob.glob(os.path.join(chunk_dir, "*.js"))):
    p = pathlib.Path(f)
    try:
        s = p.read_text(errors="replace")
    except Exception:
        continue
    if PATCHED in s:
        already += 1
        continue
    if not CALLSITE.search(s):
        continue
    bak = f + ".bak-cachecontrol-" + time.strftime("%Y%m%d-%H%M%S")
    if BACKUP: shutil.copy2(f, bak)
    new = CALLSITE.sub(lambda m: PATCHED + ("&&" + m.group("gate") if m.group("gate") else ""), s, count=1)
    if new == s:
        print("FAIL substitution produced no change in " + p.name)
        sys.exit(1)
    p.write_text(new)
    # verify on disk
    if PATCHED not in p.read_text(errors="replace"):
        p.write_text(s)
        print("FAIL verify failed, restored " + p.name)
        sys.exit(1)
    patched += 1
    print("PATCHED " + p.name + " (" + _bk_msg(bak) + ")")

if patched:
    sys.exit(0)
if already:
    print("ALREADY %d chunk(s) already carry the fix" % already)
    sys.exit(0)
print("FAIL call site not found — 9router internals may have changed")
sys.exit(1)
PY
)"
RC=$?
say "$PY_OUT"
exit $RC
