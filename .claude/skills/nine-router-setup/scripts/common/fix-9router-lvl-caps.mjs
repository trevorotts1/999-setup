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
// file; a file without the anchor is skipped, never guessed):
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

// --- Edit 3: levels rows -----------------------------------------------------
// Insert missing rows at the front of the levels array `o=[{pattern:`.
// Measured rows (Angela box + operator install): *agnes*/*nemotron* had NO
// row (served no levels); *mimo*v2.6* DOES have a row (levels incl. max) and
// *glm-5.3* has one (low/high/max) — those are left alone, never duplicated,
// so the front-insert order cannot shadow them.
const LVL_ANCHOR = 'o=[{pattern:';
const LVL_ROWS = '{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},'
  + '{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},' + MARK;

const LVL_MIMO_OLD = '{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]}';
const LVL_MIMO_NEW = '{provider:"ollama",pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]}';
const LVL_GLM52_OLD = '{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}';
const LVL_GLM52_NEW = '{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]},{provider:"ollama",pattern:"*glm-5.2*",levels:["high","xhigh"]}';

function patchLevelsRows(src) {
  let out = src;
  let changed = false;
  const hasOllamaMimo = out.includes('{provider:"ollama",pattern:"*mimo*v2.6*"');
  const hasOllamaGlm52 = out.includes('{provider:"ollama",pattern:"*glm-5.2*"');
  if (!hasOllamaMimo && count(out, LVL_MIMO_OLD) === 1) {
    out = out.replace(LVL_MIMO_OLD, LVL_MIMO_NEW);
    changed = true;
  }
  if (!hasOllamaGlm52 && count(out, LVL_GLM52_OLD) === 1) {
    out = out.replace(LVL_GLM52_OLD, LVL_GLM52_NEW);
    changed = true;
  }
  return changed ? out + MARK : out;
}

function patchLevels(src) {
  const rowPatched = patchLevelsRows(src);
  const hasAg = rowPatched.includes('*agnes*');
  const hasNe = rowPatched.includes('*nemotron*');
  if (hasAg && hasNe) return rowPatched;
  let rows = '';
  if (!hasAg) rows += '{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]},';
  if (!hasNe) rows += '{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},';
  rows += MARK;
  const i = rowPatched.indexOf(LVL_ANCHOR);
  if (i === -1) return rowPatched;
  const at = i + 'o=['.length;
  return rowPatched.slice(0, at) + rows + rowPatched.slice(at);
}

// --- Edit 4: combos inherit thinking_levels ----------------------------------
// In the combo branch of buildModelsList, after capabilities are set, copy
// the first member's thinking_levels onto the combo entry.
const E4_OLD = 'let a=(0,z.aggregateComboCapabilities)(b.models,q,E);a&&(c.capabilities=a);';
const E4_NEW = 'let a=(0,z.aggregateComboCapabilities)(b.models,q,E);a&&(c.capabilities=a);'
  + 'for(let __m of b.models||[]){let __e=(0,A.k)(null,__m);if(Array.isArray(__e)&&__e.length){c.thinking_levels=__e;break}}' + MARK;

function patchFile(src) {
  let out = src;
  let hits = 0;
  if (count(out, E1_OLD) === 1) { out = out.replace(E1_OLD, E1_NEW); hits++; }
  const m2 = out.match(E2_RE);
  if (m2 && count(out, m2[0]) === 1) { out = out.replace(E2_RE, E2_NEW); hits++; }
  const before3 = out;
  out = patchLevels(out);
  if (out !== before3) hits++;
  if (count(out, E4_OLD) === 1) { out = out.replace(E4_OLD, E4_NEW); hits++; }
  return { out, hits };
}

export function fixSourceText(src) { return patchFile(src); }

function processPkg(pkg, apply) {
  const dir = path.join(pkg, CHUNKS_REL);
  const patched = [];
  let found = 0;
  for (const name of fs.readdirSync(dir)) {
    if (!name.endsWith('.js')) continue;
    const file = path.join(dir, name);
    const src = fs.readFileSync(file, 'utf8');
    if (src.includes(MARK)) { found++; continue; }
    const r = patchFile(src);
    if (!r.hits) continue;
    found++;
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
  fs.writeFileSync(f3, 'let o=[{pattern:"*deepseek-flash*",levels:["none","low","medium","high","xhigh","max"]}];');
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
  const part = patchFile('let o=[{pattern:"*agnes*",levels:["none"]},{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh","max"]}];');
  t((part.out.match(/\*mimo\*v2\.6\*/g) || []).length === 1, 'existing mimo row kept exactly once');
  t((part.out.match(/\*agnes\*/g) || []).length === 1 && (part.out.match(/\*nemotron\*/g) || []).length === 1, 'partial file gains only the missing nemotron row');
  // N11 round 2 (QC D1): shipped 0.6.1 rows — non-opencode mimo lacks max,
  // glm-5.2 has no ollama row. Rewrite in place, never duplicate, idempotent.
  const shipped = 'let o=[{provider:"opencode",pattern:"*mimo*v2.6*",levels:["none","minimal","low","medium","high","xhigh","max"]},{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];';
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
