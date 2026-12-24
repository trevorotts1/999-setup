# Skill 48 in 999: what it needs

| What | Where | Without it |
| --- | --- | --- |
| Python 3.9 or newer, standard library only | this machine | nothing here runs |
| The stage list, the rule book and the eight SOPs | `universal-sops/fb-ad-craft/` in this folder | the foreman stops at once |
| The prompt limits (`kie_prompt_enforcer.py`) | `shared-utils`, installed beside this skill by `installer-registration/helper-deps.py` | the checks stop with that name |
| The key reader | `shared-utils/secret_helper.py` in this folder; it reads the process and the one file `$SECRETS_ENV` names | the key counts as not set |
| How an ad picture should look | Skill 45's checker, in `ultimate-funnel-ai/standalone/helpers/45-design-intelligence-library/` | no picture is ordered |
| Which picture model fits | `66-kie-image`, `scripts/select_image_model.py` | no picture is ordered |
| The one paid picture job, and fetching it | `74-kie-live-adapter`, `scripts/kie_live_adapter.py` (`submit` once per picture, never `run`) | no picture is ordered |
| `KIE_API_KEY`, the client's own | `$SECRETS_ENV` | words and briefs only; a paid run stops before any charge |
| `GOHIGHLEVEL_API_KEY` and `GOHIGHLEVEL_LOCATION_ID`, the client's own | `$SECRETS_ENV` | pictures stay on this machine |

The ads are handed over as a package for the ad system the owner uses. Nothing here places, starts or pays
for an ad.

## What differs from the onboarding copy

This is version `2.0.18` with the machine-specific parts changed and nothing else: where a run is kept (this
install's own data folder), where keys are read, the picture route (Skills 66 and 74 in place of the movie
skill's adapter), the board (there is none when claude-nine stands alone), and the files that only install the
skill into departments (left out). `scripts/ad_sync_check.py`, `scripts/test_ad_preflight.py`,
`scripts/test_ad_recovery.py` and `scripts/ad_gate_integrity_check.py` pass here as they do there.
