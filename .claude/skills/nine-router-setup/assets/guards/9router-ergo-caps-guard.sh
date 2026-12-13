#!/bin/bash
# 9router-ergo-caps-guard.sh (ROW Q3, 2026-12-09)
# Trevor's order: "Ergo in 9Router with reasoning on and the right context window".
#
# Defect (measured on 9Router 0.5.128, operator Mac, 2026-12-09):
#   GET http://127.0.0.1:20128/v1/models returned, for BOTH Ergo entries,
#     capabilities.reasoning:false, capabilities.contextWindow:200000, maxOutput:64000
#       ollama/ergo:cloud          (provider "ollama", Ollama Cloud)
#       openrouter/amazon/ergo-1.0 (provider "openrouter")
#   Why: /v1/models builds each custom-model row's capabilities from
#   getCapabilitiesForModel(provider, id) — a hardcoded MODEL_CAPABILITIES table in
#   chunk 24.js — and never from the custom-model kv row. No chunk mentions "ergo" at
#   all (count 0 across app/.next-cli-build/server/chunks/*.js), so both Ergo ids fall
#   through to the unknown-model default {reasoning:!1, contextWindow:2e5, maxOutput:64e3}.
#   The catalog (model-catalog.json) already says 1,048,576 for both upstreams
#   (ollama-cloud:ergo, and Amazon Bedrock / OpenRouter ergo-1.0 = 1048576, maxOutput 131072).
#   Trevor's OpenClaw config sets num_ctx 1048576 for ollama/ergo:cloud; 9Router served 200000.
#
# Fix: add the two Ergo entries to the MODEL_CAPABILITIES table `k` in chunk 24.js with
#   reasoning:!0, thinkingFormat:"openai" (Ergo's native envelope; mirrors the "openai"
#   thinkingFormat the bundle already uses for other Amazon/OpenRouter reasoning models),
#   contextWindow:1048576, maxOutput:131072 — the values the catalog carries and OpenClaw expects.
#   Content-anchored (a chunk-number anchor breaks on every 9Router release; see
#   9router-glm53-thinking-guard.sh v4+). Insert only; no existing entry is rewritten.
#   Idempotent: a second run reports "already applied" and writes nothing.
#
# Usage: 9router-ergo-caps-guard.sh [--check] [--quiet] [9router_root]
#   exit 0 applied/already · 2 tooling · 3 anchor not found / ambiguous (never a silent success) · 4 node --check failed
set -uo pipefail
CHECK=0; QUIET=0; ROOT=""
for a in "$@"; do case "$a" in --check) CHECK=1 ;; --quiet) QUIET=1 ;; *) ROOT="$a" ;; esac; done
# Resolve the 9Router install: npm root -g, then the running process, then known prefixes
# (Homebrew /opt/homebrew, /usr/local, ~/.npm-global). NINE_KNOWN_PREFIXES overrides the list (tests).
_resolve_9router_root() {
  local d npmbin
  for npmbin in /opt/homebrew/bin/npm /usr/local/bin/npm "$(command -v npm 2>/dev/null)"; do
    [ -x "$npmbin" ] || continue
    d="$("$npmbin" root -g 2>/dev/null)/9router"; [ -f "$d/package.json" ] && { echo "$d"; return; }
  done
  d="$(ps -axo command= 2>/dev/null | grep -o '/[^ ]*/node_modules/9router/' | head -1)"; d="${d%/}"
  [ -n "$d" ] && [ -f "$d/package.json" ] && { echo "$d"; return; }
  for d in ${NINE_KNOWN_PREFIXES:-/opt/homebrew/lib/node_modules /usr/local/lib/node_modules "$HOME/.npm-global/lib/node_modules" "$HOME/.local/share/999/npm/lib/node_modules"}; do
    [ -f "$d/9router/package.json" ] && { echo "$d/9router"; return; }
  done
  echo "$HOME/.npm-global/lib/node_modules/9router"
}
ROOT="${ROOT:-$(_resolve_9router_root)}"
CHUNKS="$ROOT/app/.next-cli-build/server/chunks"
[ -d "$CHUNKS" ] || { echo "FAIL: 9router chunks dir not found at $CHUNKS"; exit 2; }
NODE=""; for c in /opt/homebrew/bin/node /usr/local/bin/node "$(command -v node 2>/dev/null || true)"; do [ -n "$c" ] && [ -x "$c" ] && { NODE="$c"; break; }; done
[ -n "$NODE" ] || { echo "FAIL: no node binary resolvable"; exit 2; }
PY=""; for c in /opt/homebrew/bin/python3 /usr/bin/python3 "$(command -v python3 2>/dev/null || true)"; do [ -n "$c" ] && [ -x "$c" ] && { PY="$c"; break; }; done
[ -n "$PY" ] || { echo "FAIL: no python3 binary resolvable"; exit 2; }
"$PY" - "$CHUNKS" "$NODE" "$CHECK" "$QUIET" "$(date +%Y%m%d-%H%M%S)" <<'PY'
import os, glob, re, shutil, subprocess, sys
chunks, node, check, quiet, stamp = sys.argv[1], sys.argv[2], sys.argv[3] == "1", sys.argv[4] == "1", sys.argv[5]
say = (lambda *a: None) if quiet else print

# The two ids Trevor ordered, as 9Router serves them (providerAlias/id).
ERGO = {
    "ergo:cloud":                  "ollama",        # Ollama Cloud, served as ollama/ergo:cloud
    "amazon/ergo-1.0":             "openrouter",    # OpenRouter, served as openrouter/amazon/ergo-1.0
}
CAPS = 'reasoning:!0,thinkingFormat:"openai",contextWindow:1048576,maxOutput:131072'
MARK = "/*ergo-caps-v1*/"   # proof marker the installer greps for

# The MODEL_CAPABILITIES table `k` is a bare object literal in the bundle:
#   let k={"sensenova-6.8-flash-lite":{...}, ... };
# Different builds may rename the binding, so anchor on its first known key instead of the name `k`.
TABLE_ANCHOR = re.compile(r'\{"sensenova-6\.8-flash-lite":\{')

def entry(pid):
    return f'"{pid}":{{{CAPS}}}{MARK}'

def already(t):
    # Applied when BOTH ids carry our marker entry (an upstream entry without the marker is not ours).
    return all(entry(pid) in t for pid in ERGO)

def patch(t):
    """Insert the two entries at the FRONT of the capabilities table. Returns (new_text, n_inserted)."""
    m = TABLE_ANCHOR.search(t)
    if not m:
        return t, 0
    ins = entry("ergo:cloud") + "," + entry("amazon/ergo-1.0") + ","
    i = m.start() + 1  # just after the opening brace
    return t[:i] + ins + t[i:], 2

targets, applied, wrote = [], [], []
for f in sorted(glob.glob(os.path.join(chunks, "*.js"))):
    t = open(f, encoding="utf-8", errors="surrogateescape").read()
    if already(t):
        applied.append(f); continue
    if not TABLE_ANCHOR.search(t):
        continue
    targets.append(f)

if not targets and not applied:
    print("FAIL: capabilities table anchor not found in any chunk (catalog shape changed?)", file=sys.stderr)
    sys.exit(3)

if check:
    if targets:
        print(f"WOULD PATCH: {', '.join(os.path.basename(f) for f in targets)} (Ergo caps missing)")
        sys.exit(3)
    say(f"already applied: {', '.join(os.path.basename(f) for f in applied)}")
    sys.exit(0)

for f in targets:
    t = open(f, encoding="utf-8", errors="surrogateescape").read()
    nt, n = patch(t)
    if n == 0:
        print(f"FAIL: anchor vanished between read and patch in {os.path.basename(f)}", file=sys.stderr); sys.exit(3)
    BACKUP = os.environ.get("NINE_BACKUP_ORIG") == "1"  # N8 round 2: opt-in sibling copies
    if BACKUP and not os.path.exists(f + ".pre-ergocaps-" + stamp):
        shutil.copyfile(f, f + ".pre-ergocaps-" + stamp)   # one pristine copy beside the file
    tmp = f + ".tmp-" + stamp
    open(tmp, "w", encoding="utf-8", errors="surrogateescape").write(nt)
    os.replace(tmp, f)
    # node --check: a bundle that does not parse must never read as success
    rc = subprocess.run([node, "--check", f], capture_output=True).returncode
    if rc != 0:
        open(f, "w", encoding="utf-8", errors="surrogateescape").write(t)  # restore from memory
        print(f"FAIL: node --check failed after patch on {os.path.basename(f)}; restored", file=sys.stderr); sys.exit(4)
    wrote.append(f)

if wrote:
    say(f"patched {len(wrote)} chunk(s): {', '.join(os.path.basename(f) for f in wrote)} - restart 9Router to load them")
    sys.exit(10 if False else 0)   # guard contract: 0 = applied
else:
    say(f"already applied: {', '.join(os.path.basename(f) for f in applied)}")
    sys.exit(0)
PY
