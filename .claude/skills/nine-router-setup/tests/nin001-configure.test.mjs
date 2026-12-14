// NIN001: configure-nine-router.mjs against an in-process fake 9Router.
// Covers: OpenRouter-DeepSeek route with no DeepSeek/Agnes keys, existing combos
// kept, --update-combos, CLI-token auth, default (direct) regression, no key leaks.
import http from "node:http";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const SCRIPT = path.join(path.dirname(fileURLToPath(import.meta.url)), "../scripts/common/configure-nine-router.mjs");
const ORD = "openrouter/deepseek/deepseek-v4.1-flash";
const SECRET = "sk-SECRETVALUE-nin001";
const TOKEN = "clitoken-nin001";

function fakeRouter(seed = {}) {
  const st = { combos: seed.combos || [], providers: [], nodes: [], keys: [], settings: { comboStrategies: seed.strategies || {} }, log: [], n: 0 };
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      const j = body ? JSON.parse(body) : {};
      const u = req.url.split("?")[0];
      st.log.push(`${req.method} ${u}`);
      const send = (o, h = {}) => { res.writeHead(200, { "content-type": "application/json", ...h }); res.end(JSON.stringify(o)); };
      if (u === "/api/auth/login") return send({ success: true }, { "set-cookie": "auth_token=x; Path=/" });
      if (seed.requireToken && u !== "/v1/models" && req.headers["x-9r-cli-token"] !== TOKEN && !req.headers.cookie) { res.writeHead(401); return res.end("{}"); }
      if (u === "/api/settings") {
        if (req.method === "PATCH") Object.assign(st.settings, j);
        // Real 9Router 0.6.1 shape (verified live, QC round 3): GET returns
        // `hasPassword`, never a `password` key. Mirror that here so a
        // regression to settings.password fails loudly.
        const out = { ...st.settings };
        delete out.password;
        out.hasPassword = !!(st.settings.hasPassword || st.settings.newPassword);
        // The fake PATCH above stored newPassword into settings; a real
        // router hashes it and drops the plaintext from the GET surface.
        delete out.newPassword; delete out.currentPassword;
        return send(out);
      }
      if (u === "/v1/models") return send({ data: seed.served || [] });
      if (u === "/api/keys") { if (req.method === "POST") { const k = { id: "k1", name: j.name, key: "localkey" }; st.keys.push(k); return send(k); } return send({ keys: st.keys }); }
      if (u === "/api/provider-nodes") { if (req.method === "POST") { const n = { id: `node${++st.n}`, ...j }; st.nodes.push(n); return send({ node: n }); } return send({ nodes: st.nodes }); }
      if (u === "/api/providers") { if (req.method === "POST") { const c = { id: `c${++st.n}`, ...j }; st.providers.push(c); return send({ connection: c }); } return send({ connections: st.providers }); }
      if (u.startsWith("/api/providers/")) return send({ connection: {} });
      if (u === "/api/combos") { if (req.method === "POST") { st.combos.push({ id: `cb${++st.n}`, ...j }); return send({}); } return send({ combos: st.combos }); }
      if (u.startsWith("/api/combos/")) { const c = st.combos.find((x) => x.id === decodeURIComponent(u.split("/").pop())); Object.assign(c, j); return send({}); }
      if (u === "/v1/messages") return send({ content: "ok" });
      res.writeHead(404); res.end("{}");
    });
  });
  return new Promise((r) => server.listen(0, "127.0.0.1", () => r({ server, st, base: `http://127.0.0.1:${server.address().port}` })));
}

function run(base, env, args = []) {
  return new Promise((resolve) => {
    const home = fs.mkdtempSync(path.join(os.tmpdir(), "nin001-"));
    const p = spawn(process.execPath, [SCRIPT, ...args], {
      env: { PATH: process.env.PATH, HOME: home, NINEROUTER_BASE: base, ...env },
    });
    let out = "", err = "";
    p.stdout.on("data", (c) => (out += c));
    p.stderr.on("data", (c) => (err += c));
    p.on("close", (code) => {
      const line = out.split("\n").find((l, i, a) => a[i - 1] === "===999-CONFIG-REPORT===");
      resolve({ code, out, err, report: line ? JSON.parse(line) : null });
    });
  });
}

const OR_ENV = {
  NINEROUTER_DASHBOARD_PW: "pw",
  OPENROUTER_API_KEY: SECRET,
  NINE_DEEPSEEK_ROUTE: "openrouter",
  RESOLVED_MODELS: JSON.stringify({ openrouter: { free: ["a:free"], total: 2, ids: ["deepseek/deepseek-v4.1-flash", "a:free"] } }),
};
const names = (st) => Object.fromEntries(st.combos.map((c) => [c.name, c.models]));
// Complete served listing (configure's expected table, providers filtered by
// keys present per test). Fake must serve every expected id for keyed
// providers or N6-severity exit 4 fires on intentionally partial seeds.
const CLEAN_SERVED = [
  { id: "agnes/agnes-2.5-flash", caps: { reasoning: true, contextWindow: 256000 } },
  { id: "agnes/agnes-2.5-pro", caps: { reasoning: true, contextWindow: 256000 } },
  { id: "ollama/glm-5.2", caps: { reasoning: true, contextWindow: 1000000 } },
  { id: "ollama/kimi-k2.6", caps: { reasoning: true, contextWindow: 262144 } },
  { id: "ollama/gemma4:31b", caps: { reasoning: false, contextWindow: 262144 } },
  { id: "ollama/deepseek-v4.1-flash", caps: { reasoning: true, contextWindow: 1048576 } },
  { id: "ollama/glm-5.3-flash", caps: { reasoning: true, contextWindow: 1048576 } },
  { id: "ollama/glm-5.3-flash:cloud", caps: { reasoning: true, contextWindow: 1048576 } },
  { id: "ollama/mimo-v2.6-flash", caps: { reasoning: true, contextWindow: 1048576 } },
  { id: "ollama/mimo-v2.6-flash:cloud", caps: { reasoning: true, contextWindow: 1048576 } },
  { id: "openrouter/nvidia/nemotron-3.5-super-vl:free", caps: { reasoning: true, contextWindow: 1000000 } },
  { id: "openrouter/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free", caps: { reasoning: true, contextWindow: 256000 } },
];
let failed = 0;
async function t(name, fn) {
  try { await fn(); console.log(`PASS  ${name}`); } catch (e) { failed++; console.log(`FAIL  ${name}: ${e.message}`); }
}

await t("openrouter route, no DeepSeek/Agnes keys: OpenRouter-DeepSeek combos, no Agnes, no dead provider", async () => {
  const { server, st, base } = await fakeRouter({ served: CLEAN_SERVED });
  const r = await run(base, OR_ENV);
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  const c = names(st);
  assert.deepEqual(c["sonnet-chain"], [ORD]);
  assert.deepEqual(c["opus-chain"], [ORD]);
  assert.deepEqual(c["haiku-chain"], [ORD]);
  assert.deepEqual(c["fusion-chain"], [ORD, "openrouter-nvidia-free/nvidia/nemotron-3-ultra-550b-a55b:free"]);
  assert.ok(!JSON.stringify(c).includes("agnes"), "agnes member present");
  assert.ok(!st.providers.some((p) => p.provider === "deepseek" || /agnes/.test(p.name || "")), "dead provider created");
  assert.ok(!st.nodes.some((n) => ["agnes", "ds-light", "ds-max"].includes(n.prefix)), "dead node created");
  assert.equal(r.report.resolvedRoutes.subagent, ORD);
  assert.equal(r.report.verified.agnes.startsWith("skipped"), true);
  assert.ok(!(r.out + r.err).includes(SECRET), "key printed");
  assert.deepEqual(r.report.combosCreated.sort(), ["fusion-chain", "haiku-chain", "opus-chain", "sonnet-chain"]);
});

await t("openrouter route fails precisely when the exact model is not in the live catalog", async () => {
  const { server, base } = await fakeRouter({ served: CLEAN_SERVED });
  const r = await run(base, { ...OR_ENV, RESOLVED_MODELS: JSON.stringify({ openrouter: { free: [], total: 1, ids: ["other/model"] } }) });
  server.close();
  assert.notEqual(r.code, 0);
  assert.match(r.err, /does not contain deepseek\/deepseek-v4\.1-flash/);
});

await t("existing combo is kept untouched (models and strategy), missing ones created", async () => {
  const { server, st, base } = await fakeRouter({
    served: CLEAN_SERVED,
    combos: [{ id: "mine", name: "sonnet-chain", models: ["custom/client-model"] }],
    strategies: { "sonnet-chain": { fallbackStrategy: "round-robin" } },
  });
  const r = await run(base, OR_ENV);
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  assert.deepEqual(names(st)["sonnet-chain"], ["custom/client-model"]);
  assert.ok(!st.log.some((l) => l.startsWith("PUT /api/combos/")), "PUT on existing combo");
  assert.deepEqual(st.settings.comboStrategies["sonnet-chain"], { fallbackStrategy: "round-robin" });
  assert.equal(st.settings.comboStrategies["opus-chain"].fallbackStrategy, "fallback");
  assert.match(r.report.combos["sonnet-chain"], /^kept/);
  assert.deepEqual(r.report.combosKept, ["sonnet-chain"]);
  assert.match(r.err, /combos created: .*kept: sonnet-chain/);
});

await t("--update-combos updates the existing combo", async () => {
  const { server, st, base } = await fakeRouter({ served: CLEAN_SERVED, combos: [{ id: "mine", name: "sonnet-chain", models: ["custom/client-model"] }] });
  const r = await run(base, OR_ENV, ["--update-combos"]);
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  assert.deepEqual(names(st)["sonnet-chain"], [ORD]);
  assert.match(r.report.combos["sonnet-chain"], /^updated/);
});

await t("CLI token is preferred over the dashboard password", async () => {
  const { server, st, base } = await fakeRouter({ served: CLEAN_SERVED, requireToken: true });
  const r = await run(base, { ...OR_ENV, NINEROUTER_CLI_TOKEN: TOKEN });
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  assert.equal(r.report.auth, "cli-token");
  assert.ok(!st.log.includes("POST /api/auth/login"), "logged in with password anyway");
  assert.ok(!(r.out + r.err).includes(TOKEN), "token printed");
});

await t("bad CLI token falls back to the dashboard password", async () => {
  const { server, base } = await fakeRouter({ served: CLEAN_SERVED, requireToken: true });
  const r = await run(base, { ...OR_ENV, NINEROUTER_CLI_TOKEN: "wrong" });
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  assert.equal(r.report.auth, "dashboard-password");
});

await t("N2: built-in agnes connection created with the key so agnes/* resolves", async () => {
  const { server, st, base } = await fakeRouter({ served: CLEAN_SERVED });
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "pw", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a-key", OLLAMA_PLAN: "100", AGNES_PLAN: "100",
  });
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  assert.ok(st.providers.some((p) => p.provider === "agnes" && p.apiKey === "a-key"), "built-in agnes connection missing or keyless");
  assert.ok(String(r.report.providers.agnesBuiltin).includes("created"), "report must name the built-in creation: " + r.report.providers.agnesBuiltin);
  assert.ok(!(r.out + r.err).includes("a-key"), "agnes key printed");
});

await t("N7: re-run preserves the owner capacity-adapter vision choice", async () => {
  const ownerVision = { enabled: true, roundRobin: true, models: ["owner/chosen-model"] };
  const { server, st, base } = await fakeRouter({ served: CLEAN_SERVED, strategies: {} });
  st.settings.capacityAdapter = { vision: ownerVision, pdf: { enabled: true, roundRobin: false, models: ["owner/pdf"] } };
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "pw", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a", OLLAMA_PLAN: "100", AGNES_PLAN: "100",
  });
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  assert.deepEqual(st.settings.capacityAdapter.vision, ownerVision, "owner vision choice was reset");
  assert.deepEqual(st.settings.capacityAdapter.pdf.models, ["owner/pdf"], "owner pdf choice was reset");
  assert.ok(st.settings.capacityAdapter.audioInput, "missing lanes still defaulted");
  assert.ok(r.report.capacityPreserved.includes("vision"), "report must name preserved lanes");
  // N11: the session route must follow the real (owner) vision setting,
  // never the stale kimi default seeded before the capacity merge.
  assert.equal(r.report.resolvedRoutes.vision, "owner/chosen-model", "session vision route must follow the live capacity setting: " + r.report.resolvedRoutes.vision);
});

await t("N6: served listing is read and reported (not the kv store)", async () => {
  const { server, base } = await fakeRouter({ served: CLEAN_SERVED });
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "pw", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a", OPENROUTER_API_KEY: "or-key", OLLAMA_PLAN: "100", AGNES_PLAN: "100",
  });
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  assert.ok(r.report.served && r.report.served["agnes/agnes-2.5-flash"].includes("256000"), "served agnes window not reported: " + JSON.stringify(r.report.served));
  assert.ok(r.report.served["ollama/glm-5.3-flash"].includes("1048576"), "served glm window not reported");
  assert.ok(r.report.served["openrouter/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"].includes("256000"), "served nemotron window not reported");
  // QC round 3 (N6): machine-readable summary setup reports consume.
  assert.ok(r.report.servedSummary && r.report.servedSummary.ok >= 3, "servedSummary ok count missing: " + JSON.stringify(r.report.servedSummary));
  assert.equal(r.report.servedSummary.mismatch, 0, "clean served listing must have zero mismatches");
});

await t("N6 residual: served MISMATCH fails configure (exit 4) and names the model on stderr", async () => {
  const served = CLEAN_SERVED.map((m) => m.id === "agnes/agnes-2.5-flash"
    // Real 0.6.1 serves agnes at 200000 while configured is 256000 (QC evidence).
    ? { ...m, caps: { reasoning: true, contextWindow: 200000 } }
    : m);
  const { server, base } = await fakeRouter({ served });
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "pw", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a", OLLAMA_PLAN: "100", AGNES_PLAN: "100",
  });
  server.close();
  assert.equal(r.code, 4, "mismatch must exit 4, got " + r.code + " err=" + r.err.slice(-400));
  assert.ok(r.report.served["agnes/agnes-2.5-flash"].includes("MISMATCH"), "agnes 200000 vs 256000 must be a MISMATCH: " + r.report.served["agnes/agnes-2.5-flash"]);
  assert.equal(r.report.servedSummary.mismatch, 1, "servedSummary must count the mismatch so setup can warn");
  assert.equal(r.report.servedSummary.notListed, 0, "complete listing must have zero not-listed");
  assert.ok(r.err.includes("agnes/agnes-2.5-flash") && r.err.includes("MISMATCH"), "stderr must name the mismatched model");
});

await t("N10 round-3: hasPassword field read — owner box reports kept, never false factory-default", async () => {
  const { server, st, base } = await fakeRouter({ served: CLEAN_SERVED, strategies: {} });
  st.settings.hasPassword = true; // real 0.6.1 GET shape; no `password` key exists
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "pw", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a", OLLAMA_PLAN: "100", AGNES_PLAN: "100",
  });
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  assert.equal(r.report.hasPassword, true, "report.hasPassword must read settings.hasPassword");
  assert.ok(String(r.report.dashboardPasswordSet).startsWith("kept"), "owner password must be reported kept, not skipped/factory: " + r.report.dashboardPasswordSet);
  assert.ok(!st.settings.newPassword, "no password PATCH may happen on an owner box");
});

await t("N10: factory-default box gets a dashboard password set, never printed", async () => {
  const { server, st, base } = await fakeRouter({ served: CLEAN_SERVED });
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "123456", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a",
    NINEROUTER_SET_PASSWORD: "minted-secret-value", OLLAMA_PLAN: "100", AGNES_PLAN: "100",
  });
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  // QC round-2 blocker 1: `const pw` was block-scoped inside the login
  // branch, so the set threw ReferenceError and the old assertion accepted
  // "failed" OR "set" — CI green with the bug live. The fake PATCH must
  // carry the minted password as newPassword with the factory default as
  // currentPassword, and the report must say "set".
  assert.equal(st.settings.newPassword, "minted-secret-value", "PATCH must carry the minted password");
  assert.equal(st.settings.currentPassword, "123456", "PATCH currentPassword must be the factory default on a factory box");
  assert.equal(r.report.hasPassword, true, "report must show the password is now set");
  assert.ok(String(r.report.dashboardPasswordSet).startsWith("set"), "outcome must be set, not failed: " + r.report.dashboardPasswordSet);
  assert.ok(!(r.out + r.err).includes("minted-secret-value"), "dashboard password printed");
});

await t("default direct route with all keys still builds the original Agnes + DeepSeek Direct combos", async () => {
  const { server, st, base } = await fakeRouter({ served: CLEAN_SERVED });
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "pw", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a", OLLAMA_PLAN: "pro", AGNES_PLAN: "starter",
  });
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  const c = names(st);
  assert.deepEqual(c["sonnet-chain"], ["agnes/agnes-2.5-flash", "ds/deepseek-v4-flash(max)"]);
  assert.deepEqual(c["opus-chain"], ["ds-max/deepseek-v4-flash(max)", "agnes/agnes-2.5-flash"]);
  assert.deepEqual(c["fusion-chain"], ["ds-max/deepseek-v4-flash(max)", "ollama/glm-5.2"]);
});

await t("N11: served GLM levels xhigh served = MISMATCH exit 4 naming served-vs-expected", async () => {
  const five = ["low", "medium", "high", "xhigh", "max"];
  const served = CLEAN_SERVED.map((m) => (m.id === "ollama/glm-5.3-flash" || m.id === "ollama/glm-5.3-flash:cloud")
    ? { ...m, thinking_levels: five }
    : { ...m, thinking_levels: m.caps.reasoning ? five : undefined });
  const { server, base } = await fakeRouter({ served });
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "pw", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a", OLLAMA_PLAN: "100", AGNES_PLAN: "100",
  });
  server.close();
  assert.equal(r.code, 4, "glm served five levels must exit 4, got " + r.code + " err=" + r.err.slice(-400));
  assert.ok(String(r.report.served["ollama/glm-5.3-flash"]).includes("levels=[low,medium,high,xhigh,max] (want [low,high,max]) MISMATCH"), "glm served-vs-expected missing: " + r.report.served["ollama/glm-5.3-flash"]);
  assert.ok(r.err.includes("ollama/glm-5.3-flash") && r.err.includes("MISMATCH"), "stderr must name glm mismatch");
});

await t("N11: served GLM levels low/high/max exactly = clean (exit 0)", async () => {
  const five = ["low", "medium", "high", "xhigh", "max"];
  const three = ["low", "high", "max"];
  const served = CLEAN_SERVED.map((m) => {
    if (m.id.startsWith("ollama/glm-5.3-flash")) return { ...m, thinking_levels: three };
    // N11 r2: glm-5.2's real supported set is high/xhigh (no five forced).
    if (m.id === "ollama/glm-5.2") return { ...m, thinking_levels: ["high", "xhigh"] };
    return m.caps.reasoning ? { ...m, thinking_levels: five } : m;
  });
  const { server, base } = await fakeRouter({ served });
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "pw", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a", OLLAMA_PLAN: "100", AGNES_PLAN: "100",
  });
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  assert.equal(r.report.servedSummary.mismatch, 0, "clean levels must have zero mismatches: " + JSON.stringify(r.report.served));
});

await t("N11 r2: real served shape [none,...] on a patched box = clean (exit 0), no false MISMATCH", async () => {
  // QC D1 probe shape: router prepends 'none' (thinkingCanDisable default)
  // and the five-level models serve [none,low,medium,high,xhigh,max].
  // glm-5.2 serves its real supported set, mimo includes max (chunk patch).
  const withNone = ["none", "low", "medium", "high", "xhigh", "max"];
  const three = ["low", "high", "max"];
  const served = CLEAN_SERVED.map((m) => {
    if (m.id.startsWith("ollama/glm-5.3-flash")) return { ...m, thinking_levels: three };
    if (m.id === "ollama/glm-5.2") return { ...m, thinking_levels: ["high", "xhigh"] };
    if (m.id.includes("mimo-v2.6")) return { ...m, thinking_levels: withNone };
    return m.caps.reasoning ? { ...m, thinking_levels: withNone } : m;
  });
  const { server, base } = await fakeRouter({ served });
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "pw", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a", OLLAMA_PLAN: "100", AGNES_PLAN: "100",
  });
  server.close();
  assert.equal(r.code, 0, "none-prefixed served must be clean, got " + r.code + " err=" + r.err.slice(-400) + " served=" + JSON.stringify(r.report.served));
  assert.equal(r.report.servedSummary.mismatch, 0, "none-prefixed served must have zero mismatches: " + JSON.stringify(r.report.served));
  // D3: reasoningLevelsByModel covers every expected id, not one model.
  const byModel = r.report.reasoningLevelsByModel || {};
  assert.ok(Object.keys(byModel).length >= 12, "reasoningLevelsByModel must cover every expected id: " + Object.keys(byModel).join(","));
  assert.deepEqual(byModel["ollama/glm-5.3-flash"], ["low", "high", "max"], "glm-5.3-flash levels in report");
  assert.deepEqual(byModel["ollama/mimo-v2.6-flash"], ["low", "medium", "high", "xhigh", "max"], "mimo levels in report");
  assert.deepEqual(byModel["ollama/glm-5.2"], ["high", "xhigh"], "glm-5.2 levels in report");
  assert.deepEqual(byModel["agnes/agnes-2.5-flash"], ["low", "medium", "high", "xhigh", "max"], "agnes levels in report");
});

await t("N11: vision session route follows a CHANGED live vision setting", async () => {
  const { server, st, base } = await fakeRouter({ served: CLEAN_SERVED, strategies: {} });
  st.settings.capacityAdapter = { vision: { enabled: true, roundRobin: false, models: ["openrouter/nvidia/nemotron-3.5-super-vl:free", "ollama/mimo-v2.6-flash"] } };
  const r = await run(base, {
    NINEROUTER_DASHBOARD_PW: "pw", DEEPSEEK_API_KEY: "d", OLLAMA_API_KEY: "o", AGNES_API_KEY: "a", OLLAMA_PLAN: "100", AGNES_PLAN: "100",
  });
  server.close();
  assert.equal(r.code, 0, r.err.slice(-400));
  assert.equal(r.report.resolvedRoutes.vision, "openrouter/nvidia/nemotron-3.5-super-vl:free", "vision route must be first live vision model, got " + r.report.resolvedRoutes.vision);
});

console.log(failed ? `\n${failed} failed` : "\nall passed");
process.exit(failed ? 1 : 0);
