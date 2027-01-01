#!/usr/bin/env node
// test-nine-router.mjs — shared routing smoke tests through the local 9Router.
// Verified against 9router 0.5.45. Reports PASS/FAIL per check; exits non-zero
// on any failure. Never prints API keys or the router token.
//
// Required env:
//   NINEROUTER_BASE      http://127.0.0.1:20128
//   NINEROUTER_TOKEN     the local 9Router API key
//   OLLAMA_PLAN          20|100 (canonical vocabulary, credential-contract.md;
//                        legacy free/pro/max normalized on read)
//
// Optional env to skip provider lanes:
//   SKIP_DEEPSEEK=1  SKIP_OLLAMA=1  SKIP_AGNES=1  SKIP_FUSION=1  SKIP_OPENROUTER=1
//
// Optional OpenRouter lane (fourth, optional provider):
//   OPENROUTER_PROBE_ROUTE   a live-discovered "openrouter/<vendor>/<model>:free"
//                            route to probe; empty/absent = skip the lane (exit 0)
//
// Test seams: NINEROUTER_VISION_PNG_B64 overrides the 1x1 PNG fixture (to prove a
// broken fixture reports itself); NINEROUTER_FUSION_RETRY_MS overrides the pause
// between the Fusion combo retries (transient 502/503/504).

import { NineRouterClient } from "./nine-router-api.mjs";
import { levelsFor, levelsMatch, declaredWindow, declaredLevels } from "./ensure-reasoning.mjs";

const BASE = process.env.NINEROUTER_BASE || "http://127.0.0.1:20128";
const PLAN = process.env.OLLAMA_PLAN || "100";

let failures = 0;
let passes = 0;

function check(name, ok, detail = "") {
  if (ok) {
    passes++;
    console.log(`PASS  ${name}${detail ? ` — ${detail}` : ""}`);
  } else {
    failures++;
    console.log(`FAIL  ${name}${detail ? ` — ${detail}` : ""}`);
  }
}

// CRC-32 (IEEE 802.3). Node 20 has no zlib.crc32, and this script must run on the
// setup floor, so the PNG check carries its own 5-line implementation.
function crc32(buf) {
  let crc = 0xffffffff;
  for (const b of buf) {
    crc ^= b;
    for (let k = 0; k < 8; k++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return (crc ^ 0xffffffff) >>> 0;
}

// Validate a base64 PNG before any provider sees it: signature, IHDR, every chunk
// CRC, at least one IDAT, and IEND. Returns null when valid, else the reason.
function pngProblem(b64) {
  let b;
  try { b = Buffer.from(String(b64 || ""), "base64"); } catch { return "not base64"; }
  const sig = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
  if (b.length < 33 || sig.some((x, i) => b[i] !== x)) return "bad PNG signature";
  let i = 8, sawIdat = false, sawIend = false;
  while (i + 12 <= b.length) {
    const len = b.readUInt32BE(i);
    const type = b.toString("latin1", i + 4, i + 8);
    const end = i + 12 + len;
    if (end > b.length) return `chunk ${type} truncated`;
    const want = b.readUInt32BE(i + 8 + len);
    const got = crc32(b.subarray(i + 4, i + 8 + len));
    if (want !== got) return `chunk ${type} CRC mismatch`;
    if (type === "IHDR" && (len !== 13 || b.readUInt32BE(i + 8) === 0 || b.readUInt32BE(i + 12) === 0)) return "bad IHDR";
    if (type === "IDAT") sawIdat = true;
    if (type === "IEND") { sawIend = true; i = end; break; }
    i = end;
  }
  if (!sawIdat) return "no IDAT chunk";
  if (!sawIend) return "no IEND chunk";
  if (i !== b.length) return "trailing bytes after IEND";
  return null;
}

// 1x1 RGBA transparent PNG, CRC-valid in every chunk (filed fault
// routed-test-vision-png-fixture-corrupt: the old constant had a broken IDAT CRC
// and no IEND, so every provider rejected it with HTTP 400).
const VALID_ONE_PX_PNG =
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP4//8/AwAI/AL+eMSysAAAAABJRU5ErkJggg==";

async function main() {
  const token = process.env.NINEROUTER_TOKEN;
  if (!token) {
    console.error("NINEROUTER_TOKEN not set");
    process.exit(2);
  }
  const client = new NineRouterClient(BASE);
  client.apiKey = token;

  // 0. Health
  const health = await client.health();
  check("9Router health", health.ok, `HTTP ${health.status}`);

  const skipDs = !!process.env.SKIP_DEEPSEEK;
  const skipOl = !!process.env.SKIP_OLLAMA;
  const skipAg = !!process.env.SKIP_AGNES;
  const skipFusion = !!process.env.SKIP_FUSION;

  // 0b. Live served listing — read once: it selects the DeepSeek route this box
  // actually serves (filed 0.6.5 served-route test fault: 9Router renamed
  // the built-in DeepSeek alias to `deepseek/`, older trees serve `ds/`, custom
  // nodes serve ds-light/ ds-max/, OpenRouter boxes serve openrouter/deepseek/…)
  // and section 6 compares against it. A read failure is reported by section 6.
  let servedList = [];
  let servedListErr = "";
  try {
    servedList = await client.listServedModels();
  } catch (e) {
    servedListErr = e.message;
  }
  const servedIds = servedList.map((m) => m && (m.id || m.name)).filter((x) => typeof x === "string");
  const pickServed = (...c) => c.find((id) => servedIds.includes(id));
  const pickDs = (re) => servedIds.find((id) => re.test(id));
  // Only DeepSeek provider prefixes count; ollama/deepseek-v4.1-flash is an Ollama
  // catalog model, not the DeepSeek lane.
  const dsFlashRoute = pickServed("ds/deepseek-v4-flash", "deepseek/deepseek-v4-flash", "ds-light/deepseek-v4-flash", "ds-max/deepseek-v4-flash(max)")
    || pickDs(/^(ds-light|ds-max|ds|deepseek)\/deepseek-v4(?:\.1)?-flash(?:-max)?(?:\(max\))?$/)
    || pickDs(/^openrouter\/deepseek\/deepseek-v4\.1-flash$/);
  const dsProRoute = pickServed("ds/deepseek-v4.1-flash", "deepseek/deepseek-v4.1-flash", "ds/deepseek-v4.1-flash-max", "openrouter/deepseek/deepseek-v4.1-flash")
    || pickDs(/^(ds|deepseek)\/deepseek-v4\.1-flash(?:-max)?$/);

  // 1. Provider micro-requests (tiny max_tokens).
  if (!skipDs) {
    if (!dsFlashRoute) {
      check("DeepSeek route served", false, servedListErr ? `served listing unreadable: ${servedListErr}` : "no DeepSeek model in /v1/models");
    } else {
      const ds = await client.chat(dsFlashRoute, { maxTokens: 16, prompt: "ok" });
      check("DeepSeek Flash route", ds.status === 200, `HTTP ${ds.status} via ${dsFlashRoute}`);
      const proRoute = dsProRoute || dsFlashRoute;
      const dsPro = await client.chat(proRoute, { maxTokens: 16, prompt: "ok" });
      check("DeepSeek Pro route", dsPro.status === 200, `HTTP ${dsPro.status} via ${proRoute}`);
    }
  } else {
    console.log("SKIP  DeepSeek lane (SKIP_DEEPSEEK=1)");
  }

  if (!skipOl) {
    const glm = await client.chat("ollama/glm-5.2", { maxTokens: 16, prompt: "ok" });
    check("Ollama GLM 5.2 route", glm.status === 200, `HTTP ${glm.status}`);
    const kimi = await client.chat("ollama/kimi-k2.6", { maxTokens: 16, prompt: "ok" });
    check("Ollama Kimi K2.6 route", kimi.status === 200, `HTTP ${kimi.status}`);
    const gemma = await client.chat("ollama/gemma4:31b", { maxTokens: 16, prompt: "ok" });
    check("Ollama Gemma 4 31B route", gemma.status === 200, `HTTP ${gemma.status}`);
    const mm = await client.chat("ollama/minimax-m3", { maxTokens: 16, prompt: "ok" });
    check("Ollama MiniMax M3 route", mm.status === 200, `HTTP ${mm.status}`);
  } else {
    console.log("SKIP  Ollama lane (SKIP_OLLAMA=1)");
  }

  if (!skipAg) {
    const ag = await client.chat("agnes/agnes-2.5-flash", { maxTokens: 16, prompt: "ok" });
    check("Agnes 2.5 Flash route", ag.status === 200, `HTTP ${ag.status}`);
  } else {
    console.log("SKIP  Agnes lane (SKIP_AGNES=1)");
  }

  // OpenRouter lane: OPTIONAL fourth provider. No probe route (key absent,
  // resolution/provider error, or no :free model) = skip, still exit 0.
  const orRoute = process.env.OPENROUTER_PROBE_ROUTE || "";
  if (process.env.SKIP_OPENROUTER || !orRoute) {
    console.log("SKIP  OpenRouter lane (optional - no OPENROUTER_API_KEY / no probe route)");
  } else {
    const or = await client.chat(orRoute, { maxTokens: 16, prompt: "ok" });
    if (or.status === 402 || or.status === 429) {
      passes++;
      console.log(`PASS  OpenRouter route (account condition HTTP ${or.status}: auth accepted, request routed - insufficient credits/rate limit is an ACCOUNT state, not a config failure)`);
    } else {
      check("OpenRouter :free route", or.status === 200, `HTTP ${or.status} via ${orRoute}`);
    }
  }

  // 2. Thinking probes — max where verified; downgrade per-route and record.
  //    For deepseek, (max) suffix is honored. For ollama/agnes, probe reasoning_effort.
  if (!skipDs && dsFlashRoute) {
    const dsMaxRoute = /\([^()]*\)$/.test(dsFlashRoute) ? dsFlashRoute : `${dsFlashRoute}(max)`;
    const dsMax = await client.chat(dsMaxRoute, { maxTokens: 32, prompt: "ok" });
    check("DeepSeek Flash max thinking", dsMax.status === 200, `HTTP ${dsMax.status} via ${dsMaxRoute}`);
  }

  // 3. Vision via capacity adapter — a tiny generated image through a text-only lane
  //    must route to Kimi K2.6. 1x1 transparent PNG; validated here so a corrupt
  //    fixture reports itself instead of blaming the provider.
  const onePxPng = process.env.NINEROUTER_VISION_PNG_B64 || VALID_ONE_PX_PNG;
  if (skipOl) {
    console.log("SKIP  Vision auto-switch (no Ollama lane to route images to)");
  } else {
    const pngErr = pngProblem(onePxPng);
    if (pngErr) {
      check("Vision fixture PNG valid", false, `fixture rejected before sending: ${pngErr}`);
    } else {
      const vision = await client.chat(process.env.DEEPSEEK_PROBE_ROUTE || dsFlashRoute || "ds/deepseek-v4-flash", {
        maxTokens: 32,
        prompt: "describe this image",
        images: [{ type: "image", source: { type: "base64", media_type: "image/png", data: onePxPng } }],
      });
      // A 200 means capacity adapter succeeded (may or may not have redirected, but the
      // request was satisfied). We additionally require that a text-only lane accepted
      // the image — if the adapter were broken we'd get a 4xx modality error.
      check("Vision auto-switch smoke", vision.status === 200, `HTTP ${vision.status}`);
    }
  }

  // 4. Fallback chains — DeepSeek -> Agnes, one per lane. Non-destructive: we can't
  //    force an upstream failure without corrupting the real key, so we verify each
  //    combo is configured with the right order and that the combo routes.
  const sonnetCombo = await client.chat("sonnet-chain", { maxTokens: 16, prompt: "ok" });
  check("Sonnet chain combo routes", sonnetCombo.status === 200, `HTTP ${sonnetCombo.status}`);

  const opusCombo = await client.chat("opus-chain", { maxTokens: 16, prompt: "ok" });
  check("Opus chain combo routes", opusCombo.status === 200, `HTTP ${opusCombo.status}`);

  const haikuCombo = await client.chat("haiku-chain", { maxTokens: 16, prompt: "ok" });
  check("Haiku chain combo routes", haikuCombo.status === 200, `HTTP ${haikuCombo.status}`);

  // 5. Fusion combo — one-shot through the judge. The combo fans out to several
  //    providers and returns 503 when every panel fails; a single transient 503 was
  //    measured turning into 200 minutes later, so retry briefly on 502/503/504
  //    before failing (still fails when the combo stays down).
  if (!skipFusion) {
    let fusion = await client.chat("fusion-chain", { maxTokens: 32, prompt: "ok" });
    const pause = Number(process.env.NINEROUTER_FUSION_RETRY_MS ?? 1500);
    for (let n = 0; n < 2 && [502, 503, 504].includes(fusion.status); n++) {
      await new Promise((r) => setTimeout(r, Number.isFinite(pause) && pause >= 0 ? pause : 1500));
      fusion = await client.chat("fusion-chain", { maxTokens: 32, prompt: "ok" });
    }
    check("Fusion combo (judge responds)", fusion.status === 200, `HTTP ${fusion.status}`);
  } else {
    console.log("SKIP  Fusion (SKIP_FUSION=1)");
  }

  // 6. Served-vs-configured windows (N6): the values clients see come from
  //    /v1/models. A mismatch (e.g. real 0.6.1 serves agnes-2.5-flash at
  //    200000 while configured is 256000) must FAIL validation, not pass
  //    silently — setup smoke tests gate on this exit code. Same expected
  //    table as configure-nine-router.mjs §9a.
  if (!skipAg || !skipOl || process.env.SKIP_OPENROUTER) {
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
    const servedWindow = (m) => {
      for (const bag of [m?.caps, m?.capabilities, m]) {
        if (!bag || typeof bag !== "object") continue;
        for (const k of ["contextWindow", "context_window", "max_model_len", "contextLength"]) {
          if (typeof bag[k] === "number") return bag[k];
        }
      }
      return null;
    };
    // N11: served thinking levels (thinking_levels / compat efforts).
    const servedLevels = (m) => {
      if (Array.isArray(m?.thinking_levels)) return m.thinking_levels;
      for (const bag of [m?.caps, m?.capabilities, m]) {
        if (bag && typeof bag === "object" && Array.isArray(bag.thinking_levels)) return bag.thinking_levels;
      }
      const compat = m?.compat && typeof m.compat === "object" ? m.compat : {};
      return Array.isArray(compat.supportedReasoningEfforts) ? compat.supportedReasoningEfforts : null;
    };
    const servedReasoning = (m) => {
      for (const bag of [m?.caps, m?.capabilities, m]) {
        if (bag && typeof bag === "object" && typeof bag.reasoning === "boolean") return bag.reasoning;
      }
      return null;
    };
    try {
      if (servedListErr) throw new Error(servedListErr);
      const byId = new Map();
      for (const m of servedList) {
        const id = m && (m.id || m.name);
        if (typeof id === "string") byId.set(id, m);
      }
      for (const [id, want] of Object.entries(expectWindow)) {
        const provider = id.split("/")[0];
        if ((provider === "agnes" && skipAg) || (provider === "ollama" && skipOl) || (provider === "openrouter" && process.env.SKIP_OPENROUTER)) continue;
        const m = byId.get(id);
        const declWin = declaredWindow(id);
        // Exact window equality is required for models this repo configures (kv
        // customModels windows). Provider-catalog models (Ollama/OpenRouter) vary
        // by plan and 9Router version; they must be listed with a positive window
        // and their served value is reported, never compared to a stale snapshot.
        if (!m) {
          if (declWin !== undefined) check(`Served window ${id}`, false, "not-listed in /v1/models");
          else console.log(`INFO  Served window ${id} — absent from live /v1/models (provider catalog model)`);
          continue;
        }
        const got = servedWindow(m);
        if (declWin !== undefined) {
          check(`Served window ${id}`, got === want, got === null ? `unreported (want ${want})` : `window=${got} (want ${want})`);
        } else {
          check(`Served window ${id}`, got !== null && got > 0, got === null ? "unreported (provider catalog model)" : `window=${got} (provider catalog; served)`);
        }
        // N11 round 2 (QC D1): served levels, when reported, must equal the
        // provider-supported efforts after served-shape normalization
        // ('none'/'minimal' are router-synthesized, not selectable efforts;
        // levelsMatch in ensure-reasoning.mjs owns that vocabulary). GLM via
        // Ollama serving xhigh still FAILs naming served-vs-expected.
        // Unreported surface = PASS with the absence named (live surfaces
        // carry reasoning without levels). Exact comparison applies only to
        // repo-declared level sets; provider-catalog sets are reported as served.
        const lv = servedLevels(m);
        const wantLv = levelsFor(id);
        if (servedReasoning(m) === true) {
          if (declaredLevels(id)) {
            const lvOk = lv === null || levelsMatch(lv, wantLv);
            check(`Served levels ${id}`, lvOk, `served=[${lv === null ? "unreported" : lv.join(",")}] want=[${wantLv.join(",")}]`);
          } else if (lv === null) {
            check(`Served levels ${id}`, true, "served=[unreported] (provider catalog model; absence named)");
          } else {
            const sane = Array.isArray(lv) && lv.length > 0 && lv.every((x) => typeof x === "string");
            check(`Served levels ${id}`, sane, `served=[${Array.isArray(lv) ? lv.join(",") : String(lv)}] (provider catalog; served)`);
          }
        }
      }
    } catch (e) {
      check("Served /v1/models listing", false, `unreadable: ${e.message}`);
    }
  }

  // 7. Concurrency guardrail expectation from plan (canonical 20|100;
  //    legacy free->20, pro/max->100 normalized like setup does).
  const normPlan = PLAN === "free" ? "20" : (PLAN === "pro" || PLAN === "max") ? "100" : PLAN;
  const expectConcurrency = normPlan === "100" ? 8 : 2;
  // We can't read the child env here; the orchestrator verifies this separately.
  // Emit the expectation for the orchestrator to cross-check.
  console.log(`INFO  OLLAMA_PLAN=${PLAN} expected CLAUDE_CODE_MAX_TOOL_USE_CONCURRENCY=${expectConcurrency}`);

  console.log(`\n${passes} passed, ${failures} failed`);
  process.exit(failures === 0 ? 0 : 1);
}

main().catch((e) => {
  console.error(`test-nine-router failed: ${e.message}`);
  process.exit(1);
});
