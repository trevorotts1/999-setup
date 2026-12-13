#!/usr/bin/env node
// model-id.mjs — the ONE model-id parser for 9Router-routed ids.
//
// A routed id may carry suffixes the router understands but a naive
// allowlist does not: the `[1m]` context marker (opus-chain[1m],
// deepseek-chain[1m] — the 1M-context lane spellings) and the `(max)`
// thinking suffix.
//
// N10 honesty note (QC rounds 1 and 3): the `unrecognized_model` warning
// observed on Angela's fresh Mac at claude-nine launch is NOT emitted
// anywhere in this repo — no validator here printed it (searched:
// launcher, guards, configure, pre-PR tree). The emitter lives outside
// this repo (Claude Code / harness side), so this module cannot silence
// that launch-time line directly, and this fix does NOT claim to. What it
// DOES fix, substantiated: every validator IN this repo that compares a
// routed id against a known set now strips the recognized suffixes first
// via this one parser, so `opus-chain[1m]` validates as the known combo
// `opus-chain` here instead of tripping a verbatim compare, and the
// configure report routes its warning text through
// unrecognizedModelWarning so in-repo output never prints
// `unrecognized_model` for a suffixed lane; a genuinely unknown id still
// warns via unrecognizedModelWarning.
//
// Pure functions only; CLI: `node model-id.mjs <id>` prints the base id.
// Zero dependencies.

// Suffixes the 9Router model-string notation carries (see
// configure-nine-router.mjs: ds/deepseek-v4-flash(max), and the Claude Code
// [1m] 1M-context marker on fleet lane names).
export const MODEL_SUFFIXES = Object.freeze(['[1m]', '(max)']);

// Base id: the id with every recognized suffix stripped. Case is preserved
// (ids are case-sensitive); surrounding whitespace is trimmed.
export function baseModelId(id) {
  if (typeof id !== 'string') return '';
  let s = id.trim();
  let changed = true;
  while (changed) {
    changed = false;
    for (const suf of MODEL_SUFFIXES) {
      if (s.endsWith(suf)) { s = s.slice(0, -suf.length); changed = true; }
    }
  }
  return s;
}

// True when `id` (suffixes stripped) is in the known set. The known set may
// itself carry suffixed entries; both sides are stripped.
export function isKnownModel(id, known) {
  const base = baseModelId(id);
  if (!base || !known) return false;
  for (const k of known) {
    if (baseModelId(k) === base) return true;
  }
  return false;
}

// The warning validator call sites print. Returns null when known, else the
// message naming the BASE id (never the raw input) so the log line points
// at the id that is actually unknown.
export function unrecognizedModelWarning(id, known) {
  if (isKnownModel(id, known)) return null;
  return `unrecognized_model: "${baseModelId(id) || id}" is not a known model or combo`;
}

if (process.argv[1] && import.meta.url === `file://${process.argv[1]}`) {
  const [, , id] = process.argv;
  if (!id) { console.error('usage: node model-id.mjs <model-id>'); process.exit(2); }
  console.log(baseModelId(id));
}
