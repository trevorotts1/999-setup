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

// Real context windows by bare model id, from provider documentation as this
// repo records it (references/model-routing.md). Keyed by the id WITHOUT any
// provider prefix. An id not listed here keeps its existing window (whatever
// it is) and is only ever flagged, never guessed.
export const REAL_WINDOWS = Object.freeze({
  'deepseek-v4-flash': 1000000,
  'deepseek-v4.1-flash': 1000000,
  'agnes-2.5-flash': 256000,
  'agnes-2.5-pro': 256000,
  'agnes-3.0-flash': 1000000,
});

// Models whose 9Router catalog entries must carry reasoning + the five levels.
// Mirrors fix-9router-catalog.mjs FIX keys (contextWindow/maxOutput live there).
export const CATALOG_MODELS = Object.freeze(['deepseek-flash']);

// Models this setup registers as customNodes whose reasoning is OFF on
// purpose (the cheap no-thinking lane). Keyed "<nodeId>|<modelId>".
export const REASONING_OFF = new Set(['ds-light|deepseek-v4-flash']);

function levelsOk(v) {
  return Array.isArray(v) && LEVELS.every((l) => v.includes(l));
}

// The reasoning block every reasoning model must carry.
export function reasoningBlock() {
  return {
    reasoning: true,
    compat: { supportsReasoningEffort: true, supportedReasoningEfforts: [...LEVELS] },
  };
}

// Merge the reasoning block into a stored model object WITHOUT dropping
// anything: unknown fields and existing compat fields survive; existing
// levels are unioned (never narrowed). Returns { out, fixes[] }.
export function mergeReasoning(model, { off = false } = {}) {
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
  const want = [...LEVELS];
  const have = Array.isArray(compat.supportedReasoningEfforts) ? compat.supportedReasoningEfforts : [];
  const merged = [...new Set([...have, ...want])];
  if (!levelsOk(compat.supportedReasoningEfforts)) {
    compat.supportedReasoningEfforts = merged;
    compatFixed = true;
    fixes.push(`supportedReasoningEfforts=[${merged.join(',')}]`);
  }
  if (compatFixed || out.compat !== compat) out.compat = compat;
  return { out, fixes };
}

// Fix a missing or fake-default (128k) context window from the real-windows
// table. Any other existing positive window is kept untouched. Returns fixes[].
export function ensureWindow(model, modelId) {
  const fixes = [];
  const id = String(modelId || model.id || '').split('/').pop();
  const real = REAL_WINDOWS[id];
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
  const [, mid] = String(key).split('|');
  const off = REASONING_OFF.has(`${String(key).split('|')[0]}|${mid}`);
  const { out, fixes } = mergeReasoning(value, { off });
  if (!off) fixes.push(...ensureWindow(out, mid));
  return { out, fixes };
}

// Pure: ensure one compiled catalog entry string carries reasoning + levels.
// Entries look like: "deepseek-flash":{...contextWindow:1e6...} — fields are
// inserted only when absent; existing reasoning/levels are never narrowed.
export function ensureCatalogEntry(entry) {
  let e = entry;
  const fixes = [];
  if (!/\bcontextWindow\s*:/.test(e)) return { out: e, fixes }; // price table, not a catalog entry
  if (!/\breasoning\s*:/.test(e)) {
    e = e.replace(/:\{/, ':{reasoning:true,');
    fixes.push('reasoning=true');
  }
  if (!/\bsupportedReasoningEfforts\s*:/.test(e)) {
    const levels = LEVELS.map((l) => `'${l}'`).join(',');
    if (/\bcompat\s*:/.test(e)) {
      e = e.replace(/\bcompat\s*:\s*\{/, `compat:{supportedReasoningEfforts:[${levels}],supportsReasoningEffort:true,`);
    } else {
      e = e.replace(/\breasoning\s*:\s*true,?/, (m) => `${m.replace(/,$/, '')},compat:{supportsReasoningEffort:true,supportedReasoningEfforts:[${levels}]},`);
    }
    fixes.push(`supportedReasoningEfforts=[${LEVELS.join(',')}]`);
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
        const r = ensureCatalogEntry(entry);
        if (r.fixes.length) { stale++; fixesAll.push(`${key}: ${r.fixes.join('; ')}`); }
        return r.out;
      });
    }
    if (!apply || out === src) continue;
    if (!fs.existsSync(file + '.orig')) fs.copyFileSync(file, file + '.orig');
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
  console.log('SELFTEST OK');
  process.exit(0);
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  if (process.argv.includes('--selftest')) selftest();
  main().catch((e) => { console.error(`ensure-reasoning failed: ${e.message}`); process.exit(1); });
}
export default { LEVELS, REAL_WINDOWS, ensureKvModel, ensureCatalogEntry, mergeReasoning };
