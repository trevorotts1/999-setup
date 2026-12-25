#!/usr/bin/env python3
"""F122 — the claude-nine door for Funnel Studio.

Maps the sentences a person says in claude-nine to one interface call each,
sent through Command Center's local forwarder (F120) with the caller's original
request key. After a lost connection it reads status and never sends the write
again. With no Command Center, or the app off, it says so in phase one's exact
words and runs nothing here.

Standard library only. It reads no file, writes no file and reaches no address
except the configured Command Center forwarder.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Mapping, Optional
from urllib.parse import urlsplit, urlunsplit

import http.client

DOOR = "claude-nine"
VERSION = 1
FORWARDER_PATH = "/api/funnel-studio/door"
COMMAND_CENTER_URL_ENV = "UFA_COMMAND_CENTER_URL"
TOKEN_ENV = "MC_API_TOKEN"
APP_OFF_SENTENCE = "The app is not turned on for you yet. I can do it here."
REDIRECT_SENTENCE = (
    "The Command Center address tried to pass this call on to another address. I stopped there, "
    "because the call carries your Command Center token and only Command Center may have it. "
    f"Check that {COMMAND_CENTER_URL_ENV} is Command Center's own address, then ask again."
)

ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$")
OFF_REFUSALS = frozenset({
    "app_off", "app_not_on", "app_not_turned_on", "not_paired", "not_connected", "unpaired", "door_box_not_paired",
})
# Command Center or the app gives these when the answer was lost, which can be after the write was kept.
LOST_REFUSALS = frozenset({"app_unreachable", "door_unavailable"})
WRITE_CALLS = frozenset({"start_chat"})
SENTENCE_CALLS = {
    "open my funnel app": "owner_link",
    "let me drive": "owner_link",
    "have the app build that page": "start_chat",
    "what did the app finish": "read_status",
}


class StudioRefusal(Exception):
    """Checked and refused before anything was sent."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class TransportFailure(Exception):
    """The forwarder could not deliver an answer."""


class ServiceUnavailable(TransportFailure):
    """The forwarder could not be reached; no call is known to be sent."""


class ConnectionLost(TransportFailure):
    """The call may have been sent but the answer never arrived."""


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: Dict[str, str]
    body: Optional[str] = None
    timeout: int = 30


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Dict[str, str] = field(default_factory=dict)
    body: str = ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A followed redirect would carry the token to another address; a 3xx stays an HTTPError."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class HttpTransport:
    """The one real transport. Tests inject a stand-in instead."""

    def __call__(self, request: HttpRequest) -> HttpResponse:
        data = request.body.encode("utf-8") if isinstance(request.body, str) else request.body
        req = urllib.request.Request(request.url, data=data, headers=dict(request.headers), method=request.method)
        try:
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=request.timeout) as answer:
                body = answer.read()
                headers = dict(answer.headers.items()) if getattr(answer, "headers", None) else {}
                return HttpResponse(int(answer.status), headers, body.decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                # Its own body is not read: it is not Command Center's answer.
                exc.close()
                return HttpResponse(int(exc.code), {}, json.dumps(
                    {"ok": False, "refusal": "redirect_refused", "message": REDIRECT_SENTENCE}))
            try:
                text = exc.read().decode("utf-8", "replace")
            except (OSError, http.client.HTTPException) as cut:
                raise ConnectionLost("the answer was cut off; the outcome is unknown") from cut
            headers = {}
            try:
                headers = dict(exc.headers.items())
            except Exception:
                pass
            return HttpResponse(int(exc.code), headers, text)
        except urllib.error.URLError as exc:
            # A reset or broken pipe here came while sending, so part of the call may have arrived.
            if isinstance(exc.reason, (TimeoutError, ConnectionError)) and \
                    not isinstance(exc.reason, ConnectionRefusedError):
                raise ConnectionLost("the request was lost while it was sent; the outcome is unknown") from exc
            raise ServiceUnavailable("Command Center could not be reached") from exc
        except (OSError, http.client.HTTPException) as exc:
            # urllib wraps every failure to connect in URLError, so this one came after the call was sent.
            raise ConnectionLost("the request was lost after it was sent; the outcome is unknown") from exc


def normalize_sentence(sentence: Any) -> str:
    if not isinstance(sentence, str):
        return ""
    text = " ".join(sentence.split()).lower()
    return re.sub(r"[.!?]+$", "", text)


def _require_id(field_name: str, value: Any) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise StudioRefusal("invalid_input", f"{field_name} is not a valid opaque id")
    return value


def _optional_id(field_name: str, value: Any) -> Optional[str]:
    if value is None:
        return None
    return _require_id(field_name, value)


def _require_text(field_name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 20000:
        raise StudioRefusal("invalid_input", f"{field_name} must be 1 to 20000 characters of text")
    return value


def normalize_command_center_url(raw: str) -> str:
    text = (raw or "").strip()
    parts = urlsplit(text)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or parts.path not in ("", "/")
    ):
        raise StudioRefusal(
            "invalid_input",
            "the Command Center address must be one origin with no path, query or credentials",
        )
    if parts.scheme == "http" and parts.hostname.lower() not in ("localhost", "127.0.0.1", "::1"):
        raise StudioRefusal("invalid_input", "a plain http Command Center address is allowed only on this machine")
    return urlunsplit((parts.scheme, parts.netloc, "", "", ""))


def make_call(sentence: str, *, request_key: str, chat_id: Optional[str] = None,
              page_ref: Optional[str] = None, words: Optional[str] = None,
              run_id: Optional[str] = None) -> Dict[str, Any]:
    """Return exactly one interface call for one mapped sentence, with the original request key."""
    key = _require_id("request_key", request_key)
    kind = SENTENCE_CALLS.get(normalize_sentence(sentence))
    if kind is None:
        raise StudioRefusal(
            "unmapped_sentence",
            "that sentence is not one of the mapped sentences: open my funnel app, "
            "have the app build that page, what did the app finish?, let me drive",
        )
    if kind == "owner_link":
        return {"version": VERSION, "call": "owner_link", "request_key": key, "door": DOOR}
    if kind == "start_chat":
        return {
            "version": VERSION,
            "call": "start_chat",
            "request_key": key,
            "door": DOOR,
            "chat_id": _optional_id("chat_id", chat_id),
            "words": _require_text("words", words if words is not None else sentence),
            "page_ref": _optional_id("page_ref", page_ref),
        }
    if chat_id is not None:
        return {
            "version": VERSION,
            "call": "read_chat",
            "request_key": key,
            "door": DOOR,
            "chat_id": _require_id("chat_id", chat_id),
        }
    return {
        "version": VERSION,
        "call": "read_events",
        "request_key": key,
        "door": DOOR,
        "after": None,
        "run_id": _optional_id("run_id", run_id),
    }


_CALL_KEYS = {
    "owner_link": {"version", "call", "request_key", "door"},
    "start_chat": {"version", "call", "request_key", "door", "chat_id", "words", "page_ref"},
    "read_chat": {"version", "call", "request_key", "door", "chat_id"},
    "read_events": {"version", "call", "request_key", "door", "after", "run_id"},
}


def validate_call(call: Any) -> Dict[str, Any]:
    if not isinstance(call, dict):
        raise StudioRefusal("invalid_input", "a call must be an object")
    name = call.get("call")
    if name not in _CALL_KEYS or set(call) != _CALL_KEYS[name]:
        raise StudioRefusal("invalid_input", "the call does not match one of the four mapped call shapes")
    if call.get("version") != VERSION or call.get("door") != DOOR:
        raise StudioRefusal("invalid_input", "the call must be version 1 for door claude-nine")
    _require_id("request_key", call.get("request_key"))
    if name == "owner_link":
        return call
    if name == "start_chat":
        _optional_id("chat_id", call.get("chat_id"))
        _require_text("words", call.get("words"))
        _optional_id("page_ref", call.get("page_ref"))
        return call
    if name == "read_chat":
        _require_id("chat_id", call.get("chat_id"))
        return call
    if call.get("after") is not None:
        _require_id("after", call.get("after"))
    _optional_id("run_id", call.get("run_id"))
    return call


def _status_key(original_key: str) -> str:
    return "status-" + hashlib.sha256(original_key.encode("utf-8")).hexdigest()[:24]


class StudioSession:
    """One claude-nine session talking to the app through Command Center's forwarder."""

    def __init__(self, *, environ: Optional[Mapping[str, str]] = None,
                 command_center_url: Optional[str] = None, token_env: Optional[str] = None,
                 transport: Optional[Callable[[HttpRequest], HttpResponse]] = None):
        self._environ = dict(os.environ) if environ is None else environ
        raw = command_center_url if command_center_url is not None else self._environ.get(COMMAND_CENTER_URL_ENV, "")
        raw = raw.strip() if isinstance(raw, str) else ""
        self._url = normalize_command_center_url(raw) if raw else None
        self._token_env = token_env or TOKEN_ENV
        self._transport = transport if transport is not None else HttpTransport()
        self._chat_id: Optional[str] = None
        self._run_id: Optional[str] = None
        self._calls: Dict[str, Dict[str, Any]] = {}
        self._results: Dict[str, Dict[str, Any]] = {}

    def __repr__(self) -> str:
        return f"StudioSession(url={self._url!r}, token_env={self._token_env!r}, paired={self.configured()})"

    def _token(self) -> Optional[str]:
        value = self._environ.get(self._token_env, "")
        if not isinstance(value, str) or not value.strip() or "\r" in value or "\n" in value:
            return None
        return value

    def configured(self) -> bool:
        return self._url is not None and self._token() is not None

    def _app_off_result(self, request_key: Optional[str], failure_code: Optional[str]) -> Dict[str, Any]:
        return {
            "schema": "ufa.studio.answer/1",
            "state": "app_off",
            "call": None,
            "request_key": request_key,
            "failure_code": failure_code,
            "sentence": APP_OFF_SENTENCE,
            "next_step": "chat",
            "local_fallback": False,
        }

    def _headers(self, token: str) -> Dict[str, str]:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
        }

    def _post(self, call: Dict[str, Any]) -> HttpResponse:
        token = self._token()
        if token is None:
            raise StudioRefusal("not_connected", APP_OFF_SENTENCE)
        request = HttpRequest(
            "POST",
            self._url + FORWARDER_PATH,
            self._headers(token),
            json.dumps(call, sort_keys=True, separators=(",", ":")),
            30,
        )
        return self._transport(request)

    @staticmethod
    def _decode(response: HttpResponse) -> Any:
        text = response.body
        if isinstance(text, (bytes, bytearray)):
            text = text.decode("utf-8", "replace")
        if not isinstance(text, str) or not text.strip():
            return None
        try:
            return json.loads(text)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _refusal_of(body: Any) -> tuple:
        code = None
        message = ""
        if isinstance(body, dict):
            candidate = body.get("refusal") or body.get("failure_code") or body.get("error")
            if isinstance(candidate, str) and candidate:
                code = candidate
            text = body.get("message") or body.get("detail")
            if isinstance(text, str) and text.strip():
                message = text.strip()[:300]
        return (code or "provider_refused"), message

    def _done_result(self, call: Dict[str, Any], body: Dict[str, Any]) -> Dict[str, Any]:
        answer = dict(body)
        result: Dict[str, Any] = {
            "schema": "ufa.studio.answer/1",
            "state": "done",
            "call": call,
            "request_key": call["request_key"],
            "resent": False,
            "local_fallback": False,
            "answer": answer,
        }
        if call["call"] == "owner_link" and isinstance(answer.get("link"), str):
            result["link"] = answer["link"]
        if call["call"] == "start_chat":
            chat_id = answer.get("chat_id")
            if isinstance(chat_id, str) and ID_RE.fullmatch(chat_id):
                self._chat_id = chat_id
                result["chat_id"] = chat_id
        result["keeper_running"] = answer.get("keeper_running")
        result["notice"] = answer.get("notice")
        return result

    def _remember(self, call: Dict[str, Any], result: Dict[str, Any]) -> None:
        self._calls[call["request_key"]] = dict(call)
        self._results[call["request_key"]] = dict(result)

    def _status_call(self, original_key: str) -> Dict[str, Any]:
        key = _status_key(original_key)
        if self._chat_id:
            return {"version": VERSION, "call": "read_chat", "request_key": key, "door": DOOR, "chat_id": self._chat_id}
        return {
            "version": VERSION,
            "call": "read_events",
            "request_key": key,
            "door": DOOR,
            "after": None,
            "run_id": self._run_id,
        }

    def _read_once(self, call: Dict[str, Any]) -> Dict[str, Any]:
        validate_call(call)
        try:
            response = self._post(call)
        except StudioRefusal:
            return self._app_off_result(call["request_key"], "not_connected")
        except (ConnectionLost, ServiceUnavailable):
            return {
                "schema": "ufa.studio.status/1",
                "state": "unavailable",
                "call": call,
                "request_key": call["request_key"],
                "failure_code": "unavailable",
                "resent": False,
                "message": "The status read could not reach Command Center. Do not resend the call; read status again later.",
            }
        body = self._decode(response)
        if response.status == 200 and isinstance(body, dict) and body.get("ok") is True:
            return {
                "schema": "ufa.studio.status/1",
                "state": "done",
                "call": call,
                "request_key": call["request_key"],
                "answer": dict(body),
            }
        code, message = self._refusal_of(body)
        if code in OFF_REFUSALS:
            return self._app_off_result(call["request_key"], code)
        return {
            "schema": "ufa.studio.status/1",
            "state": "refused",
            "call": call,
            "request_key": call["request_key"],
            "failure_code": code,
            "message": message or "Command Center refused the status read.",
        }

    def _after_lost(self, call: Dict[str, Any]) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "schema": "ufa.studio.answer/1",
            "state": "unknown",
            "failure_code": "unknown_outcome",
            "call": call,
            "request_key": call["request_key"],
            "retry": "after_reconcile",
            "next_supported_action": "status",
            "resent": False,
            "local_fallback": False,
            "message": (
                "Connection was lost after the call was sent. Read the app status; "
                "the call was not sent again and nothing was run locally."
            ),
        }
        if call["call"] in WRITE_CALLS:
            status_call = self._status_call(call["request_key"])
            result["status_call"] = status_call
            result["status"] = self._read_once(status_call)
        self._remember(call, result)
        return result

    def route(self, sentence: str, *, request_key: str, chat_id: Optional[str] = None,
              page_ref: Optional[str] = None, words: Optional[str] = None,
              run_id: Optional[str] = None) -> Dict[str, Any]:
        if not self.configured():
            key = request_key if isinstance(request_key, str) else None
            return self._app_off_result(key, "not_connected")
        existing = self._results.get(request_key)
        if existing is not None:
            stored = self._calls.get(request_key)
            asked = make_call(sentence, request_key=request_key, chat_id=chat_id,
                              page_ref=page_ref, words=words, run_id=run_id)
            resolved = make_call(sentence, request_key=request_key,
                                 chat_id=chat_id if chat_id is not None else self._chat_id,
                                 page_ref=page_ref, words=words, run_id=run_id)
            if stored not in (asked, resolved):
                raise StudioRefusal(
                    "request_key_reused",
                    "the same request key was already used for a different call",
                )
            cached = dict(existing)
            cached["reused_answer"] = True
            return cached
        effective_chat = chat_id if chat_id is not None else self._chat_id
        call = make_call(sentence, request_key=request_key, chat_id=effective_chat,
                         page_ref=page_ref, words=words, run_id=run_id)
        validate_call(call)
        if run_id is not None:
            self._run_id = run_id
        if call["call"] == "start_chat" and call["chat_id"] is not None:
            self._chat_id = call["chat_id"]
        self._calls[call["request_key"]] = dict(call)
        try:
            response = self._post(call)
        except ConnectionLost:
            return self._after_lost(call)
        except ServiceUnavailable:
            return {
                "schema": "ufa.studio.answer/1",
                "state": "failed",
                "failure_code": "unavailable",
                "call": call,
                "request_key": call["request_key"],
                "retry": "same_request",
                "resent": False,
                "local_fallback": False,
                "message": "Command Center cannot be reached right now. Nothing was sent and no local job was started.",
            }
        body = self._decode(response)
        if response.status == 200 and isinstance(body, dict) and body.get("ok") is True:
            result = self._done_result(call, body)
            self._remember(call, result)
            return result
        code, message = self._refusal_of(body)
        if code in OFF_REFUSALS:
            result = self._app_off_result(call["request_key"], code)
            self._remember(call, result)
            return result
        unreadable = not isinstance(body, dict) and (response.status == 200 or response.status >= 500)
        if call["call"] in WRITE_CALLS and (code in LOST_REFUSALS or unreadable):
            return self._after_lost(call)
        result = {
            "schema": "ufa.studio.answer/1",
            "state": "refused",
            "failure_code": code,
            "call": call,
            "request_key": call["request_key"],
            "message": message or "Command Center refused the call.",
            "resent": False,
            "local_fallback": False,
        }
        self._remember(call, result)
        return result

    def read_status(self, *, request_key: str, chat_id: Optional[str] = None,
                    run_id: Optional[str] = None) -> Dict[str, Any]:
        if not self.configured():
            key = request_key if isinstance(request_key, str) else None
            return self._app_off_result(key, "not_connected")
        key = _require_id("request_key", request_key)
        effective_chat = chat_id if chat_id is not None else self._chat_id
        if effective_chat is not None:
            call = {"version": VERSION, "call": "read_chat", "request_key": key, "door": DOOR,
                    "chat_id": _require_id("chat_id", effective_chat)}
        else:
            rid = run_id if run_id is not None else self._run_id
            call = {"version": VERSION, "call": "read_events", "request_key": key, "door": DOOR,
                    "after": None, "run_id": _optional_id("run_id", rid)}
        return self._read_once(call)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="door.py", description="The claude-nine door for Funnel Studio (F122).")
    sub = parser.add_subparsers(dest="command", required=True)
    route = sub.add_parser("route", help="map one sentence to one interface call through Command Center's forwarder")
    route.add_argument("--sentence", required=True)
    route.add_argument("--request-key", required=True)
    route.add_argument("--chat-id")
    route.add_argument("--page-ref")
    route.add_argument("--words")
    route.add_argument("--run-id")
    route.add_argument("--command-center-url")
    route.add_argument("--token-env", default=None)
    status = sub.add_parser("status", help="read the app status after a lost connection")
    status.add_argument("--request-key", required=True)
    status.add_argument("--chat-id")
    status.add_argument("--run-id")
    status.add_argument("--command-center-url")
    status.add_argument("--token-env", default=None)
    return parser


def main(argv=None, *, environ: Optional[Mapping[str, str]] = None,
         transport: Optional[Callable[[HttpRequest], HttpResponse]] = None) -> int:
    args = _build_parser().parse_args(argv)
    session = StudioSession(
        environ=environ,
        command_center_url=args.command_center_url,
        token_env=args.token_env,
        transport=transport,
    )
    try:
        if args.command == "route":
            answer = session.route(
                args.sentence,
                request_key=args.request_key,
                chat_id=args.chat_id,
                page_ref=args.page_ref,
                words=args.words,
                run_id=args.run_id,
            )
        else:
            answer = session.read_status(
                request_key=args.request_key,
                chat_id=args.chat_id,
                run_id=args.run_id,
            )
    except StudioRefusal as exc:
        print(json.dumps({"state": "refused", "failure_code": exc.code, "message": exc.message},
                         indent=2, sort_keys=True))
        return 4
    print(json.dumps(answer, indent=2, sort_keys=True))
    if answer.get("state") in ("done", "app_off"):
        return 0
    if answer.get("state") == "refused":
        return 4
    return 1


if __name__ == "__main__":
    sys.exit(main())
