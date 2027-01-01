#!/usr/bin/env node
// configure-nine-router.mjs — idempotent provider/routing/combos configuration
// through the 9Router management API. Verified against 9router 0.5.45; surface
// re-verified 0.5.50 on 2026-08-08.
//
// Reads credentials from environment variables (set by the platform orchestrator
// from API docs.md, kept in memory only). Never prints keys.
//
// Required env:
//   NINEROUTER_BASE            e.g. http://127.0.0.1:20128
//   NINEROUTER_DASHBOARD_PW    current dashboard password (initial or stored)
//   DEEPSEEK_API_KEY           (optional — skips DeepSeek if absent)
//   OLLAMA_API_KEY             (optional — skips Ollama if absent)
//   AGNES_API_KEY              (optional — skips Agnes if absent)
//   OPENROUTER_API_KEY         (optional — skips OpenRouter if absent; failures never block the other providers)
//   NINE_DEEPSEEK_ROUTE        direct (default) | openrouter. openrouter routes every DeepSeek
//                              lane to openrouter/deepseek/deepseek-v4.1-flash with
//                              OPENROUTER_API_KEY; no direct DeepSeek provider is created.
//   NINEROUTER_CLI_TOKEN       (optional) machine-local x-9r-cli-token; preferred over the
//                              dashboard password when it works, password is the fallback
//   OLLAMA_PLAN                20|100 (N9 canonical; legacy free/pro/max normalized)
//   AGNES_PLAN                 free|40|100 (N9 canonical; legacy starter/plus/pro normalized)
//   DEEPSEEK_FLASH_VARIANT     (optional) ollama-0731 override
//
// Outputs a JSON report on stdout with NO secrets.
//
// Flags:
//   --update-combos            overwrite the model list of combos that already exist.
//                              Without it an existing combo (and its strategy) is NEVER
//                              touched; only missing combos are created.
//
// Members with no key are omitted from every combo (no Agnes key = no Agnes member).

import { execFileSync } from "node:child_process";
import { NineRouterClient, DEFAULT_INITIAL_PASSWORD } from "./nine-router-api.mjs";
import { ensureKvModel, LEVELS, levelsFor, levelsMatch, declaredWindow, declaredLevels } from "./ensure-reasoning.mjs";
import { isKnownModel, unrecognizedModelWarning } from "./model-id.mjs";

const BASE = process.env.NINEROUTER_BASE || "http://127.0.0.1:20128";
// N9: canonical plan vocabulary (credential-contract.md + capacity-resolver.sh):
// OLLAMA_PLAN 20|100, AGNES_PLAN free|40|100. Legacy words normalize here too
// so a direct helper invocation with an old API docs.md still agrees.
const PLAN_RAW = process.env.OLLAMA_PLAN || "100";
const PLAN = PLAN_RAW === "free" ? "20" : (PLAN_RAW === "pro" || PLAN_RAW === "max") ? "100" : PLAN_RAW;
const AGNES_PLAN_RAW = process.env.AGNES_PLAN || "free";
const AGNES_PLAN = AGNES_PLAN_RAW === "starter" ? "free" : AGNES_PLAN_RAW === "plus" ? "40" : AGNES_PLAN_RAW === "pro" ? "100" : AGNES_PLAN_RAW;
const FLASH_VARIANT = process.env.DEEPSEEK_FLASH_VARIANT || "";
const OVERRIDE_0731 = FLASH_VARIANT === "ollama-0731";
const DS_ROUTE = process.env.NINE_DEEPSEEK_ROUTE || "direct";
const OR_DS = DS_ROUTE === "openrouter";
const OR_DS_MODEL = "deepseek/deepseek-v4.1-flash";
const UPDATE_COMBOS = process.argv.includes("--update-combos");

const RESOLVED_ROUTES = {};

function planToConcurrency(plan) {
  switch (plan) {
    case "20": case "free": return 2;
    case "100": case "max": case "pro":
    default: return 8;
  }
}

// The kv table lives in 9Router's local sqlite and has no management endpoint, so
// the model registrations below write to it directly. There is no cross-platform
// sqlite CLI guaranteed to exist, so prefer Node's built-in sqlite (Node 22.5+)
// and fall back to the platform python. Returns null only if BOTH are missing.
function resolvePython() {
  if (process.platform === "win32") {
    const probes = [["python"], ["py", "-3"]];
    for (const args of probes) {
      try {
        execFileSync(args[0], [...args.slice(1), "-c", "import sqlite3"], { stdio: "ignore" });
        return { args };
      } catch { /* try next */ }
    }
    return null;
  }
  try {
    execFileSync("/usr/bin/python3", ["-c", "import sqlite3"], { stdio: "ignore" });
    return { args: ["/usr/bin/python3"] };
  } catch {
    try {
      execFileSync("python3", ["-c", "import sqlite3"], { stdio: "ignore" });
      return { args: ["python3"] };
    } catch { return null; }
  }
}

// node:sqlite is only available on Node 22.5+; a STATIC import of it fails
// hard on older Node (ERR_UNKNOWN_BUILTIN_MODULE) before any fallback can
// run — CI's Node 20 proved that (QC round-2 CI catch). Load it dynamically
// at module scope instead: absent module -> hasNodeSqlite false, python
// fallback below carries registration. The top-level await is safe here
// (ESM entry, no importer waits on the namespace synchronously).
let sqlite = null;
try { sqlite = (await import("node:sqlite")).default; } catch { sqlite = null; }
const hasNodeSqlite = !!sqlite;

// Merge the reasoning guard into a stored kv row value (never a bare template):
// unknown fields survive, existing levels are unioned, a 128k default window
// is replaced by the real one. Returns the value to store + the fixes applied.
function mergeKvValue(key, storedValue) {
  try {
    const parsed = JSON.parse(storedValue);
    const { out, fixes } = ensureKvModel(key, parsed);
    return { value: JSON.stringify(out), fixes, parsed: out };
  } catch {
    return { value: storedValue, fixes: ["UNPARSEABLE — left untouched"], parsed: null };
  }
}

// Write custom-model kv rows (INSERT OR REPLACE — idempotent) for the given node.
// Tries Node's built-in sqlite first, then the platform python. A silent failure
// here would make the model registry silently miss the custom node, so when BOTH
// fail this logs a loud warning and returns false (callers still downgrade-grace).
function kvRegisterModels(nodeId, models) {
  const dbPath = `${process.env.HOME}/.9router/db/data.sqlite`;
  // MERGE, never replace: read any existing row first and merge the template
  // into it, then run the reasoning guard — unknown fields an operator added
  // (windows, limits, notes) survive every re-run, and reasoning/levels/window
  // are restored when a 9Router update stripped them.
  const readExisting = (db) => {
    const get = db.prepare("SELECT value FROM kv WHERE scope = 'customModels' AND key = ?");
    const m = new Map();
    for (const mid of models) {
      const key = `${nodeId}|${mid}|llm`;
      const row = get.get(key);
      if (row) { const r = mergeKvValue(key, row.value); m.set(key, { value: r.value, fixes: r.fixes }); }
    }
    return m;
  };
  const rows = models.map((mid) => ({
    scope: "customModels",
    key: `${nodeId}|${mid}|llm`,
    value: JSON.stringify({ providerAlias: nodeId, id: mid, type: "llm", name: mid }, null, 0),
  }));

  const fixLines = [];
  const runSqlite3 = (db) => {
    const existing = readExisting(db);
    const insert = db.prepare("INSERT OR REPLACE INTO kv(scope,key,value) VALUES(?,?,?)");
    for (const r of rows) {
      const ex = existing.get(r.key);
      if (ex) {
        if (ex.fixes.length) fixLines.push(`${r.key}: ${ex.fixes.join("; ")}`);
        insert.run(r.scope, r.key, ex.value);  // merged+guarded value just read — byte-stable no-op when clean
      } else {
        const guarded = ensureKvModel(r.key, JSON.parse(r.value));
        if (guarded.fixes.length) fixLines.push(`${r.key}: ${guarded.fixes.join("; ")}`);
        insert.run(r.scope, r.key, JSON.stringify(guarded.out));
      }
    }
  };

  if (hasNodeSqlite) {
    try {
      const db = new sqlite.DatabaseSync(dbPath);
      try { runSqlite3(db); } finally { db.close(); }
      kvRegisterModels.lastFixes = fixLines;
      return true;
    } catch (e) {
      console.error(`configure-nine-router: WARNING: kv registration via node:sqlite failed for ${nodeId} (${dbPath}): ${e.message}`);
    }
  }

  const py = resolvePython();
  if (py) {
    // The python fallback cannot run the JS guard, so pass the guarded
    // template values in via env (already merged for new rows here; existing
    // rows are left untouched on this path — ensure-reasoning.mjs at setup
    // END owns their merge when node:sqlite is unavailable).
    const guardedRows = rows.map((r) => ({ key: r.key, value: JSON.stringify(ensureKvModel(r.key, JSON.parse(r.value)).out) }));
    const script = `
import sqlite3, os, json
db = sqlite3.connect(os.path.expanduser("~/.9router/db/data.sqlite"))
guarded = json.loads(os.environ["KV_GUARDED_ROWS"])
for row in guarded:
    existing = db.execute("SELECT value FROM kv WHERE scope='customModels' AND key=?", (row["key"],)).fetchone()
    if existing is None:
        db.execute("INSERT OR REPLACE INTO kv(scope,key,value) VALUES(?,?,?)", ("customModels", row["key"], row["value"]))
db.commit()
print(f"registered {len(guarded)} models")
`;
    try {
      execFileSync(py.args[0], [...py.args.slice(1), "-c", script], {
        env: { ...process.env, KV_GUARDED_ROWS: JSON.stringify(guardedRows) },
        encoding: "utf-8",
        stdio: ["ignore", "pipe", "pipe"],
      });
      kvRegisterModels.lastFixes = [];
      return true;
    } catch (e) {
      console.error(`configure-nine-router: WARNING: kv registration via python failed for ${nodeId} (${dbPath}): ${e.message}`);
    }
  } else {
    console.error(`configure-nine-router: WARNING: no sqlite-capable python or node:sqlite available — kv registration SKIPPED for ${nodeId} (${dbPath})`);
  }
  return false;
}

function err(msg, code = 1) {
  console.error(`configure-nine-router: ${msg}`);
  process.exit(code);
}

async function main() {
  const client = new NineRouterClient(BASE);

  // 1. Login with the dashboard password.
  if (!["direct", "openrouter"].includes(DS_ROUTE)) err(`NINE_DEEPSEEK_ROUTE must be direct or openrouter (got '${DS_ROUTE}')`);
  if (OR_DS && !process.env.OPENROUTER_API_KEY) err("NINE_DEEPSEEK_ROUTE=openrouter needs OPENROUTER_API_KEY");

  // Prefer the machine-local CLI token when one is supplied and accepted; fall back
  // to the dashboard password (default path, unchanged).
  let login = null;
  let dashboardPw = null;
  let authPath = "dashboard-password";
  if (process.env.NINEROUTER_CLI_TOKEN) {
    client.useCliToken(process.env.NINEROUTER_CLI_TOKEN);
    try {
      await client.getSettings();
      login = { success: true, mustChangePassword: false };
      authPath = "cli-token";
    } catch {
      client.useCliToken(null);
      console.error("configure-nine-router: CLI token not accepted - falling back to the dashboard password");
    }
  }
  if (!login) {
    dashboardPw = process.env.NINEROUTER_DASHBOARD_PW;
    if (!dashboardPw) err("NINEROUTER_DASHBOARD_PW not set");
    login = await client.login(dashboardPw).catch((e) =>
      err(`dashboard login failed: ${e.message}. If you changed the dashboard password, re-run with NINEROUTER_DASHBOARD_PW=<your password>.`)
    );
    if (!login.success) err("dashboard login rejected");
  }

  // N10: set a real dashboard password when the box still runs the factory
  // default. PATCH /api/settings {newPassword, currentPassword} (verified in
  // the 0.6.1 settings route: hashes newPassword when currentPassword checks
  // out; with no stored password any currentPassword other than the factory
  // default is refused, so the factory default is sent). The generated
  // password arrives via env (NINEROUTER_SET_PASSWORD, set by setup-macos.sh
  // from Keychain/0600-file storage) and is NEVER printed here — the report
  // carries hasPassword only. A box whose owner already changed the password
  // (login above used it, mustChangePassword false) is left untouched: this
  // is first-run hardening, not rotation. Local-only bind (127.0.0.1) is
  // enforced by setup before this runs.
  const report = { providers: {}, combos: {}, capacity: {}, routes: {}, plan: { ollama: PLAN, agnes: AGNES_PLAN }, auth: authPath, deepseekRoute: DS_ROUTE };
  const settings = await client.getSettings();
  // Real 9Router (verified 0.6.1 live) returns `hasPassword` on
  // /api/settings and NO `password` key — reading settings.password made
  // every box report hasPassword:false and falsely claim "factory default
  // still in effect" on owner boxes (QC round 3). Read the real field;
  // keep the legacy key as a fallback for older routers only.
  report.hasPassword = !!(settings.hasPassword ?? settings.password);
  const wantedPw = process.env.NINEROUTER_SET_PASSWORD || "";
  if (!report.hasPassword && wantedPw && authPath === "dashboard-password") {
    try {
      await client.patchSettings({ newPassword: wantedPw, currentPassword: dashboardPw || DEFAULT_INITIAL_PASSWORD });
      report.hasPassword = true;
      report.dashboardPasswordSet = "set (stored by setup, never printed)";
    } catch (e) {
      report.dashboardPasswordSet = `failed: ${e.message}`;
    }
  } else if (!report.hasPassword) {
    report.dashboardPasswordSet = "skipped (no NINEROUTER_SET_PASSWORD supplied; factory default still in effect)";
  } else {
    report.dashboardPasswordSet = "kept (owner-set password untouched)";
  }

  // 2. Create/reuse the local API key.
  let apiKey = null;
  {
    const keys = await client.listKeys();
    const existing = keys.find((k) => k.name === "BlackCEO Claude Code");
    if (existing && existing.key) {
      apiKey = existing.key;
      report.localApiKey = "reused";
    } else if (existing) {
      // Listed key may be masked; we need the raw value, and create is not an
      // option while a same-named key already exists (POST would either
      // duplicate it or the dashboard would reject it). Continuing with
      // apiKey=null here would let every one of the 9 verification probes
      // below fail with 401 while the script still exits 0 — a "complete"
      // run with every lane silently unverified. Hard-stop instead.
      err(
        "a local API key named 'BlackCEO Claude Code' exists but its value cannot be read — delete it in the dashboard Keys page and re-run.",
        3
      );
    } else {
      const created = await client.createKey("BlackCEO Claude Code");
      apiKey = created.key;
      report.localApiKey = "created";
    }
  }
  client.apiKey = apiKey;

  // Ensure the default model is set on every provider connection so the router
  // always has an explicit model for bare "provider/model" requests. Uses the
  // management API (PUT /api/providers/<id> with defaultModel); idempotent.
  const ensureDefaultModel = async (connection, defaultModel) => {
    if (!connection) return "no-connection";
    try {
      await client.patchProvider(connection.id, { defaultModel });
      return "set";
    } catch (e) {
      console.error(`configure-nine-router: WARNING: defaultModel set failed for ${connection.id}: ${e.message}`);
      return "failed";
    }
  };

  // 4. Providers.
  const nodes = await client.listProviderNodes();
  const providers = await client.listProviders();

  // `providers` is fetched once at the start, so a connection created after that
  // is not in the array and a defaultModel lookup on it would silently miss.
  // Refresh in place (splice keeps every closure referencing `providers` seeing
  // the fresh data) after each creation, before the defaultModel lookups.
  const refreshProviders = async () => {
    const fresh = await client.listProviders();
    providers.splice(0, providers.length, ...fresh);
  };

  const deepseekKey = process.env.DEEPSEEK_API_KEY;
  const ollamaKey = process.env.OLLAMA_API_KEY;
  const agnesKey = process.env.AGNES_API_KEY;

  // DeepSeek Direct only when a key exists AND the route is not openrouter.
  const dsDirect = !!deepseekKey && !OR_DS;
  if (!dsDirect) {
    report.providers.deepseek = OR_DS ? "skipped (DeepSeek route = openrouter)" : "skipped (no DEEPSEEK_API_KEY)";
  }
  if (!ollamaKey) report.providers.ollama = "skipped (no OLLAMA_API_KEY)";
  if (!agnesKey) report.providers.agnes = "skipped (no AGNES_API_KEY)";

  if (dsDirect) {
    const existing = providers.find((p) => p.provider === "deepseek");
    if (existing) {
      // Real repair-on-rerun (README: "running it again repairs and
      // updates"): PUT the current key every run rather than silently
      // ignoring a rotated key on an existing connection.
      await client.updateProvider(existing.id, { provider: "deepseek", apiKey: deepseekKey, name: "DeepSeek Direct" });
      report.providers.deepseek = "reused (key refreshed)";
    } else {
      await client.createProvider({ provider: "deepseek", apiKey: deepseekKey, name: "DeepSeek Direct" });
      report.providers.deepseek = "created";
      await refreshProviders();  // new connection is not in the stale `providers` array
    }
    // Native DeepSeek Direct connection default model (producer of the flash route).
    const dsConn = providers.find((p) => p.provider === "deepseek");
    report.providers.deepseek += `, defaultModel=${await ensureDefaultModel(dsConn, "deepseek-v4-flash")}`;
  }

  if (ollamaKey) {
    const existing = providers.find((p) => p.provider === "ollama");
    if (existing) {
      await client.updateProvider(existing.id, { provider: "ollama", apiKey: ollamaKey, name: "Ollama Cloud" });
      report.providers.ollama = "reused (key refreshed)";
    } else {
      await client.createProvider({ provider: "ollama", apiKey: ollamaKey, name: "Ollama Cloud" });
      report.providers.ollama = "created";
      await refreshProviders();  // new connection is not in the stale `providers` array
    }
    // ollama-CUSTOM connection default model (kimi-k2.6, the vision lane).
    const ollamaConn = providers.find((p) => p.provider === "ollama");
    report.providers.ollama += `, defaultModel=${await ensureDefaultModel(ollamaConn, "kimi-k2.6")}`;
  }

  // Agnes: built-in provider connection FIRST (N2), then the custom node.
  // 9Router 0.6.2 ships a built-in `agnes` provider; the `agnes/` prefix
  // resolves to IT, not to the custom node below, and 404s with
  // "No active credentials for provider: agnes" until a built-in connection
  // holding the key exists. On older routers with no built-in agnes slug
  // this create can fail — that is non-fatal (the custom node still serves
  // agnes/* there), recorded honestly in the report.
  if (agnesKey) {
    try {
      const builtIn = providers.find((p) => p.provider === "agnes");
      if (builtIn) {
        await client.updateProvider(builtIn.id, { provider: "agnes", apiKey: agnesKey, name: "Agnes AI (built-in)" });
        report.providers.agnesBuiltin = "reused (key refreshed)";
      } else {
        await client.createProvider({ provider: "agnes", apiKey: agnesKey, name: "Agnes AI (built-in)" });
        report.providers.agnesBuiltin = "created";
        await refreshProviders();
      }
      const agnesBuiltinConn = providers.find((p) => p.provider === "agnes");
      report.providers.agnesBuiltin += `, defaultModel=${await ensureDefaultModel(agnesBuiltinConn, "agnes-2.5-flash")}`;
    } catch (e) {
      report.providers.agnesBuiltin = `unavailable: ${e.message} (custom node below still serves agnes/* on routers without the built-in)`;
    }
  }

  // Agnes: custom OpenAI-compatible node + paired connection.
  if (agnesKey) {
    let agnesNode = nodes.find((n) => n.prefix === "agnes");
    if (!agnesNode) {
      const created = await client.createProviderNode({
        name: "Agnes AI",
        prefix: "agnes",
        type: "openai-compatible",
        apiType: "chat",
        baseUrl: "https://apihub.agnes-ai.com/v1",
      });
      agnesNode = created;
      report.providers.agnes = "node-created";
    } else {
      report.providers.agnes = "node-reused";
    }
    const agnesConn = providers.find((p) => p.provider === agnesNode.id);
    if (!agnesConn) {
      await client.createProvider({ provider: agnesNode.id, apiKey: agnesKey, name: "Agnes AI" });
      report.providers.agnes += ", connection-created";
      await refreshProviders();  // new connection is not in the stale `providers` array
    } else {
      // Real repair-on-rerun: PUT the current key rather than silently
      // ignoring a rotated AGNES_API_KEY on an existing connection.
      await client.updateProvider(agnesConn.id, { provider: agnesNode.id, apiKey: agnesKey, name: "Agnes AI" });
      report.providers.agnes += ", connection-reused (key refreshed)";
    }
    // Agnes connection default model (refetch above guarantees a fresh lookup).
    const agnesConnFresh = providers.find((p) => p.provider === agnesNode.id);
    report.providers.agnes += `, defaultModel=${await ensureDefaultModel(agnesConnFresh, "agnes-2.5-flash")}`;

    // Register ALL THREE Agnes models in the kv table so the model registry knows
    // them for custom nodes. There is no management endpoint for kv writes, so
    // this is done directly against 9Router's local sqlite (INSERT OR REPLACE
    // keeps this idempotent) — via node:sqlite when available, else the platform
    // python (Windows uses `python`/`py -3`, macOS /usr/bin/python3). nodeId is
    // the custom node id, which is the connection's provider id.
    const agnesKv = kvRegisterModels(agnesNode.id, ["agnes-2.5-flash", "agnes-2.5-pro"]);
    report.providers.agnes += agnesKv ? ", kv-models-registered" : ", kv-models-FAILED";
  }

  // OpenRouter: OPTIONAL. Built-in apikey provider (slug "openrouter", verified
  // 0.5.50: thinkingFormat openai, live modelsFetcher, passthroughModels) — every
  // catalog model routes as openrouter/<vendor>/<model> once this connection exists.
  const openrouterKey = process.env.OPENROUTER_API_KEY;
  if (openrouterKey) {
    try {
      const existing = providers.find((p) => p.provider === "openrouter");
      if (existing) {
        await client.updateProvider(existing.id, { provider: "openrouter", apiKey: openrouterKey, name: "OpenRouter" });
        report.providers.openrouter = "reused (key refreshed)";
      } else {
        await client.createProvider({ provider: "openrouter", apiKey: openrouterKey, name: "OpenRouter" });
        report.providers.openrouter = "created";
      }
    } catch (e) {
      report.providers.openrouter = `error: ${e.message}`;
    }
  } else {
    report.providers.openrouter = "skipped (no OPENROUTER_API_KEY)";
    // Per the operator: still set up the NVIDIA-free provider and request the key
    // — never silently skip. The key is required for the fusion panel member.
  }

  // NVIDIA-free custom node (openrouter-nvidia-free) — the fusion panel's third
  // member. Built when an OpenRouter key exists; otherwise recorded as missing
  // so the completion report can request the key from the user.
  let nvidiaNode = null;
  if (openrouterKey) {
    try {
      nvidiaNode = nodes.find((n) => n.prefix === "openrouter-nvidia-free");
      if (!nvidiaNode) {
        nvidiaNode = await client.createProviderNode({
          name: "OpenRouter Nvidia Free",
          prefix: "openrouter-nvidia-free",
          type: "openai-compatible",
          apiType: "chat",
          baseUrl: "https://openrouter.ai/api/v1",
        });
        await client.createProvider({ provider: nvidiaNode.id, apiKey: openrouterKey, name: "OpenRouter Nvidia Free" });
        await ensureDefaultModel({ id: nvidiaNode.id }, "nvidia/nemotron-3-ultra-550b-a55b:free");
        kvRegisterModels(nvidiaNode.id, ["nvidia/nemotron-3-ultra-550b-a55b:free"]);
        report.providers.nvidiaFree = "created";
      } else {
        report.providers.nvidiaFree = "reused";
      }
    } catch (e) {
      report.providers.nvidiaFree = `error: ${e.message}`;
    }
  } else {
    report.providers.nvidiaFree = "MISSING_KEY — request the user's OpenRouter API key";
  }

  // 5. Route strings are built from the provider IDs validated against the live
  //    catalogs (resolve-models.mjs ran first). Use the exact returned IDs.
  let resolved = {};
  try { resolved = JSON.parse(process.env.RESOLVED_MODELS || "{}"); } catch {}

  // resolve-models.mjs --all never fails the process on a per-lane error - it
  // embeds the message in .errors and exits 0, so a bad key or dead lane was
  // previously silently swallowed here (falling through to the hardcoded
  // fallback catalogs below), turning the "never substitute models" gate into
  // a no-op. DeepSeek/Ollama/Agnes are mandatory, so any resolution error on
  // those three is fatal at this preflight step, named, instead of a confusing
  // 401 later. OpenRouter is OPTIONAL: its resolution error is captured and
  // reported honestly on its own line later, never fatal here.
  const allErrors = resolved.errors || [];
  const openrouterResolveError = allErrors.find((m) => m.startsWith("openrouter:")) || "";
  const mandatoryErrors = allErrors.filter((m) => !m.startsWith("openrouter:"));
  if (mandatoryErrors.length) err("live catalog resolution failed: " + mandatoryErrors.join("; "));

  // Assert each lane's model is present in the resolved catalog (defense in depth).
  const has = (list, id) => Array.isArray(list) && list.includes(id);
  const dsIds = resolved.deepseek || ["deepseek-v4-flash", "deepseek-v4.1-flash"];
  const olIds = resolved.ollama || ["glm-5.2", "kimi-k2.6", "minimax-m3", "gemma4:31b"];
  const agIds = resolved.agnes || ["agnes-2.5-flash"];

  if (dsDirect && (!has(dsIds, "deepseek-v4-flash") || !has(dsIds, "deepseek-v4.1-flash"))) {
    err("live DeepSeek catalog does not contain deepseek-v4-flash / deepseek-v4.1-flash");
  }
  if (ollamaKey && (!has(olIds, "glm-5.2") || !has(olIds, "kimi-k2.6"))) {
    err("live Ollama catalog does not contain glm-5.2 / kimi-k2.6");
  }
  if (agnesKey && !has(agIds, "agnes-2.5-flash")) {
    err("live Agnes catalog does not contain agnes-2.5-flash");
  }
  if (OR_DS) {
    // Never substitute: the exact OpenRouter id must be in the live catalog.
    if (openrouterResolveError) err("OpenRouter DeepSeek route: " + openrouterResolveError);
    if (!has(resolved.openrouter?.ids, OR_DS_MODEL)) {
      err(`live OpenRouter catalog does not contain ${OR_DS_MODEL}`);
    }
  }
  if (OVERRIDE_0731 && !has(olIds, "deepseek-v4.1-flash")) {
    err("DEEPSEEK_FLASH_VARIANT=ollama-0731 is set but the live Ollama catalog lacks deepseek-v4.1-flash");
  }

  // DS Light and DS Max: two custom OpenAI-compatible DeepSeek nodes for explicit
  // thinking control (deterministic provider-level wiring instead of the (max)
  // suffix). DS Light (deepseek-v4-flash) is the cheap no-thinking Haiku lane; DS
  // Max (deepseek-v4-flash) forces max thinking for Opus — the operator's verified
  // canary config (DS Max = DeepSeek v4 FLASH + max, NOT pro). Reuse existing
  // nodes with the same prefix — idempotent. Both use the DeepSeek API key.
  let dsLightNode = null;
  let dsMaxNode = null;
  const dsLightPrefix = "ds-light";
  const dsMaxPrefix = "ds-max";

  const ensureCustomNode = async ({ name, prefix, existing }) => {
    const found = nodes.find((n) => n.prefix === prefix);
    if (found) return found;
    const created = await client.createProviderNode({
      name,
      prefix,
      type: "openai-compatible",
      apiType: "chat",
      baseUrl: "https://api.deepseek.com",
    });
    if (existing) existing.push(created);
    return created;
  };
  const ensureCustomConnection = async (node) => {
    const conn = providers.find((p) => p.provider === node.id);
    if (!conn) {
      await client.createProvider({ provider: node.id, apiKey: deepseekKey, name: node.name });
    }
    return conn;
  };

  if (dsDirect) {
    dsLightNode = await ensureCustomNode({ name: "DS Light", prefix: dsLightPrefix });
    dsMaxNode = await ensureCustomNode({ name: "DS Max", prefix: dsMaxPrefix });
    await ensureCustomConnection(dsLightNode);
    await ensureCustomConnection(dsMaxNode);

    // The providers list fetched at the top predates the freshly created custom
    // connections, so refresh before the defaultModel lookup — a stale array
    // would silently skip defaultModel on first-run connections.
    await refreshProviders();

    // defaultModel per custom-node connection (DS Light → flash, DS Max → flash
    // — the operator's canary: DS Max = DeepSeek v4 Flash with max thinking).
    const dsLightConn = providers.find((p) => p.provider === dsLightNode.id);
    const dsMaxConn = providers.find((p) => p.provider === dsMaxNode.id);
    await ensureDefaultModel(dsLightConn, "deepseek-v4-flash");
    await ensureDefaultModel(dsMaxConn, "deepseek-v4-flash");

    // Register the single model each node serves in the kv table (same mechanism
    // as the Agnes registration above — INSERT OR REPLACE keeps this idempotent).
    const lightKv = kvRegisterModels(dsLightNode.id, ["deepseek-v4-flash"]) ? "kv-ok" : "kv-failed";
    const maxKv = kvRegisterModels(dsMaxNode.id, ["deepseek-v4-flash"]) ? "kv-ok" : "kv-failed";
    report.providers.dsLight = `${dsLightNode.prefix} (${lightKv})`;
    report.providers.dsMax = `${dsMaxNode.prefix} (${maxKv})`;

    // Provider-level thinking wiring: DS Light off (explicit no-thinking lane),
    // DS Max forced max (Opus lane). Keyed by node id in settings.providerThinking.
    const provThinking = (await client.getSettings()).providerThinking || {};
    const lightNext = { ...provThinking, [dsLightNode.id]: { mode: "none" } };
    const maxNext = { ...provThinking, [dsMaxNode.id]: { mode: "max" } };
    const mergedThinking = { ...lightNext, ...maxNext };
    await client.patchSettings({ providerThinking: mergedThinking });
    report.providerThinking = { ...(report.providerThinking || {}), dsLight: "none", dsMax: "max" };
  }

  // Model-string notation (two documented mechanisms, deliberately):
  //   ds/deepseek-v4-flash(max)   - "(max)" is 9Router's thinking-effort suffix,
  //                                 parsed by stripThinkingSuffix/applyThinking.
  //   ds/deepseek-v4.1-flash-max      - the max variant is a registry model variant that
  //                                 maps upstream to deepseek-v4.1-flash. This is the
  //                                 verified 9Router form for the Pro/Max lane.
  // Subagent must ALSO be the max route (spec: CLAUDE_CODE_SUBAGENT_MODEL = Flash
  // max), not the plain model — an unmetered subagent lane silently loses max.
  const dsPrefix = "ds";
  const olPrefix = "ollama";
  const agPrefix = "agnes";

  // DS Light / DS Max custom-node lane strings (thinking handled at the provider
  // level, not via the (max) suffix): DS Light has thinking OFF — no "(max)".
  // DS Max carries "(max)" as a belt-and-braces signal on top of the provider
  // wiring; 9Router's stripThinkingSuffix/applyThinking handles it deterministically.
  // DS Max = DeepSeek v4 FLASH + max (the operator's canary), NOT pro.
  const dsLightFlash = `${dsLightPrefix}/deepseek-v4-flash`; // no (max) — thinking OFF
  const dsMaxFlash = `${dsMaxPrefix}/deepseek-v4-flash(max)`; // DS Max = Flash + max
  const dsFlashMax = `${dsPrefix}/deepseek-v4-flash(max)`;
  const dsProMax = `${dsPrefix}/deepseek-v4.1-flash-max`;
  const olGlm = `${olPrefix}/glm-5.2`;
  const olKimi = `${olPrefix}/kimi-k2.6`;
  const agFlash = `${agPrefix}/agnes-2.5-flash`;
  const overrideFlash = `${olPrefix}/deepseek-v4.1-flash`;

  // NVIDIA-free panel member via OpenRouter (custom node openrouter-nvidia-free),
  // built only when an OpenRouter key exists on the box. Thinking max.
  const nvidiaFree = "openrouter-nvidia-free/nvidia/nemotron-3-ultra-550b-a55b:free";

  // Standard wiring (the operator's standard spec): Fable = the fusion combo,
  // Opus = DS Max (Flash+max), Sonnet = Agnes 2.5 Flash, Haiku = DS Light (off).
  const fableLane = OVERRIDE_0731 ? overrideFlash : "fusion-chain";

  // DeepSeek members per lane. openrouter route: every DeepSeek member is the same
  // OpenRouter route. No DeepSeek source at all: null, filtered out of every combo.
  const orDs = `openrouter/${OR_DS_MODEL}`;
  const pick = (direct) => (OR_DS ? orDs : dsDirect ? direct : null);
  const mDsHeavy = pick(dsFlashMax);
  const mDsMax = pick(dsMaxFlash);
  const mDsLight = pick(dsLightFlash);
  const mJudge = pick(dsProMax);
  // No Agnes key = no Agnes member anywhere (never a dead provider in a combo).
  const mAgnes = agnesKey ? agFlash : null;
  const members = (...m) => [...new Set(m.filter(Boolean))];

  RESOLVED_ROUTES.fable = fableLane;  // the fusion combo
  RESOLVED_ROUTES.opus = "opus-chain";  // Opus → opus-chain (primary: DS Max = DeepSeek v4 FLASH, thinking MAX; fallback: Agnes 2.5 Flash)
  RESOLVED_ROUTES.sonnet = "sonnet-chain";  // Sonnet → sonnet-chain (primary: Agnes 2.5 Flash; fallback: DS Flash+max)
  RESOLVED_ROUTES.haiku = "haiku-chain";  // Haiku → haiku-chain (primary: DS Light = DeepSeek v4 Flash, thinking OFF; fallback: Agnes 2.5 Flash)
  RESOLVED_ROUTES.subagent = OVERRIDE_0731 ? overrideFlash : mDsHeavy;
  if (ollamaKey) RESOLVED_ROUTES.vision = olKimi;  // default; corrected to the real setting below (N11 session)
  if (mAgnes) RESOLVED_ROUTES.haikuFallback = agFlash;  // Haiku fallback lane (Agnes AI), carried through to routing state
  report.resolvedRoutes = RESOLVED_ROUTES;

  // 6. Combos.
  const combos = await client.listCombos();
  // Every name passed to upsertCombo this run — collected as we go, never
  // hardcoded, so the RESOLVED_ROUTES guard below cannot go stale when a combo
  // is added or renamed. This is what the model-id assertions above never
  // tracked, which is exactly how a lane pointing at a nonexistent combo name
  // sailed past them.
  const comboNames = [];
  const sameModels = (a, b) => {
    const aa = Array.isArray(a) ? a : [];
    const bb = Array.isArray(b) ? b : [];
    return aa.length === bb.length && aa.every((m, i) => m === bb[i]);
  };
  // Combos this run wrote (created, or updated under --update-combos). Only these get
  // a strategy patch below; an existing combo and its strategy are left as found.
  const touchedCombos = [];
  const upsertCombo = async (name, models) => {
    if (models.length === 0) err(`combo ${name} would have no members (need a DeepSeek source: DEEPSEEK_API_KEY or NINE_DEEPSEEK_ROUTE=openrouter)`);
    comboNames.push(name);
    const existing = combos.find((c) => c.name === name);
    if (existing) {
      if (UPDATE_COMBOS && !sameModels(existing.models, models)) {
        await client.updateCombo(existing.id, { name, models, kind: existing.kind ?? null });
        report.combos[name] = "updated (--update-combos)";
        touchedCombos.push(name);
      } else if (UPDATE_COMBOS) {
        report.combos[name] = "kept (already current)";
        touchedCombos.push(name);
      } else {
        report.combos[name] = "kept (existing, untouched)";
      }
    } else {
      await client.createCombo({ name, models, kind: null });
      report.combos[name] = "created";
      touchedCombos.push(name);
    }
  };

  await upsertCombo("sonnet-chain", members(mAgnes, mDsHeavy));
  await upsertCombo("opus-chain", members(mDsMax, mAgnes));
  await upsertCombo("haiku-chain", members(mDsLight, mAgnes));
  // The standard fleet fusion combo — panels: DS Max (Flash+max), GLM 5.2
  // (Ollama Cloud), NVIDIA-free (OpenRouter) — judge: DeepSeek v4 Pro max.
  // The NVIDIA panel member is only included when an OpenRouter key exists;
  // otherwise the combo still builds with the two panels it has.
  const fusionModels = members(mDsMax, ollamaKey && olGlm, openrouterKey && nvidiaFree);
  await upsertCombo("fusion-chain", fusionModels);
  const created = Object.keys(report.combos).filter((n) => report.combos[n] === "created");
  const kept = Object.keys(report.combos).filter((n) => report.combos[n].startsWith("kept"));
  report.combosCreated = created;
  report.combosKept = kept;
  console.error(`configure-nine-router: combos created: ${created.join(", ") || "none"}; kept: ${kept.join(", ") || "none"}${UPDATE_COMBOS ? " (--update-combos on)" : ""}`);

  // Assert each ROUTE resolves to something real (defense in depth, the combo-name
  // twin of the model-id assertions above, which never checked this): every value
  // in RESOLVED_ROUTES must either (a) contain a "/" — a raw provider model,
  // already covered by the catalog assertions above — or (b) exactly match a name
  // passed to upsertCombo in this run. A lane wired to a combo name that was
  // never actually created (a typo'd or stale string one edit away from the
  // combo's real name) produces a route that is perfectly valid JSON and
  // perfectly unresolvable — the model assertions above would never catch it,
  // because they only ever look at provider model ids, never combo names. This
  // is that missing check.
  for (const [lane, route] of Object.entries(RESOLVED_ROUTES)) {
    if (typeof route !== "string") continue;
    if (route.includes("/")) continue; // raw provider model — covered above
    // N10: a suffixed lane name (opus-chain[1m]) is the combo it names with
    // the 1M marker — known here once suffixes are stripped. model-id.mjs
    // strips the recognized suffixes on BOTH sides (one parser, no verbatim
    // compare). The configure report records the SAME verdict via
    // unrecognizedModelWarning into report.modelWarnings, so setup output
    // never prints `unrecognized_model` for a suffixed lane (QC round 3).
    // Boundary, stated plainly: the warning seen on Angela's box was
    // observed at claude-nine launch; no emitter exists in this repo
    // (searched launcher, guards, configure — see model-id.mjs header), so
    // that launch-time line belongs to the harness/router side. What this
    // repo owns — every in-repo compare and report — is suffix-tolerant.
    if (isKnownModel(route, comboNames)) continue; // matches a combo created this run (suffixes ignored)
    const warn = unrecognizedModelWarning(route, comboNames);
    if (warn) (report.modelWarnings ||= []).push(warn);
    err(
      `route "${lane}" resolves to "${route}", which is neither a provider model nor a combo created this run (combos created: ${comboNames.join(", ") || "none"})`
    );
  }

  // 7. Combo strategies + capacity adapter + security defaults via PATCH /api/settings.
  const wantStrategies = {
    "sonnet-chain": { fallbackStrategy: "fallback" },
    "opus-chain": { fallbackStrategy: "fallback" },
    "haiku-chain": { fallbackStrategy: "fallback" },
    "fusion-chain": {
      fallbackStrategy: "fusion",
      judgeModel: mJudge,
      fusionTuning: { minPanel: 2, stragglerGraceMs: 8000, panelHardTimeoutMs: 90000 },
    },
  };
  // Merge into what the router already holds: strategies of kept combos stay as found.
  const settingsBeforePatch = await client.getSettings();
  const comboStrategies = { ...(settingsBeforePatch.comboStrategies || {}) };
  for (const n of touchedCombos) comboStrategies[n] = wantStrategies[n];
  // N7: merge into the router's existing capacityAdapter — a re-run must
  // never reset the owner's vision/audio/pdf/video choices. Only lanes the
  // router does not hold yet get the setup default; lanes it holds (even
  // disabled ones the owner set) are kept byte-for-byte.
  const existingCapacity = settingsBeforePatch.capacityAdapter || {};
  const capacityFallback = {
    vision: ollamaKey ? { enabled: true, roundRobin: false, models: [olKimi] } : { enabled: false, roundRobin: false, models: [] },
    pdf: { enabled: false, roundRobin: false, models: [] },
    audioInput: { enabled: false, roundRobin: false, models: [] },
    videoInput: { enabled: false, roundRobin: false, models: [] },
  };
  const mergedCapacity = { ...existingCapacity };
  for (const lane of Object.keys(capacityFallback)) {
    if (mergedCapacity[lane] === undefined) mergedCapacity[lane] = capacityFallback[lane];
  }
  report.capacityPreserved = Object.keys(existingCapacity).filter((k) => mergedCapacity[k] === existingCapacity[k]);
  // N11: the session file must follow the REAL vision setting. RESOLVED_ROUTES
  // was seeded with the kimi default above; when the owner kept a different
  // vision model list (preserved lane), the session route is the first model
  // of that list — never the stale default.
  const liveVision = mergedCapacity.vision && Array.isArray(mergedCapacity.vision.models) && mergedCapacity.vision.models.length
    ? mergedCapacity.vision.models[0] : RESOLVED_ROUTES.vision;
  if (typeof liveVision === "string" && liveVision) RESOLVED_ROUTES.vision = liveVision;
  report.resolvedRoutes = { ...RESOLVED_ROUTES };
  const patch = {
    comboStrategy: "fallback",
    comboStickyRoundRobinLimit: 1,
    comboStrategies,
    capacityAdapter: mergedCapacity,
    tunnelEnabled: false,
    tailscaleEnabled: false,
    tunnelDashboardAccess: false,
    requireLogin: true,
    requireApiKey: true,
  };
  await client.patchSettings(patch);
  report.settingsPatched = true;

  // 8. Provider thinking (deepseek only — ollama/agnes handled by probe later).
  //    Uses the providerThinking settings map: {"deepseek": {"mode": "max"}}.
  const settingsAfter = await client.getSettings();
  const providerThinking = settingsAfter.providerThinking || {};
  if (!dsDirect) {
    report.providerThinking = { deepseek: "skipped" };
  } else if (!providerThinking.deepseek || providerThinking.deepseek.mode !== "max") {
    await client.patchSettings({ providerThinking: { ...providerThinking, deepseek: { mode: "max" } } });
    report.providerThinking = { deepseek: "max" };
  } else {
    report.providerThinking = { deepseek: "reused" };
  }

  // 9. Post-configuration live verification: probe every configured lane through
  //    the router and record pass/fail. The completion report derives its
  //    "OK" lines from these results — never hardcode "Agnes AI: OK" when the
  //    lane is actually broken (a silent ignore is exactly the failure mode that
  //    shipped before).
  report.verified = {};
  const probes = [
    ["fable", RESOLVED_ROUTES.fable],
    ["opus", RESOLVED_ROUTES.opus],
    ["sonnet", RESOLVED_ROUTES.sonnet],
    ["haiku", RESOLVED_ROUTES.haiku],
  ];
  if (agnesKey) probes.push(["agnes", `${agPrefix}/agnes-2.5-flash`]);
  else report.verified.agnes = "skipped - no AGNES_API_KEY (Agnes members omitted from every combo)";

  // 9a. Served-listing verification (N6): the values clients see come from
  //     /v1/models, NOT the kv store. A kv row can be perfect while the
  //     served listing still carries catalog defaults (Nemotron 128k, Agnes
  //     reasoning off, Ollama 1000000 instead of 1048576). Read the served
  //     listing and record, per expected model, the window + reasoning it
  //     actually serves. A mismatch is recorded (never hidden) — the chunk
  //     catalog fix (fix-9router-catalog.mjs + ensure-reasoning.mjs) is the
  //     path that makes served values right, applied by setup/launcher,
  //     and this probe proves it landed. Shape-tolerant: field names vary
  //     across router versions (contextWindow/context_window/max_model_len,
  //     reasoning/capabilities.reasoning).
  // Served shape (verified in the 0.6.1 bundle, /api/models route):
  // { id, fullModel, routedModel, caps:{vision,search,reasoning,
  // contextWindow,maxOutput}, thinking_levels? } — plus the OpenAI
  // /v1/models shape { id, ... } on the gateway surface. Read caps first,
  // then the flat fields, so either surface proves the same thing.
  const servedWindow = (m) => {
    if (!m || typeof m !== "object") return null;
    for (const bag of [m.caps, m.capabilities, m]) {
      if (!bag || typeof bag !== "object") continue;
      for (const k of ["contextWindow", "context_window", "max_model_len", "contextLength"]) {
        if (typeof bag[k] === "number") return bag[k];
      }
    }
    return null;
  };
  const servedReasoning = (m) => {
    if (!m || typeof m !== "object") return null;
    for (const bag of [m.caps, m.capabilities, m]) {
      if (bag && typeof bag === "object" && typeof bag.reasoning === "boolean") return bag.reasoning;
    }
    const compat = m.compat && typeof m.compat === "object" ? m.compat : {};
    if (compat.supportedReasoningEfforts !== undefined) return true;
    if (Array.isArray(m.thinking_levels) && m.thinking_levels.length) return true;
    return null;
  };
  // N11: SERVED thinking levels — what /v1/models actually exposes
  // (thinking_levels on the caps surface, supportedReasoningEfforts in
  // compat). First array found wins; null = unreported.
  const servedLevels = (m) => {
    if (!m || typeof m !== "object") return null;
    if (Array.isArray(m.thinking_levels)) return m.thinking_levels;
    for (const bag of [m.caps, m.capabilities, m]) {
      if (bag && typeof bag === "object" && Array.isArray(bag.thinking_levels)) return bag.thinking_levels;
    }
    const compat = m.compat && typeof m.compat === "object" ? m.compat : {};
    if (Array.isArray(compat.supportedReasoningEfforts)) return compat.supportedReasoningEfforts;
    return null;
  };
  report.served = {};
  try {
    const served = await client.listServedModels();
    const byId = new Map();
    for (const m of served) {
      const id = m && (m.id || m.name);
      if (typeof id === "string") byId.set(id, m);
    }
    const expectWindow = {
      "agnes/agnes-2.5-flash": 256000,
      "agnes/agnes-2.5-pro": 256000,
      "ollama/glm-5.2": 1000000,
      "ollama/kimi-k2.6": 262144,
      "ollama/gemma4:31b": 262144,
      "ollama/deepseek-v4.1-flash": 1048576,
      "ollama/glm-5.3-flash": 1048576,
      "ollama/glm-5.3-flash:cloud": 1048576,
      "ollama/mimo-v2.6-flash": 1048576,
      "ollama/mimo-v2.6-flash:cloud": 1048576,
      "openrouter/nvidia/nemotron-3.5-super-vl:free": 1000000,
      "openrouter/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free": 256000,
    };
    for (const [id, want] of Object.entries(expectWindow)) {
      const provider = id.split("/")[0];
      if ((provider === "agnes" && !agnesKey) || (provider === "ollama" && !ollamaKey) || (provider === "openrouter" && !openrouterKey)) continue;
      const m = byId.get(id);
      const declWin = declaredWindow(id);
      if (!m) {
        // A repo-configured model (kv customModels window) must be listed; a
        // provider-catalog model (Ollama/OpenRouter) may be absent on some plans.
        report.served[id] = declWin !== undefined
          ? "not-listed (served listing has no such id — shape/id drift, not a kv verdict)"
          : "absent from live /v1/models (provider catalog model; reported, not a failure)";
        continue;
      }
      const got = servedWindow(m);
      const rsn = servedReasoning(m);
      // N11 round 2 (QC D1): served LEVELS, when reported, must equal the
      // provider-supported efforts after served-shape normalization
      // ('none'/'minimal' are router-synthesized; levelsMatch owns that
      // vocabulary — a correctly patched box serving
      // [none,low,medium,high,xhigh,max] is a PASS, not a MISMATCH).
      // An UNREPORTED levels surface is informational, not a mismatch:
      // several live surfaces carry caps.reasoning without any levels
      // array, and failing those would break every clean install.
      // Wrong levels fail loudly; absent levels are named, never hidden.
      // Exact comparison applies only where THIS repo configures the value
      // (declared windows and declared level sets); provider-catalog windows
      // and level sets vary by plan/version and are reported as served.
      const lv = servedLevels(m);
      const wantLv = levelsFor(id);
      const winPart = declWin !== undefined
        ? `window=${got === null ? "unreported" : got} (want ${want})${got === want ? " ok" : " MISMATCH"}`
        : `window=${got === null ? "unreported" : got} (provider catalog; served)${got !== null && got > 0 ? " ok" : " MISMATCH"}`;
      let lvPart;
      if (lv === null) lvPart = "unreported";
      else if (declaredLevels(id)) lvPart = `[${lv.join(",")}] (want [${wantLv.join(",")}])${levelsMatch(lv, wantLv) ? "" : " MISMATCH"}`;
      else lvPart = `[${lv.join(",")}] (provider catalog; served)${Array.isArray(lv) && lv.length > 0 && lv.every((x) => typeof x === "string") ? "" : " MISMATCH"}`;
      report.served[id] = `${winPart}; reasoning=${rsn === null ? "unreported" : rsn}; levels=${lvPart}`;
    }
    // N6 (QC round 3): machine-readable counts so setup completion reports
    // can surface MISMATCH/not-listed verdicts without re-parsing strings.
    {
      const vals = Object.values(report.served);
      report.servedSummary = {
        ok: vals.filter((v) => typeof v === "string" && v.includes(" ok")).length,
        mismatch: vals.filter((v) => typeof v === "string" && v.includes("MISMATCH")).length,
        notListed: vals.filter((v) => typeof v === "string" && v.includes("not-listed")).length,
      };
    }
    // N2 proof: agnes/* must resolve to a credentialed provider. The chat
    // probe below already exercises it; record the built-in connection state.
    if (agnesKey) report.served["agnes-builtin-connection"] = report.providers.agnesBuiltin || "unreported";
  } catch (e) {
    report.served.error = `served listing unreadable: ${e.message}`;
    report.servedSummary = { ok: 0, mismatch: 0, notListed: 0, error: report.served.error };
  }
  for (const [name, route] of probes) {
    try {
      const r = await client.chat(route, { maxTokens: 16, prompt: "ok" });
      report.verified[name] = r.status === 200 ? "ok" : `HTTP ${r.status}`;
    } catch (e) {
      report.verified[name] = `error: ${e.message}`;
    }
  }

  // 9b. Thinking-level verification, not just HTTP 200: send a chat completion
  //     with max_tokens 1500 (the floor) and inspect the response body. A model
  //     with thinking ENABLED and max_tokens too low returns zero text — so the
  //     thinking lanes must return content, and DS Light must return content
  //     WITHOUT any thinking field. Record pass/fail per route in
  //     report.thinkingVerified (never fail the whole run on a downgrade —
  //     record it, matching the "downgrade and record" doctrine).
  report.thinkingVerified = {};
  const thinkingProbes = [
    // max-thinking lanes — content must come back with 1500 max_tokens
    ["opus", RESOLVED_ROUTES.opus, "max"],
    ["sonnet", RESOLVED_ROUTES.sonnet, "max"],
    ["fable", RESOLVED_ROUTES.fable, "max"],
    // no-thinking lane — must respond WITHOUT thinking
    // (openrouter route has no thinking-off lane: haiku is a content check there)
    ["haiku", RESOLVED_ROUTES.haiku, OR_DS ? "max" : "off"],
  ];
  for (const [name, route, expected] of thinkingProbes) {
    try {
      const r = await client.chat(route, { maxTokens: 1500, prompt: "ok" });
      const body = r.data;
      const text = (body && typeof body === "object" && typeof body.content === "string") ? body.content : "";
      const thinking = body && typeof body === "object" && body.thinking ? body.thinking : null;
      // DeepSeek surfaces thinking via "reasoning_content"; Anthropic format uses
      // content blocks. Treat any non-empty reasoning/thinking field as thinking-on.
      const hasThinking =
        !!thinking ||
        (typeof body?.reasoning_content === "string" && body.reasoning_content.length > 0) ||
        (Array.isArray(body?.content) && body.content.some((b) => b?.type === "thinking" || b?.type === "redacted_thinking"));
      const gotText = text.length > 0 || (Array.isArray(body?.content) && body.content.some((b) => b?.type === "text" && b.text));
      if (expected === "off") {
        report.thinkingVerified[name] = r.status === 200 && !hasThinking && gotText
          ? "ok-no-thinking"
          : `unexpected-thinking${r.status !== 200 ? ` HTTP ${r.status}` : ""}`;
      } else {
        // max lanes: content with max_tokens 1500 proves thinking does not eat
        // the whole budget; thinking fields present are a bonus signal.
        report.thinkingVerified[name] = r.status === 200 && gotText ? "ok-thinking" : `no-content${r.status !== 200 ? ` HTTP ${r.status}` : ""}`;
      }
    } catch (e) {
      report.thinkingVerified[name] = `error: ${e.message}`;
    }
  }

  // OpenRouter verification probe: OPTIONAL, account-condition-aware. 402/429
  // mean auth succeeded and the request routed — that is a correctly configured
  // provider, not a setup failure, so it is reported as an account condition,
  // never an error.
  let openrouterProbe = "";
  if (!openrouterKey) {
    report.verified.openrouter = "skipped - no OPENROUTER_API_KEY found in API docs.md";
  } else if (openrouterResolveError) {
    report.verified.openrouter = `error: ${openrouterResolveError}`;
  } else if (String(report.providers.openrouter).startsWith("error")) {
    report.verified.openrouter = report.providers.openrouter;
  } else {
    const freeIds = resolved.openrouter?.free || [];
    if (freeIds.length === 0) {
      report.verified.openrouter = "error: no :free model available to verify with";
    } else {
      openrouterProbe = `openrouter/${freeIds[0]}`;   // live-discovered, never hardcoded
      try {
        const r = await client.chat(openrouterProbe, { maxTokens: 16, prompt: "ok" });
        if (r.status === 200) report.verified.openrouter = `ok (via ${openrouterProbe})`;
        else if (r.status === 402) report.verified.openrouter = "account: HTTP 402 insufficient credits - provider configured correctly, not a setup failure";
        else if (r.status === 429) report.verified.openrouter = "account: HTTP 429 free-tier rate limit - provider configured correctly, not a setup failure";
        else report.verified.openrouter = `HTTP ${r.status}`;
      } catch (e) { report.verified.openrouter = `error: ${e.message}`; }
    }
  }
  report.openrouterProbe = openrouterProbe;

  report.reasoningLevels = [...LEVELS];
  // N11 round 2 (QC D3): per-model supported levels for EVERY expected id
  // the served check enforces — derived from the same expectWindow table,
  // never a hardcoded one-model subset that drifts from the check.
  report.reasoningLevelsByModel = Object.fromEntries(
    Object.keys({
      "agnes/agnes-2.5-flash": 256000,
      "agnes/agnes-2.5-pro": 256000,
      "ollama/glm-5.2": 1000000,
      "ollama/kimi-k2.6": 262144,
      "ollama/gemma4:31b": 262144,
      "ollama/deepseek-v4.1-flash": 1048576,
      "ollama/glm-5.3-flash": 1048576,
      "ollama/glm-5.3-flash:cloud": 1048576,
      "ollama/mimo-v2.6-flash": 1048576,
      "ollama/mimo-v2.6-flash:cloud": 1048576,
      "openrouter/nvidia/nemotron-3.5-super-vl:free": 1000000,
      "openrouter/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free": 256000,
    }).map((id) => [id, levelsFor(id)]),
  );
  report.concurrency = planToConcurrency(PLAN);
  // The verified live routes the orchestrators' completion report reads — emitted
  // here so the report never falls back to hardcoded defaults.
  report.resolvedRoutes = { ...RESOLVED_ROUTES };
  const PORT = (() => {
    const m = BASE.match(/:(\d+)/);
    return m ? m[1] : "20128";
  })();
  report.dashboardUrl = `http://127.0.0.1:${PORT}`;  // or extract from BASE
  report.dashboardMessage = `Your 9Router dashboard: http://127.0.0.1:${PORT} — open this in your browser to manage providers and models.`;
  // mustChangePassword is advisory only: the orchestrators use it for the
  // completion message telling the user the default password stays and they
  // change it themselves in the dashboard. No rotation happens, ever.
  report.mustChangePassword = !!login.mustChangePassword;
  report.notes = [
    OVERRIDE_0731
      ? "DEEPSEEK_FLASH_VARIANT=ollama-0731 enabled: Flash routed to Ollama Cloud deepseek-v4.1-flash; concurrency recalculated."
      : "Flash routed to DeepSeek Direct by default; Ollama Fusion panel holds 2 models.",
    "PDF auto-switch disabled (not verified end-to-end).",
    "Audio auto-switch disabled (Gemma 4 31B has no audio input).",
    agnesKey
      ? "Agnes is a custom OpenAI-compatible node (agnes/agnes-2.5-flash) — if its lane shows non-OK, re-check AGNES_API_KEY before claiming success."
      : "No Agnes key: Agnes provider not created and omitted from every combo.",
    OR_DS
      ? `DeepSeek route = openrouter: every DeepSeek lane is ${orDs} (OPENROUTER_API_KEY); no DeepSeek Direct provider.`
      : "haiku-chain: ds-light/deepseek-v4-flash (thinking OFF) → agnes/agnes-2.5-flash.",
  ];
  if (openrouterKey) {
    report.notes.push(
      "OpenRouter wired as optional fourth provider (all catalog models route via openrouter/<vendor>/<model>; only the :free lane is verified)."
    );
  }

  // Machine-readable output for the orchestrators: a sentinel line followed by ONE
  // compact JSON line. Line-based extractors on both platforms parse exactly this
  // line; pretty-printed/nested JSON must NOT be emitted here (nested braces
  // break sed-range and PowerShell line-filter parsing).
  // N6 residual: a served MISMATCH must surface from THIS helper too, not only
  // in a later completion-report note — stderr names it and the exit code is
  // nonzero so callers that check rc fail loudly. Setup runs its catalog fix
  // before configure; if served still drifts, that is a real failure.
  const servedBad = report.servedSummary && (report.servedSummary.mismatch > 0 || report.servedSummary.notListed > 0 || report.servedSummary.error);
  if (servedBad) {
    console.error(`configure-nine-router: WARNING: served model windows mismatch (live /v1/models): ok=${report.servedSummary.ok} mismatch=${report.servedSummary.mismatch} not-listed=${report.servedSummary.notListed}${report.servedSummary.error ? ` error=${report.servedSummary.error}` : ""}`);
    for (const [id, v] of Object.entries(report.served || {})) {
      if (typeof v === "string" && (v.includes("MISMATCH") || v.includes("not-listed"))) console.error(`configure-nine-router:   ${id}: ${v}`);
    }
  }
  console.log("===999-CONFIG-REPORT===");
  console.log(JSON.stringify(report));
  if (servedBad) process.exitCode = 4;
}

main().catch((e) => {
  console.error(`configure-nine-router failed: ${e.message}`);
  process.exit(1);
});
