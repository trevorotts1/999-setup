#!/usr/bin/env python3
"""Send one plain-text email through the Gmail API as a Workspace user, using the
service account with domain-wide delegation (same route as the n8n mail slot).

Body on stdin. Never prints key material or tokens. Exit 0 sent, 1 failed.
"""
import argparse, base64, json, os, subprocess, sys, tempfile, time, urllib.parse, urllib.request
from email.message import EmailMessage

SCOPE = "https://www.googleapis.com/auth/gmail.send"
TOKEN_URL = "https://oauth2.googleapis.com/token"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """same as shared-utils/safe_http.py: a key never follows a redirect."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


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
        tok = json.load(urllib.request.build_opener(_NoRedirect()).open(urllib.request.Request(TOKEN_URL, data=data), timeout=20))["access_token"]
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
        urllib.request.build_opener(_NoRedirect()).open(req, timeout=20).read()
    except Exception as e:
        print("mail: send failed: %s" % type(e).__name__, file=sys.stderr)
        return 1
    print("mail: sent subject '%s' to %s" % (a.subject, a.to))
    return 0


if __name__ == "__main__":
    sys.exit(main())
