#!/usr/bin/env node
// ensure-reasoning.mjs — reasoning-level guard for the 9Router model catalog.
//
// Every model entry 9Router serves must carry: reasoning ON, all five thinking
// levels (low, medium, high, xhigh, max), and its REAL context window — never
// the 128k catalog default. A 9Router update restores its shipped catalog
// (several entries at 128k, no thinking levels), which silently strips the
// levels from every box until this runs. Setup runs it once at the END; the
// claude-nine launcher re-runs it on every launch (same pattern as
// fix-9router-catalog.mjs), so an update can never leave a box stripped.
//
// Targets (all merge-only, unknown fields preserved):
//   1. The kv `customModels` rows this repo registers (Agnes, DS Light/Max,
//      NVIDIA-free) in ~/.9router/db/data.sqlite — existing rows are MERGED
//      (deep-merged per key), never replaced from a bare template.
//   2. The compiled catalog chunks (fix-9router-catalog.mjs FIX table): for
//      each FIX'd model the chunk entry must also carry thinking levels.
//      fix-9router-catalog.mjs owns contextWindow/maxOutput; this helper owns
//      reasoning + supportedReasoningEfforts, so the two never fight.
//
// Real windows come from provider metadata as this repo knows it
// (references/model-routing.md: DeepSeek V4 = 1,000,000). 128000 is treated
// as the WRONG default and replaced; any other existing value is kept.
//
// Contract:
//   - Already correct -> write NOTHING, print "already ensured: <n> models".
//   - Fixed           -> write, print one line per fix, exit 0.
//   - --check         -> print gaps, write nothing, exit 3 (0 when clean).
//     UNDETERMINED-window lines (no real window known, never guessed) are
//     printed as flags but are NOT gaps: they never block --check exit 0.
//   - DB/chunk missing -> name it, exit 0 (setup on a box without that store
//     is not a failure; the launcher re-runs when the store exists).
// Providers/modules importing this file get pure functions; CLI only when run
// directly. Zero dependencies, no network, no secrets, never prints values
// from the DB beyond model ids and field names.

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const LEVELS = Object.freeze(['low', 'medium', 'high', 'xhigh', 'max']);
export const WRONG_DEFAULT_WINDOW = 128000;

// N11: per-provider supported levels. Ollama Cloud's plugin hardcodes
// low/medium/high/max upstream, but its GLM 5.3 Flash catalog row serves
// low/high/max only — forcing xhigh/medium onto it is wrong. Keyed by
// "<providerPrefix>/<bareModelId>" (prefix from the kv key / served id);
// a provider-agnostic row for a bare id applies only when the provider is
// unknown. Anything not listed keeps LEVELS (the standing five-level rule).
// Round 2 (QC D1): the shipped 0.6.1 levels resolver (chunk 7843 module
// 72239) serves mimo-v2.6 without max (non-opencode row) and glm-5.2 via
// the zai format table ['thinking'] (no ollama row, thinkingCanDisable
// false strips none) — both measured live on the operator install. Table
// the real supported sets so `want` matches a correctly patched box;
// the chunk patch below rewrites the shipped rows to these same sets.
export const LEVELS_BY_MODEL = Object.freeze({
  'ollama/glm-5.3-flash': ['low', 'high', 'max'],
  'glm-5.3-flash': ['low', 'high', 'max'],
  'ollama/glm-5.2': ['high', 'xhigh'],
  'glm-5.2': ['high', 'xhigh'],
  'ollama/mimo-v2.6-flash': ['low', 'medium', 'high', 'xhigh', 'max'],
  'mimo-v2.6-flash': ['low', 'medium', 'high', 'xhigh', 'max'],
  'mimo-v2.6': ['low', 'medium', 'high', 'xhigh', 'max'],
});

// Supported levels for one model id, optionally provider-qualified.
// Returns a copy so callers can never mutate the table.
export function levelsFor(modelId, provider) {
  const raw = String(modelId || '');
  const bare = raw.split('/').pop();
  const prov = String(provider || (raw.includes('/') ? raw.split('/')[0] : '') || '');
  // Variant suffixes (`:cloud`, `:free`, ...) never change the supported set:
  // try the exact id, then suffix-stripped candidates (same walk as windows).
  let cur = bare;
  for (;;) {
    // QC N11-D1: when a provider IS known, only its provider-qualified row
    // applies; the bare row is the unknown-provider fallback (table comment).
    // Falling through to the bare row for a known provider rewrote foreign
    // rows (nvidia/openrouter z-ai/glm-5.3-flash) from five levels down to
    // [low,high,max], where every unlisted model must keep LEVELS.
    const hit = prov ? LEVELS_BY_MODEL[`${prov}/${cur}`] : LEVELS_BY_MODEL[cur];
    if (hit) return [...hit];
    if (!cur.includes(':')) break;
    cur = cur.slice(0, cur.lastIndexOf(':'));
  }
  return [...LEVELS];
}

// Served-shape normalization (N11 round 2, QC D1): 9Router's resolver
// prepends 'none' whenever thinkingCanDisable is not false (default true),
// and synthesizes 'minimal' for openai-format models. Neither is a
// reasoning EFFORT a client selects at the levels this repo checks, so the
// served check compares only the effort levels. Unknown extras serving
// ('ultra', 'thinking') stay in the set — a wrong-shape surface must still
// mismatch loudly, never normalize away.
export function servedEfforts(lv) {
  if (!Array.isArray(lv)) return null;
  return lv.filter((l) => l !== 'none' && l !== 'minimal');
}

export function levelsMatch(served, want) {
  const eff = servedEfforts(served);
  if (eff === null) return false;
  return eff.length === want.length && want.every((l) => eff.includes(l));
}

// Real context windows by bare model id, from provider documentation as this
// repo records it (references/model-routing.md). Keyed by the id WITHOUT any
// provider prefix. An id not listed here keeps its existing window (whatever
// it is) and is only ever flagged, never guessed.
export const REAL_WINDOWS = Object.freeze({
  'deepseek-v4-flash': 1000000,
  'deepseek-v4.1-flash': 1000000,
  // Ollama Cloud `show` (1048576, not the 1000000 catalog default) — N4.
  // QC round 2: live kv ids carry the ':cloud' suffix
  // ('glm-5.3-flash:cloud'); ensureWindow strips suffixes (below) AND both
  // forms are tabled so either lookup lands.
  'deepseek-v4.1-flash:1017': 1048576,
  'glm-5.3-flash': 1048576,
  'glm-5.3-flash:cloud': 1048576,
  'mimo-v2.6-flash': 1048576,
  'mimo-v2.6-flash:cloud': 1048576,
  // OpenRouter live catalog values — N4.
  'nemotron-3.5-super-vl:free': 1000000,
  'nemotron-3-nano-omni-30b-a3b-reasoning:free': 256000,
  // Bundle catalog key forms (openrouter/nvidia passthrough ids) — N4/N6.
  'nemotron-3.5-super-vl-free': 1048576,
  'nemotron-3-nano-omni-30b-a3b-reasoning': 256000,
  'nvidia/nemotron-3-nano-omni-30b-a3b-reasoning': 256000,
  'agnes-2.5-flash': 256000,
  'agnes-2.5-pro': 256000,
  'agnes-3.0-flash': 1000000,
});

// Strip a variant suffix (`:cloud`, `:free`, `:1017`, ...) for the table
// lookup. Returns candidates in priority order: exact id first, then the
// bare id, then the id with only its last :-segment removed repeatedly —
// deterministic, never a guess beyond suffix stripping.
export function windowCandidates(modelId) {
  const raw = String(modelId || '').split('/').pop();
  const out = [raw];
  let cur = raw;
  while (cur.includes(':')) {
    cur = cur.slice(0, cur.lastIndexOf(':'));
    if (!out.includes(cur)) out.push(cur);
  }
  return out;
}

// --- Served-listing expectation policy ---------------------------------------
// Exact window/level equality is a valid gate only for values THIS repo
// configures: the kv customModels windows it writes (declared windows below)
// and the level sets in LEVELS_BY_MODEL plus the *agnes*/*nemotron* rows the
// lvl-caps patch forces. Everything else in the /v1/models watch list is the
// provider's live catalog (Ollama and OpenRouter catalogs differ by plan and
// version); those are reported as served, never compared to a stale snapshot.
// Filed faults: test-nine-router-served-windows-stale and the 0.6.5 served-route test fault.
export const DECLARED_WINDOWS = Object.freeze({
  'agnes/agnes-2.5-flash': 256000,
  'agnes/agnes-2.5-pro': 256000,
});

// Expected window when the repo configures it, else undefined (provider catalog).
export function declaredWindow(id) {
  return DECLARED_WINDOWS[String(id || '')];
}

// True when levelsFor(id) comes from a repo-declared set (explicit
// LEVELS_BY_MODEL row for that provider, or the agnes/nemotron families the
// lvl-caps table rows own) rather than the generic five-level default.
export function declaredLevels(id) {
  const raw = String(id || '');
  const bare = raw.split('/').pop();
  const prov = raw.includes('/') ? raw.split('/')[0] : '';
  if (bare.includes('agnes') || bare.includes('nemotron')) return true;
  let cur = bare;
  for (;;) {
    if (prov ? LEVELS_BY_MODEL[`${prov}/${cur}`] : LEVELS_BY_MODEL[cur]) return true;
    if (!cur.includes(':')) break;
    cur = cur.slice(0, cur.lastIndexOf(':'));
  }
  return false;
}

// Models whose 9Router catalog entries must carry reasoning + the five levels.
// Mirrors fix-9router-catalog.mjs FIX keys (contextWindow/maxOutput live there).
export const CATALOG_MODELS = Object.freeze(['deepseek-flash']);

// Models this setup registers as customNodes whose reasoning is OFF on
// purpose (the cheap no-thinking lane). Keyed "<nodeId>|<modelId>".
export const REASONING_OFF = new Set(['ds-light|deepseek-v4-flash']);

function levelsOk(v, want = LEVELS) {
  return Array.isArray(v) && want.every((l) => v.includes(l));
}

// The reasoning block every reasoning model must carry.
export function reasoningBlock(modelId, provider) {
  return {
    reasoning: true,
    compat: { supportsReasoningEffort: true, supportedReasoningEfforts: levelsFor(modelId, provider) },
  };
}

// Merge the reasoning block into a stored model object WITHOUT dropping
// anything: unknown fields and existing compat fields survive. Levels are
// SET to the provider-supported set for this model (N11): a stored row that
// claims unsupported levels (e.g. xhigh on Ollama GLM 5.3 Flash) is
// corrected down, never unioned up — unioning is exactly how five levels
// got forced onto fewer-level providers. Returns { out, fixes[] }.
export function mergeReasoning(model, { off = false, modelId = '', provider = '' } = {}) {
  const out = { ...model };
  const fixes = [];
  if (off) {
    if (out.reasoning !== false) { out.reasoning = false; fixes.push('reasoning=false (deliberate no-thinking lane)'); }
    return { out, fixes };
  }
  if (out.reasoning !== true) { out.reasoning = true; fixes.push('reasoning=true'); }
  const compat = { ...(out.compat && typeof out.compat === 'object' ? out.compat : {}) };
  let compatFixed = false;
  if (compat.supportsReasoningEffort !== true) { compat.supportsReasoningEffort = true; compatFixed = true; }
  const want = levelsFor(modelId || out.id || '', provider || out.providerAlias || out.provider || '');
  const have = Array.isArray(compat.supportedReasoningEfforts) ? compat.supportedReasoningEfforts : [];
  const exact = have.length === want.length && want.every((l) => have.includes(l));
  if (!exact) {
    compat.supportedReasoningEfforts = want;
    compatFixed = true;
    fixes.push(`supportedReasoningEfforts=[${want.join(',')}]`);
  }
  if (compatFixed || out.compat !== compat) out.compat = compat;
  return { out, fixes };
}

// Fix a missing or fake-default (128k) context window from the real-windows
// table. Any other existing positive window is kept untouched. Returns fixes[].
export function ensureWindow(model, modelId) {
  const fixes = [];
  const id = String(modelId || model.id || '').split('/').pop();
  // N4 round 2: live Ollama Cloud ids are 'glm-5.3-flash:cloud' /
  // 'mimo-v2.6-flash:cloud'; the bare-id table missed them and kept 128000.
  // Exact id first, then suffix-stripped candidates.
  let real;
  for (const cand of windowCandidates(id)) {
    if (REAL_WINDOWS[cand] !== undefined) { real = REAL_WINDOWS[cand]; break; }
  }
  const cur = model.contextWindow;
  if (real === undefined) {
    if (!(typeof cur === 'number' && cur > 0)) fixes.push('contextWindow: UNDETERMINED (no real window known for this model — flagged, not guessed)');
    return fixes;
  }
  if (cur === WRONG_DEFAULT_WINDOW || !(typeof cur === 'number' && cur > 0)) {
    model.contextWindow = real;
    fixes.push(`contextWindow=${real} (was ${cur === undefined ? 'missing' : cur})`);
  }
  return fixes;
}

// Pure: merge one stored kv model value. `key` is "<nodeId>|<modelId>|llm".
export function ensureKvModel(key, value) {
  const [nodeId, mid] = String(key).split('|');
  const off = REASONING_OFF.has(`${nodeId}|${mid}`);
  const { out, fixes } = mergeReasoning(value, { off, modelId: mid, provider: nodeId });
  if (!off) fixes.push(...ensureWindow(out, mid));
  return { out, fixes };
}

// Pure: ensure one compiled catalog entry string carries reasoning + levels.
// Entries look like: "deepseek-flash":{...contextWindow:1e6...} — fields are
// inserted only when absent; existing reasoning/levels are never narrowed.
export function ensureCatalogEntry(entry, modelId = '') {
  let e = entry;
  const fixes = [];
  if (!/\bcontextWindow\s*:/.test(e)) return { out: e, fixes }; // price table, not a catalog entry
  const want = levelsFor(modelId);
  // N5: 9Router 0.6.x chunks are minified — `reasoning:!0` / `reasoning:!1`,
  // never `reasoning:true`. The old insert matched only the `true` form, so
  // its replace silently no-opped while the fix was still reported (a false
  // pass; --check exited 3 forever). Every fix below is pushed only when the
  // string actually changed.
  const minified = /\breasoning\s*:\s*!/.test(e);
  const on = minified ? '!0' : 'true';
  const mOff = e.match(/\breasoning\s*:\s*(!1|false)\b/);
  if (mOff) {
    const next = e.replace(/\breasoning\s*:\s*(?:!1|false)\b/, `reasoning:${on}`);
    if (next !== e) { e = next; fixes.push('reasoning=true'); }
  } else if (!/\breasoning\s*:/.test(e)) {
    const next = e.replace(/:\{/, `:{reasoning:${on},`);
    if (next !== e) { e = next; fixes.push('reasoning=true'); }
  }
  const levelsText = want.map((l) => `'${l}'`).join(',');
  const wantFix = `supportedReasoningEfforts=[${want.join(',')}]`;
  if (!/\bsupportedReasoningEfforts\s*:/.test(e)) {
    let next;
    if (/\bcompat\s*:/.test(e)) {
      next = e.replace(/\bcompat\s*:\s*\{/, `compat:{supportedReasoningEfforts:[${levelsText}],supportsReasoningEffort:${on},`);
    } else {
      const compatText = `compat:{supportsReasoningEffort:${on},supportedReasoningEfforts:[${levelsText}]}`;
      next = e.replace(/\breasoning\s*:\s*(?:!0|true)\b,?/, (m) => (m.endsWith(',') ? `${m}${compatText},` : `${m},${compatText},`));
    }
    if (next !== e) { e = next; fixes.push(wantFix); }
  } else if (modelId) {
    // N11: an existing levels array claiming unsupported levels is corrected
    // to the provider-supported set (xhigh never written where unsupported).
    const m = e.match(/\bsupportedReasoningEfforts\s*:\s*\[([^\]]*)\]/);
    if (m) {
      const have = m[1].split(',').map((s) => s.trim().replace(/^['"]|['"]$/g, '')).filter(Boolean);
      const exact = have.length === want.length && want.every((l) => have.includes(l));
      if (!exact) {
        const next = e.replace(/\bsupportedReasoningEfforts\s*:\s*\[[^\]]*\]/, `supportedReasoningEfforts:[${levelsText}]`);
        if (next !== e) { e = next; fixes.push(wantFix); }
      }
    }
  }
  return { out: e, fixes };
}

async function loadSqlite() {
  try { return (await import('node:sqlite')).default; } catch { return null; }
}

function kvPath() {
  return process.env.NINE_ROUTER_KV_DB || path.join(os.homedir(), '.9router', 'db', 'data.sqlite');
}

export function fixChunks(pkgDir, apply) {
  const dir = path.join(pkgDir, 'app', '.next-cli-build', 'server', 'chunks');
  if (!fs.existsSync(dir)) return { found: 0, stale: 0, patched: [], missing: true };
  let found = 0, stale = 0;
  const patched = [];
  const fixesAll = [];
  for (const name of fs.readdirSync(dir)) {
    if (!name.endsWith('.js')) continue;
    const file = path.join(dir, name);
    const src = fs.readFileSync(file, 'utf8');
    let out = src;
    for (const key of CATALOG_MODELS) {
      const re = new RegExp(`"${key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}":\\{[^{}]*\\}`, 'g');
      out = out.replace(re, (entry) => {
        if (!/\bcontextWindow\s*:/.test(entry)) return entry; // price table, not a catalog entry
        found++;
        const r = ensureCatalogEntry(entry, key);
        if (r.fixes.length) { stale++; fixesAll.push(`${key}: ${r.fixes.join('; ')}`); }
        return r.out;
      });
    }
    if (!apply || out === src) continue;
    // N8: .orig pristine copies are opt-in (no backups without asking).
    if (process.env.NINE_BACKUP_ORIG === '1' && !fs.existsSync(file + '.orig')) fs.copyFileSync(file, file + '.orig');
    const tmp = `${file}.tmp-${process.pid}`;
    fs.writeFileSync(tmp, out);
    fs.renameSync(tmp, file);
    patched.push(file);
  }
  return { found, stale, patched, fixesAll };
}

// ponytail: chunk dirs are found inline here (3 candidate prefixes) instead of
// importing findPkgs from fix-9router-catalog.mjs — add the npm-root-g fallback
// when a box installs 9Router somewhere else.
function pkgCandidates() {
  const home = os.homedir();
  const c = [];
  if (process.env.NINE_ROUTER_NPM_PREFIX) c.push(path.join(process.env.NINE_ROUTER_NPM_PREFIX, 'lib', 'node_modules', '9router'));
  c.push(path.join(home, '.local', 'share', '999', 'npm', 'lib', 'node_modules', '9router'));
  c.push(path.join(home, '.npm-global', 'lib', 'node_modules', '9router'));
  if (process.env.APPDATA) c.push(path.join(process.env.APPDATA, 'npm', 'node_modules', '9router'));
  return [...new Set(c)].filter((p) => fs.existsSync(path.join(p, 'app', '.next-cli-build', 'server', 'chunks')));
}

async function main() {
  const args = process.argv.slice(2);
  const check = args.includes('--check');
  if (args.some((a) => !['--check', '--quiet', '--selftest'].includes(a))) {
    console.error('usage: node ensure-reasoning.mjs [--check] [--quiet]');
    process.exit(2);
  }
  const quiet = args.includes('--quiet');
  const lines = [];
  const undetermined = [];

  // 1. kv customModels rows — merge into what is stored, never replace.
  const dbPath = kvPath();
  let kvChecked = 0;
  if (fs.existsSync(dbPath)) {
    const sqlite = await loadSqlite();
    if (!sqlite) {
      console.error(`ensure-reasoning: node:sqlite unavailable — cannot check ${dbPath} (Node >= 22.5 required)`);
    } else {
      const db = new sqlite.DatabaseSync(dbPath);
      try {
        const rows = db.prepare("SELECT key, value FROM kv WHERE scope = 'customModels'").all();
        const upd = db.prepare('UPDATE kv SET value = ? WHERE scope = ? AND key = ?');
        for (const row of rows) {
          let value;
          try { value = JSON.parse(row.value); } catch { lines.push(`UNPARSEABLE kv row ${row.key} — left untouched`); continue; }
          kvChecked++;
          const r = ensureKvModel(row.key, value);
          const real = r.fixes.filter((f) => !f.includes('UNDETERMINED'));
          const undet = r.fixes.filter((f) => f.includes('UNDETERMINED'));
          if (real.length) lines.push(`${row.key}: ${real.join('; ')}`);
          if (undet.length) undetermined.push(`${row.key}: ${undet.join('; ')}`);
          if (!check && JSON.stringify(r.out) !== JSON.stringify(value)) upd.run(JSON.stringify(r.out), 'customModels', row.key);
        }
      } finally { db.close(); }
    }
  }

  // 2. Compiled catalog chunks.
  let chunkFound = 0, chunkStale = 0;
  for (const pkg of pkgCandidates()) {
    const r = fixChunks(pkg, !check);
    chunkFound += r.found; chunkStale += r.stale;
    for (const f of r.fixesAll || []) lines.push(`catalog ${f}`);
  }

  const gaps = lines.length;
  if (check) {
    if (gaps) {
      console.log(lines.join('\n'));
      if (undetermined.length) console.log(undetermined.join('\n'));
      process.exit(3);
    }
    if (undetermined.length) console.log(undetermined.join('\n'));
    console.log(`OK: reasoning ensured (${kvChecked} kv models, ${chunkFound} catalog entries)`);
    process.exit(0);
  }
  if (!quiet) {
    if (gaps) console.log(lines.join('\n'));
    if (undetermined.length) console.log(undetermined.join('\n'));
    console.log(`ensured reasoning levels on ${kvChecked} kv models, ${chunkFound} catalog entries (${gaps} fix(es))`);
  }
  process.exit(0);
}

// Selftest: pure-function checks only (no filesystem, no DB). Exit 0 = pass.
function selftest() {
  const assert = (cond, msg) => { if (!cond) { console.error(`SELFTEST FAIL: ${msg}`); process.exit(1); } };
  const bare = { providerAlias: 'agnes', id: 'agnes-2.5-flash', type: 'llm', name: 'agnes-2.5-flash', custom: 'keep-me' };
  const r1 = ensureKvModel('agnes|agnes-2.5-flash|llm', bare);
  assert(r1.out.reasoning === true, 'reasoning restored');
  assert(levelsOk(r1.out.compat.supportedReasoningEfforts), 'five levels restored');
  assert(r1.out.contextWindow === 256000, 'real window set');
  assert(r1.out.custom === 'keep-me', 'unknown field preserved');
  const full = { ...r1.out };
  const r2 = ensureKvModel('agnes|agnes-2.5-flash|llm', full);
  assert(r2.fixes.length === 0 && JSON.stringify(r2.out) === JSON.stringify(full), 'idempotent on full entry');
  const fake = { ...r1.out, contextWindow: 128000 };
  const r3 = ensureKvModel('agnes|agnes-2.5-flash|llm', fake);
  assert(r3.out.contextWindow === 256000, '128k default replaced');
  const off = ensureKvModel('ds-light|deepseek-v4-flash|llm', { id: 'deepseek-v4-flash' });
  assert(off.out.reasoning === false, 'ds-light stays reasoning-off');
  const cat = ensureCatalogEntry('"deepseek-flash":{contextWindow:1e6,maxOutput:384e3}');
  assert(/\breasoning:true/.test(cat.out) && /\bsupportedReasoningEfforts/.test(cat.out), 'catalog entry gains reasoning');
  const cat2 = ensureCatalogEntry('"deepseek-flash":{input:.14}');
  assert(cat2.fixes.length === 0, 'price table untouched by pure helper');
  // N5: minified 0.6.x chunk form — reasoning:!0 present, compat absent.
  // The old pattern matched only `reasoning:true` and reported a fix that
  // never landed; the output must actually carry the compat block now.
  const mini = ensureCatalogEntry('"deepseek-flash":{vision:!0,reasoning:!0,thinkingFormat:"deepseek",contextWindow:128e3,maxOutput:64e3}');
  assert(/supportsReasoningEffort:!0/.test(mini.out) && /supportedReasoningEfforts:\['low','medium','high','xhigh','max'\]/.test(mini.out), 'minified entry gains compat (N5)');
  assert(mini.fixes.length === 1, 'minified entry reports exactly the compat fix');
  const mini2 = ensureCatalogEntry(mini.out);
  assert(mini2.fixes.length === 0 && mini2.out === mini.out, 'minified entry idempotent');
  const miniOff = ensureCatalogEntry('"deepseek-flash":{reasoning:!1,contextWindow:128e3}');
  assert(/reasoning:!0/.test(miniOff.out) && /supportedReasoningEfforts/.test(miniOff.out), 'reasoning:!1 flipped to !0 with compat (N5)');
  // N4: real windows for the models the fresh-Mac run missed.
  assert(ensureKvModel('ollama|deepseek-v4.1-flash:1017|llm', { id: 'deepseek-v4.1-flash:1017', contextWindow: 128000 }).out.contextWindow === 1048576, 'deepseek-v4.1-flash:1017 window 1048576 (N4)');
  assert(ensureKvModel('ollama|glm-5.3-flash|llm', { id: 'glm-5.3-flash', contextWindow: 128000 }).out.contextWindow === 1048576, 'glm-5.3-flash window 1048576 (N4)');
  assert(ensureKvModel('ollama|mimo-v2.6-flash|llm', { id: 'mimo-v2.6-flash', contextWindow: 128000 }).out.contextWindow === 1048576, 'mimo-v2.6-flash window 1048576 (N4)');
  assert(ensureKvModel('openrouter|nemotron-3.5-super-vl:free|llm', { id: 'nemotron-3.5-super-vl:free', contextWindow: 128000 }).out.contextWindow === 1000000, 'nemotron-3.5-super-vl:free window 1000000 (N4)');
  assert(ensureKvModel('openrouter|nemotron-3-nano-omni-30b-a3b-reasoning:free|llm', { id: 'nemotron-3-nano-omni-30b-a3b-reasoning:free', contextWindow: 128000 }).out.contextWindow === 256000, 'nemotron-3-nano-omni:free window 256000 (N4)');
  // N4 round 2: live Ollama Cloud kv ids carry ':cloud' — the exact ids QC
  // proved kept 128000 under the bare-id table.
  assert(ensureKvModel('ollama|glm-5.3-flash:cloud|llm', { id: 'glm-5.3-flash:cloud', contextWindow: 128000 }).out.contextWindow === 1048576, 'glm-5.3-flash:cloud window 1048576 (N4 r2)');
  assert(ensureKvModel('ollama|mimo-v2.6-flash:cloud|llm', { id: 'mimo-v2.6-flash:cloud', contextWindow: 128000 }).out.contextWindow === 1048576, 'mimo-v2.6-flash:cloud window 1048576 (N4 r2)');
  assert(ensureKvModel('ollama|glm-5.3-flash:cloud|llm', { id: 'glm-5.3-flash:cloud' }).out.contextWindow === 1048576, 'missing window filled for :cloud id (N4 r2)');
  // N11: per-provider levels — Ollama GLM 5.3 Flash = low/high/max only.
  const glm = ensureKvModel('ollama|glm-5.3-flash|llm', { id: 'glm-5.3-flash', contextWindow: 1048576 });
  assert(JSON.stringify(glm.out.compat.supportedReasoningEfforts) === JSON.stringify(['low', 'high', 'max']), 'ollama glm-5.3-flash gets low/high/max only (N11)');
  const glmCloud = ensureKvModel('ollama|glm-5.3-flash:cloud|llm', { id: 'glm-5.3-flash:cloud' });
  assert(!glmCloud.out.compat.supportedReasoningEfforts.includes('xhigh') && !glmCloud.out.compat.supportedReasoningEfforts.includes('medium'), ':cloud form never gets xhigh/medium (N11)');
  const glmOver = ensureKvModel('ollama|glm-5.3-flash|llm', { id: 'glm-5.3-flash', compat: { supportedReasoningEfforts: ['low', 'medium', 'high', 'xhigh', 'max'] } });
  assert(glmOver.out.compat.supportedReasoningEfforts.length === 3 && glmOver.fixes.some((f) => f.includes('[low,high,max]')), 'stored five levels corrected DOWN to supported three (N11)');
  const glmAgain = ensureKvModel('ollama|glm-5.3-flash|llm', glm.out);
  assert(glmAgain.fixes.filter((f) => f.includes('supportedReasoningEfforts')).length === 0, 'glm levels idempotent (N11)');
  assert(JSON.stringify(levelsFor('agnes-2.5-flash', 'agnes')) === JSON.stringify([...LEVELS]), 'unlisted model keeps five levels (N11)');
  const catGlm = ensureCatalogEntry('"glm-5.3-flash":{reasoning:!0,contextWindow:128e3}', 'glm-5.3-flash');
  assert(/supportedReasoningEfforts:\['low','high','max'\]/.test(catGlm.out) && !catGlm.out.includes('xhigh'), 'catalog entry for glm gets three levels (N11)');
  const catGlmOver = ensureCatalogEntry('"glm-5.3-flash":{reasoning:!0,compat:{supportedReasoningEfforts:[\'low\',\'medium\',\'high\',\'xhigh\',\'max\']},contextWindow:128e3}', 'glm-5.3-flash');
  assert(/supportedReasoningEfforts:\['low','high','max'\]/.test(catGlmOver.out), 'catalog five levels corrected to three (N11)');
  // N11 round 2 (QC D1): shipped resolver serves mimo without max and
  // glm-5.2 via the zai table — table the real sets, never force five.
  assert(JSON.stringify(levelsFor('ollama/mimo-v2.6-flash')) === JSON.stringify(['low', 'medium', 'high', 'xhigh', 'max']), 'mimo-v2.6-flash gains max via table (N11 r2)');
  assert(JSON.stringify(levelsFor('ollama/mimo-v2.6-flash:cloud')) === JSON.stringify(['low', 'medium', 'high', 'xhigh', 'max']), 'mimo :cloud form keeps max (N11 r2)');
  assert(JSON.stringify(levelsFor('glm-5.2')) === JSON.stringify(['high', 'xhigh']), 'bare glm-5.2 keeps its row (N11 r2)');
  // N11-D1 (QC): a KNOWN provider with no provider-qualified row keeps the
  // standing five levels - the bare row is the UNKNOWN-provider fallback.
  // The operator kv carries nvidia|z-ai/glm-5.3-flash and
  // openrouter|z-ai/glm-5.3-flash verbatim today; this PR narrowed them to
  // [low,high,max]. Bare fallback for an UNKNOWN provider still works.
  assert(JSON.stringify(levelsFor('z-ai/glm-5.3-flash', 'nvidia')) === JSON.stringify([...LEVELS]), 'known provider without a row keeps five levels (N11-D1)');
  assert(JSON.stringify(levelsFor('z-ai/glm-5.3-flash', 'openrouter')) === JSON.stringify([...LEVELS]), 'openrouter foreign glm row keeps five levels (N11-D1)');
  const nvKv = ensureKvModel('nvidia|z-ai/glm-5.3-flash|llm', { id: 'z-ai/glm-5.3-flash', compat: { supportedReasoningEfforts: [...LEVELS] } });
  assert(JSON.stringify(nvKv.out.compat.supportedReasoningEfforts) === JSON.stringify([...LEVELS]) && !nvKv.fixes.some((f) => f.includes('supportedReasoningEfforts')), 'nvidia kv round-trip does not touch levels (N11-D1)');
  const orKv = ensureKvModel('openrouter|z-ai/glm-5.3-flash|llm', { id: 'z-ai/glm-5.3-flash', compat: { supportedReasoningEfforts: [...LEVELS] } });
  assert(JSON.stringify(orKv.out.compat.supportedReasoningEfforts) === JSON.stringify([...LEVELS]) && !orKv.fixes.some((f) => f.includes('supportedReasoningEfforts')), 'openrouter kv round-trip does not touch levels (N11-D1)');
  const mimoKv = ensureKvModel('ollama|mimo-v2.6-flash|llm', { id: 'mimo-v2.6-flash' });
  assert(mimoKv.out.compat.supportedReasoningEfforts.includes('max'), 'mimo kv row carries max (N11 r2)');
  const glm52Kv = ensureKvModel('ollama|glm-5.2|llm', { id: 'glm-5.2' });
  assert(JSON.stringify(glm52Kv.out.compat.supportedReasoningEfforts) === JSON.stringify(['high', 'xhigh']), 'glm-5.2 kv row trimmed to high/xhigh (N11 r2)');
  // Served normalization: 'none'/'minimal' never mismatch; wrong efforts do.
  assert(levelsMatch(['none', 'low', 'medium', 'high', 'xhigh', 'max'], [...LEVELS]) === true, 'served none+five matches five (N11 r2)');
  assert(levelsMatch(['none', 'minimal', 'low', 'medium', 'high', 'xhigh'], [...LEVELS]) === false, 'served missing max still mismatches (N11 r2)');
  assert(levelsMatch(['low', 'high', 'max'], ['low', 'high', 'max']) === true, 'glm served three matches (N11 r2)');
  assert(levelsMatch(['low', 'medium', 'high', 'xhigh'], ['low', 'medium', 'high', 'xhigh', 'max']) === false, 'mimo shipped no-max mismatches until chunk patch adds max (N11 r2)');
  assert(levelsMatch(['thinking'], ['high', 'xhigh']) === false, 'zai thinking-only surface mismatches (N11 r2)');
  assert(levelsMatch(null, [...LEVELS]) === false, 'unreported levels never claim a match (N11 r2)');
  // Served-expectation policy: exact only where the repo configures the value.
  assert(declaredWindow('agnes/agnes-2.5-flash') === 256000 && declaredWindow('ollama/gemma4:31b') === undefined, 'declared windows: agnes only, provider catalog models reported');
  assert(declaredLevels('ollama/glm-5.3-flash') && declaredLevels('ollama/glm-5.3-flash:cloud') && declaredLevels('ollama/mimo-v2.6-flash:cloud') && declaredLevels('agnes/agnes-2.5-flash') && declaredLevels('openrouter/nvidia/nemotron-3.5-super-vl:free'), 'declared levels: explicit table rows, suffixes, agnes/nemotron');
  assert(!declaredLevels('ollama/kimi-k2.6') && !declaredLevels('ollama/gemma4:31b') && !declaredLevels('ollama/deepseek-v4.1-flash'), 'declared levels: provider-only models stay informational');
  console.log('SELFTEST OK');
  process.exit(0);
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  if (process.argv.includes('--selftest')) selftest();
  main().catch((e) => { console.error(`ensure-reasoning failed: ${e.message}`); process.exit(1); });
}
export default { LEVELS, LEVELS_BY_MODEL, levelsFor, servedEfforts, levelsMatch, REAL_WINDOWS, windowCandidates, ensureKvModel, ensureCatalogEntry, mergeReasoning, DECLARED_WINDOWS, declaredWindow, declaredLevels };
