// scripts/common/safe-fetch.mjs: a key never reaches the address a redirect names; a download does arrive.
// Two local servers stand in for the service and for the second address. Made-up keys only, no network.
// Run: node safe-fetch.test.mjs (it starts itself once more, so that Node trusts the certificate it makes here).
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import dns from "node:dns";
import http from "node:http";
import https from "node:https";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const HOST = "files.example.test";
const dir = process.env.SAFE_FETCH_TEST_DIR;
if (!dir) {
  const made = mkdtempSync(join(tmpdir(), "safe-fetch-"));
  try {
    execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", `/CN=${HOST}`,
      "-addext", `subjectAltName=DNS:${HOST}`, "-keyout", join(made, "key.pem"), "-out", join(made, "cert.pem")], { stdio: "pipe" });
    const run = spawnSync(process.execPath, [fileURLToPath(import.meta.url)], {
      stdio: "inherit", env: { ...process.env, SAFE_FETCH_TEST_DIR: made, NODE_EXTRA_CA_CERTS: join(made, "cert.pem") },
    });
    process.exitCode = run.status ?? 1;
  } finally {
    rmSync(made, { recursive: true, force: true });
  }
} else {
  // The made-up name has a public address, and its line ends at the local server.
  const [lookup, find] = [dns.lookup, dns.promises.lookup];
  dns.lookup = (host, options, done) => lookup(host === HOST ? "127.0.0.1" : host, options, done);
  dns.promises.lookup = (host, options) => find(host === HOST ? "8.8.8.8" : host, options);
  syncBuiltinESMExports();
  const { fetchKeyed, fetchDownload } = await import("../scripts/common/safe-fetch.mjs");

  const KEY = "made-up-key-123";
  const keyed = { Authorization: `Bearer ${KEY}`, "x-9r-cli-token": KEY, Cookie: `s=${KEY}`, "User-Agent": "the-caller/1", Accept: "image/png" };
  const open = [];
  const site = async (answer, tls) => {
    const server = (tls ? https : http).createServer(tls || {}, async (req, res) => {
      let body = "";
      for await (const part of req) body += part;
      server.got.push({ method: req.method, url: req.url, headers: req.headers, body });
      answer(res);
    });
    server.got = [];
    await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
    server.url = `http://127.0.0.1:${server.address().port}`;
    open.push(server);
    return server;
  };
  const moved = (code, to) => site((res) => res.writeHead(code, { Location: to }).end("moved"));
  const second = await site((res) => res.end("second"));

  try {
    // control: plain fetch hands the key to the second address
    await fetch((await moved(307, `${second.url}/x`)).url, { method: "POST", headers: keyed, body: KEY });
    assert.equal(second.got[0].headers["x-9r-cli-token"], KEY);
    assert.equal(second.got[0].body, KEY);
    second.got.length = 0;

    for (const code of [301, 302, 303, 307, 308]) {
      for (const method of ["GET", "POST", "PUT"]) {
        const first = await moved(code, `${second.url}/x`);
        await assert.rejects(fetchKeyed(`${first.url}/?key=${KEY}`, { method, headers: keyed, body: method === "GET" ? undefined : KEY }),
          (err) => err.message.startsWith(`HTTP ${code}: the address answered with a redirect`) && !err.message.includes(KEY));
      }
    }
    assert.deepEqual(second.got, [], "the second address was called");

    // the scripts that send a key: every request of theirs stops at a redirect
    const { NineRouterClient } = await import("../scripts/common/nine-router-api.mjs");
    const models = await import("../scripts/common/resolve-models.mjs");
    const front = await moved(307, `${second.url}/x`);
    const client = new NineRouterClient(front.url);
    client.useCliToken(KEY);
    client.apiKey = KEY;
    const real = globalThis.fetch;
    globalThis.fetch = (url, init) => real(String(url).replace(/^https:\/\/[^/]+/, front.url), init);
    for (const [name, send] of Object.entries({
      createProvider: () => client.createProvider({ apiKey: KEY }), login: () => client.login(KEY),
      listServedModels: () => client.listServedModels(), chat: () => client.chat("m"), chatOpenAI: () => client.chatOpenAI("m"),
      resolveDeepSeek: () => models.resolveDeepSeek(KEY), resolveOllama: () => models.resolveOllama(KEY),
      resolveAgnes: () => models.resolveAgnes(KEY), resolveOpenRouter: () => models.resolveOpenRouter(KEY),
    })) {
      front.got.length = 0;
      await assert.rejects(send(), /HTTP 307: the address answered with a redirect/, name);
      assert.ok(JSON.stringify(front.got).includes(KEY), `${name}: the first address still gets the key`);
      assert.deepEqual(second.got, [], `${name}: the second address was called`);
    }
    globalThis.fetch = real;

    // method, body, headers, answer, errors and time limit stay the caller's
    const plain = await site((res) => res.writeHead(404, { "X-Told": "yes" }).end("no such thing"));
    const told = await fetchKeyed(`${plain.url}/a?b=1`, { method: "PATCH", headers: keyed, body: "body" });
    assert.deepEqual([told.status, told.ok, told.headers.get("x-told"), await told.text()], [404, false, "yes", "no such thing"]);
    const [asked] = plain.got;
    assert.deepEqual([asked.method, asked.url, asked.body, asked.headers["x-9r-cli-token"]], ["PATCH", "/a?b=1", "body", KEY]);
    const slow = await site(() => {});
    await assert.rejects(fetchKeyed(slow.url, { signal: AbortSignal.timeout(100) }), { name: "TimeoutError" });

    // a download arrives from the second address, without the key
    const store = await site((res) => res.end("the picture"), {
      cert: readFileSync(join(dir, "cert.pem")), key: readFileSync(join(dir, "key.pem")),
    });
    for (const code of [301, 302, 303, 307, 308]) {
      store.got.length = 0;
      const first = await moved(code, `https://${HOST}:${store.address().port}/a.png?signature=abc`);
      assert.equal(await (await fetchDownload(`${first.url}/?key=${KEY}`, { headers: keyed })).text(), "the picture");
      assert.equal(first.got[0].headers["x-9r-cli-token"], KEY, "the first address still gets the key");
      const [got] = store.got;
      assert.deepEqual([got.method, got.url, got.headers["user-agent"], got.headers.accept],
        ["GET", "/a.png?signature=abc", "the-caller/1", "image/png"]);
      assert.ok(!JSON.stringify(store.got).includes(KEY));
    }

    // never to plain http, never inside this computer or its network
    const { port } = second.address();
    for (const to of [second.url, `https://127.0.0.1:${port}/`, `https://localhost:${port}/`, `https://[::1]:${port}/`,
      `https://[::ffff:127.0.0.1]:${port}/`, `https://2130706433:${port}/`, "https://0.0.0.0/", "https://10.0.0.5/",
      "https://192.168.1.1/", "https://169.254.169.254/latest/meta-data", "https://user:pw@8.8.8.8/", "file:///etc/hosts"]) {
      await assert.rejects(fetchDownload((await moved(302, to)).url, { headers: keyed }), /not https, or that lies inside this computer/, to);
    }
    assert.deepEqual(second.got, [], "the second address was called");

    // an endless chain stops, and a download is a GET
    const loop = await site((res) => res.writeHead(302, { Location: `https://${HOST}:${ring.address().port}/` }).end());
    const ring = await site((res) => res.writeHead(302, { Location: "/again" }).end(), {
      cert: readFileSync(join(dir, "cert.pem")), key: readFileSync(join(dir, "key.pem")),
    });
    await assert.rejects(fetchDownload(loop.url), /too many times/);
    assert.equal(ring.got.length, 5);
    await assert.rejects(fetchDownload(second.url, { method: "POST" }), TypeError);
    assert.equal(await (await fetchDownload(second.url)).text(), "second");
    console.log("safe-fetch: ALL PASS");
  } finally {
    for (const server of open) { server.closeAllConnections(); server.close(); }
  }
}
