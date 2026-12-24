"""A stand-in paired campaign engine behind an https address, for the F56 offline tests.

It answers the wire protocol declared in paired/command_schema.json with plain
Python data. It opens no socket, reads no file and needs no engine code.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

DEFAULT_ADDRESS = "https://paired-engine.example.test"
DEFAULT_TOKEN = "TEST-ONLY-PAIRED-TOKEN-NOT-A-SECRET"
DEFAULT_OBSERVED_AT = "2026-12-23T05:15:00Z"
DEFAULT_EXPIRY = "2026-12-23T07:00:00Z"

DEFAULT_CAPABILITIES = {
    "operations": [
        "pair", "capabilities", "status", "reopen", "events", "reports", "submit", "send_event",
    ],
    "actions": [
        "campaign.set_mode", "page.change_text", "page.build", "page.check", "page.publish",
    ],
    "approval_required_actions": ["page.publish"],
    "approval_service": "available",
    "command_center": "available",
}


@dataclass
class FakeResponse:
    status: int
    headers: Dict[str, str]
    body: str


def _json(status: int, payload: Any, *, version: str, protocol: str, content_type: str = "application/json") -> FakeResponse:
    headers = {
        "Content-Type": content_type,
        "X-UFA-Service-Version": version,
        "X-UFA-Protocol": protocol,
    }
    return FakeResponse(status, headers, json.dumps(payload, sort_keys=True))


def _fingerprint(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


class StandInEngine:
    def __init__(self, *, address: str = DEFAULT_ADDRESS, token: str = DEFAULT_TOKEN,
                 client_id: str = "client-a", workspace_id: str = "workspace-a",
                 location_id: str = "location-a", binding_id: str = "binding-a",
                 operator_id: str = "operator-a", service_version: str = "1.0.0",
                 protocol: str = "ufa-paired/1", capabilities: Optional[Dict[str, Any]] = None):
        self.address = address
        self.token = token
        self.client_id = client_id
        self.workspace_id = workspace_id
        self.location_id = location_id
        self.binding_id = binding_id
        self.operator_id = operator_id
        self.service_version = service_version
        self.protocol = protocol
        self.header_version: Optional[str] = None
        self.capabilities = json.loads(json.dumps(DEFAULT_CAPABILITIES))
        if capabilities is not None:
            self.capabilities.update(capabilities)
        self.requests: List[Any] = []
        self.delivered: List[Any] = []
        self.next_exception: Optional[BaseException] = None
        self.runs: Dict[str, Dict[str, Any]] = {}
        self.commands: Dict[str, Dict[str, Any]] = {}
        self.command_executions: List[str] = []
        self.events: List[Dict[str, Any]] = []
        self.event_log: Dict[str, Dict[str, Any]] = {}
        self.cards: Dict[tuple, Dict[str, Any]] = {}
        self.work_orders: List[Dict[str, Any]] = []
        self.work_order_checks: List[Dict[str, Any]] = []
        self.observed_at = DEFAULT_OBSERVED_AT
        self.report_rows = [{"report_id": "report-1", "period": "2026-12-14/2026-12-21"}]

    # ---- transport -------------------------------------------------------------------------------
    def transport(self, request: Any) -> FakeResponse:
        self.requests.append(request)
        if self.next_exception is not None:
            exc = self.next_exception
            self.next_exception = None
            raise exc
        if not request.url.startswith(self.address + "/"):
            raise AssertionError("the adapter called an address other than the paired one")
        self.delivered.append(request)
        return self._handle(request)

    def _version(self) -> str:
        return self.header_version if self.header_version is not None else self.service_version

    def _reply(self, status: int, payload: Any) -> FakeResponse:
        return _json(status, payload, version=self._version(), protocol=self.protocol)

    def _auth_ok(self, request: Any) -> bool:
        return request.headers.get("Authorization") == "Bearer " + self.token

    def _parse_body(self, request: Any) -> Any:
        if not request.body:
            return None
        return json.loads(request.body)

    def _deny_auth(self) -> FakeResponse:
        return self._reply(401, {"state": "refused", "failure_code": "not_authorized", "message": "bad credential"})

    def _handle(self, request: Any) -> FakeResponse:
        url = urlparse(request.url)
        path = url.path
        query = {key: values[-1] for key, values in parse_qs(url.query).items()}
        if path == "/api/ufa/paired/v1/pairing" and request.method == "GET":
            if not self._auth_ok(request):
                return self._deny_auth()
            return self._reply(200, {
                "schema": "ufa.paired.service/1",
                "protocol": self.protocol,
                "service_version": self.service_version,
                "client_id": self.client_id,
                "workspace_id": self.workspace_id,
                "location_id": self.location_id,
                "binding_id": self.binding_id,
                "operator_id": self.operator_id,
                "capabilities": self.capabilities,
            })
        if not path.startswith("/api/funnel-runs/"):
            return self._reply(404, {"state": "refused", "failure_code": "invalid_input", "message": "no such route"})
        rest = path[len("/api/funnel-runs/"):]
        parts = rest.split("/")
        run_id = parts[0]
        tail = "/".join(parts[1:])
        if request.method == "GET" and tail == "":
            return self._get_run(request, run_id, query)
        if request.method == "GET" and tail == "reports":
            return self._get_reports(request, run_id, query)
        if request.method == "POST" and tail == "actions":
            return self._post_action(request, run_id)
        if request.method == "POST" and tail == "events":
            return self._post_event(request, run_id)
        return self._reply(404, {"state": "refused", "failure_code": "invalid_input", "message": "no such route"})

    # ---- scope -----------------------------------------------------------------------------------
    def _query_scope_ok(self, query: Dict[str, str]) -> bool:
        return (
            query.get("client_id") == self.client_id
            and query.get("workspace_id") == self.workspace_id
            and query.get("location_id") == self.location_id
        )

    def _body_scope_ok(self, body: Dict[str, Any]) -> bool:
        return (
            body.get("client_id") == self.client_id
            and body.get("workspace_id") == self.workspace_id
            and body.get("location_id") == self.location_id
        )

    # ---- run reads -------------------------------------------------------------------------------
    def seed_run(self, run_id: str, *, revision: int = 1, state: str = "running",
                 mode: str = "do_it_for_me") -> Dict[str, Any]:
        run = {
            "run_id": run_id,
            "revision": revision,
            "state": state,
            "mode": mode,
            "pending_actions": [],
            "events": [],
        }
        self.runs[run_id] = run
        return run

    def _get_run(self, request: Any, run_id: str, query: Dict[str, str]) -> FakeResponse:
        if not self._auth_ok(request):
            return self._deny_auth()
        if not self._query_scope_ok(query):
            return self._reply(403, {"state": "refused", "failure_code": "not_authorized", "message": "scope does not match"})
        run = self.runs.get(run_id)
        if run is None:
            return self._reply(404, {"state": "refused", "failure_code": "invalid_input", "message": "run not known"})
        events = list(run["events"])
        after = query.get("after")
        if after is not None:
            ids = [row.get("event_id") for row in events]
            if after in ids:
                events = events[ids.index(after) + 1:]
            else:
                events = []
        return self._reply(200, {
            "schema": "ufa.paired.run_view/1",
            "client_id": self.client_id,
            "workspace_id": self.workspace_id,
            "location_id": self.location_id,
            "run_id": run_id,
            "state": run["state"],
            "mode": run["mode"],
            "pending_actions": list(run["pending_actions"]),
            "events": events,
            "app": True,
            "open_path": "/funnel-runs/" + run_id,
            "observed_at": self.observed_at,
            "next_supported_action": "status",
            "message": "Run status read.",
        })

    def _get_reports(self, request: Any, run_id: str, query: Dict[str, str]) -> FakeResponse:
        if not self._auth_ok(request):
            return self._deny_auth()
        if not self._query_scope_ok(query):
            return self._reply(403, {"state": "refused", "failure_code": "not_authorized", "message": "scope does not match"})
        return self._reply(200, {
            "client_id": self.client_id,
            "workspace_id": self.workspace_id,
            "location_id": self.location_id,
            "run_id": run_id,
            "reports": list(self.report_rows),
            "observed_at": self.observed_at,
        })

    # ---- command log -----------------------------------------------------------------------------
    def _command_refusal(self, status: int, code: str, *, retry: str = "never", next_action: str = "status") -> FakeResponse:
        return self._reply(status, {
            "state": "refused",
            "failure_code": code,
            "retry": retry,
            "next_supported_action": next_action,
            "message": f"{code} by the stand-in engine",
        })

    def _post_action(self, request: Any, run_id: str) -> FakeResponse:
        if not self._auth_ok(request):
            return self._deny_auth()
        body = self._parse_body(request)
        if not isinstance(body, dict) or body.get("run_id") != run_id:
            return self._command_refusal(400, "invalid_input")
        if not self._body_scope_ok(body):
            return self._command_refusal(403, "not_authorized")
        if body.get("binding_id") != self.binding_id:
            return self._command_refusal(403, "not_authorized")
        principal = body.get("principal")
        if principal != {"kind": "agent", "id": self.operator_id}:
            return self._command_refusal(403, "not_authorized")
        if body.get("origin", {}).get("door") not in ("chat", "schedule", "app", "claude-nine"):
            return self._command_refusal(400, "invalid_input")
        request_key = body.get("request_key")
        action = body.get("action")
        fingerprint = _fingerprint(body)
        prior = self.commands.get(request_key)
        if prior is not None:
            if prior["fingerprint"] != fingerprint:
                return self._reply(409, {
                    "state": "refused",
                    "failure_code": "conflict",
                    "retry": "after_fresh_diff",
                    "next_supported_action": "status",
                    "message": "request key reused with changed content",
                })
            return self._reply(200, prior["result"])
        existing = self.runs.get(run_id)
        current_revision = existing["revision"] if existing else 0
        if body.get("expected_revision") != current_revision:
            return self._reply(409, {
                "state": "refused",
                "failure_code": "stale_revision",
                "retry": "after_fresh_diff",
                "next_supported_action": "status",
                "message": "the run revision has moved on",
            })
        if action not in self.capabilities["actions"]:
            return self._command_refusal(400, "unsupported")
        # K03/K06 rule mirrored for the work-order assertion: only chat/schedule doors, do_it_for_me.
        mode = existing["mode"] if existing else "do_it_for_me"
        door = body.get("origin", {}).get("door")
        allowed = door in ("chat", "schedule") and mode == "do_it_for_me"
        self.work_order_checks.append({"door": door, "allowed": allowed, "request_key": request_key})
        if allowed:
            self.work_orders.append({"request_key": request_key, "door": door})
        if action in self.capabilities["approval_required_actions"] and not body.get("approval_refs"):
            result = {
                "state": "refused",
                "failure_code": "not_authorized",
                "retry": "after_owner",
                "recovery_action": "Ask the owner for a current approval for this action.",
                "next_supported_action": "status",
                "message": "No current owner approval covers this action.",
                "command_id": body.get("command_id"),
                "request_key": request_key,
                "run_id": run_id,
                "action": action,
                "client_id": self.client_id,
                "workspace_id": self.workspace_id,
                "location_id": self.location_id,
                "observed_at": self.observed_at,
            }
            self.commands[request_key] = {"fingerprint": fingerprint, "result": result}
            return self._reply(403, result)
        if existing is None:
            existing = self.seed_run(run_id, revision=0)
        existing["revision"] += 1
        existing["state"] = "done"
        self.command_executions.append(request_key)
        result = {
            "state": "done",
            "command_id": body.get("command_id"),
            "request_key": request_key,
            "run_id": run_id,
            "action": action,
            "client_id": self.client_id,
            "workspace_id": self.workspace_id,
            "location_id": self.location_id,
            "evidence": f"runs/{run_id}/evidence/{body.get('command_id')}.json",
            "observed_state": f"revision {existing['revision']} {action} done",
            "expiry": DEFAULT_EXPIRY,
            "next_supported_action": "status",
            "failure_code": None,
            "retry": "never",
            "message": "Action completed.",
            "details": {"revision": existing["revision"], "operator": principal["id"]},
            "observed_at": self.observed_at,
        }
        self.commands[request_key] = {"fingerprint": fingerprint, "result": result}
        return self._reply(200, result)

    # ---- events ----------------------------------------------------------------------------------
    def _post_event(self, request: Any, run_id: str) -> FakeResponse:
        if not self._auth_ok(request):
            return self._deny_auth()
        event = self._parse_body(request)
        if not isinstance(event, dict) or event.get("run_id") != run_id:
            return self._command_refusal(400, "invalid_input")
        if not self._body_scope_ok(event):
            return self._command_refusal(403, "not_authorized")
        origin = event.get("origin")
        if not isinstance(origin, dict) or origin.get("door") not in ("chat", "schedule", "app", "claude-nine"):
            return self._command_refusal(400, "invalid_input")
        event_id = event.get("event_id")
        fingerprint = _fingerprint(event)
        prior = self.event_log.get(event_id)
        if prior is not None:
            if prior["fingerprint"] != fingerprint:
                return self._reply(409, {
                    "state": "refused", "failure_code": "conflict", "retry": "after_fresh_diff",
                    "message": "event id reused with changed content",
                })
            return self._reply(200, prior["answer"])
        if event_id in self.event_log:
            return self._reply(409, {"state": "refused", "failure_code": "conflict", "message": "duplicate event id"})
        self.events.append(event)
        run = self.runs.setdefault(run_id, {
            "run_id": run_id, "revision": 1, "state": "running", "mode": "do_it_for_me",
            "pending_actions": [], "events": [],
        })
        run["events"].append(event)
        door = origin["door"]
        run_from = "Run from: " + door
        if event.get("event_type") == "step":
            stage = event.get("stage") or "main"
            self.cards[(run_id, "stage", stage)] = {
                "run_from": run_from,
                "door": door,
                "stage_state": event.get("stage_state"),
                "line": event.get("line"),
            }
            mode = self.runs.get(run_id, {}).get("mode", "do_it_for_me")
            allowed = door in ("chat", "schedule") and mode == "do_it_for_me"
            self.work_order_checks.append({"door": door, "allowed": allowed, "event_id": event_id})
            if allowed:
                self.work_orders.append({"event_id": event_id, "door": door})
        elif event.get("event_type") == "card":
            self.cards[(run_id, "card", event.get("card_kind"), event_id)] = {
                "run_from": run_from,
                "door": door,
                "title": event.get("title"),
                "state": event.get("state"),
            }
            self.cards[(run_id, "main")] = {"run_from": run_from, "door": door}
        else:
            self.cards[(run_id, "main")] = {"run_from": run_from, "door": door, "event_type": event.get("event_type")}
        command_center = self.capabilities.get("command_center", "available")
        if command_center != "available":
            answer = {
                "state": "queued_projection",
                "queued": True,
                "event_id": event_id,
                "run_id": run_id,
                "origin": origin,
                "client_id": self.client_id,
                "workspace_id": self.workspace_id,
                "location_id": self.location_id,
                "observed_at": self.observed_at,
                "message": "Command Center is unavailable; the event is kept on the service and a scoped projection is queued.",
            }
        else:
            answer = {
                "state": "stored",
                "queued": False,
                "event_id": event_id,
                "run_id": run_id,
                "origin": origin,
                "client_id": self.client_id,
                "workspace_id": self.workspace_id,
                "location_id": self.location_id,
                "observed_at": self.observed_at,
                "message": "Event stored by the paired service.",
            }
        self.event_log[event_id] = {"fingerprint": fingerprint, "answer": answer}
        return self._reply(200, answer)
