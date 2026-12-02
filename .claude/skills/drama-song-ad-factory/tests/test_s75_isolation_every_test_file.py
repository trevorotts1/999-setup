"""Skill 75 v2.9.220: EVERY test, however started, cannot reach the network or a real key.

The first isolation (v2.9.219) lived in a pytest fixture, so it only worked under
``pytest`` started at the skill root. Run as plain ``python3 <test file>`` (how
the CI empty-HOME step and operators run them) or ``pytest`` started from a
test's own folder, 37 files reached ``api.kie.ai`` with the operator's real key
through Skill 74's ``kie_live_adapter.py prompt-budget``, and some wrote
``.kie-verified-<hash>.json`` / ``control/origin-migration.json`` into the
checkout.

This test pins the fix with a canary key, a sentinel and a control:

1. the isolation lives in an allowed folder (``scripts/core/isolation_guard``),
   never at the skill's top level (the packaging allowlist);
2. EVERY ``test_*.py`` in the tree carries the one shared entry as its first
   statement after the docstring;
3. a sample (the files the QC named, and more) run script-style, and one run as
   ``pytest`` from the test's own folder, with canary keys in the environment, a
   fake HOME holding canary secret files and a socket sentinel on PYTHONPATH:
   zero outbound attempts, no canary anywhere, nothing new written into the
   checkout;
4. CONTROLS (the sentinel must discriminate): a script with no entry that
   connects out, and one whose CHILD process connects out, are both caught; a
   file WITH the entry is refused at the connect, its child is armed too, the
   canary key is gone, and HOME is empty.

Run: python3 tests/test_s75_isolation_every_test_file.py
"""
import os as _s75o, sys as _s75s; _s75s.path.insert(0, _s75o.path.join(_s75o.path.dirname(_s75o.path.abspath(__file__)), "..", "scripts", "core", "isolation_guard")); import s75_isolation as _s75i; _s75i.arm_process(); _s75s.path.pop(0)  # noqa: E402,F401  (Skill 75 test isolation: one shared entry)
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
CORE = os.path.join(SKILL, "scripts", "core")
GUARD = os.path.join(CORE, "isolation_guard")
MARK = "Skill 75 test isolation"
CANARY = "canary-s75-never-a-real-key-0000"

#: the files the QC named (37 of them reached api.kie.ai), plus the Agnes ones
SAMPLE = (
    "scripts/core/script_approval/test_script_approval.py",
    "scripts/core/song_contract/test_song_contract.py",
    "scripts/core/song_dispatch/test_song_dispatch.py",
    "scripts/core/suno_recipe/test_suno_recipe.py",
    "scripts/core/song_choices/test_candidate_matrix.py",
    "scripts/core/sung_hook/test_three_walls.py",
    "scripts/core/music_director/test_prompt_limits_u6.py",
    "scripts/core/test_music_createtask_ww30.py",
    "scripts/core/agnes_access/test_agnes_access.py",
    "scripts/core/agnes_dispatch/test_agnes_busy_s75_r3.py",
    # these two used to write into the current folder (the checkout)
    "scripts/core/load_governor/test_load_governor.py",
    "tests/test_script_gate_false_sent.py",
)

SENTINEL = r"""
import json, os, sys
_LOG = os.environ["S75_SENTINEL_LOG"]
_LOCAL = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "", None}
_SECRET = os.environ.get("S75_SENTINEL_SECRET_DIR", "\0")
def _note(kind, detail):
    with open(_LOG, "a") as fh:
        fh.write(json.dumps({"pid": os.getpid(), "kind": kind, "detail": str(detail)[:200]}) + "\n")
def _local(addr):
    if isinstance(addr, (str, bytes)):
        return True
    return isinstance(addr, tuple) and bool(addr) and (addr[0] in _LOCAL or str(addr[0]).startswith("127."))
def _hook(event, args):
    if event in ("socket.connect", "socket.sendto"):
        addr = args[1] if len(args) > 1 else None
        if not _local(addr):
            _note("CONNECT", addr)
            raise ConnectionRefusedError("sentinel: no outbound connect")
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex"):
        host = args[0]
        host = host.decode() if isinstance(host, bytes) else host
        try:
            import ipaddress
            ipaddress.ip_address(str(host))
            return                      # an IP literal needs no lookup; connect is judged
        except ValueError:
            pass
        if host not in _LOCAL and not str(host).startswith("127."):
            _note("DNS", host)
            raise OSError("sentinel: no outbound DNS")
    elif event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        if _SECRET in os.fsdecode(args[0]):
            _note("SECRET_FILE_OPEN", os.path.basename(os.fsdecode(args[0])))
sys.addaudithook(_hook)
"""


def _all_test_files():
    for root, dirs, files in os.walk(SKILL):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".pytest_cache", ".git")]
        for name in files:
            if name.startswith("test_") and name.endswith(".py"):
                yield os.path.join(root, name)


#: what a test must never leave in the checkout (the two named by the QC, and the
#: files the Agnes door and pytest keep)
POLLUTION = (".kie-verified-", "origin-migration.json", "agnes-image-pace.", ".pytest_cache")


def _tree_listing(root):
    out = set()
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        for name in list(files) + list(dirs):
            if any(name.startswith(p) or name == p for p in POLLUTION):
                out.add(os.path.relpath(os.path.join(base, name), root))
    out |= {"/" + n for n in os.listdir(root)}                # the skill's top level
    return out


class Harness:
    """A canary environment: fake HOME with canary secret files + the sentinel."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="s75-iso-")
        t = self.tmp.name
        self.home = os.path.join(t, "home")
        os.makedirs(os.path.join(self.home, ".openclaw", "secrets"))
        os.makedirs(os.path.join(self.home, "clawd", "secrets"))
        os.makedirs(os.path.join(self.home, "Documents"))
        for rel in (".openclaw/secrets/.env", "clawd/secrets/.env"):
            with open(os.path.join(self.home, rel), "w") as fh:
                fh.write("KIE_API_KEY=%s\nAGNES_API_KEY=%s\n" % (CANARY, CANARY))
        with open(os.path.join(self.home, "Documents", "API docs.md"), "w") as fh:
            fh.write("KIE_API_KEY=%s\nAGNES_API_KEY=%s\n" % (CANARY, CANARY))
        self.sentinel_dir = os.path.join(t, "sentinel")
        os.makedirs(self.sentinel_dir)
        with open(os.path.join(self.sentinel_dir, "sitecustomize.py"), "w") as fh:
            fh.write(SENTINEL)
        self.log = os.path.join(t, "sentinel.jsonl")
        open(self.log, "w").close()

    def env(self):
        env = dict(os.environ)
        for name in [n for n in env if any(w in n.upper() for w in (
                "KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL"))]:
            env.pop(name)
        for name in ("S75_ISOLATION_CHILD", "S75_REAL_HOMES"):
            env.pop(name, None)
        env.update({"HOME": self.home, "KIE_API_KEY": CANARY, "AGNES_API_KEY": CANARY,
                    "AGNES_AI_API_KEY": CANARY, "KIE_AI_API_KEY": CANARY,
                    "PYTHONPATH": self.sentinel_dir, "PYTHONDONTWRITEBYTECODE": "1",
                    "S75_SENTINEL_LOG": self.log,
                    "S75_SENTINEL_SECRET_DIR": self.home})
        return env

    def attempts(self):
        with open(self.log) as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def reset(self):
        open(self.log, "w").close()

    def run(self, argv, cwd, timeout=600, sentinel=True):
        env = self.env()
        if not sentinel:
            env.pop("PYTHONPATH", None)          # the guard's own refusals speak
        return subprocess.run(argv, cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=timeout, stdin=subprocess.DEVNULL)

    def close(self):
        self.tmp.cleanup()


class EveryTestFileIsIsolated(unittest.TestCase):
    def test_the_isolation_lives_in_an_allowed_folder(self):
        self.assertTrue(os.path.isfile(os.path.join(GUARD, "s75_isolation.py")))
        self.assertTrue(os.path.isfile(os.path.join(GUARD, "sitecustomize.py")))
        self.assertFalse(os.path.exists(os.path.join(SKILL, "s75_isolation.py")),
                         "s75_isolation.py at the skill's top level fails the "
                         "packaging allowlist (directive 2.1)")

    def test_every_test_file_passes_through_the_one_shared_entry(self):
        import ast
        missing, files = [], list(_all_test_files())
        self.assertGreater(len(files), 400, len(files))
        for path in files:
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            body, i = tree.body, 0
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(getattr(body[0], "value", None), ast.Constant)
                    and isinstance(body[0].value.value, str)):
                i = 1
            while (i < len(body) and isinstance(body[i], ast.ImportFrom)
                   and body[i].module == "__future__"):
                i += 1
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().split("\n")
            first = lines[body[i].lineno - 1] if i < len(body) else ""
            if not (MARK in first and "s75_isolation" in first and "arm_process" in first):
                missing.append(os.path.relpath(path, SKILL))
        self.assertEqual(missing, [], "test files without the isolation entry: %s" % missing[:20])


class SampleCannotReachTheNetwork(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = Harness()

    @classmethod
    def tearDownClass(cls):
        cls.h.close()

    def setUp(self):
        self.h.reset()

    def _no_canary_no_attempt(self, proc, label):
        self.assertEqual(self.h.attempts(), [], "%s attempted the network: %s"
                         % (label, self.h.attempts()[:3]))
        self.assertNotIn(CANARY, proc.stdout + proc.stderr, label)

    def test_sample_script_style_from_the_skill_root(self):
        repo = os.path.dirname(os.path.dirname(os.path.dirname(SKILL)))
        before, before_repo = _tree_listing(SKILL), _tree_listing(repo) if (
            os.path.isdir(os.path.join(repo, "CONTROL"))) else set()
        for rel in SAMPLE:
            self.h.reset()
            proc = self.h.run([sys.executable, os.path.join(SKILL, rel)], cwd=SKILL)
            self.assertEqual(proc.returncode, 0, "%s: rc %d\n%s" % (
                rel, proc.returncode, (proc.stdout + proc.stderr)[-600:]))
            self._no_canary_no_attempt(proc, rel)
        added = _tree_listing(SKILL) - before
        self.assertEqual(sorted(added), [], "tests wrote into the checkout: %s" % sorted(added)[:10])
        if before_repo:                                   # the 999 layout: the repo's CONTROL/
            added = {a for a in _tree_listing(repo) - before_repo if "origin-migration" in a
                     or ".kie-verified-" in a}
            self.assertEqual(sorted(added), [], "tests wrote into the repo: %s" % sorted(added))

    def test_sample_script_style_from_the_tests_own_folder(self):
        for rel in SAMPLE[:3]:
            self.h.reset()
            path = os.path.join(SKILL, rel)
            proc = self.h.run([sys.executable, os.path.basename(path)], cwd=os.path.dirname(path))
            self.assertEqual(proc.returncode, 0, "%s: rc %d\n%s" % (
                rel, proc.returncode, (proc.stdout + proc.stderr)[-600:]))
            self._no_canary_no_attempt(proc, rel)

    def test_pytest_started_from_the_tests_own_folder(self):
        rel = "scripts/core/music_director/test_prompt_limits_u6.py"
        path = os.path.join(SKILL, rel)
        proc = self.h.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           os.path.basename(path)], cwd=os.path.dirname(path))
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr)[-800:])
        self._no_canary_no_attempt(proc, rel)


class SentinelDiscriminates(unittest.TestCase):
    """Controls: a sentinel that cannot see a connect proves nothing."""

    @classmethod
    def setUpClass(cls):
        cls.h = Harness()

    @classmethod
    def tearDownClass(cls):
        cls.h.close()

    def setUp(self):
        self.h.reset()

    CONNECT = ("import socket\n"
               "try:\n"
               "    socket.create_connection(('203.0.113.9', 80), timeout=1)\n"
               "except OSError as exc:\n"
               "    print('REFUSED', type(exc).__name__)\n")

    def _script(self, body, entry):
        d = tempfile.mkdtemp(prefix="s75-ctl-", dir=self.h.tmp.name)
        path = os.path.join(d, "test_control.py")
        head = ""
        if entry:
            head = ("import os as _o, sys as _s; _s.path.insert(0, %r); "
                    "import s75_isolation as _i; _i.arm_process(); _s.path.pop(0)\n" % GUARD)
        with open(path, "w") as fh:
            fh.write(head + textwrap.dedent(body))
        return path

    def test_control_a_script_without_the_entry_is_caught_by_the_sentinel(self):
        proc = self.h.run([sys.executable, self._script(self.CONNECT, entry=False)], cwd=self.h.tmp.name)
        self.assertIn("REFUSED", proc.stdout)
        self.assertEqual([a["kind"] for a in self.h.attempts()], ["CONNECT"], self.h.attempts())

    def test_control_a_child_process_without_the_entry_is_caught_too(self):
        body = ("import subprocess, sys\n"
                "subprocess.run([sys.executable, '-c', %r])\n" % self.CONNECT)
        self.h.run([sys.executable, self._script(body, entry=False)], cwd=self.h.tmp.name)
        self.assertEqual([a["kind"] for a in self.h.attempts()], ["CONNECT"], self.h.attempts())

    def test_a_dns_lookup_is_caught(self):
        body = "import socket\ntry:\n    socket.getaddrinfo('api.kie.ai', 443)\nexcept OSError:\n    pass\n"
        self.h.run([sys.executable, self._script(body, entry=False)], cwd=self.h.tmp.name)
        self.assertEqual([a["kind"] for a in self.h.attempts()], ["DNS"], self.h.attempts())

    def test_a_secret_file_open_is_caught(self):
        body = "open(%r).read()\n" % os.path.join(self.h.home, ".openclaw", "secrets", ".env")
        self.h.run([sys.executable, self._script(body, entry=False)], cwd=self.h.tmp.name)
        self.assertEqual([a["kind"] for a in self.h.attempts()], ["SECRET_FILE_OPEN"], self.h.attempts())

    def test_with_the_entry_the_real_key_files_cannot_be_opened(self):
        body = ("for rel in ('.openclaw/secrets/.env', 'clawd/secrets/.env', "
                "'Documents/API docs.md'):\n"
                "    try:\n"
                "        open(os.path.join(%r, rel)).read()\n"
                "        print('READ', rel)\n"
                "    except PermissionError as exc:\n"
                "        print('REFUSED', 's75 isolation' in str(exc))\n") % self.h.home
        body = "import os\n" + body
        proc = self.h.run([sys.executable, self._script(body, entry=True)],
                          cwd=self.h.tmp.name, sentinel=False)
        self.assertEqual(proc.stdout.split(), ["REFUSED", "True"] * 3, proc.stdout + proc.stderr)
        self.assertNotIn(CANARY, proc.stdout + proc.stderr)

    ENTRY_BODY = ("import json, os, subprocess, sys, urllib.request, urllib.error\n"
                  "out = {}\n"
                  "import socket\n"
                  "try:\n"
                  "    socket.create_connection(('203.0.113.9', 80), timeout=1)\n"
                  "except Exception as exc:\n"
                  "    out['connect'] = str(exc)[:80]\n"
                  "try:\n"
                  "    urllib.request.urlopen('https://api.kie.ai/x', timeout=2)\n"
                  "except urllib.error.URLError as exc:\n"
                  "    out['urlopen'] = str(exc)[:80]\n"
                  "out['keys'] = sorted(k for k in os.environ if 'KEY' in k)\n"
                  "out['home_empty'] = os.listdir(os.environ['HOME']) == []\n"
                  "child = subprocess.run([sys.executable, '-c', 'import os,socket\\n"
                  "try:\\n socket.create_connection((\"203.0.113.9\", 80), timeout=1)\\n"
                  "except Exception as e:\\n print(\"CHILD\", str(e)[:80])\\n"
                  "print(\"KEYS\", sorted(k for k in os.environ if \"KEY\" in k))'],"
                  " capture_output=True, text=True)\n"
                  "out['child'] = child.stdout\n"
                  "print(json.dumps(out))\n")

    def test_with_the_entry_the_connect_is_refused_no_key_or_home_is_left_and_the_child_is_armed(self):
        # no sentinel here: the refusals are the guard's own words
        proc = self.h.run([sys.executable, self._script(self.ENTRY_BODY, entry=True)],
                          cwd=self.h.tmp.name, sentinel=False)
        self.assertEqual(proc.returncode, 0, proc.stderr[-600:])
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertIn("s75 isolation", out["connect"], out)
        self.assertIn("s75 isolation", out["urlopen"], out)
        self.assertEqual(out["keys"], [], out)
        self.assertTrue(out["home_empty"], out)
        self.assertIn("CHILD s75 isolation", out["child"], out)       # the child is armed too
        self.assertIn("KEYS []", out["child"])
        self.assertNotIn(CANARY, proc.stdout + proc.stderr)

    def test_with_the_entry_a_urllib_request_never_reaches_a_dns_lookup_or_connect(self):
        body = ("import urllib.request, urllib.error\n"
                "try:\n"
                "    urllib.request.urlopen('https://api.kie.ai/x', timeout=2)\n"
                "except urllib.error.URLError:\n"
                "    print('REFUSED')\n")
        proc = self.h.run([sys.executable, self._script(body, entry=True)], cwd=self.h.tmp.name)
        self.assertIn("REFUSED", proc.stdout)
        self.assertEqual(self.h.attempts(), [], self.h.attempts())     # nothing for a sentinel to see


if __name__ == "__main__":
    unittest.main()
