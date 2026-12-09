#!/usr/bin/env python3
"""price-sync: keep 9Router's dashboard cost correct (Trevor, Dec 7 2026: "Fix it so it's calculating things correctly.").

Shipped copy of the operator tool `~/.claude/tools/9router-price-sync.py` (row Q4).
Why the shipped copy exists: the operator tool logged `UNPRICED agnes/agnes-3.0-flash(high)`
and `UNPRICED deepseek/deepseek-flash(max)` on every 5-minute run, so two models stayed
unpriced forever and 9Router fell back to guessing for them.

The three resolution rules this file fixes:
  * DeepSeek Direct base prices are on record (9Router's own catalog: input 0.14,
    output 0.28, cached 0.0028 per million, cache_creation 0.14, reasoning 0.28;
    a live read of 40,462 recorded rows matched that formula exactly). They are
    now a BASE table here so the "(max)" thinking suffix always resolves.
  * A flat-plan connection has a marginal cost of zero and is named as such, not
    logged as an unpriceable model. Agnes is a Token Plan (connection "Agnes Token
    Plan"); Ollama Cloud and the local Ollama are flat; muse-web is a subscription
    login. Free models (a `-free` suffix) are zero by definition.
  * Anything else is still logged `UNPRICED` and NEVER guessed. Unknown stays
    unknown; a wrong number is worse than a visible gap.

Every 5 min (launchd com.blackceo.9router-price-sync), for each (provider, model)
recorded in usageHistory in the last N days (default 3):
  1. entry exists -> nothing.
  2. flat plan / subscription / free model -> $0.
  3. BASE has the base name, or the same model without its "(suffix)" has an
     entry -> that price.
  4. provider 'openrouter' -> median of OpenRouter's live per-provider prices
     (public endpoints API, no key).
  5. otherwise -> logged UNPRICED, left for a human.
Then every request recorded in the last N days under a name that just got an
entry is re-costed with 9Router's own formula (chunk 6763.js
calculateCostFromTokens), and the Eastern-day totals in usageDaily are corrected
by the same amounts. Only ADDS price entries; never changes an existing one.
Never restarts 9Router (prices are read fresh per request).

Usage:  python3 price-sync.py [days]          sync (default 3 days)
        python3 price-sync.py --dry-run [days] report only, writes nothing
Env:    NINE_ROUTER_DB overrides the database path (tests).
"""
import collections
import datetime
import json
import os
import re
import sqlite3
import statistics
import sys
import urllib.request

DB = os.environ.get("NINE_ROUTER_DB") or os.path.expanduser("~/.9router/db/data.sqlite")
LOG = os.environ.get("NINE_ROUTER_PRICE_LOG") or os.path.expanduser(
    "~/Library/Logs/9router-price-sync.log")
SUFFIX = re.compile(r"\((?:none|minimal|low|medium|high|xhigh|max)\)$")

# Flat-plan / subscription / local providers: marginal cost is zero.
FLAT_PLAN = ("ollama", "ollama-local", "muse-web", "agnes")

# Base prices per million tokens, from 9Router's own catalog (chunk 6763.js).
# Keys are (provider, model-without-thinking-suffix).
BASE = {
    ("deepseek", "deepseek-flash"): {"input": 0.14, "cached": 0.0028, "output": 0.28,
                                     "reasoning": 0.28, "cache_creation": 0.14},
    ("deepseek", "deepseek-v4-pro"): {"input": 0.435, "cached": 0.003625, "output": 0.87,
                                      "reasoning": 0.87, "cache_creation": 0.435},
}


def log(msg, dry=False):
    if dry:
        print(msg)
        return
    with open(LOG, "a") as f:
        f.write(f"{datetime.datetime.now():%Y-%m-%d %-I:%M %p} {msg}\n")


def P(i, c, o, cw=0.0):
    return {"input": i, "output": o, "cached": c, "reasoning": o, "cache_creation": cw}


def openrouter_price(base, timeout=20):
    try:
        e = json.load(urllib.request.urlopen(
            f"https://openrouter.ai/api/v1/models/{base}/endpoints", timeout=timeout))["data"]["endpoints"]
    except Exception:
        return None
    if not e:
        return None
    med = lambda k: statistics.median(float(x["pricing"].get(k) or 0) * 1e6 for x in e)
    i, o = med("prompt"), med("completion")
    cr = [float(x["pricing"]["input_cache_read"]) * 1e6 for x in e if x["pricing"].get("input_cache_read")]
    cw = [float(x["pricing"]["input_cache_write"]) * 1e6 for x in e if x["pricing"].get("input_cache_write")]
    return P(round(i, 6),
             round(statistics.median(cr), 6) if cr else round(i, 6),
             round(o, 6),
             round(statistics.median(cw), 6) if cw else 0)


def cost(t, p):  # 9Router's own formula (chunk 6763.js calculateCostFromTokens)
    d = t.get("prompt_tokens") or t.get("input_tokens") or 0
    e = t.get("cached_tokens") or t.get("cache_read_input_tokens") or 0
    f = t.get("cache_creation_input_tokens") or 0
    c = max(0, d - e - f) * p["input"] / 1e6
    if e > 0:
        c += e * ((p.get("cached") or p["input"]) / 1e6)
    c += (t.get("completion_tokens") or t.get("output_tokens") or 0) * p["output"] / 1e6
    j = t.get("reasoning_tokens") or 0
    if j > 0:
        c += j * ((p.get("reasoning") or p["output"]) / 1e6)
    if f > 0:
        c += f * ((p.get("cache_creation") or p["input"]) / 1e6)
    return c


def resolve(prov, model, kv, dry=False):
    """Return (price or None, reason). Never guesses."""
    if not prov or not model:
        return None, None
    if model in kv.get(prov, {}):
        return None, "have"                       # already priced
    base = SUFFIX.sub("", model)
    if prov in FLAT_PLAN or re.search(r"-free(\(|$)", model):
        return P(0, 0, 0), "flat-plan"            # flat plan / subscription / free
    if (prov, base) in BASE:
        return dict(BASE[(prov, base)]), "base"
    if base in kv.get(prov, {}):
        return dict(kv[prov][base]), "sibling"    # same model without its suffix
    if prov == "openrouter":
        p = openrouter_price(base)
        if p is not None:
            return p, "openrouter"
    return None, "unpriced"


def sync(db_path=DB, days=3, dry=False):
    db = sqlite3.connect(db_path, timeout=30)
    db.execute("pragma busy_timeout=30000")
    kv = {k: json.loads(v) for k, v in
          db.execute("select key, value from kv where scope='pricing'")}
    since = f"-{days} days"
    seen = set(db.execute(
        "select distinct provider, model from usageHistory "
        "where timestamp >= strftime('%Y-%m-%dT%H:%M:%S','now',?)", (since,)))
    added = []
    for prov, model in sorted(seen):
        price, reason = resolve(prov, model, kv, dry)
        if reason == "have":
            continue
        if price is None:
            log(f"UNPRICED {prov}/{model} - no entry, no base entry, no live price; "
                "9Router will guess for it", dry)
            continue
        kv.setdefault(prov, {})[model] = price
        added.append((prov, model, reason))
        log(f"PRICED {prov}/{model} ({reason})", dry)
    if not added or dry:
        if not added:
            log("nothing to add", dry)
        return {"added": added, "recosted": 0}
    db.execute("begin")
    for prov in {p for p, _, _ in added}:
        db.execute(
            "insert into kv(scope,key,value) values('pricing',?,?) "
            "on conflict(scope,key) do update set value=excluded.value",
            (prov, json.dumps(kv[prov])))
    deltas = collections.defaultdict(float)
    n = 0
    for prov, model, _ in added:
        p = kv[prov][model]
        rows = db.execute(
            "select id,timestamp,connectionId,apiKey,endpoint,cost,tokens,"
            "promptTokens,completionTokens from usageHistory "
            "where provider=? and model=? and timestamp >= "
            "strftime('%Y-%m-%dT%H:%M:%S','now',?)", (prov, model, since)).fetchall()
        for rid, ts, conn, ak, ep, old, tok, pt, ct in rows:
            try:
                t = json.loads(tok) if tok else {}
            except Exception:
                t = {}
            t = t or {"prompt_tokens": pt or 0, "completion_tokens": ct or 0}
            new = cost(t, p)
            db.execute("update usageHistory set cost=? where id=?", (new, rid))
            n += 1
            day = (datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
                   - datetime.timedelta(hours=5)).strftime("%Y-%m-%d")
            dl = new - (old or 0)
            for k in ("cost", f"P|{prov}", f"M|{model}|{prov}", f"A|{conn}",
                      f"K|{ak}|{model}|{prov}", f"E|{ep}|{model}|{prov}"):
                deltas[(day, k)] += dl
    tables = {"P": "byProvider", "M": "byModel", "A": "byAccount",
              "K": "byApiKey", "E": "byEndpoint"}
    for day in sorted({d for d, _ in deltas}):
        row = db.execute("select data from usageDaily where dateKey=?", (day,)).fetchone()
        if not row:
            continue
        d = json.loads(row[0])
        for (dd, k), v in deltas.items():
            if dd != day:
                continue
            if k == "cost":
                d["cost"] = max(0.0, d.get("cost", 0) + v)
                continue
            typ, rest = k.split("|", 1)
            ent = d.get(tables[typ], {}).get(rest)
            if ent is not None:
                ent["cost"] = max(0.0, ent.get("cost", 0) + v)
        db.execute("update usageDaily set data=? where dateKey=?", (json.dumps(d), day))
    db.commit()
    log(f"ADDED prices for {len(added)} model names: "
        f"{', '.join(p + '/' + m for p, m, _ in added)} | re-costed {n} requests "
        f"(last {days} days)", dry)
    return {"added": added, "recosted": n}


def main(argv):
    dry = "--dry-run" in argv
    args = [a for a in argv if not a.startswith("-")]
    days = int(args[0]) if args and args[0].isdigit() else 3
    sync(DB, days, dry)


if __name__ == "__main__":
    main(sys.argv[1:])
