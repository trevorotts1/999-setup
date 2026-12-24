---
name: 48-facebook-ad-generator
description: Turns two client documents (a show/product bio + an audience profile) into a complete, ready-to-run batch of 10 Facebook & Instagram ads — ~70 overlay lines, a human pick-10, 10 bodies + 10 headlines + 10 image prompts, 10 square images via Kie gpt-image (text baked in), a verified PLAI-shape targeting brief, GoHighLevel-hosted image links, a copy-paste ad-text doc, and a PLAI-ready handoff package. Dependency-map foreman, money ceiling, run-id no-double-charge, two human pauses, independent QC. PLAI is the only ad path; no direct Meta API.
---

# Facebook & Instagram Ad Generator (Skill 48)

A creative assembly line. A client
(e.g. a podcast host) hands two documents — a show/product bio and an audience profile
— and the skill produces a finished batch of **10 Facebook + Instagram ads**, pausing
at exactly two human gates.

## What a run produces

1. ~70 short **overlay lines** (baked-in image text) — `s1-overlays.md`
2. **Pick-10** (human pause #1) — the owner picks their favourite 10 — `s1-selection.json`
3. 10 **primary-text bodies** (125-char hook / exactly 3 CTAs / controlled emoji) — `s2-primary-text.md`
4. 10 **headlines** (only four locked shapes) — `s3-headlines.md`
5. 10 **image-instruction prompts** (3,500–18,000 chars; creativity/typography/color-grading/quality/facial-intelligence) — `s4-image-prompts.md`
6. 10 **square 1500×1500 images** with the text **baked in** through Skill 74's one paid job, on the model Skill 66 picks — `s5-image-receipt.json`
7. A **verified targeting brief** in PLAI's three-tier shape (every interest real or flagged-unverified) — `s6-targeting.json`
8. Images **hosted in GoHighLevel** (public, login-free links)
9. A **copy-paste ad-text doc** — Headline + Body as two separate blocks per ad (Notion → Google Doc → plain text)
10. A **PLAI-ready package** (hosted links + copy variants + targeting table) + **approve-to-publish** (human pause #2)

## The enforcement spine (a dependency-map foreman)

- **Single source of truth:** `universal-sops/fb-ad-craft/AD-PIPELINE-MANIFEST.json` — every stage, owning role, produced file, `depends_on[]` map, and gate code.
- **Foreman:** `scripts/ad_director.py` — a DEPENDENCY-MAP gate-and-attest driver: S2/S3/S4 run in parallel after PICK-10; S5 waits on S4; S6 on S2+S3; S7 on S5+S6. The two human gates (PICK-10, PUBLISH) are NON-skippable.
- **Receipt validators + money gates:** `scripts/ad_build_check.py` — 35 offline checkers + the Phase-0 Kie balance preflight.
- **Rule book:** `universal-sops/fb-ad-craft/MASTER-AD-QC-AUTOFAIL-RULESET.md` — one machine-checkable row per autofail.
- **Lockstep + Guard A + negative suite:** `scripts/ad_sync_check.py` (incl. recovery R1-R4), `scripts/ad_gate_integrity_check.py`, `scripts/test_ad_preflight.py` (37 autofails, all negative-tested).
- **Self-correct + park-and-resume:** `scripts/ad_recovery.py` (the engine) + `ad_director.py --recover/--resume/--status`. A recoverable (`recovery:auto`) failure redoes ONLY the failing artifact with the gate feedback, re-runs the REAL check, up to a bounded budget, then continues; a non-recoverable (`recovery:park`) condition — over the money ceiling / out of balance, a fabrication/tampering check, a missing human approval — writes a DURABLE save-point (`PARKED.json` + a pointer under the install's data folder, `workspace/.park/fbad/`, exit 5) and PAUSES, never self-correcting past it. `--resume` re-enters at the exact last-incomplete phase, idempotent on the run-id ledger (never re-charges, never re-uploads). Per-gate policy lives in the manifest (`recovery` + `max_fix_attempts`), is mirrored in the ruleset Section-7 + Recovery column, and is proven by `scripts/test_ad_recovery.py`. Operators inspect/clear parks with `scripts/unpark-ad-run.sh`.

## Money control (LOCKED)

Estimate up front → per-job ceiling (HARD-fail if the estimate is over, before any spend) → a cheap LOCAL running tally that stops before crossing → a single balance preflight at start. **Never** a balance lookup per image. A unique **run-id** namespaces every receipt so a retry never re-spends or double-uploads.

**Credit preflight rule (fleet-wide):** live balance (`GET https://api.kie.ai/api/v1/chat/credit`, response BODY `code` must be 200) must be at least estimated cost x 200 credits per USD (1 credit is about $0.005, kie.ai/pricing) x **1.30**. A short balance is reported with the balance, the floor and the shortfall in credits (and PARKS the run as a recoverable money park). A paid run on a box with no real `KIE_API_KEY` (unset, or only the installer placeholder) FAILS: the legacy `--phase` path aborts at Phase-0 with exit 4 (AF-FBAD-KIE-BALANCE, naming the credits required) and `--recover` PARKS it as a recoverable money park. It never proceeds to a paid dispatch. Canonical rules: `references/kie-common-rules.md` in `07-kie-setup`, installed beside this skill. Image model ids come from Skill 66 (`66-kie-image/models.json`): the skill dispatches `gpt-image-2-6/sunburst-text-to-image`; the `gpt-image-` prefix is only the family gate.

## Independent QC

Five scored gates (Words / Image Prompts / Images / Targeting / Package). A gate opens only with zero autofails AND an 8.5+ average (no category < 7) from a DIFFERENT worker than the maker (`AF-FBAD-QC-INDEPENDENCE`). Below the line auto-redoes only the failing piece; escalates to the owner only after the redo budget is spent.

## Boundaries

- **PLAI is the only ad path** — no direct Meta/Facebook API call.
- **No ad-policy gate** and **no separate text-reading/OCR step** (by decision) — text stays baked in; legibility is judged by an independent VISION reviewer at Gate C + the human at the approve pause.
- Images are hosted **only** in the client's own GoHighLevel (client's own location PIT, never the operator's key). Generation uses the client's own `KIE_API_KEY`.

## Roles

In claude-nine one session does each stage in turn, and a **separate** session grades it: the maker of a piece
never scores it (`AF-FBAD-QC-INDEPENDENCE`). The writing lenses are pinned per stage (overlays = Brendan Kane +
Phil Jones + Shelle Rose Charvet; bodies = Robert Bly + Joanna Wiebe + Donald Miller + Alex Hormozi; headlines =
Robert Bly + Brendan Kane).

## Files in this skill

- `INSTRUCTIONS.md`, `EXAMPLES.md`, `DEPENDENCY-MANIFEST.md` (what it needs, and what differs from the onboarding copy)
- `universal-sops/fb-ad-craft/`: the stage list, the rule book and one SOP for each stage
- `scripts/`: the foreman, the checkers, the recovery engine, the hand-over builders and their tests;
  `scripts/unpark-ad-run.sh` lists and clears parked runs
- `tools/ghl_media.py`: puts finished pictures in the client's own media library
- `shared-utils/`: the key reader and its list of names
- `test-fixtures/make-ad-fixtures.sh`: a good and a bad example run
