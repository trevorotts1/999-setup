"""A stand-in Command Center forwarder for the F122 offline tests.

It opens no socket, reads no file and needs no Command Center code. It mirrors
F120's local route: a bearer-gated POST carries one of the six interface calls
with door claude-nine and the caller's request key, and the app's answer comes
back as JSON. It never calls a real app.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

DEFAULT_URL = "http://127.0.0.1:3000"
DEFAULT_TOKEN = "TEST-ONLY-BOX-TOKEN-NOT-A-SECRET"
DEFAULT_CHAT = "chat-1"
DEFAULT_LINK = "https://app.example.test/api/v1/open?link=link-test-1"
KEEPER_NOTICE = "The keeper is stopped right now. Your work is queued and will start when the keeper runs again."


@dataclass(frozen=True)
class FakeResponse:
    status: int
    headers: Dict[str, str]
    body: str


def _json_response(status: int, payload: Any) -> FakeResponse:
    return FakeResponse(status, {"Content-Type": "application/json", "Cache-Control": "no-store"},
                        json.dumps(payload, sort_keys=True))


class StandInForwarder:
    def __init__(self, *, url: str = DEFAULT_URL, token: str = DEFAULT_TOKEN,
                 app_on: bool = True, paired: bool = True, keeper_running: bool = True):
        self.url = url
        self.token = token
        self.app_on = app_on
        self.paired = paired
        self.keeper_running = keeper_running
        self.requests: List[Any] = []
        self.delivered: List[Dict[str, Any]] = []
        self.fail_queue: List[Optional[BaseException]] = []
        self._chats: Dict[str, Dict[str, Any]] = {}
        self._next_chat = 1
        self._next_job = 1
        self._seen: Dict[str, Dict[str, Any]] = {}

    def drop_next(self, exc: BaseException) -> None:
        self.fail_queue.append(exc)

    def transport(self, request: Any) -> FakeResponse:
        self.requests.append(request)
        if self.fail_queue:
            exc = self.fail_queue.pop(0)
            if exc is not None:
                raise exc
        parsed = urlparse(request.url)
        if request.method != "POST" or parsed.path != "/api/funnel-studio/door":
            return _json_response(404, {"ok": False, "refusal": "not_found", "message": "wrong place"})
        if request.headers.get("Authorization") != "Bearer " + self.token:
            return _json_response(401, {"ok": False, "refusal": "not_authorized", "message": "bad token"})
        try:
            body = json.loads(request.body or "")
        except (TypeError, ValueError):
            return _json_response(400, {"ok": False, "refusal": "invalid_input", "message": "bad json"})
        if not isinstance(body, dict):
            return _json_response(400, {"ok": False, "refusal": "invalid_input", "message": "not an object"})
        if body.get("door") != "claude-nine" or body.get("version") != 1:
            return _json_response(400, {"ok": False, "refusal": "invalid_input", "message": "wrong door or version"})
        if "company_id" in body:
            return _json_response(400, {"ok": False, "refusal": "door_company_from_pairing", "message": "no company in the body"})
        key = body.get("request_key")
        if not isinstance(key, str) or not key:
            return _json_response(400, {"ok": False, "refusal": "invalid_input", "message": "no request key"})
        previous = self._seen.get(key)
        if previous is not None and previous != body:
            return _json_response(409, {"ok": False, "refusal": "door_request_key_reused", "message": "request key reused"})
        self._seen[key] = body
        if not self.paired:
            return _json_response(409, {"ok": False, "refusal": "not_paired", "message": "not connected"})
        if not self.app_on:
            return _json_response(409, {"ok": False, "refusal": "app_not_on", "message": "not turned on"})
        self.delivered.append(body)
        return self._handle(body)

    def _notice(self) -> Optional[str]:
        return None if self.keeper_running else KEEPER_NOTICE

    def _handle(self, body: Dict[str, Any]) -> FakeResponse:
        call = body.get("call")
        key = body["request_key"]
        base = {
            "ok": True,
            "call": call,
            "request_key": key,
            "door": "claude-nine",
            "company_id": "company-a",
            "keeper_running": self.keeper_running,
            "notice": self._notice(),
        }
        if call == "owner_link":
            base.update({
                "link": DEFAULT_LINK,
                "link_id": "ol_test_1",
                "expires_at": "2026-12-23T12:10:00Z",
                "one_use": True,
                "expires_in_seconds": 600,
            })
            return _json_response(200, base)
        if call == "start_chat":
            chat_id = body.get("chat_id")
            if chat_id is None:
                chat_id = f"chat-{self._next_chat}"
                self._next_chat += 1
            if chat_id not in self._chats:
                self._chats[chat_id] = {
                    "chat_id": chat_id,
                    "company_id": "company-a",
                    "title": "Test chat",
                    "state": "working",
                    "last_activity_at": "2026-12-23T12:00:00Z",
                    "hidden": False,
                    "campaign_run_ids": [],
                    "created_at": "2026-12-23T12:00:00Z",
                }
            job_id = f"job-{self._next_job}"
            self._next_job += 1
            base.update({
                "chat_id": chat_id,
                "turn_id": f"turn-{self._next_job}",
                "job_id": job_id,
                "state": "queued",
                "words": body.get("words"),
                "page_ref": body.get("page_ref"),
            })
            return _json_response(200, base)
        if call == "read_chat":
            chat_id = body.get("chat_id")
            chat = self._chats.get(chat_id)
            if chat is None:
                return _json_response(404, {"ok": False, "refusal": "door_chat_not_found", "message": "no such chat"})
            base.update({
                "chat": chat,
                "latest_owner_words": "Build the page for the evening class.",
                "latest_agent_words": "Done in 4 steps. The draft page is ready.",
                "latest_turn_id": "turn-1",
                "cards": [{"card_kind": "page", "record": {"kind": "page", "id": "page-1", "revision": 1}}],
                "waiting_question": None,
            })
            return _json_response(200, base)
        if call == "read_events":
            base.update({
                "events": [
                    {"event_id": "evt-1", "event_type": "step", "step": "page.build", "state": "done",
                     "line": "Built the page.", "run_id": "run-a"},
                ],
                "next_after": "evt-1",
            })
            return _json_response(200, base)
        return _json_response(400, {"ok": False, "refusal": "door_call_malformed", "message": "unknown call"})

    def called(self, name: str) -> List[Dict[str, Any]]:
        return [body for body in self.delivered if body.get("call") == name]
