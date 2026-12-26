// safe-fetch.mjs: the one way a script sends a request that carries a key (Node.js 18+, no dependency).
// The same two doors as shared-utils/safe_http.py.
//
// fetch follows a redirect by itself. It takes Authorization and Cookie off for another host, but sends every
// other header on (x-9r-cli-token, x-api-key), and on 307 and 308 the body too.
//
//   fetchKeyed(url, init)      a redirect is refused; the key goes to no other address
//   fetchDownload(url, init)   a download: the redirect is followed WITHOUT the key
//
// Both take the place of fetch: same arguments, same answer, same errors. A refused redirect is an Error whose
// message is one plain sentence.
import { lookup } from "node:dns/promises";
import { BlockList, isIPv6 } from "node:net";

const REDIRECTS = [301, 302, 303, 307, 308];
const MAX_REDIRECTS = 5;
// The only headers a second address ever gets. A list of what may pass, because a key can have any name.
const PLAIN_HEADERS = ["accept", "range", "user-agent"];

// This computer, its network, and addresses that are nobody's. BlockList reads ::ffff:127.0.0.1 as 127.0.0.1.
const inside = new BlockList();
for (const [net, bits] of [["0.0.0.0", 8], ["10.0.0.0", 8], ["100.64.0.0", 10], ["127.0.0.0", 8], ["169.254.0.0", 16],
  ["172.16.0.0", 12], ["192.0.0.0", 24], ["192.168.0.0", 16], ["198.18.0.0", 15], ["224.0.0.0", 3]]) inside.addSubnet(net, bits);
for (const [net, bits] of [["::", 96], ["fc00::", 7], ["fe80::", 10], ["ff00::", 8]]) inside.addSubnet(net, bits, "ipv6");

export async function fetchKeyed(url, init = {}) {
  const res = await fetch(url, { ...init, redirect: "manual" });
  if (!REDIRECTS.includes(res.status)) return res;
  await res.body?.cancel();
  throw new Error(`HTTP ${res.status}: the address answered with a redirect, which is not followed because this ` +
    "request carries a key; check that the address in the settings is the service's own");
}

export async function fetchDownload(url, init = {}) {
  if ((init.method || "GET").toUpperCase() !== "GET") throw new TypeError("a download is a GET request");
  let next = { ...init, redirect: "manual" };
  for (let left = MAX_REDIRECTS; ; left--) {
    const res = await fetch(url, next);
    const target = REDIRECTS.includes(res.status) && res.headers.get("location");
    if (!target) return res;
    await res.body?.cancel();
    if (!left) throw new Error(`HTTP ${res.status}: the download was sent on too many times`);
    const to = new URL(target, url);
    // shortcut: the name is looked up here and once more by fetch; the certificate check of https is what stops a
    // name that changes in between. Pin the connection to the looked-up address if http is ever allowed.
    const host = to.hostname.replace(/^\[|\]$/g, "");
    if (to.protocol !== "https:" || to.username || to.password ||
        (await lookup(host, { all: true })).some(({ address }) => inside.check(address, isIPv6(address) ? "ipv6" : "ipv4"))) {
      throw new Error(`HTTP ${res.status}: the download was sent on to an address that is not https, or that lies ` +
        "inside this computer or its network, so it is not fetched");
    }
    const given = new Headers(init.headers);
    url = to;
    next = {
      headers: PLAIN_HEADERS.filter((name) => given.has(name)).map((name) => [name, given.get(name)]),
      signal: init.signal,
      redirect: "manual",
    };
  }
}
