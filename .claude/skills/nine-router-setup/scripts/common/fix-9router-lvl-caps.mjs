#!/usr/bin/env node
// fix-9router-lvl-caps.mjs — N11: make 9Router 0.6.x SERVE the stored
// reasoning/window overrides instead of ignoring them.
//
// Measured root cause (0.6.1/0.6.2): the `customModels` kv rows are read
// only through a boolean-only `caps` object (chunk with
// installCustomCapsSource), the caps resolver overwrites contextWindow
// from the synced model-catalog limits AFTER the declared caps, and
// thinking levels come only from pattern rows in the levels chunk —
// combos expose no levels at all. The main-window patch that fixed
// Angela's box tagged every edit `/*lvl-caps-v1*/` and was lost on any
// 9Router update. This ships it as a supported, idempotent,
// marker-tagged patch, re-applied by setup and by the launcher.
//
// Edits (each only when its content anchor matches exactly once in a
// file; a file without the anchor is skipped, never guessed). Levels
// edits are verified after applying (N11 D4): the chunk carrying the
// levels table must hold every expected row, else the run is
// undetermined (exit 2, nothing written that run) — never a false fixed.
//   1. Declared caps source: store reasoning + contextWindow from the kv
//      row (numbers/booleans), not only `true` caps entries.
//   2. Caps resolver (every copy): declared contextWindow/reasoning win
//      over the synced-catalog limits.
//   3. Levels table: all-level rows for *agnes* and *nemotron*, max for
//      *mimo*v2.6* (only where no row already covers the pattern).
//      Round 2 (QC D1): the shipped non-opencode *mimo*v2.6* row lacks max
//      and has no ollama *glm-5.2* row (zai format table serves ['thinking']);
//      rewrite those rows in place to the supported sets. Shipped rows are
//      never duplicated — an ollama mimo row is only inserted when the
//      rewrite target is absent, so first-match order stays deterministic.
//   4. Combo listing: combos inherit thinking_levels from their first
//      member that has any.
//
// Shape-mismatch refusal (QC D4, N11 round 3): the levels rewrites anchor
// on exact shipped row strings. When a levels-bearing chunk's mimo/glm-5.2
// row shape drifts, or the levels insert anchor is gone, or a
// stamped chunk is missing its ollama rows, the whole package refuses:
// exit 2 (undetermined), nothing written, no MARK stamp. A marker alone
// never counts as patched for a levels-bearing chunk.
//
// 0.6.5 anchors (filed faults lvl-caps-anchor-gone-065): the levels table
// moved to `u=[{provider:"antigravity",...` (the `o=[{pattern:` anchor is
// gone), the caps resolver was split into a helper + two consumers, and the
// combo branch renamed its aliases. Each shape has its own exact anchor; a
// missing one still refuses exit 2 and writes nothing.
//
// Value verification (QC D4-RESIDUAL, N11 round 4): row identity is not
// enough - the levels VALUES are compared to the expected sets (ollama
// *mimo*v2.6* all levels incl. max, ollama *glm-5.2* high/xhigh, *agnes*/
// *nemotron* all levels). Choice for upstream-ships-wrong-values: an
// UNSTAMPED ollama/agnes/nemotron row with wrong values is corrected in
// place to the expected set, then re-verified before any stamp; a STAMPED
// chunk whose values drifted (edited after patching) refuses exit 2 with
// nothing written. Drifted values are never stamped.
//
// Effective-row verification (QC D4R-2, N11 round 5): the product resolver
// is FIRST-MATCH over table order (`o.find(a=>(!a.provider||a.provider===c)
// &&match(a.pattern,b))`, 7843.js module 72239), so the row that serves a
// (provider, model) pair is the first row whose provider is absent or equal
// and whose glob matches - NOT the first indexOf of the ollama prefix. A
// provider-less generic row sitting before the ollama row shadows it.
// Verification therefore resolves the EFFECTIVE row per (provider, model)
// over table order and compares ITS values; citing rows by first
// indexOf(prefix) stamped chunks whose effective row had drifted.
// Correction choice (unstamped only): EVERY levels row matching the target
// pattern - generic and provider-qualified alike - is rewritten in place
// to the expected set, so whichever row wins first-match holds the right
// values for every provider it can serve. Rows for other providers are
// untouched (provider-qualified rows of other providers keep their sets;
// the provider-less row takes the ollama-proven set because it is the row
// that serves ollama for that pattern). A STAMPED chunk whose effective
// row drifted refuses exit 2 naming the shadow row offset - never a stamp
// over drift.
//
// Backups: none by default (N8 round 2). NINE_BACKUP_ORIG=1 keeps one
// `<file>.lvl-caps-orig` sibling. Rollback on node --check failure
// restores from memory.
//
// Usage: node fix-9router-lvl-caps.mjs [--check] [--quiet] [--pkg <dir>]
// Exit: --check 0 patched | 3 needs patching | 2 undetermined
//       apply   0 nothing to do | 10 patched, restart | 2 undetermined
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { findPkgs } from './fix-9router-catalog.mjs';

export const MARK = '/*lvl-caps-v1*/';
export const CHUNKS_REL = path.join('app', '.next-cli-build', 'server', 'chunks');

const count = (s, sub) => s.split(sub).length - 1;

// --- Edit 1: declared caps carry reasoning + contextWindow -----------------
const E1_OLD = 'for(let[c,d]of Object.entries(b.caps||{}))!0===d&&(a[c]=!0);';
const E1_NEW = 'for(let[c,d]of Object.entries(b.caps||{}))!0===d&&(a[c]=!0);'
  + '!0===b.reasoning&&(a.reasoning=!0);'
  + 'Number.isFinite(b.contextWindow)&&(a.contextWindow=b.contextWindow);'
  + 'Number.isFinite(b.maxOutput)&&(a.maxOutput=b.maxOutput);' + MARK;

// --- Edit 2: declared wins over synced catalog -----------------------------
// Anchor on the custom-caps merge tail (unique shape in every caps copy).
const E2_RE = /let j=\("u"<typeof globalThis\?(?:w|null):globalThis\.__9rCustomCapsSource\|\|null\)\?\.getDeclaredCaps\(d,c\);if\(j\)for\(let a of Object\.keys\(j\)\)"boolean"==typeof e\[a\]&&\(e\[a\]=!0\);/;
const E2_NEW = 'let j=("u"<typeof globalThis?w:globalThis.__9rCustomCapsSource||null)?.getDeclaredCaps(d,c);'
  + 'if(j)for(let a of Object.keys(j))"boolean"==typeof e[a]&&(e[a]=!0);'
  + 'j&&(Number.isFinite(j.contextWindow)&&(e.contextWindow=j.contextWindow),'
  + 'Number.isFinite(j.maxOutput)&&(e.maxOutput=j.maxOutput),'
  + '"boolean"==typeof j.reasoning&&(e.reasoning=j.reasoning));' + MARK;

// --- Edit 2 (0.6.5 shape): declared wins over synced catalog -----------------
// 0.6.5 split the resolver into a helper (R/J) returning the declared caps and
// two consumers that merge them: T/L (catalog caps path: synced limits are
// applied first, then declared booleans) and S/K (provider caps path). Both
// gain the declared window/maxOutput/reasoning after the boolean loop; the
// variable holding the helper result is captured so every copy patches with
// its own name.
const E2_065_T = /let ([A-Za-z_$][\w$]*)=([A-Za-z_$][\w$]*)\(d,b,c\);if\(\1\)for\(let a of Object\.keys\(\1\)\)"boolean"==typeof e\[a\]&&\(e\[a\]=!0\);/;
const E2_065_S = /let ([A-Za-z_$][\w$]*)=([A-Za-z_$][\w$]*)\(b,c,d\);if\(!\1\)return a;for\(let b of Object\.keys\(\1\)\)"boolean"==typeof a\[b\]&&\(a\[b\]=!0\);/;
function declaredCapsTail(v, target) {
  return `${v}&&(Number.isFinite(${v}.contextWindow)&&(${target}.contextWindow=${v}.contextWindow),`
    + `Number.isFinite(${v}.maxOutput)&&(${target}.maxOutput=${v}.maxOutput),`
    + `"boolean"==typeof ${v}.reasoning&&(${target}.reasoning=${v}.reasoning));`;
}

// --- Edit 3: levels rows -----------------------------------------------------
// Insert missing rows at the front of the levels array `o=[{pattern:`.
// Measured rows (Angela box + operator install): *agnes*/*nemotron* had NO
// row (served no levels); *mimo*v2.6* DOES have a row (levels incl. max) and
// *glm-5.3* has one (low/high/max) — those are left alone, never duplicated,
// so the front-insert order cannot shadow them.
const LVL_ANCHOR = 'o=[{pattern:';
// 0.6.5 re-serialized the levels table: the array variable was renamed and the
// first row gained a provider, so `o=[{pattern:` no longer exists. Anchor on the
// table's first row instead and insert right after its opening bracket.
const LVL_ANCHOR_065 = '[{provider:"antigravity",pattern:"*gemini-helium*",levels:d.CB}';
function tableInsertAt(src) {
  if (count(src, LVL_ANCHOR) === 1) return src.indexOf(LVL_ANCHOR) + 'o=['.length;
  if (count(src, LVL_ANCHOR_065) === 1) return src.indexOf(LVL_ANCHOR_065) + 1;
  return -1;
}
const LVL_ROWS = '{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},'
  + '{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},' + MARK;

const LVL_MIMO_OLD = '{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]}';
const LVL_MIMO_NEW = '{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]}';
const LVL_GLM52_OLD = '{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}';
const LVL_GLM52_NEW = '{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}';
const OLLAMA_MIMO = '{provider:"ollama",pattern:"*mimo*v2.6*"';
const OLLAMA_GLM52 = '{provider:"ollama",pattern:"*glm-5.2*"';

// D4-RESIDUAL: expected levels VALUES per row (full content, not prefix).
const ALL_LEVELS = '["none","low","medium","high","xhigh","max"]';
const HIGH_XHIGH = '["high","xhigh"]';
const LVL_MIMO_NEW_NOMARK = '{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]}';
const LVL_GLM52_OLL = '{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}';
const AGNES_NEW = '{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]}';
const NEMO_NEW = '{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]}';

// Extract levels array text for a row starting with `prefix`
// (prefix ends just before `,levels:`). Returns null when absent, or the
// raw levels payload (e.g. `["low"]`) for comparison to expected sets.
function rowLevels(src, prefix) {
  const i = src.indexOf(prefix);
  if (i === -1) return null;
  const m = src.slice(i + prefix.length).match(/^,levels:(\[[^\]]*\])/);
  return m ? m[1] : '(no levels array)';
}

// --- Effective-row resolution (D4R-2) --------------------------------------
// Parse the levels table `o=[...]` in order into rows {provider, pattern,
// levels, at} (at = offset of the row's `{` in src). Rows whose levels are
// not a plain string array (identifier spreads like `levels:n`, `caps:{…}`
// rows) are skipped - they owe nothing here, exactly as before.
// ponytail: regex over single-line minified rows as shipped; upgrade to a
// real parser if upstream emits multi-line/escaped/variable rows.
const ROW_RE = /\{(?:provider:"([^"]*)",)?pattern:"([^"]*)",levels:(\[[^\]]*\])\}/g;
function parseRows(src) {
  const rows = [];
  for (const m of src.matchAll(ROW_RE)) rows.push({ provider: m[1] || null, pattern: m[2], levels: m[3], at: m.index });
  return rows;
}
// Product glob (gH in 412.js / k in 539.js): split on `*`, escape literal
// parts, join `.*`, anchored, case-insensitive.
function globMatch(pattern, model) {
  const re = new RegExp('^' + pattern.split('*').map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('.*') + '$', 'i');
  return re.test(model);
}
// First-match over table order, mirroring
// `o.find(a=>(!a.provider||a.provider===c)&&match(a.pattern,b))`.
function effectiveRow(src, provider, model) {
  for (const r of parseRows(src)) {
    if ((!r.provider || r.provider === provider) && globMatch(r.pattern, model)) return r;
  }
  return null;
}
// Value check on the EFFECTIVE row for (provider, model): null when its
// values equal `want`, else a refusal naming the effective row by table
// offset (D4R-2: rows are cited by offset, not first indexOf(prefix)).
function effectiveReason(src, provider, model, label, want) {
  const r = effectiveRow(src, provider, model);
  if (!r) return `${label} effective row missing for ${provider}/${model} (want levels ${want})`;
  if (r.levels !== want) return `${label} EFFECTIVE row levels drift: expected ${want}, actual ${r.levels} (row at offset ${r.at}: provider=${r.provider || '(none)'} pattern=${JSON.stringify(r.pattern)})`;
  return null;
}

// agnes/nemotron rows with any levels values (for in-place correction).
const AGNES_RE = /\{pattern:"\*agnes\*",levels:\[[^\]]*\]\}/g;
const NEMO_RE = /\{pattern:"\*nemotron\*",levels:\[[^\]]*\]\}/g;
// D4R-2 correction: EVERY levels row for the target pattern is rewritten
// in place to the expected set - provider-less generic rows (the shadow
// risk) and rows qualified for the TARGET provider ('ollama'). Qualified
// rows of OTHER providers (opencode, codebuddy-cn, ...) keep their own
// values untouched: they never serve ollama, and rewriting them would
// clobber another provider's set. So whichever row wins first-match for
// ollama holds the expected values.
const MIMO_ANY_RE = /\{(?:provider:"(ollama)",)?pattern:"\*mimo\*v2\.6\*",levels:\[[^\]]*\]\}/g;
const GLM52_ANY_RE = /\{(?:provider:"(ollama)",)?pattern:"\*glm-5\.2\*",levels:\[[^\]]*\]\}/g;
function rewriteAny(src, re, genericRow, qualifiedRow) {
  return src.replace(re, (m, provider) => (provider ? qualifiedRow : genericRow));
}

// A chunk is levels-bearing when it carries the levels-table insert anchor
// or a shipped *mimo*v2.6*/glm-5.2 LEVELS row (…levels:[…]). The caps
// chunks also name those patterns with caps:{…} rows - those owe nothing.
// Only levels-bearing chunks owe the ollama rows; every other chunk
// (declared-caps, resolver, combo, caps tables) is unaffected.
function isLevelsBearing(src) {
  return src.includes(LVL_ANCHOR)
    || src.includes(LVL_ANCHOR_065)
    || src.includes('pattern:"*mimo*v2.6*",levels:[')
    || src.includes('pattern:"glm-5.2",levels:[');
}

// Value check for one finished row. `want` = exact expected levels text.
// Returns null when exact, else a refusal naming row + expected vs actual.
function valueReason(src, prefix, label, want) {
  const actual = rowLevels(src, prefix);
  if (actual === null) return `${label} row missing (want levels ${want})`;
  if (actual !== want) return `${label} levels drift: expected ${want}, actual ${actual}`;
  return null;
}

// QC N11-D2: agnes/nemotron rows are GENERIC patterns (*agnes*/*nemotron*),
// so they serve every provider. A provider-qualified row with the same
// pattern placed before the generic row wins first-match for ITS provider
// and serves its wrong values while a literal-prefix check on the generic
// row still passed. Check EVERY parsed row whose pattern serves the family
// (product glob semantics), citing each drifted row by offset with expected
// vs actual - never the first indexOf of the generic prefix.
function familyRowsReason(src, model, label, want) {
  const hitting = parseRows(src).filter((r) => globMatch(r.pattern, model));
  if (!hitting.length) return [`${label} row missing (no levels row serves ${model}; want levels ${want})`];
  return hitting
    .filter((r) => r.levels !== want)
    .map((r) => `${label} row levels drift: expected ${want}, actual ${r.levels} (row at offset ${r.at}: provider=${r.provider || '(none)'} pattern=${JSON.stringify(r.pattern)})`);
}

// D4 + D4-RESIDUAL refusal reasons for a levels-bearing chunk, [] when sound.
// PRE-check (unstamped): shipped-row shapes anchor the rewrite; existing
// ollama/agnes/nemotron rows with wrong VALUES are correctable in place
// (patchLevels rewrites them), so they are not pre-refusals - except a
// malformed/no-levels-array row, which cannot be safely identified.
// POST/stamped check: exact VALUES required - prefix presence never counts.
// Stamped chunks additionally owe agnes/nemotron presence.
function levelsRefusal(src) {
  if (!isLevelsBearing(src)) return [];
  const reasons = [];
  const stamped = src.includes(MARK);
  const hasMimo = src.includes(OLLAMA_MIMO);
  const hasGlm = src.includes(OLLAMA_GLM52);
  if (stamped && !hasMimo) reasons.push('stamped but no ollama *mimo*v2.6* row');
  if (stamped && !hasGlm) reasons.push('stamped but no ollama *glm-5.2* row');
  if (stamped) {
    // D4R-2: on a STAMPED chunk the EFFECTIVE row must hold the expected
    // values - a generic row inserted before the ollama row shadows it and
    // the marker must not pass while the served set drifted.
    const v1 = effectiveReason(src, 'ollama', 'mimo-v2.6-flash', 'ollama *mimo*v2.6*', ALL_LEVELS);
    if (v1) reasons.push(v1);
    const v2 = effectiveReason(src, 'ollama', 'glm-5.2', 'ollama *glm-5.2*', HIGH_XHIGH);
    if (v2) reasons.push(v2);
    if (!src.includes('*agnes*')) reasons.push('stamped but no *agnes* row');
    else reasons.push(...familyRowsReason(src, 'agnes-2.5-flash', '*agnes*', ALL_LEVELS));
    if (!src.includes('*nemotron*')) reasons.push('stamped but no *nemotron* row');
    else reasons.push(...familyRowsReason(src, 'nemotron-3.5-super-vl', '*nemotron*', ALL_LEVELS));
  }
  if (!hasMimo && count(src, LVL_MIMO_OLD) !== 1) {
    reasons.push(`no ollama *mimo*v2.6* row and shipped row not found exactly once (${count(src, LVL_MIMO_OLD)}x) - levels shape drift`);
  }
  if (!hasGlm && count(src, LVL_GLM52_OLD) !== 1) {
    reasons.push(`no ollama *glm-5.2* row and shipped codebuddy-cn glm-5.2 row not found exactly once (${count(src, LVL_GLM52_OLD)}x) - levels shape drift`);
  }
  // An ollama row present but without a parseable levels array cannot be
  // value-verified or safely rewritten - refuse rather than guess.
  if (hasMimo && rowLevels(src, OLLAMA_MIMO) === '(no levels array)') reasons.push('ollama *mimo*v2.6* row has no levels array (value unverifiable)');
  if (hasGlm && rowLevels(src, OLLAMA_GLM52) === '(no levels array)') reasons.push('ollama *glm-5.2* row has no levels array (value unverifiable)');
  if (!hasMimo || !hasGlm) {
    const wantsInsert = !src.includes('*agnes*') || !src.includes('*nemotron*');
    if (wantsInsert && tableInsertAt(src) === -1) {
      reasons.push(`levels insert anchor '${LVL_ANCHOR}' (or 0.6.5 table head) not found exactly once (${count(src, LVL_ANCHOR)}x / ${count(src, LVL_ANCHOR_065)}x)`);
    }
  }
  return reasons;
}

// Post-patch verification: after edits, every owed row must match expected
// VALUES exactly. Any mismatch refuses (caller writes nothing).
function levelsPostRefusal(src) {
  if (!isLevelsBearing(src)) return [];
  const reasons = [];
  // D4R-2: verify the EFFECTIVE row per (provider, model) with product
  // first-match semantics - a correct ollama row behind a wrong generic
  // row must refuse, never stamp.
  for (const [provider, model, label, want] of [
    ['ollama', 'mimo-v2.6-flash', 'ollama *mimo*v2.6*', ALL_LEVELS],
    ['ollama', 'glm-5.2', 'ollama *glm-5.2*', HIGH_XHIGH],
  ]) {
    const v = effectiveReason(src, provider, model, label, want);
    if (v) reasons.push(v);
  }
  // QC N11-D2: agnes/nemotron check EVERY serving row, not the generic
  // prefix - a provider-qualified shadow with wrong values must refuse.
  reasons.push(...familyRowsReason(src, 'agnes-2.5-flash', '*agnes*', ALL_LEVELS));
  reasons.push(...familyRowsReason(src, 'nemotron-3.5-super-vl', '*nemotron*', ALL_LEVELS));
  return reasons;
}

function patchLevelsRows(src) {
  let out = src;
  let changed = false;
  if (!out.includes(OLLAMA_MIMO) && count(out, LVL_MIMO_OLD) === 1) {
    out = out.replace(LVL_MIMO_OLD, LVL_MIMO_NEW.replace(MARK, ''));
    if (out !== src) changed = true;
  }
  // D4R-2: ALWAYS rewrite every *mimo*v2.6* levels row in place (generic
  // and qualified), not only when the ollama row is missing. A generic row
  // before the ollama row wins first-match for ollama, so leaving it makes
  // the effective served set wrong even with a correct ollama row behind it.
  // The generic row takes the all-levels set (the ollama-proven set); the
  // ollama row takes the same. Other providers' qualified rows untouched.
  {
    const fixed = rewriteAny(out, MIMO_ANY_RE, '{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]}', LVL_MIMO_NEW_NOMARK);
    if (fixed !== out) { out = fixed; changed = true; }
  }
  if (!out.includes(OLLAMA_GLM52) && count(out, LVL_GLM52_OLD) === 1) {
    out = out.replace(LVL_GLM52_OLD, LVL_GLM52_NEW);
    changed = true;
  }
  // D4R-2: same for glm-5.2 - every *glm-5.2* row corrected in place, so a
  // generic shadow row cannot serve ['high'] to ollama past a correct row.
  {
    const fixed = rewriteAny(out, GLM52_ANY_RE, '{pattern:"*glm-5.2*",levels:["high","xhigh"]}', LVL_GLM52_OLL);
    if (fixed !== out) { out = fixed; changed = true; }
  }
  return changed ? out + MARK : out;
}

function patchLevels(src) {
  let rowPatched = patchLevelsRows(src);
  // Correct wrong-valued agnes/nemotron rows in place (unstamped path:
  // patchFile already refused stamped drift; correction only pre-stamp).
  // ponytail: covers shipped-value correction; verify via post-check.
  const corrAg = rowPatched.replace(AGNES_RE, AGNES_NEW);
  const corrNe = corrAg.replace(NEMO_RE, NEMO_NEW);
  if (corrNe !== rowPatched) {
    rowPatched = corrNe.includes(MARK) ? corrNe : corrNe + MARK;
  }
  // QC N11-D2: provider-qualified agnes/nemotron rows with wrong values are
  // the shadow case - the generic row behind them would carry the pass
  // while the qualified row keeps serving its wrong set. Rewrite EVERY
  // levels row whose pattern serves the family (generic AND qualified) in
  // place, mirroring the mimo/glm-5.2 correction choice; the post-check
  // now verifies each of them, so a refused drift can never be stamped.
  // N11-D2 residue (#591): a provider-qualified row keeps its provider on
  // rewrite - a generic row carries the all-levels set for every provider,
  // but a qualified row's set belongs to that provider alone.
  for (const [rowRe, pattern, levels] of [
    [/\{(?:provider:"([^"]*)",)?pattern:"\*agnes\*",levels:\[[^\]]*\]\}/g, '*agnes*', ALL_LEVELS],
    [/\{(?:provider:"([^"]*)",)?pattern:"\*nemotron\*",levels:\[[^\]]*\]\}/g, '*nemotron*', ALL_LEVELS],
  ]) {
    rowPatched = rowPatched.replace(rowRe, (m, prov) => (prov
      ? `{provider:"${prov}",pattern:"${pattern}",levels:${levels}}`
      : `{pattern:"${pattern}",levels:${levels}}`));
  }
  const hasAg = rowPatched.includes('*agnes*');
  const hasNe = rowPatched.includes('*nemotron*');
  if (hasAg && hasNe) return rowPatched;
  let rows = '';
  if (!hasAg) rows += AGNES_NEW + ',';
  if (!hasNe) rows += NEMO_NEW + ',';
  rows += MARK;
  const at = tableInsertAt(rowPatched);
  if (at === -1) return rowPatched;
  return rowPatched.slice(0, at) + rows + rowPatched.slice(at);
}

function patchLevelsChecked(src) {
  const reasons = levelsRefusal(src);
  if (reasons.length) return { error: reasons.join('; ') };
  const out = patchLevels(src);
  // Verify VALUES after edits before any write/stamp (D4-RESIDUAL):
  // correction must have landed exactly; never stamp drifted values.
  const post = levelsPostRefusal(out);
  if (post.length) return { error: `post-patch value verification failed (${post.join('; ')}) - nothing written` };
  return { out };
}

// --- Edit 4: combos inherit thinking_levels ----------------------------------
// In the combo branch of buildModelsList, after capabilities are set, copy
// the first member's thinking_levels onto the combo entry.
const E4_OLD = 'let a=(0,z.aggregateComboCapabilities)(b.models,q,E);a&&(c.capabilities=a);';
const E4_NEW = 'let a=(0,z.aggregateComboCapabilities)(b.models,q,E);a&&(c.capabilities=a);'
  + 'for(let __m of b.models||[]){let __e=(0,A.k)(null,__m);if(Array.isArray(__e)&&__e.length){c.thinking_levels=__e;break}}' + MARK;
// 0.6.5: buildModelsList renamed the aggregate alias (y) and the combos map (u);
// the thinking-levels export is webpack module 72239 (`<alias>.k(provider, model)`).
const E4_065_RE = /let a=\(0,([A-Za-z_$][\w$]*)\.aggregateComboCapabilities\)\(b\.models,([A-Za-z_$][\w$]*),([A-Za-z_$][\w$]*)\);a&&\(c\.capabilities=a\);/;

function patchFile(src) {
  let out = src;
  let hits = 0;
  if (count(out, E1_OLD) === 1) { out = out.replace(E1_OLD, E1_NEW); hits++; }
  const m2 = out.match(E2_RE);
  if (m2 && count(out, m2[0]) === 1) { out = out.replace(E2_RE, E2_NEW); hits++; }
  for (const [re, target] of [[E2_065_T, 'e'], [E2_065_S, 'a']]) {
    const m = out.match(re);
    if (m && count(out, m[0]) === 1) {
      out = out.replace(re, (s, v) => s + declaredCapsTail(v, target) + MARK);
      hits++;
    }
  }
  // D4: a levels-bearing chunk whose rows drifted refuses as a whole -
  // no partial write with a MARK stamp over unpatched levels.
  const refusal = levelsRefusal(out);
  if (refusal.length) return { error: refusal.join('; ') };
  const before3 = out;
  out = patchLevels(out);
  if (isLevelsBearing(before3)) {
    const post = levelsPostRefusal(out);
    if (post.length) return { error: `post-patch value verification failed (${post.join('; ')})` };
  }
  if (out !== before3) hits++;
  if (count(out, E4_OLD) === 1) { out = out.replace(E4_OLD, E4_NEW); hits++; }
  else {
    const m4n = out.match(E4_065_RE);
    if (m4n && count(out, m4n[0]) === 1) {
      const lv = (out.match(/\b([A-Za-z_$][\w$]*)=c\(72239\)/) || [])[1];
      if (!lv) return { error: 'combo thinking-levels anchor found but the levels module alias c(72239) is missing' };
      out = out.replace(E4_065_RE, (m) => m
        + `for(let __m of b.models||[]){let __s=String(__m),__i=__s.indexOf("/"),__e=(0,${lv}.k)(__i>0?__s.slice(0,__i):null,__i>0?__s.slice(__i+1):__s);if(Array.isArray(__e)&&__e.length){c.thinking_levels=__e;break}}` + MARK);
      hits++;
    }
  }
  return { out, hits };
}

export function fixSourceText(src) { return patchFile(src); }

function processPkg(pkg, apply) {
  const dir = path.join(pkg, CHUNKS_REL);
  const patched = [];
  let found = 0;
  const names = fs.readdirSync(dir).filter((n) => n.endsWith('.js')).sort();
  // Pre-scan (D4): refuse the whole package before writing anything.
  // A levels-bearing chunk with drifted rows, or a stamped chunk missing
  // its ollama rows, makes the package undetermined - never false-fixed.
  const plan = [];
  for (const name of names) {
    const file = path.join(dir, name);
    const src = fs.readFileSync(file, 'utf8');
    if (src.includes(MARK)) {
      const refusal = levelsRefusal(src);
      if (refusal.length) return { error: `${file}: stamped but incomplete (${refusal.join('; ')})` };
      plan.push({ pending: false });
      continue;
    }
    const chk = patchLevelsChecked(src);
    if (chk.error) return { error: `${file}: ${chk.error} (nothing written)` };
    const r = patchFile(src);
    if (r.error) return { error: `${file}: ${r.error} (nothing written)` };
    plan.push({ file, pending: true, r });
  }
  for (const step of plan) {
    if (!step.pending || !step.r.hits) { if (!step.pending) found++; continue; }
    found++;
    const { file, r } = step;
    if (!apply) { patched.push(file); continue; }
    if (process.env.NINE_BACKUP_ORIG === '1' && !fs.existsSync(file + '.lvl-caps-orig')) {
      fs.copyFileSync(file, file + '.lvl-caps-orig');
    }
    const tmp = `${file}.lvl-tmp-${process.pid}.js`;
    fs.writeFileSync(tmp, r.out);
    try {
      execFileSync('node', ['--check', tmp], { stdio: 'pipe' });
    } catch {
      fs.rmSync(tmp, { force: true });
      return { error: `${file}: patched text fails node --check (restored, nothing written)` };
    }
    fs.renameSync(tmp, file);
    patched.push(file);
  }
  return { found, patched };
}

export function run(argv) {
  const check = argv.includes('--check');
  const quiet = argv.includes('--quiet');
  const say = (m) => { if (!quiet) console.log(m); };
  const undetermined = (m) => { console.error(`fix-9router-lvl-caps: UNDETERMINED - ${m}`); return 2; };
  const pi = argv.indexOf('--pkg');
  let pkgs;
  if (pi !== -1) {
    const d = argv[pi + 1];
    if (!d || !fs.existsSync(path.join(d, CHUNKS_REL))) return undetermined(`--pkg ${d || '(missing)'} has no ${CHUNKS_REL}`);
    pkgs = [d];
  } else {
    pkgs = findPkgs();
    if (!pkgs.length) return undetermined('no 9Router install found (checked NINE_ROUTER_NPM_PREFIX, ~/.local/share/999/npm, ~/.npm-global, %APPDATA%\\npm, npm root -g)');
  }
  let rc = 0;
  for (const pkg of pkgs) {
    let r;
    try { r = processPkg(pkg, !check); } catch (e) { return undetermined(`${pkg}: ${e.message}`); }
    if (r.error) return undetermined(r.error);
    if (!r.found) return undetermined(`${pkg}: no lvl-caps anchor in any chunk (bundle shape changed?)`);
    if (check) {
      say(`${pkg}: ${r.patched.length ? `${r.patched.length} chunk(s) need the lvl-caps patch` : 'lvl-caps patch present'}`);
      if (r.patched.length) rc = 3;
    } else if (r.patched.length) {
      say(`${pkg}: patched ${r.patched.length} chunk(s) ${MARK} - restart 9Router to load them`);
      rc = 10;
    } else {
      say(`${pkg}: lvl-caps patch already present, nothing to do`);
    }
  }
  return rc;
}

function selftest() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'fix-lvl-caps-'));
  const dir = path.join(tmp, CHUNKS_REL);
  fs.mkdirSync(dir, { recursive: true });
  const f1 = path.join(dir, '3100.js');
  const f2 = path.join(dir, '24.js');
  const f3 = path.join(dir, '7843.js');
  const f4 = path.join(dir, '7220.js');
  fs.writeFileSync(f1, `for(let b of x){let a={};${E1_OLD}}`);
  fs.writeFileSync(f2, 'function y(a,b,c,d){let j=("u"<typeof globalThis?w:globalThis.__9rCustomCapsSource||null)?.getDeclaredCaps(d,c);if(j)for(let a of Object.keys(j))"boolean"==typeof e[a]&&(e[a]=!0);return e}let s=[{pattern:"*nemotron*",caps:{}}];');
  fs.writeFileSync(f3, 'let o=[{pattern:"*deepseek-flash*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];');
  fs.writeFileSync(f4, `let a=(0,z.aggregateComboCapabilities)(b.models,q,E);a&&(c.capabilities=a);${''}`);
  let fails = 0;
  const t = (ok, name) => { console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}`); if (!ok) fails++; };
  const q = ['--pkg', tmp, '--quiet'];
  t(run(['--check', ...q]) === 3, '--check exits 3 when patch missing');
  t(!fs.readFileSync(f1, 'utf8').includes(MARK), '--check writes nothing');
  t(run(q) === 10, 'apply exits 10 (patched)');
  t(fs.readFileSync(f1, 'utf8').includes('a.contextWindow=b.contextWindow'), 'declared-caps edit carries contextWindow');
  t(fs.readFileSync(f2, 'utf8').includes('e.contextWindow=j.contextWindow'), 'resolver edit: declared window wins');
  const lvl = fs.readFileSync(f3, 'utf8');
  t(lvl.includes('*agnes*') && lvl.includes('*nemotron*'), 'levels rows for agnes + nemotron inserted');
  t(lvl.includes('{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]}'), 'shipped mimo row rewritten on disk (N11 r3)');
  t(lvl.includes('{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}'), 'ollama glm-5.2 row added on disk (N11 r3)');
  t(fs.readFileSync(f4, 'utf8').includes('c.thinking_levels='), 'combo inherits thinking_levels');
  for (const f of [f1, f2, f3, f4]) {
    try { execFileSync('node', ['--check', f], { stdio: 'pipe' }); t(true, `${path.basename(f)} parses`); }
    catch { t(false, `${path.basename(f)} parses`); }
  }
  t(!fs.readdirSync(dir).some((n) => n.includes('.lvl-caps-orig')), 'no backup by default (N8)');
  const b1 = fs.readFileSync(f1, 'utf8');
  t(run(q) === 0 && fs.readFileSync(f1, 'utf8') === b1, 'second apply is a no-op (exit 0)');
  t(run(['--check', ...q]) === 0, '--check after fix exits 0');
  // N11: existing mimo/glm rows are never duplicated or shadowed; a partial
  // file (agnes present, nemotron missing) gains only the nemotron row.
  const part = patchFile('let o=[{pattern:"*agnes*",levels:["none"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}];');
  t((part.out.match(/\*mimo\*v2\.6\*/g) || []).length === 1, 'existing mimo row kept exactly once');
  t((part.out.match(/\*agnes\*/g) || []).length === 1 && (part.out.match(/\*nemotron\*/g) || []).length === 1, 'partial file gains only the missing nemotron row');
  // N11 round 2 (QC D1): shipped 0.6.1 rows — non-opencode mimo lacks max,
  // glm-5.2 has no ollama row. Rewrite in place, never duplicate, idempotent.
  const shipped = 'let o=[{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{provider:"opencode",pattern:"*mimo*v2.6*",levels:["none","minimal","low","medium","high","xhigh","max"]},{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];';
  const fixed = patchFile(shipped);
  t(fixed.out.includes('{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]}'), 'shipped mimo row rewritten with max (N11 r2)');
  t((fixed.out.match(/pattern:"\*mimo\*v2\.6\*"/g) || []).length === 2, 'opencode mimo row untouched, no duplicate (N11 r2)');
  t(fixed.out.includes('{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}'), 'ollama glm-5.2 row added (N11 r2)');
  t((fixed.out.match(/pattern:"\*glm-5\.2\*"/g) || []).length === 1, 'glm-5.2 row exactly once (N11 r2)');
  const fixed2 = patchFile(fixed.out);
  t(fixed2.out === fixed.out && fixed2.hits === 0, 'levels row rewrite idempotent (N11 r2)');
  // N11 robust-shape: a pkg whose chunks carry NO anchor at all must be
  // undetermined (exit 2, loud), never a silent "already patched".
  const bare = fs.mkdtempSync(path.join(os.tmpdir(), 'fix-lvl-caps-bare-'));
  const bareDir = path.join(bare, CHUNKS_REL);
  fs.mkdirSync(bareDir, { recursive: true });
  fs.writeFileSync(path.join(bareDir, '9999.js'), 'let x=1;');
  t(run(['--check', '--pkg', bare, '--quiet']) === 2, 'anchorless pkg is undetermined (2), not silent pass');
  fs.rmSync(bare, { recursive: true, force: true });
  // N11 r3 (QC D4): chunk-shape drift on a levels-bearing chunk refuses
  // loudly (exit 2), writes nothing, stamps nothing - no false fixed.
  // (a) generic mimo row shape drifted (the QC repro).
  const drift = fs.mkdtempSync(path.join(os.tmpdir(), 'fix-lvl-caps-drift-'));
  const driftDir = path.join(drift, CHUNKS_REL);
  fs.mkdirSync(driftDir, { recursive: true });
  const driftFile = path.join(driftDir, '7843.js');
  const driftSrc = 'let o=[{pattern:"*deepseek-flash*",levels:["none","low"]},{pattern:"*mimo*v2.6*",levels:["none","minimal","low","medium","high"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];';
  fs.writeFileSync(driftFile, driftSrc);
  const e1File = path.join(driftDir, '3100.js');
  const e1Src = `for(let b of x){let a={};${E1_OLD}}`;
  fs.writeFileSync(e1File, e1Src);
  t(run(['--pkg', drift, '--quiet']) === 2, 'drifted mimo row: apply refuses (2), no false fixed');
  t(fs.readFileSync(driftFile, 'utf8') === driftSrc && !driftSrc.includes(MARK), 'drifted chunk untouched, no stamp');
  t(fs.readFileSync(e1File, 'utf8') === e1Src, 'clean sibling chunk untouched (pkg refused whole)');
  t(run(['--check', '--pkg', drift, '--quiet']) === 2, 'drifted pkg: --check refuses (2), never false present');
  // (b) codebuddy-cn glm-5.2 row shape drifted.
  const driftG = fs.mkdtempSync(path.join(os.tmpdir(), 'fix-lvl-caps-driftg-'));
  const driftGDir = path.join(driftG, CHUNKS_REL);
  fs.mkdirSync(driftGDir, { recursive: true });
  const driftGFile = path.join(driftGDir, '7843.js');
  const driftGSrc = 'let o=[{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high"]}];';
  fs.writeFileSync(driftGFile, driftGSrc);
  t(run(['--pkg', driftG, '--quiet']) === 2, 'drifted glm-5.2 row: apply refuses (2)');
  t(fs.readFileSync(driftGFile, 'utf8') === driftGSrc, 'drifted glm chunk untouched, no stamp');
  fs.rmSync(driftG, { recursive: true, force: true });
  // (c) levels table present but the o=[{pattern: insert anchor is gone.
  const driftA = fs.mkdtempSync(path.join(os.tmpdir(), 'fix-lvl-caps-drifta-'));
  const driftADir = path.join(driftA, CHUNKS_REL);
  fs.mkdirSync(driftADir, { recursive: true });
  const driftAFile = path.join(driftADir, '7843.js');
  const driftASrc = 'let o=[{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];'.replace('o=[', 'p=[');
  fs.writeFileSync(driftAFile, driftASrc);
  t(run(['--pkg', driftA, '--quiet']) === 2, 'missing insert anchor: apply refuses (2)');
  t(fs.readFileSync(driftAFile, 'utf8') === driftASrc, 'anchorless levels chunk untouched, no stamp');
  fs.rmSync(driftA, { recursive: true, force: true });
  // (d) half-fixed by the old code: MARK present, ollama rows missing.
  // The stamp must not pass as patched - refuse (2), never 0.
  const half = fs.mkdtempSync(path.join(os.tmpdir(), 'fix-lvl-caps-half-'));
  const halfDir = path.join(half, CHUNKS_REL);
  fs.mkdirSync(halfDir, { recursive: true });
  const halfFile = path.join(halfDir, '7843.js');
  const halfSrc = 'let o=[{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]}' + MARK + ',{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];';
  fs.writeFileSync(halfFile, halfSrc);
  t(run(['--check', '--pkg', half, '--quiet']) === 2, 'stamped-but-incomplete: --check refuses (2), never false present');
  t(run(['--pkg', half, '--quiet']) === 2, 'stamped-but-incomplete: apply refuses (2), never false fixed');
  t(fs.readFileSync(halfFile, 'utf8') === halfSrc, 'stamped-but-incomplete chunk untouched');
  fs.rmSync(half, { recursive: true, force: true });
  // N11 r4 (QC D4-RESIDUAL): row CONTENT verified, not prefix identity.
  // (e) stamped chunk edited after patching: ollama mimo levels narrowed
  // (no max) - marker + prefix present, values drifted. Refuse (2).
  const mkLevelsPkg = (src) => {
    const d = fs.mkdtempSync(path.join(os.tmpdir(), 'fix-lvl-caps-val-'));
    const dd = path.join(d, CHUNKS_REL);
    fs.mkdirSync(dd, { recursive: true });
    const f = path.join(dd, '7843.js');
    fs.writeFileSync(f, src);
    return { d, f };
  };
  const stampedMimoDrift = mkLevelsPkg('let o=[{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}' + MARK + '];');
  t(run(['--check', '--pkg', stampedMimoDrift.d, '--quiet']) === 2, 'stamped mimo value drift (no max): --check refuses (2)');
  t(run(['--pkg', stampedMimoDrift.d, '--quiet']) === 2, 'stamped mimo value drift: apply refuses (2), never false fixed');
  t(fs.readFileSync(stampedMimoDrift.f, 'utf8').includes('pattern:"*mimo*v2.6*",levels:["none","low","medium","high"]}'), 'stamped mimo drift chunk untouched');
  fs.rmSync(stampedMimoDrift.d, { recursive: true, force: true });
  // (f) stamped chunk, ollama glm-5.2 levels narrowed (no xhigh).
  const stampedGlmDrift = mkLevelsPkg('let o=[{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high"]}' + MARK + '];');
  t(run(['--check', '--pkg', stampedGlmDrift.d, '--quiet']) === 2, 'stamped glm-5.2 value drift (no xhigh): --check refuses (2)');
  t(run(['--pkg', stampedGlmDrift.d, '--quiet']) === 2, 'stamped glm-5.2 value drift: apply refuses (2)');
  t(fs.readFileSync(stampedGlmDrift.f, 'utf8').includes('pattern:"*glm-5.2*",levels:["high"]}'), 'stamped glm drift chunk untouched');
  fs.rmSync(stampedGlmDrift.d, { recursive: true, force: true });
  // (g) upstream ships its own ollama rows with WRONG values (unstamped):
  // corrected in place to expected sets, verified, only then stamped -
  // never stamped with drifted values (QC PROBE B shape verbatim).
  const upstream = mkLevelsPkg('let o=[{pattern:"*deepseek-flash*",levels:["none","low"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["low","medium","high"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high"]}];');
  t(run(['--check', '--pkg', upstream.d, '--quiet']) === 3, 'upstream wrong values: --check needs patch (3)');
  t(run(['--pkg', upstream.d, '--quiet']) === 10, 'upstream wrong values: apply patches (10)');
  const upLvl = fs.readFileSync(upstream.f, 'utf8');
  t(upLvl.includes('{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]}'), 'upstream mimo values corrected to all-levels incl max');
  t(upLvl.includes('{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}'), 'upstream glm-5.2 values corrected to high/xhigh');
  t(upLvl.includes(MARK), 'corrected upstream chunk stamped only after correction');
  t(run(['--check', '--pkg', upstream.d, '--quiet']) === 0, 'corrected pkg: --check 0 (values verified)');
  t(run(['--pkg', upstream.d, '--quiet']) === 0, 'corrected pkg: second apply no-op (0)');
  fs.rmSync(upstream.d, { recursive: true, force: true });
  // N11 r5 (QC D4R-2): the EFFECTIVE row is verified with product
  // first-match semantics. A provider-less generic row placed BEFORE the
  // ollama row shadows it - patch must correct the shadowing row too,
  // and a stamped chunk must refuse while the shadow serves wrong values.
  // (h) P9 shape: shipped generic mimo row kept, wrong ollama row after it.
  const shadowP9 = mkLevelsPkg('let o=[{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["low","medium","high"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];');
  t(run(['--pkg', shadowP9.d, '--quiet']) === 10, 'shadow P9 (wrong generic before wrong ollama): apply patches (10)');
  {
    const s = fs.readFileSync(shadowP9.f, 'utf8');
    const eff = effectiveRow(s, 'ollama', 'mimo-v2.6-flash');
    t(!!eff && eff.levels === '["none","low","medium","high","xhigh","max"]', 'shadow P9: EFFECTIVE mimo row corrected to all-levels incl max');
    t(run(['--check', '--pkg', shadowP9.d, '--quiet']) === 0, 'shadow P9: --check 0 after correction (effective verified)');
    t(run(['--pkg', shadowP9.d, '--quiet']) === 0, 'shadow P9: second apply no-op (0)');
  }
  fs.rmSync(shadowP9.d, { recursive: true, force: true });
  // (i) P13 shape: generic row wrong, ollama row ALREADY correct behind it.
  // The ollama row must not carry the pass - the generic shadow is corrected.
  const shadowP13 = mkLevelsPkg('let o=[{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];');
  t(run(['--pkg', shadowP13.d, '--quiet']) === 10, 'shadow P13 (wrong generic before correct ollama): apply patches (10)');
  {
    const s = fs.readFileSync(shadowP13.f, 'utf8');
    const eff = effectiveRow(s, 'ollama', 'mimo-v2.6-flash');
    t(!!eff && eff.levels === '["none","low","medium","high","xhigh","max"]', 'shadow P13: EFFECTIVE mimo row corrected (generic rewritten)');
    t(run(['--check', '--pkg', shadowP13.d, '--quiet']) === 0, 'shadow P13: --check 0 after correction');
  }
  fs.rmSync(shadowP13.d, { recursive: true, force: true });
  // (j) P11 shape: stamped, then a generic shadow row inserted BEFORE the
  // patched ollama row. --check/apply must refuse (2), never stamp-clean.
  const shadowP11 = mkLevelsPkg('let o=[{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*mimo*v2.6*",levels:["low","medium","high"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}' + MARK + '];');
  const p11Before = fs.readFileSync(shadowP11.f, 'utf8');
  t(run(['--check', '--pkg', shadowP11.d, '--quiet']) === 2, 'shadow P11 (stamped + generic inserted): --check refuses (2)');
  t(run(['--pkg', shadowP11.d, '--quiet']) === 2, 'shadow P11: apply refuses (2), never false fixed');
  t(fs.readFileSync(shadowP11.f, 'utf8') === p11Before, 'shadow P11: chunk untouched');
  fs.rmSync(shadowP11.d, { recursive: true, force: true });
  // (k) P12 shape: glm-5.2 generic shadow before a correct ollama row,
  // stamped chunk. Effective glm serves ['high'] - must refuse (2).
  const shadowP12 = mkLevelsPkg('let o=[{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*glm-5.2*",levels:["high"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}' + MARK + '];');
  const p12Before = fs.readFileSync(shadowP12.f, 'utf8');
  t(run(['--check', '--pkg', shadowP12.d, '--quiet']) === 2, 'shadow P12 (stamped glm generic shadow): --check refuses (2)');
  t(run(['--pkg', shadowP12.d, '--quiet']) === 2, 'shadow P12: apply refuses (2)');
  t(fs.readFileSync(shadowP12.f, 'utf8') === p12Before, 'shadow P12: chunk untouched');
  fs.rmSync(shadowP12.d, { recursive: true, force: true });
  // (l) UNSTAMPED glm generic shadow: corrected in place, effective verified.
  const shadowGlm = mkLevelsPkg('let o=[{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{pattern:"*glm-5.2*",levels:["high"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];');
  t(run(['--pkg', shadowGlm.d, '--quiet']) === 10, 'shadow glm unstamped (generic before codebuddy): apply patches (10)');
  {
    const s = fs.readFileSync(shadowGlm.f, 'utf8');
    const eff = effectiveRow(s, 'ollama', 'glm-5.2');
    t(!!eff && eff.levels === '["high","xhigh"]', 'shadow glm: EFFECTIVE glm-5.2 corrected to high/xhigh');
    t(run(['--check', '--pkg', shadowGlm.d, '--quiet']) === 0, 'shadow glm: --check 0 after correction');
  }
  fs.rmSync(shadowGlm.d, { recursive: true, force: true });
  // (m) QC N11-D2: a provider-QUALIFIED *agnes*/*nemotron* row with wrong
  // values placed before the generic row wins first-match and served its
  // wrong set while the old literal generic-prefix check passed. Stamped:
  // refuse (2), untouched. The generic-drift control stays refused (2).
  const agShadow = mkLevelsPkg('let o=[{provider:"agnes",pattern:"*agnes*",levels:["low"]},{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}' + MARK + '];');
  const agShadowBefore = fs.readFileSync(agShadow.f, 'utf8');
  t(run(['--check', '--pkg', agShadow.d, '--quiet']) === 2, 'agnes shadow (stamped, qualified row before generic): --check refuses (2)');
  t(run(['--pkg', agShadow.d, '--quiet']) === 2, 'agnes shadow: apply refuses (2), never false fixed');
  t(fs.readFileSync(agShadow.f, 'utf8') === agShadowBefore, 'agnes shadow: chunk untouched');
  fs.rmSync(agShadow.d, { recursive: true, force: true });
  const nemShadow = mkLevelsPkg('let o=[{provider:"openrouter",pattern:"*nemotron*",levels:["low"]},{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}' + MARK + '];');
  t(run(['--check', '--pkg', nemShadow.d, '--quiet']) === 2, 'nemotron shadow (stamped, openrouter row): --check refuses (2)');
  t(run(['--pkg', nemShadow.d, '--quiet']) === 2, 'nemotron shadow: apply refuses (2)');
  fs.rmSync(nemShadow.d, { recursive: true, force: true });
  // (n) same shadows CORRECT values: a stamped chunk carrying them is sound.
  const agOk = mkLevelsPkg('let o=[{provider:"agnes",pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}' + MARK + '];');
  t(run(['--check', '--pkg', agOk.d, '--quiet']) === 0, 'correct agnes shadow rows: --check 0 (values verified per row)');
  fs.rmSync(agOk.d, { recursive: true, force: true });
  // (o) UNSTAMPED qualified shadow: corrected in place to the full set, then
  // stamped only after the post-check verifies every serving row.
  const agFix = mkLevelsPkg('let o=[{provider:"agnes",pattern:"*agnes*",levels:["low"]},{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];');
  t(run(['--pkg', agFix.d, '--quiet']) === 10, 'unstamped agnes shadow: apply corrects and stamps (10)');
  {
    const s = fs.readFileSync(agFix.f, 'utf8');
    const rows = parseRows(s).filter((r) => r.pattern === '*agnes*');
    t(rows.length === 2 && rows.every((r) => r.levels === '["none","low","medium","high","xhigh","max"]'), 'unstamped agnes shadow: BOTH rows corrected to all-levels');
    t(rows.some((r) => r.provider === 'agnes'), 'unstamped agnes shadow: provider attribute preserved on rewrite (#591 residue)');
    t(run(['--check', '--pkg', agFix.d, '--quiet']) === 0, 'unstamped agnes shadow: --check 0 after correction');
  }
  fs.rmSync(agFix.d, { recursive: true, force: true });
  // (#591 residue) a provider-qualified nemotron row keeps its provider too.
  const neFix = mkLevelsPkg('let o=[{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{provider:"openrouter",pattern:"*nemotron*",levels:["low"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];');
  t(run(['--pkg', neFix.d, '--quiet']) === 10, 'unstamped nemotron shadow: apply corrects and stamps (10)');
  {
    const s = fs.readFileSync(neFix.f, 'utf8');
    const rows = parseRows(s).filter((r) => r.pattern === '*nemotron*');
    t(rows.length === 2 && rows.every((r) => r.levels === '["none","low","medium","high","xhigh","max"]'), 'unstamped nemotron shadow: BOTH rows corrected to all-levels');
    t(rows.some((r) => r.provider === 'openrouter'), 'unstamped nemotron shadow: provider attribute preserved on rewrite (#591 residue)');
    t(run(['--check', '--pkg', neFix.d, '--quiet']) === 0, 'unstamped nemotron shadow: --check 0 after correction');
  }
  fs.rmSync(neFix.d, { recursive: true, force: true });
  // 0.6.5 shapes (filed fault lvl-caps-anchor-gone-065): table starts with a
  // provider row under a renamed array, the resolver is a helper + two
  // consumers, and the combo branch renamed its aliases.
  const pkg065 = fs.mkdtempSync(path.join(os.tmpdir(), 'fix-lvl-caps-065-'));
  const dir065 = path.join(pkg065, CHUNKS_REL);
  fs.mkdirSync(dir065, { recursive: true });
  fs.writeFileSync(path.join(dir065, '5349.js'), `let g={};function j(){for(let b of x){let a={};${E1_OLD}}}j();`);
  fs.writeFileSync(path.join(dir065, '24.js'),
    'function S(a,b,c,d){let e=R(b,c,d);if(!e)return a;for(let b of Object.keys(e))"boolean"==typeof a[b]&&(a[b]=!0);return a}'
    + 'function T(a,b,c,d){let e={};let i=R(d,b,c);if(i)for(let a of Object.keys(i))"boolean"==typeof e[a]&&(e[a]=!0);return e}');
  fs.writeFileSync(path.join(dir065, '1835.js'),
    'let u=[{provider:"antigravity",pattern:"*gemini-helium*",levels:d.CB},'
    + '{provider:"opencode",pattern:"*mimo*v2.6*",levels:["none","minimal","low","medium","high","xhigh","max"]},'
    + '{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},'
    + '{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];function w(){return u.find(a=>!a.provider)}w();');
  fs.writeFileSync(path.join(dir065, '5891.js'),
    'let z=c(72239);function n(k,u,D){let s=[];for(let b of k){let c={};let a=(0,y.aggregateComboCapabilities)(b.models,u,D);a&&(c.capabilities=a);s.push(c)}return s}n();');
  t(run(['--check', '--pkg', pkg065, '--quiet']) === 3, '0.6.5 shapes: --check exits 3 when patch missing');
  t(run(['--pkg', pkg065, '--quiet']) === 10, '0.6.5 shapes: apply exits 10');
  const l065 = fs.readFileSync(path.join(dir065, '1835.js'), 'utf8');
  t(l065.startsWith('let u=[{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]}'),
    '0.6.5 levels rows inserted at the front of the renamed table');
  t(effectiveRow(l065, 'ollama', 'mimo-v2.6-flash')?.levels === ALL_LEVELS, '0.6.5 effective mimo row gains max');
  t(l065.includes('{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}'), '0.6.5 ollama glm-5.2 row added');
  const c24 = fs.readFileSync(path.join(dir065, '24.js'), 'utf8');
  t(c24.includes('i&&(Number.isFinite(i.contextWindow)&&(e.contextWindow=i.contextWindow)'), '0.6.5 catalog-caps consumer: declared window wins');
  t(c24.includes('e&&(Number.isFinite(e.contextWindow)&&(a.contextWindow=e.contextWindow)'), '0.6.5 provider-caps consumer: declared window wins');
  t(fs.readFileSync(path.join(dir065, '5349.js'), 'utf8').includes('Number.isFinite(b.contextWindow)&&(a.contextWindow=b.contextWindow)'), '0.6.5 declared-caps source carries contextWindow');
  t(fs.readFileSync(path.join(dir065, '5891.js'), 'utf8').includes('(0,z.k)(') && fs.readFileSync(path.join(dir065, '5891.js'), 'utf8').includes('c.thinking_levels=__e'), '0.6.5 combo inherits thinking_levels via module 72239');
  for (const n of ['5349.js', '24.js', '1835.js', '5891.js']) {
    try { execFileSync('node', ['--check', path.join(dir065, n)], { stdio: 'pipe' }); t(true, `0.6.5 ${n} parses`); }
    catch { t(false, `0.6.5 ${n} parses`); }
  }
  t(run(['--pkg', pkg065, '--quiet']) === 0, '0.6.5 shapes: second apply is a no-op (0)');
  t(run(['--check', '--pkg', pkg065, '--quiet']) === 0, '0.6.5 shapes: --check after apply exits 0');
  fs.rmSync(pkg065, { recursive: true, force: true });
  fs.rmSync(drift, { recursive: true, force: true });
  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(fails ? `selftest FAILED (${fails})` : 'selftest OK');
  return fails ? 1 : 0;
}

const realOrResolved = (p) => { try { return fs.realpathSync(p); } catch { return path.resolve(p); } };
if (process.argv[1] && realOrResolved(process.argv[1]) === realOrResolved(fileURLToPath(import.meta.url))) {
  const argv = process.argv.slice(2);
  try {
    process.exitCode = argv.includes('--selftest') ? selftest() : run(argv);
  } catch (e) {
    console.error(`fix-9router-lvl-caps: UNDETERMINED - ${e.message}`);
    process.exitCode = 2;
  }
}
