#!/usr/bin/env bash
# install-hooks.sh — REGISTER THE ENFORCERS (fix #1)
#
# Usage:
#   install-hooks.sh [--root <config-root>]
#   install-hooks.sh --selftest
#
# Copies this skill's four hooks into <root>/hooks/ (plus staffing.py and
# capacity_probe.py into <root>/hooks/workflow-guard/, where dispatch-gate.py
# finds them -- the same place Hook Skill puts its workflow-guard, so both
# installers agree) and MERGES their
# registrations into <root>/settings.json. <root> defaults to
# ${CLAUDE_CONFIG_DIR:-$HOME/.claude}; with no argument and no CLAUDE_CONFIG_DIR it ALSO installs into
# $HOME/.claude-nine when that folder exists (same registrations in both). The registrations:
#   Stop                                 -> conversation-gate.py, gate0-claim-gate.py
#   PreToolUse matcher "Workflow"        -> workflow-syntax-gate.py
#   PreToolUse matcher "Workflow|Agent|Task|SendMessage" -> dispatch-gate.py (timeout 120)
#   env CLAUDE_CODE_WORKFLOW_MAX_CONCURRENT_AGENTS = this box's MEASURED
#       per-workflow cap (capacity_probe.py: RAM, cores, container limits).
#
# MERGE, NEVER REPLACE. Every existing key and hook entry is kept. A hook whose
# filename is already registered is not added twice; if it sits under a
# different matcher, that entry's matcher is updated (or, when the entry also
# runs other hooks, the one hook is moved to its own entry so the others keep
# their matcher). A registered command whose file is gone is repointed at the
# fresh copy. N8: a backup copy (settings.json.bak-spec-protocol-<ISO8601Z>)
# is written before any change ONLY when NINE_BACKUP_SETTINGS=1 — no backups
# without asking; a run that changes nothing writes nothing either way. The
# file is never printed.
#
# Then runs every copied hook's --selftest (the ones that have one).
#
# EXIT CODES
#   0  installed (or already installed), every hook selftest passed
#   1  installed, but a hook selftest failed
#   2  UNDETERMINED — no python3, a hook source missing, or settings.json
#      unparseable (nothing written)
set -uo pipefail

SELF_SRC="${BASH_SOURCE[0]}"
SCRIPT_DIR="$(cd "$(dirname "${SELF_SRC}")" && pwd)"
SELF="${SCRIPT_DIR}/$(basename "${SELF_SRC}")"
SRC_HOOKS="${SCRIPT_DIR}/hooks"
# Lock-aware writes: a locked settings file is unlocked for the merge and always re-locked.
. "${SCRIPT_DIR}/settings-lock.sh" || { echo "INSTALL-HOOKS UNDETERMINED | settings-lock.sh missing" >&2; exit 2; }
PY="${INSTALL_HOOKS_PYTHON:-python3}"   # install-hooks.ps1 passes the Windows interpreter
HOOK_FILES="conversation-gate.py gate0-claim-gate.py workflow-syntax-gate.py dispatch-gate.py"
# staffing.py (the plan rules) and capacity_probe.py (the measured cap) live in hooks/workflow-guard/ beside Hook Skill's guard.
WG_FILES="staffing.py capacity_probe.py"

install_root() {
  local root="$1" f bak rc=0
  command -v "${PY}" >/dev/null 2>&1 || { echo "INSTALL-HOOKS UNDETERMINED | ${PY} not found — nothing written" >&2; return 2; }
  for f in ${HOOK_FILES}; do
    [ -f "${SRC_HOOKS}/${f}" ] || { echo "INSTALL-HOOKS UNDETERMINED | skill copy missing: ${SRC_HOOKS}/${f}" >&2; return 2; }
  done
  for f in ${WG_FILES}; do
    [ -f "${SRC_HOOKS}/${f}" ] || { echo "INSTALL-HOOKS UNDETERMINED | skill copy missing: ${SRC_HOOKS}/${f}" >&2; return 2; }
  done
  mkdir -p "${root}/hooks/workflow-guard" || return 2
  for f in ${WG_FILES}; do
    cp "${SRC_HOOKS}/${f}" "${root}/hooks/workflow-guard/${f}" || return 2
  done
  for f in ${HOOK_FILES}; do
    cp "${SRC_HOOKS}/${f}" "${root}/hooks/${f}" && chmod 755 "${root}/hooks/${f}" || return 2
  done
  bak="${root}/settings.json.bak-spec-protocol-$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  sl_unlock "${root}/settings.json" || { echo "INSTALL-HOOKS UNDETERMINED | ${root}/settings.json is locked and could not be unlocked — nothing written" >&2; return 2; }
  "${PY}" - "${root}" "${bak}" "${PY}" <<'PYEOF'
import json, os, shlex, shutil, sys
root, bak, py = sys.argv[1], sys.argv[2], sys.argv[3]
path = os.path.join(root, "settings.json")
hooks_dir = os.path.join(root, "hooks")
WANT = [("Stop", None, "conversation-gate.py"),
        ("Stop", None, "gate0-claim-gate.py"),
        ("PreToolUse", "Workflow", "workflow-syntax-gate.py"),
        ("PreToolUse", "Workflow|Agent|Task|SendMessage", "dispatch-gate.py")]
TIMEOUT = {"dispatch-gate.py": 120}  # the gate reads the plan and the guard journal: 120 s, same as the workflow-guard hooks
if os.path.exists(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise ValueError
    except Exception:
        print("INSTALL-HOOKS UNDETERMINED | %s is not a JSON object — nothing written" % path, file=sys.stderr)
        sys.exit(2)
else:
    data = {}
before = json.dumps(data, sort_keys=True)
# The per-workflow cap is MEASURED on this box (capacity_probe.py), never typed.
import importlib.util
_spec = importlib.util.spec_from_file_location("capacity_probe", os.path.join(hooks_dir, "workflow-guard", "capacity_probe.py"))
_cp = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_cp)
cap = _cp.probe()["per_workflow_cap"]
env = data.setdefault("env", {})
if not isinstance(env, dict):
    print("INSTALL-HOOKS UNDETERMINED | env in %s is not an object — nothing written" % path, file=sys.stderr)
    sys.exit(2)
env["CLAUDE_CODE_WORKFLOW_MAX_CONCURRENT_AGENTS"] = str(cap)
hooks = data.setdefault("hooks", {})
if not isinstance(hooks, dict):
    print("INSTALL-HOOKS UNDETERMINED | hooks in %s is not an object — nothing written" % path, file=sys.stderr)
    sys.exit(2)

def cmd_for(fname):
    # Both quoted: an interpreter path with spaces (C:/Program Files/...) must survive the shell.
    return '"%s" "%s"' % (py, os.path.join(hooks_dir, fname).replace("\\", "/"))

def cmd_path(cmd, fname):
    try:
        toks = shlex.split(cmd)
    except ValueError:
        toks = cmd.split()
    return next((t for t in toks if t.endswith(fname)), None)

for event, matcher, fname in WANT:
    entries = hooks.setdefault(event, [])
    found = None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        for h in entry.get("hooks") or []:
            if isinstance(h, dict) and fname in str(h.get("command", "")):
                found = (entry, h)
                break
        if found:
            break
    if found is None:
        new = {"hooks": [{"type": "command", "command": cmd_for(fname), "timeout": TIMEOUT.get(fname, 30)}]}
        if matcher is not None:
            new = {"matcher": matcher, **new}
        entries.append(new)
        continue
    entry, h = found
    p = cmd_path(str(h.get("command", "")), fname)
    if not p or not os.path.isfile(os.path.expanduser(p)):
        h["command"] = cmd_for(fname)
    if fname in TIMEOUT and h.get("timeout") != TIMEOUT[fname]:
        h["timeout"] = TIMEOUT[fname]
    if matcher is not None and entry.get("matcher") != matcher:
        if len(entry.get("hooks") or []) == 1:
            entry["matcher"] = matcher
        else:
            entry["hooks"].remove(h)
            entries.append({"matcher": matcher, "hooks": [h]})

if json.dumps(data, sort_keys=True) == before:
    print("INSTALL-HOOKS | root=%s | settings=unchanged" % root)
    sys.exit(0)
# N8: settings backups are opt-in (NINE_BACKUP_SETTINGS=1); default writes the
# merged file only — no backup without asking.
backed_up = False
if os.environ.get("NINE_BACKUP_SETTINGS") == "1" and os.path.exists(path) and not os.path.exists(bak):  # never overwrite an earlier backup
    shutil.copy2(path, bak)
    backed_up = True
    if hasattr(os, "chflags"):  # a copy of a locked file inherits the lock flag; the backup must stay deletable
        os.chflags(bak, os.stat(bak).st_flags & ~0x2)
tmp = path + ".tmp.%d" % os.getpid()
with open(tmp, "w", encoding="utf-8") as fh:
    json.dump(data, fh, indent=2)
    fh.write("\n")
os.replace(tmp, path)
print("INSTALL-HOOKS | root=%s | settings=merged | backup=%s" % (root, bak if backed_up else "none (no prior file or NINE_BACKUP_SETTINGS!=1)"))
PYEOF
  rc=$?
  sl_relock_all
  [ "${rc}" = "0" ] || return 2
  rc=0
  for f in ${HOOK_FILES}; do
    grep -q -- '--selftest' "${root}/hooks/${f}" || { echo "INSTALL-HOOKS | hook=${f} | selftest=none"; continue; }
    if "${PY}" "${root}/hooks/${f}" --selftest >/dev/null 2>&1 </dev/null; then
      echo "INSTALL-HOOKS | hook=${f} | selftest=pass"
    else
      echo "INSTALL-HOOKS | hook=${f} | selftest=FAIL"; rc=1
    fi
  done
  return "${rc}"
}

run_selftest() {
  local T out rc c1 c2 ok=1
  T="$(mktemp -d "${TMPDIR:-/tmp}/install-hooks-selftest.XXXXXX")" || exit 2
  # shellcheck disable=SC2064
  trap "rm -rf '${T}'" EXIT
  # The operator-box shape: dispatch-gate AND workflow-syntax-gate under a
  # "Workflow" matcher in ONE entry, plus a foreign Stop hook and a decoy key.
  mkdir -p "${T}/root/hooks"
  cat > "${T}/root/settings.json" <<'JSON'
{"apiKeyHelper": "DECOY-MUST-SURVIVE", "hooks": {
  "PreToolUse": [{"matcher": "Workflow", "hooks": [
     {"type": "command", "command": "python3 /nonexistent/workflow-syntax-gate.py"},
     {"type": "command", "command": "python3 /nonexistent/dispatch-gate.py"}]}],
  "Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}
JSON
  # N8 default: no env opt-in -> zero backups on the first (changing) run.
  out="$(NINE_BACKUP_SETTINGS= bash "${SELF}" --root "${T}/root" 2>&1)"; rc=$?
  [ -z "$(ls "${T}/root/settings.json.bak-spec-protocol-"* 2>/dev/null)" ] || ok=0
  # Opt-in run on a fresh root shape: exactly one backup with NINE_BACKUP_SETTINGS=1.
  mkdir -p "${T}/root2"
  cp "${T}/root/settings.json" "${T}/root2/settings.json.bak-seed"
  python3 - "${T}/root2/settings.json" <<'PYEOF' || ok=0
import json, sys
# root2 starts from a settings file that still needs the merge (no env cap yet is
# fine — the merge adds it). Use a minimal pre-merge file so a change is certain.
json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}, open(sys.argv[1], "w"))
PYEOF
  # Do NOT gate ok on this run's exit code: install_root returns 1 when an
  # installed hook's own --selftest fails (pre-existing, HOME-dependent —
  # the installed dispatch-gate needs ~/.claude/skills/.../project-profile.mjs).
  # The old selftest never asserted that; asserting only the backup count here.
  NINE_BACKUP_SETTINGS=1 bash "${SELF}" --root "${T}/root2" >/dev/null 2>&1 || true
  [ "$(ls "${T}/root2" | grep -c '^settings.json.bak-spec-protocol-')" = "1" ] || ok=0
  out="$(bash "${SELF}" --root "${T}/root" 2>&1)"; rc=$?
  c1="$(shasum -a 256 "${T}/root/settings.json" | awk '{print $1}')"
  bash "${SELF}" --root "${T}/root" >/dev/null 2>&1
  c2="$(shasum -a 256 "${T}/root/settings.json" | awk '{print $1}')"
  python3 - "${T}/root/settings.json" <<'PYEOF' || ok=0
import json, sys
d = json.load(open(sys.argv[1]))
h = d["hooks"]
def where(fname):
    return [(e.get("matcher"), c["command"]) for e in h.get("PreToolUse", []) + h.get("Stop", [])
            for c in e["hooks"] if fname in c["command"]]
assert d["apiKeyHelper"] == "DECOY-MUST-SURVIVE"
assert any(c["command"] == "echo mine" for e in h["Stop"] for c in e["hooks"])
for f in ("conversation-gate.py", "gate0-claim-gate.py"):
    assert len(where(f)) == 1 and where(f)[0][0] is None, f
assert len(where("workflow-syntax-gate.py")) == 1 and where("workflow-syntax-gate.py")[0][0] == "Workflow"
assert len(where("dispatch-gate.py")) == 1 and where("dispatch-gate.py")[0][0] == "Workflow|Agent|Task|SendMessage"
assert all(c.get("timeout") == 120 for e in h["PreToolUse"] for c in e["hooks"] if "dispatch-gate.py" in c["command"])
assert "/nonexistent/" not in json.dumps(d)
PYEOF
  [ "${c1}" = "${c2}" ] || ok=0
  [ -f "${T}/root/hooks/workflow-guard/staffing.py" ] && [ -f "${T}/root/hooks/workflow-guard/capacity_probe.py" ] || ok=0
  python3 -c 'import json,sys,subprocess; d=json.load(open(sys.argv[1])); c=json.loads(subprocess.check_output([sys.executable,sys.argv[2]]))["per_workflow_cap"]; assert d["env"]["CLAUDE_CODE_WORKFLOW_MAX_CONCURRENT_AGENTS"]==str(c) and 1<=c<=10' "${T}/root/settings.json" "${T}/root/hooks/workflow-guard/capacity_probe.py" || ok=0
  # N8: default runs made zero backups in root; the opt-in root2 made exactly one.
  [ -z "$(ls "${T}/root/settings.json.bak-spec-protocol-"* 2>/dev/null)" ] || ok=0
  [ "$(ls "${T}/root2" | grep -c '^settings.json.bak-spec-protocol-')" = "1" ] || ok=0
  case "${out}" in *DECOY*) ok=0 ;; esac
  if [ "${ok}" = "1" ]; then
    echo "install-hooks.sh selftest: PASS (merge kept foreign keys/hooks, moved dispatch-gate to Workflow|Agent|Task|SendMessage (timeout 120), N8 default zero backups + opt-in one backup, re-run byte-identical; first-run rc=${rc})"
    exit 0
  fi
  echo "install-hooks.sh selftest: FAIL"
  printf '%s\n' "${out}"
  exit 1
}

case "${1:-}" in
  --selftest) run_selftest ;;
  --root) install_root "${2:?--root needs a path}"; exit $? ;;
  -h|--help) sed -n '2,30p' "${SELF}"; exit 0 ;;
  "")  # no argument: claude (or CLAUDE_CONFIG_DIR) AND, when the folder exists, claude-nine -- same registrations in both
    rc=0; install_root "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" || rc=$?
    if [ -z "${CLAUDE_CONFIG_DIR:-}" ] && [ -d "$HOME/.claude-nine" ]; then
      install_root "$HOME/.claude-nine" || { r=$?; [ "$rc" = "2" ] || rc=$r; }
    fi
    exit "$rc" ;;
  *) echo "install-hooks.sh: unknown argument $1" >&2; exit 2 ;;
esac
