#!/usr/bin/env python3
"""Send one plain-text email through the Gmail API as a Workspace user, using the
service account with domain-wide delegation (same route as the n8n mail slot).

Body on stdin. Never prints key material or tokens. Exit 0 sent, 1 failed.
"""
import argparse, base64, json, os, subprocess, sys, tempfile, time, urllib.parse, urllib.request
from email.message import EmailMessage

SCOPE = "https://www.googleapis.com/auth/gmail.send"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def _safe_http():
    """shared-utils/safe_http.py: a key never follows a redirect. A box whose shared-utils is older gets the same in short."""
    import importlib.util, os, pathlib, types
    roots = [*pathlib.Path(globals().get("__file__") or "/").resolve().parents,
             pathlib.Path(os.path.expanduser("~/.openclaw/skills")), pathlib.Path("/data/.openclaw/skills")]
    for helper in (r / "shared-utils" / "safe_http.py" for r in roots):
        if helper.is_file():
            spec = importlib.util.spec_from_file_location("safe_http", helper)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

    class Refuse(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    def open_keyed(request, *args, context=None, **kwargs):
        https = urllib.request.HTTPSHandler(context=context)
        return urllib.request.build_opener(Refuse, https).open(request, *args, **kwargs)

    def open_download(request, *args, **kwargs):
        for name in set(request.headers) - {"User-agent", "Accept", "Range"}:
            request.add_unredirected_header(name, request.headers.pop(name))
        return urllib.request.urlopen(request, *args, **kwargs)
    return types.SimpleNamespace(open_keyed=open_keyed, open_download=open_download)


_open_keyed = _safe_http().open_keyed


def b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def load_env_value(name):
    if os.environ.get(name):
        return os.environ[name]
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="sender", required=True)
    ap.add_argument("--to", required=True)
    ap.add_argument("--subject", required=True)
    a = ap.parse_args()
    key_file = (load_env_value("GOOGLE_SA_KEY_FILE") or load_env_value("GOOGLE_APPLICATION_CREDENTIALS")
                or os.path.expanduser("~/.openclaw/secrets/gcp-service-account.json"))
    try:
        sa = json.load(open(key_file))
    except Exception as e:
        print("mail: cannot read service-account key file: %s" % type(e).__name__, file=sys.stderr)
        return 1
    now = int(time.time())
    head = b64u(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claim = b64u(json.dumps({"iss": sa["client_email"], "sub": a.sender, "scope": SCOPE,
                             "aud": TOKEN_URL, "iat": now, "exp": now + 3000}).encode())
    signing_input = ("%s.%s" % (head, claim)).encode()
    pem = sa["private_key"].encode()
    with tempfile.NamedTemporaryFile("wb", delete=False) as kf:
        os.chmod(kf.name, 0o600)
        kf.write(pem)
    try:
        r = subprocess.run(["openssl", "dgst", "-sha256", "-sign", kf.name], input=signing_input, capture_output=True)
    finally:
        os.unlink(kf.name)
    if r.returncode != 0:
        print("mail: JWT signing failed", file=sys.stderr)
        return 1
    jwt = "%s.%s" % (signing_input.decode(), b64u(r.stdout))
    data = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt}).encode()
    try:
        tok = json.load(_open_keyed(urllib.request.Request(TOKEN_URL, data=data), timeout=20))["access_token"]
    except Exception as e:
        print("mail: token request failed: %s" % type(e).__name__, file=sys.stderr)
        return 1
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = a.sender, a.to, a.subject
    msg.set_content(sys.stdin.read())
    body = json.dumps({"raw": b64u(msg.as_bytes())}).encode()
    req = urllib.request.Request("https://gmail.googleapis.com/gmail/v1/users/%s/messages/send" % urllib.parse.quote(a.sender),
                                 data=body, headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
    try:
        _open_keyed(req, timeout=20).read()
    except Exception as e:
        print("mail: send failed: %s" % type(e).__name__, file=sys.stderr)
        return 1
    print("mail: sent subject '%s' to %s" % (a.subject, a.to))
    return 0


if __name__ == "__main__":
    sys.exit(main())
