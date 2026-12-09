#!/usr/bin/env python3
"""Tests for scripts/price-sync.py (row Q4: 9Router shows the right cost).

Runs against a throwaway SQLite database built to 9Router's real schema, so the
test proves the two live gaps the audit found (P10#56) are closed:
  * `deepseek/deepseek-flash(max)` resolves from the recorded base prices
  * `agnes/agnes-3.0-flash(high)` on the "Agnes Token Plan" connection is $0
and that a true unknown stays UNPRICED rather than guessed.

Run:  python3 -I -B scripts/test_price_sync.py
"""
import importlib.util
import json
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
TOOL = HERE / "price-sync.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("price_sync", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SCHEMA = """
CREATE TABLE kv (scope TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (scope, key));
CREATE TABLE usageHistory (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL,
  provider TEXT, model TEXT, connectionId TEXT, apiKey TEXT, endpoint TEXT,
  promptTokens INTEGER DEFAULT 0, completionTokens INTEGER DEFAULT 0, cost REAL DEFAULT 0,
  status TEXT, tokens TEXT, meta TEXT);
CREATE TABLE usageDaily (dateKey TEXT PRIMARY KEY, data TEXT NOT NULL);
"""

NOW = "2026-12-09T06:00:00.000Z"   # inside the default 3-day window
DAY = "2026-12-09"


def build_db(path):
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    # one recorded request per model, tokens chosen so the arithmetic is exact
    rows = [
        ("deepseek", "deepseek-flash(max)", '{"prompt_tokens":1000000,"completion_tokens":0}'),
        ("agnes", "agnes-3.0-flash(high)", '{"prompt_tokens":1000,"completion_tokens":2000}'),
        ("muse", "muse-ember-1.1(max)", '{"prompt_tokens":10,"completion_tokens":10}'),
        ("somevendor", "mystery-model", '{"prompt_tokens":10,"completion_tokens":10}'),
    ]
    # muse keeps an apikey connection with no proven flat plan (3rd-party musebot?):
    # it must stay UNPRICED, never silently zeroed.
    for prov, model, tokens in rows:
        db.execute(
            "insert into usageHistory(timestamp, provider, model, connectionId, apiKey, "
            "endpoint, promptTokens, completionTokens, cost, tokens) "
            "values(?,?,?,?,?,?,?,?,?,?)",
            (NOW, prov, model, "c1", "k1", "e1", 0, 0, 0.0, tokens))
    db.execute("insert into usageDaily(dateKey, data) values(?,?)",
               (DAY, json.dumps({"cost": 0.0, "byProvider": {
                   "deepseek": {"cost": 0.0},
                   "agnes": {"cost": 0.0},
               }})))
    db.commit()
    db.close()


def run():
    work = tempfile.mkdtemp(prefix="price-sync-test-")
    try:
        db_path = os.path.join(work, "data.sqlite")
        build_db(db_path)
        log_path = os.path.join(work, "price-sync.log")
        os.environ["NINE_ROUTER_DB"] = db_path
        os.environ["NINE_ROUTER_PRICE_LOG"] = log_path
        tool = load_tool()

        result = tool.sync(db_path, days=3, dry=False)
        added = {(p, m): r for p, m, r in result["added"]}

        # 1. the DeepSeek gap: base prices resolve, the long-form suffix included
        assert ("deepseek", "deepseek-flash(max)") in added, added
        assert added[("deepseek", "deepseek-flash(max)")] == "base", added

        # 2. the Agnes gap: a Token Plan connection costs zero, never "unpriced"
        assert ("agnes", "agnes-3.0-flash(high)") in added, added
        assert added[("agnes", "agnes-3.0-flash(high)")] == "flat-plan", added

        # 3. a provider we have no proven price for (muse, apikey connection with
        #    no published rate) stays UNPRICED, never silently zeroed
        assert ("muse", "muse-ember-1.1(max)") not in added, added
        log_text = open(log_path).read()
        assert "UNPRICED muse/muse-ember-1.1(max)" in log_text, log_text

        # 4. a true unknown is NEVER guessed
        assert ("somevendor", "mystery-model") not in added, added
        log_text = open(log_path).read()
        assert "UNPRICED somevendor/mystery-model" in log_text, log_text

        db = sqlite3.connect(db_path)
        kv = {k: json.loads(v) for k, v in
              db.execute("select key, value from kv where scope='pricing'")}
        # 1e6 input tokens at $0.14/M = $0.14 exactly
        assert abs(kv["deepseek"]["deepseek-flash(max)"]["input"] - 0.14) < 1e-12
        assert abs(kv["deepseek"]["deepseek-flash(max)"]["cached"] - 0.0028) < 1e-12
        cost = db.execute("select cost from usageHistory where provider='deepseek'").fetchone()[0]
        assert abs(cost - 0.14) < 1e-9, cost
        assert db.execute(
            "select cost from usageHistory where provider='agnes'").fetchone()[0] == 0.0
        daily = json.loads(db.execute(
            "select data from usageDaily where dateKey=?", (DAY,)).fetchone()[0])
        assert abs(daily["cost"] - 0.14) < 1e-9, daily
        db.close()

        # 5. dry run writes nothing
        db2 = os.path.join(work, "data2.sqlite")
        build_db(db2)
        r2 = load_tool().sync(db2, days=3, dry=True)
        assert r2["recosted"] == 0
        d2 = sqlite3.connect(db2)
        assert d2.execute(
            "select count(*) from kv where scope='pricing'").fetchone()[0] == 0
        d2.close()

        # 6. an already-priced model is left alone (only ADDS, never changes)
        db3 = os.path.join(work, "data3.sqlite")
        build_db(db3)
        d3 = sqlite3.connect(db3)
        d3.execute("insert into kv(scope,key,value) values('pricing','deepseek',?)",
                   (json.dumps({"deepseek-flash(max)": {"input": 9, "output": 9,
                                                        "cached": 9, "reasoning": 9,
                                                        "cache_creation": 9}}),))
        d3.commit()
        d3.close()
        r3 = load_tool().sync(db3, days=3, dry=False)
        assert ("deepseek", "deepseek-flash(max)") not in {(p, m) for p, m, _ in r3["added"]}
        d3 = sqlite3.connect(db3)
        kept = json.loads(d3.execute(
            "select value from kv where scope='pricing' and key='deepseek'").fetchone()[0])
        assert kept["deepseek-flash(max)"]["input"] == 9, kept
        d3.close()

        print("price-sync: all 6 proofs PASS")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(run())
