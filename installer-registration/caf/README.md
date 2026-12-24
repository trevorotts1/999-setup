# N01 — the `caf` command installed with 999

999 carries its own copy of Skill 44 (`convert-and-flow-operator`), but its installer puts no `caf`
command on the person's machine: on a reviewed Mac the command pointed into the OpenClaw
installation, so a person with no OpenClaw had no `caf`. This helper makes one.

## Entry point

```
python3 installer-registration/caf/install_caf.py              # install
python3 installer-registration/caf/install_caf.py --check      # write nothing, name what it would write
python3 installer-registration/caf/install_caf.py --replace-broken
python3 installer-registration/caf/install_caf.py --platform windows   # target the Windows command file
```

Exit codes: `0` installed / already working / check done; `1` could not (no Skill 44 copy, no Git
Bash on Windows, write failed); `2` usage; `3` a broken `caf` was found and nothing was written.

## What it does

- **Mac and Linux:** writes `$HOME/.local/bin/caf`, a small shell wrapper that runs 999's own copy
  of Skill 44 (`<copy>/tools/engine/caf`) with bash.
- **Windows:** writes `%LOCALAPPDATA%\BlackCEO\999\bin\caf.cmd` (the matching command file) that
  runs the same Skill 44 `caf` through Git Bash. When Git Bash cannot be found it says plainly
  that it could not and writes nothing.
- **Which copy of Skill 44:** the installed skill first (`$CLAUDE_CONFIG_DIR`, `~/.claude`,
  `~/.claude-nine`), then the copy beside this helper in the 999 checkout. A copy that resolves
  inside an OpenClaw folder (`.openclaw` or `openclaw`) is refused.
- **Never overwrites a working `caf`:** the first `caf` on `PATH` (or one at the target) is checked;
  if it runs, it is left alone and reported. The helper never reads a key file and never prints an
  environment value.
- **A broken `caf`** (a missing target, a non-executable file, or a link/wrapper into a missing
  OpenClaw folder) is reported as `BROKEN` together with the one step that repairs it: run this
  helper again with `--replace-broken`, which replaces only a command already judged broken.
- **`--check`** writes nothing and prints `WOULD WRITE <path>` (or `WOULD REPLACE <path>` for a
  broken command, or `LEFT ALONE <path>` for a working one). A second real run changes nothing.

## Rows, source and tests

| Row | Source | Tests |
| --- | --- | --- |
| N01-A1 empty home, no OpenClaw: makes a `caf` that starts 999's copy of Skill 44 | `main`, `find_skill_caf`, `posix_shim`, `windows_shim`, `find_bash_windows` | `tests/ultimate-funnel-ai/N01/test_a1_makes_caf.py` |
| N01-A2 check mode writes nothing and names each file; second run changes nothing | `main` (`--check`), `_write_atomic` | `test_a2_check_and_second_run.py` |
| N01-A3 working `caf` left alone and reported; broken OpenClaw `caf` reported with repair step | `find_caf`, `classify`, `_openclaw_tokens`, `_repair_command`, `main` (`--replace-broken`) | `test_a3_working_and_broken.py` |
| N01-A4 adapter paragraph says the install provides `caf`, fall-back kept, rest unchanged | `.claude/skills/ghl-install-pages/ADAPTER.md` | `test_a4_adapter_contract.py` |

Tests: `tests/ultimate-funnel-ai/N01/`, standard library only, every home folder is a temporary
scratch folder; run from the repository root with
`python3 -m unittest discover -s tests/ultimate-funnel-ai/N01 -p "test_*.py" -v` or through
`ufa_offline.sh`. Nothing is installed on the build machine.

The registration lists (`CONTROL/bundled-skills.txt`, `CONTROL/bundled-components.json`,
`CONTROL/release-pin.json`, `installer-registration/helper-dependencies.json`) are F57's to edit:
this piece adds no skill and changes no count.
