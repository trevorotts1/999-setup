"""Skill 75 whole-tree test isolation: no real network, no real key, no real HOME.

ONE shared entry for every Skill 75 test, however it is started:

* ``python3 <test file>`` (how the CI empty-home step and operators run them),
* ``pytest`` from the skill root, from ``scripts/`` or from a test's own folder.

Every ``test_*.py`` carries one bootstrap line (checked by
``tests/test_s75_isolation_every_test_file.py``) that calls ``arm_process()``;
the skill-root ``conftest.py`` and ``scripts/conftest.py`` call it too and wrap
each pytest test in ``arm()``. CI runs with ``HOME=$(mktemp -d)``, so a test
that only passes because a real key or a real network is within reach passes
there and fails on an operator box; this makes every box behave like CI.

``arm_process()`` (idempotent, once per process, never undone):

* makes ``urllib`` refuse a non-loopback URL with a URLError before any DNS
  lookup or connect (no attempt for a network sentinel to see);
* installs an AUDIT HOOK, which cannot be bypassed by rebinding
  ``socket.socket`` and sees the C-level connect: a connect or send to a
  non-loopback address, and a DNS lookup of a host NAME that is not loopback,
  raise at once (loopback, unix sockets and IP literals that are loopback stay
  allowed: they never leave the machine);
* points ``HOME`` at a fresh empty folder, so ``~/.openclaw/.env``,
  ``~/.openclaw/secrets/.env``, ``~/clawd/secrets/.env`` and ``API docs.md``
  are not found, and refuses an ``open`` of those files under the REAL home
  directory even when a path is built without ``HOME`` (``pwd``, an absolute
  path);
* removes every environment variable that looks like a credential (name
  contains ``KEY``, ``SECRET``, ``TOKEN``, ``PASSWORD`` or ``CREDENTIAL``, so
  ``GOOGLE_SA_KEY_FILE`` goes too); a test that needs one sets its own fake
  inside the test;
* makes every CHILD Python process (a test that runs ``kie_live_adapter.py`` or
  any other helper) arm the same guard on start: the folder holding this file
  also holds a ``sitecustomize.py`` and goes on the front of ``PYTHONPATH``.
  That is how Skill 74's ``kie_live_adapter.py prompt-budget`` used to reach
  ``api.kie.ai`` with the operator's real key from a plain ``python3`` run.

``arm()`` is the per-test layer pytest adds on top (a fresh empty ``HOME`` per
test, credential variables a test set are dropped after it) and returns an undo
function.
"""
import atexit
import ipaddress
import os
import shutil
import socket
import sys
import tempfile

GUARD_DIR = os.path.dirname(os.path.abspath(__file__))
#: files that hold a key; never opened from the REAL home directory in a test
_SECRET_TAILS = (".openclaw", "clawd", os.path.join("Documents", "API docs.md"))
_SECRET_MARKS = (".openclaw", "clawd", "API docs.md")
_STATE_ATTR = "_s75_isolation_state"      # on ``sys``: survives module-hygiene drops


def _is_local_host(host):
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if host in (None, "", "localhost", "localhost.localdomain", "ip6-localhost"):
        return True
    try:
        ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return False
    return True      # an IP literal needs no lookup; connect() judges it


def _is_local_address(address):
    if isinstance(address, (str, bytes)):          # AF_UNIX path
        return True
    try:
        host = address[0]
        if isinstance(host, bytes):
            host = host.decode("ascii", "replace")
        if host in ("localhost", "", "localhost.localdomain", "ip6-localhost"):
            return True
        ip = ipaddress.ip_address(str(host).split("%")[0])
        return ip.is_loopback or str(ip) in ("0.0.0.0", "::")
    except (TypeError, IndexError, ValueError):
        return False


def _looks_like_a_credential(name):
    up = name.upper()
    return ("KEY" in up or "SECRET" in up or "TOKEN" in up or "PASSWORD" in up
            or "CREDENTIAL" in up)


# ---------------------------------------------------------------------------
# process layer: audit hook + empty HOME + no credential variables + children

def _real_homes():
    homes = set()
    for cand in (os.environ.get("HOME"), os.path.expanduser("~")):
        if cand and cand != "~":
            homes.add(os.path.realpath(cand))
    try:
        import pwd
        homes.add(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir))
    except Exception:                                  # noqa: BLE001
        pass
    return sorted(homes)


def _secret_prefixes(homes):
    out = []
    for home in homes:
        for tail in _SECRET_TAILS:
            out.append(os.path.join(home, tail))
            out.append(os.path.join(os.path.realpath(home), tail))
    return tuple(sorted(set(out)))


def _make_hook(state):
    prefixes = state["secret_prefixes"]

    def hook(event, args):
        if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
            address = args[1] if len(args) > 1 else None
            if address is not None and not _is_local_address(address):
                raise ConnectionRefusedError(
                    "s75 isolation: a real network %s to %r was attempted; the "
                    "test must use a fake transport"
                    % (event.split(".")[1],
                       address[0] if isinstance(address, tuple) else address))
        elif event in ("socket.getaddrinfo", "socket.gethostbyname",
                       "socket.gethostbyname_ex", "socket.gethostbyaddr"):
            host = args[0] if args else None
            if not _is_local_host(host):
                raise OSError(
                    "s75 isolation: a real DNS lookup of %r was attempted; "
                    "the test must use a fake transport" % (host,))
        elif event == "open" and prefixes:
            path = args[0] if args else None
            if isinstance(path, (str, bytes, os.PathLike)):
                try:
                    raw = os.fsdecode(path)
                except (TypeError, ValueError):
                    return
                if not any(tail in raw for tail in _SECRET_MARKS):
                    return                      # cheap filter: most opens end here
                try:
                    shown = (os.path.abspath(raw), os.path.realpath(raw))
                except (OSError, ValueError):
                    return
                if any(p.startswith(prefixes) for p in shown):
                    raise PermissionError(
                        "s75 isolation: a test opened a real key file (%s); "
                        "tests run with an empty HOME" % os.path.basename(shown[0]))
    return hook


def _url_host(url):
    import urllib.parse
    try:
        return urllib.parse.urlsplit(str(url)).hostname
    except ValueError:
        return None


def _refuse_urlopen():
    """``urllib`` answers a non-loopback URL with a URLError at once.

    Everything that speaks HTTP through ``urllib.request`` (Skill 74's adapter,
    the Agnes door's default transport, the uploaders) then fails exactly as it
    does on a box with no network, WITHOUT a DNS lookup or a connect attempt
    that a network sentinel would have to catch. The audit hook stays as the
    backstop for ``http.client``, raw sockets and ``requests``.
    """
    import urllib.error
    import urllib.request
    original = urllib.request.OpenerDirector.open
    if getattr(original, "_s75_guard", False):
        return

    def guarded(self, fullurl, *args, **kwargs):
        url = getattr(fullurl, "full_url", fullurl)
        host = _url_host(url)
        scheme = str(url).split(":", 1)[0].lower()
        if host and not _is_local_host(host) and scheme in ("http", "https", "ftp"):
            raise urllib.error.URLError(
                "s75 isolation: a real network request to %s was refused; the "
                "test must use a fake transport" % host)
        return original(self, fullurl, *args, **kwargs)
    guarded._s75_guard = True
    urllib.request.OpenerDirector.open = guarded


def _child_env_entry():
    """Put the guard folder (its ``sitecustomize.py``) first on PYTHONPATH."""
    parts = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    if GUARD_DIR not in parts:
        parts.insert(0, GUARD_DIR)
    os.environ["PYTHONPATH"] = os.pathsep.join(parts)


def arm_process():
    """Arm the whole process (idempotent). -> True the first time, else False."""
    if getattr(sys, _STATE_ATTR, None):
        return False
    inherited = os.environ.get("S75_REAL_HOMES")
    if os.environ.get("S75_ISOLATION_CHILD") and inherited:
        homes = [h for h in inherited.split(os.pathsep) if h]    # the parent's
    else:
        homes = _real_homes()
    state = {"secret_prefixes": _secret_prefixes(homes), "home": None}
    setattr(sys, _STATE_ATTR, state)
    if not os.environ.get("S75_ISOLATION_CHILD"):
        # The top process scrubs once. A CHILD keeps what its parent passed on
        # purpose (a test hands a fake key to a helper it starts): the parent
        # already removed every real one.
        for name in [n for n in os.environ if _looks_like_a_credential(n)]:
            os.environ.pop(name, None)
        # the top process of this run owns an empty HOME; a child inherits it
        empty = tempfile.mkdtemp(prefix="s75-nohome-")
        state["home"] = empty
        atexit.register(shutil.rmtree, empty, ignore_errors=True)
        os.environ["HOME"] = empty
        os.environ["S75_ISOLATION_CHILD"] = "1"
        os.environ["S75_REAL_HOMES"] = os.pathsep.join(homes)
    _child_env_entry()
    sys.addaudithook(_make_hook(state))
    _refuse_urlopen()
    return True


# ---------------------------------------------------------------------------
# per-test layer (pytest): same guard at the socket class, fresh HOME per test

def _socket_classes():
    found = {socket.socket}
    for cls in socket.SocketType.__subclasses__():
        if cls.__module__ == "socket" and cls.__name__ == "socket":
            found.add(cls)
    return [c for c in found if isinstance(c, type)]


def _refuse_connect(original):
    def guarded(self, address, *args, **kwargs):
        if _is_local_address(address):
            return original(self, address, *args, **kwargs)
        raise AssertionError("a real network connect to %r was attempted; "
                             "the test must use a fake transport"
                             % (address[0] if isinstance(address, tuple)
                                else address,))
    guarded._s75_guard = True
    return guarded


def _refuse_lookup(original):
    def guarded(host, *args, **kwargs):
        if _is_local_host(host):
            return original(host, *args, **kwargs)
        raise AssertionError("a real DNS lookup of %r was attempted; the test "
                             "must use a fake transport" % (host,))
    guarded._s75_guard = True
    return guarded


def arm():
    """Install the per-test guard; -> an undo function. Safe to nest.

    Also arms the process layer, so a conftest that only calls ``arm()`` is
    covered.
    """
    arm_process()
    undo = []
    for cls in _socket_classes():
        for name in ("connect", "connect_ex"):
            original = getattr(cls, name)
            if getattr(original, "_s75_guard", False):
                continue
            setattr(cls, name, _refuse_connect(original))
            undo.append((cls, name, original))
    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex"):
        original = getattr(socket, name)
        if getattr(original, "_s75_guard", False):
            continue
        setattr(socket, name, _refuse_lookup(original))
        undo.append((socket, name, original))
    saved_env = {n: os.environ.pop(n) for n in list(os.environ)
                 if _looks_like_a_credential(n)}
    saved_home = os.environ.get("HOME")
    empty_home = tempfile.TemporaryDirectory(prefix="s75-nohome-")
    os.environ["HOME"] = empty_home.name

    def disarm():
        for owner, name, original in undo:
            setattr(owner, name, original)
        # a test may have set its own fake credential; drop those too
        for n in [n for n in os.environ if _looks_like_a_credential(n)]:
            os.environ.pop(n, None)
        os.environ.update(saved_env)
        if saved_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = saved_home
        empty_home.cleanup()
    return disarm
