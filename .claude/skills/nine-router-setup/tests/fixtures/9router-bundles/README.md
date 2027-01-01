# 9Router bundle excerpts

Verbatim excerpts of the npm-published `9router` prebuilt bundle (`app/.next-cli-build/server/chunks/*.js`, MIT licence,
https://www.npmjs.com/package/9router), taken with `npm pack 9router@<version>` and never installed. Each file is the
bytes of one webpack module (or one function) from the real chunk, wrapped in `exports.modules={...}` only so it parses.
They are what the guards' content anchors are tested against in `tests/test-9router-guards-new-bundles.sh`.

| file | what it is |
|---|---|
| `converter.js` | stream converter module 71857 (`new TextEncoder`, `translate`/`passthrough`, `transform`, `flush`) — ollama-done and ollama-stream-error |
| `combo.js` | combo module (`18910` up to 0.5.104, `25308` from 0.5.109), export `Pr` — failover guard, ollama-overload guard |
| `resolver.js` | model resolver module 38775, export `mA` — required by the two guards above |
| `nonstream.js` | non-stream response module 5016 — ollama-overload guard, part B |
| `effort.js` | the `case"deepseek"` branch of the thinking serializer — deepseek-effort |
| `serializer.js` | the thinking-intent helpers and the applier function — GLM 5.3 guard, part D |

Versions: `0.5.104` (last version the guards were written against), `0.5.111`, `0.5.112`. For 0.5.111 only `effort.js`
and `serializer.js` differ from 0.5.112 (the serializer call has six arguments up to 0.5.111, seven from 0.5.112); the
0.5.111 converter and combo modules are byte-identical to 0.5.112's (compared with `cmp` when these fixtures were cut),
so the test runs 0.5.111 against the 0.5.112 copies of those.

## 0.5.128

Added for `tests/test-9router-nineguards-fleetfix.sh` (verbatim excerpts, same wrapping rule). They carry the shapes introduced in 0.5.116 and still current in 0.5.128:
`cli-kill.js` (`killAllAppProcesses()` with no parameter; nextserver guard), `cachecontrol.js` (the `preserveCacheControl` literal gated on the OPENAI target),
`transport.js` (transformRequest with the stream_options clause and the extra `(provider, format, credentials)` call; GLM 5.3 part C), `serializer.js` (the applier whose
call carries the eighth `String(...).startsWith("openai-compatible-")` argument; part D) and `nonstream-reasoning.js` (the string `reasoning` read; part F).

## 0.6.5

Added for `tests/test-9router-065-lvl-caps.sh` and filed fault `lvl-caps-anchor-gone-065` (verbatim module excerpts, same wrapping rule).
0.6.5 re-serialized the N11 lvl-caps targets: the levels table moved to `u=[{provider:"antigravity",...` (the old `o=[{pattern:` insert anchor is gone)
and the caps resolver was split into a helper plus two consumers.
`lvl-caps-1835.js` (module 46714: levels table + resolver, first copy), `lvl-caps-7843.js` (module 72239: second levels copy),
`lvl-caps-24.js` (module 24: caps resolver S/T and declared-caps helper), `lvl-caps-4334.js` (module 64334: second resolver copy),
`lvl-caps-3445.js` (functions J, K, L from the large-bundle copy: declared-caps helper and both consumers),
`lvl-caps-5349.js` (module 65349: installCustomCapsSource, E1) and `lvl-caps-5891.js` (module 2574: buildModelsList combo branch, E4).
