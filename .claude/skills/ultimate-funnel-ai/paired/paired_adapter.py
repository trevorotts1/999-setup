#!/usr/bin/env python3
"""Ultimate Funnel AI - paired adapter for Claude Code and Claude-Nine (Skill 86).

The paired engine is reached only by an explicitly selected https address. Every
request is authenticated with the credential referenced by name in the pairing
record. This adapter is a scoped client: it never writes campaign records
locally, never becomes a standalone writer when the connection is lost, never
reads another installation's secrets or folders, and gives no model route any
way to change the client scope, operator identity or approval references.

Standard library only. No engine files are imported or read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
SCHEMA = json.loads((HERE / "command_schema.json").read_text(encoding="utf-8"))

PROTOCOL = SCHEMA["protocol"]
PINNED_SERVICE_VERSION = SCHEMA["pinned_service_version"]
ORIGIN_DOOR = SCHEMA["origin_door"]
DEFAULT_CREDENTIAL_REF = SCHEMA["default_credential_ref"]
WIRE = SCHEMA["wire"]

ID_RE = re.compile(SCHEMA["id_pattern"])
ACTION_RE = re.compile(SCHEMA["action_pattern"])
STEP_RE = re.compile(SCHEMA["action_pattern"])
CRED_RE = re.compile(SCHEMA["credential_ref_pattern"])
ADDRESS_RE = re.compile(SCHEMA["address_pattern"])
TIME_RE = re.compile(SCHEMA["time_pattern"])
ORIGIN_REF_RE = re.compile(SCHEMA["origin_ref_pattern"])
WORKSPACE_PATH_RE = re.compile(SCHEMA["result_ref_patterns"]["workspace_path"])
HTTPS_URL_RE = re.compile(SCHEMA["result_ref_patterns"]["https_url"])
ID_KEYS = ("client_id", "workspace_id", "location_id", "binding_id", "operator_id")


class PairedRefusal(Exception):
    """A refusal decided by the adapter or the paired service; nothing written."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class TransportFailure(Exception):
    """Base for a transport that could not deliver an answer."""


class ServiceUnavailable(TransportFailure):
    """The paired service could not be reached; no request is known to be sent."""


class ConnectionLost(TransportFailure):
    """The request may have been sent but the answer never arrived."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _time_text(moment: Optional[datetime] = None) -> str:
    moment = moment or _utc_now()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _require_id(field_name: str, value: Any) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise PairedRefusal("invalid_input", f"{field_name} is not a valid opaque id")
    return value


def _require_time(field_name: str, value: Any) -> str:
    if not isinstance(value, str) or not TIME_RE.fullmatch(value):
        raise PairedRefusal("invalid_input", f"{field_name} must be UTC in the form 2026-12-22T14:30:00Z")
    return value


def _require_line(field_name: str, value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > 300 or "\r" in value or "\n" in value:
        raise PairedRefusal("invalid_input", f"{field_name} must be one plain line of 1 to 300 characters")
    return value


def _require_workspace_path(field_name: str, value: Any) -> str:
    if not isinstance(value, str) or not WORKSPACE_PATH_RE.fullmatch(value):
        raise PairedRefusal("invalid_input", f"{field_name} must be a path inside the workspace folder")
    return value


def _require_result_ref(field_name: str, value: Any) -> str:
    if not isinstance(value, str) or not (WORKSPACE_PATH_RE.fullmatch(value) or HTTPS_URL_RE.fullmatch(value)):
        raise PairedRefusal("invalid_input", f"{field_name} must be a workspace path or an https address")
    return value


def _validate_address(address: Any) -> str:
    if not isinstance(address, str) or not ADDRESS_RE.fullmatch(address):
        raise PairedRefusal("invalid_input", "the paired service address must be one explicit https address with no path")
    return address


def validate_credential_ref(reference: Any) -> str:
    if not isinstance(reference, str) or not CRED_RE.fullmatch(reference):
        raise PairedRefusal("invalid_input", "credential reference must be a UFA_PAIRED_* name from the approved local credential store")
    return reference


def resolve_credential(reference: str, environ: Optional[Mapping[str, str]] = None) -> str:
    """Read only the named credential. Never enumerates, never opens a file, never prints a value."""
    reference = validate_credential_ref(reference)
    env = os.environ if environ is None else environ
    value = env.get(reference)
    if not isinstance(value, str) or not value:
        raise PairedRefusal("unavailable", f"credential reference {reference} is not set in the approved local credential store")
    if "\r" in value or "\n" in value:
        raise PairedRefusal("invalid_input", f"credential reference {reference} holds an unusable value")
    return value


def _auth_headers(reference: str, environ: Optional[Mapping[str, str]], *, with_body: bool = False) -> Dict[str, str]:
    token = resolve_credential(reference, environ)
    headers = {
        "Accept": "application/json",
        "Authorization": "Bearer " + token,
        "X-UFA-Protocol": PROTOCOL,
        "X-UFA-Command-Schema": SCHEMA["schema"],
    }
    if with_body:
        headers["Content-Type"] = "application/json"
    return headers


def _validate_origin(origin: Any, *, allow_missing: bool) -> Optional[Dict[str, Any]]:
    if origin is None and allow_missing:
        return None
    if not isinstance(origin, dict):
        raise PairedRefusal("invalid_input", "origin must be an object with door claude-nine")
    unknown = set(origin) - set(SCHEMA["command_envelope"]["origin_keys"])
    if unknown:
        raise PairedRefusal("invalid_input", "origin carries a field outside the schema")
    if origin.get("door") != ORIGIN_DOOR:
        raise PairedRefusal("invalid_input", f"origin door must be {ORIGIN_DOOR}")
    if "ref" in origin:
        if not isinstance(origin["ref"], str) or not ORIGIN_REF_RE.fullmatch(origin["ref"]):
            raise PairedRefusal("invalid_input", "origin ref is not valid")
    return dict(origin)


def _validate_capabilities(capabilities: Any) -> Dict[str, Any]:
    if not isinstance(capabilities, dict):
        raise PairedRefusal("provider_refused", "the paired service capability report is not an object")
    missing = [key for key in SCHEMA["capabilities_required"] if key not in capabilities]
    if missing:
        raise PairedRefusal("provider_refused", "the paired service capability report is missing: " + ", ".join(missing))
    operations = capabilities["operations"]
    if not isinstance(operations, list) or any(op not in SCHEMA["operations"] for op in operations) or len(set(operations)) != len(operations):
        raise PairedRefusal("provider_refused", "the paired service lists an unknown or repeated operation")
    actions = capabilities["actions"]
    approval_actions = capabilities["approval_required_actions"]
    for label, values in (("actions", actions), ("approval_required_actions", approval_actions)):
        if not isinstance(values, list) or any(not isinstance(a, str) or not ACTION_RE.fullmatch(a) for a in values):
            raise PairedRefusal("provider_refused", f"the paired service lists an invalid {label} entry")
        if len(set(values)) != len(values):
            raise PairedRefusal("provider_refused", f"the paired service repeats an entry in {label}")
    if not set(approval_actions).issubset(set(actions)):
        raise PairedRefusal("provider_refused", "the paired service names an approval action outside its allowed actions")
    if capabilities["approval_service"] not in SCHEMA["approval_service_states"]:
        raise PairedRefusal("provider_refused", "the paired service gives an unknown approval service state")
    if capabilities["command_center"] not in SCHEMA["command_center_states"]:
        raise PairedRefusal("provider_refused", "the paired service gives an unknown Command Center state")
    return {
        "operations": list(operations),
        "actions": list(actions),
        "approval_required_actions": list(approval_actions),
        "approval_service": capabilities["approval_service"],
        "command_center": capabilities["command_center"],
    }


@dataclass(frozen=True)
class Pairing:
    address: str
    client_id: str
    workspace_id: str
    location_id: str
    binding_id: str
    operator_id: str
    service_version: str
    protocol: str
    credential_ref: str
    capabilities: Dict[str, Any]
    paired_at: str

    def to_record(self) -> Dict[str, Any]:
        return {
            "address": self.address,
            "protocol": self.protocol,
            "service_version": self.service_version,
            "client_id": self.client_id,
            "workspace_id": self.workspace_id,
            "location_id": self.location_id,
            "binding_id": self.binding_id,
            "operator_id": self.operator_id,
            "credential_ref": self.credential_ref,
            "capabilities": self.capabilities,
            "paired_at": self.paired_at,
        }


def _pairing_from_record(record: Any) -> Pairing:
    if not isinstance(record, dict):
        raise PairedRefusal("invalid_input", "a pairing configuration must be a JSON object")
    if record.get("schema") != "ufa.paired.config/1":
        raise PairedRefusal("unsupported_version", "pairing configuration has an unknown schema version")
    allowed = set(SCHEMA["config_keys"])
    unknown = sorted(set(record) - allowed)
    if unknown:
        raise PairedRefusal("invalid_input", "pairing configuration carries a field outside the schema: " + ", ".join(unknown))
    address = _validate_address(record.get("address"))
    for key in ID_KEYS:
        _require_id(key, record.get(key))
    if record.get("protocol") != PROTOCOL or record.get("service_version") != PINNED_SERVICE_VERSION:
        raise PairedRefusal("unsupported_version", "pairing configuration was made for a different service version; pair again")
    credential_ref = validate_credential_ref(record.get("credential_ref"))
    capabilities = _validate_capabilities(record.get("capabilities"))
    paired_at = _require_time("paired_at", record.get("paired_at"))
    return Pairing(
        address=address,
        client_id=record["client_id"],
        workspace_id=record["workspace_id"],
        location_id=record["location_id"],
        binding_id=record["binding_id"],
        operator_id=record["operator_id"],
        service_version=PINNED_SERVICE_VERSION,
        protocol=PROTOCOL,
        credential_ref=credential_ref,
        capabilities=capabilities,
        paired_at=paired_at,
    )


@dataclass
class HttpRequest:
    method: str
    url: str
    headers: Dict[str, str]
    body: Optional[str] = None
    timeout: int = 30


@dataclass
class HttpResponse:
    status: int
    headers: Dict[str, str] = field(default_factory=dict)
    body: str = ""


def _header(headers: Mapping[str, str], name: str) -> Optional[str]:
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


class HttpTransport:
    """The one real transport. Tests always inject a stand-in transport instead."""

    def __call__(self, request: HttpRequest) -> HttpResponse:
        import socket as _socket
        import urllib.error
        import urllib.request

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            """A followed redirect would carry the credential to another address; a 3xx stays an HTTPError."""

            def redirect_request(self, *args: Any, **kwargs: Any) -> None:
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        data = request.body.encode("utf-8") if isinstance(request.body, str) else request.body
        req = urllib.request.Request(request.url, data=data, headers=dict(request.headers), method=request.method)
        try:
            with opener.open(req, timeout=request.timeout) as answer:
                body = answer.read()
                headers = dict(answer.headers.items()) if getattr(answer, "headers", None) else {}
                return HttpResponse(int(answer.status), headers, body.decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            try:
                text = exc.read().decode("utf-8", "replace")
            except Exception:
                text = ""
            headers = {}
            try:
                headers = dict(exc.headers.items())
            except Exception:
                pass
            return HttpResponse(int(exc.code), headers, text)
        except (TimeoutError, _socket.timeout) as exc:
            raise ConnectionLost("the request timed out after it was sent; the outcome is unknown") from exc
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (TimeoutError, _socket.timeout)):
                raise ConnectionLost("the request timed out after it was sent; the outcome is unknown") from exc
            raise ServiceUnavailable("the paired service could not be reached") from exc
        except OSError as exc:
            raise ServiceUnavailable("the paired service could not be reached") from exc


def _decode_json(response: HttpResponse) -> Any:
    text = response.body
    if isinstance(text, (bytes, bytearray)):
        text = text.decode("utf-8", "replace")
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def _check_header_versions(response: HttpResponse) -> None:
    service_version = _header(response.headers, "X-UFA-Service-Version")
    if service_version is not None and service_version.strip() != PINNED_SERVICE_VERSION:
        raise PairedRefusal(
            "unsupported_version",
            f"the paired service reports version {service_version.strip()!r}; the pinned version is {PINNED_SERVICE_VERSION!r}",
        )
    protocol = _header(response.headers, "X-UFA-Protocol")
    if protocol is not None and protocol.strip() != PROTOCOL:
        raise PairedRefusal("unsupported_version", "the paired service reports a different protocol; pair again with the pinned version")


def _status_code(body: Any) -> Optional[str]:
    if isinstance(body, dict):
        code = body.get("failure_code")
        if isinstance(code, str) and code in {
            "invalid_input", "unsupported", "unsupported_version", "implicit_default_account", "not_authorized",
            "stale_revision", "conflict", "missing_prerequisite", "unavailable", "provider_refused",
            "unknown_outcome", "check_failed",
        }:
            return code
    return None


def _status_message(body: Any, default: str) -> str:
    if isinstance(body, dict) and isinstance(body.get("message"), str) and body["message"].strip():
        return body["message"].strip()[:300]
    return default


def _refusal_from_response(response: HttpResponse, body: Any, default: str) -> PairedRefusal:
    code = _status_code(body)
    if code is None:
        if response.status in (401, 403):
            code = "not_authorized"
        elif response.status in (409,):
            code = "conflict"
        elif response.status in (404, 400, 422):
            code = "invalid_input"
        elif response.status >= 500:
            code = "unavailable"
        else:
            code = "provider_refused"
    return PairedRefusal(code, _status_message(body, default))


def _validate_descriptor(body: Any) -> Dict[str, Any]:
    if not isinstance(body, dict):
        raise PairedRefusal("provider_refused", "the paired service returned an unusable answer")
    if body.get("schema") not in (None, "ufa.paired.service/1"):
        raise PairedRefusal("unsupported_version", "the paired service reports an unknown pairing schema")
    if body.get("protocol") != PROTOCOL:
        raise PairedRefusal("unsupported_version", f"the paired service protocol is {body.get('protocol')!r}, not {PROTOCOL!r}")
    if body.get("service_version") != PINNED_SERVICE_VERSION:
        raise PairedRefusal(
            "unsupported_version",
            f"the paired service version is {body.get('service_version')!r}; the pinned version is {PINNED_SERVICE_VERSION!r}",
        )
    for key in ID_KEYS:
        _require_id(key, body.get(key))
    capabilities = _validate_capabilities(body.get("capabilities"))
    return {
        "client_id": body["client_id"],
        "workspace_id": body["workspace_id"],
        "location_id": body["location_id"],
        "binding_id": body["binding_id"],
        "operator_id": body["operator_id"],
        "capabilities": capabilities,
    }


class PairedAdapter:
    """A scoped client of one paired campaign service at one explicit address."""

    def __init__(self, pairing: Pairing, *, transport: Optional[Callable[[HttpRequest], HttpResponse]] = None,
                 environ: Optional[Mapping[str, str]] = None, now: Optional[Callable[[], datetime]] = None):
        self.pairing = pairing
        self._transport = transport if transport is not None else HttpTransport()
        self._environ = os.environ if environ is None else environ
        self._now = now or _utc_now
        self._checked_at = pairing.paired_at
        self._last_known: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}

    def __repr__(self) -> str:
        p = self.pairing
        return (
            f"PairedAdapter(address={p.address!r}, client_id={p.client_id!r}, "
            f"location_id={p.location_id!r}, service_version={p.service_version!r}, "
            f"credential_ref={p.credential_ref!r})"
        )

    # ---- pairing ---------------------------------------------------------------------------------
    @classmethod
    def pair(cls, address: str, *, client_id: Optional[str] = None, workspace_id: Optional[str] = None,
             location_id: Optional[str] = None, binding_id: Optional[str] = None,
             credential_ref: str = DEFAULT_CREDENTIAL_REF,
             transport: Optional[Callable[[HttpRequest], HttpResponse]] = None,
             environ: Optional[Mapping[str, str]] = None,
             now: Optional[Callable[[], datetime]] = None) -> "PairedAdapter":
        address = _validate_address(address)
        credential_ref = validate_credential_ref(credential_ref)
        chosen = {
            "client_id": client_id,
            "workspace_id": workspace_id,
            "location_id": location_id,
            "binding_id": binding_id,
        }
        for key, value in chosen.items():
            if value is not None:
                _require_id(key, value)
        transport = transport if transport is not None else HttpTransport()
        clock = now or _utc_now
        request = HttpRequest("GET", address + WIRE["pairing"], _auth_headers(credential_ref, environ))
        try:
            response = transport(request)
        except ServiceUnavailable as exc:
            raise PairedRefusal("unavailable", "could not reach the paired campaign service") from exc
        except ConnectionLost as exc:
            raise PairedRefusal("unavailable", "connection lost while pairing with the paired campaign service") from exc
        _check_header_versions(response)
        body = _decode_json(response)
        if response.status != 200:
            raise _refusal_from_response(response, body, "the paired service refused the pairing request")
        descriptor = _validate_descriptor(body)
        for key, value in chosen.items():
            if value is not None and descriptor[key] != value:
                raise PairedRefusal("conflict", f"conflicting client selection: {key} does not match the paired service")
        pairing = Pairing(
            address=address,
            client_id=descriptor["client_id"],
            workspace_id=descriptor["workspace_id"],
            location_id=descriptor["location_id"],
            binding_id=descriptor["binding_id"],
            operator_id=descriptor["operator_id"],
            service_version=PINNED_SERVICE_VERSION,
            protocol=PROTOCOL,
            credential_ref=credential_ref,
            capabilities=descriptor["capabilities"],
            paired_at=_time_text(clock()),
        )
        return cls(pairing, transport=transport, environ=environ, now=clock)

    @classmethod
    def load_pairing(cls, path: str, *, transport: Optional[Callable[[HttpRequest], HttpResponse]] = None,
                     environ: Optional[Mapping[str, str]] = None,
                     now: Optional[Callable[[], datetime]] = None) -> "PairedAdapter":
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise PairedRefusal("unavailable", "the pairing configuration could not be read") from exc
        try:
            record = json.loads(raw)
        except ValueError as exc:
            raise PairedRefusal("invalid_input", "the pairing configuration is not valid JSON") from exc
        return cls(_pairing_from_record(record), transport=transport, environ=environ, now=now)

    def save_pairing(self, path: str) -> None:
        record = {"schema": "ufa.paired.config/1", **self.pairing.to_record()}
        _pairing_from_record(record)
        Path(path).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def report(self, *, refresh: bool = False) -> Dict[str, Any]:
        if refresh:
            self.refresh_capabilities()
        value = self._environ.get(self.pairing.credential_ref)
        p = self.pairing
        return {
            "schema": "ufa.paired.capability_report/1",
            "address": p.address,
            "protocol": p.protocol,
            "service_version": p.service_version,
            "pinned_service_version": PINNED_SERVICE_VERSION,
            "client_id": p.client_id,
            "workspace_id": p.workspace_id,
            "location_id": p.location_id,
            "binding_id": p.binding_id,
            "operator_id": p.operator_id,
            "credential_ref": p.credential_ref,
            "credential_present": isinstance(value, str) and bool(value),
            "capabilities": p.capabilities,
            "operations": list(SCHEMA["operations"].keys()),
            "origin_door": ORIGIN_DOOR,
            "local_writer": False,
            "model_routes": False,
            "foreign_secret_access": False,
            "checked_at": self._checked_at,
            "paired": True,
        }

    def refresh_capabilities(self) -> Dict[str, Any]:
        request = HttpRequest("GET", self.pairing.address + WIRE["pairing"],
                              _auth_headers(self.pairing.credential_ref, self._environ))
        try:
            response = self._transport(request)
        except ServiceUnavailable as exc:
            raise PairedRefusal("unavailable", "could not reach the paired campaign service") from exc
        except ConnectionLost as exc:
            raise PairedRefusal("unavailable", "connection lost while reading the paired service capabilities") from exc
        _check_header_versions(response)
        body = _decode_json(response)
        if response.status != 200:
            raise _refusal_from_response(response, body, "the paired service refused the capability read")
        descriptor = _validate_descriptor(body)
        for key in ID_KEYS:
            if descriptor[key] != getattr(self.pairing, key):
                raise PairedRefusal("conflict", f"conflicting client selection: {key} changed at the paired service; pair again")
        self.pairing = replace(self.pairing, capabilities=descriptor["capabilities"])
        self._checked_at = _time_text(self._now())
        return self.report()

    # ---- transport helpers -----------------------------------------------------------------------
    def _require_operation(self, operation: str) -> None:
        if operation not in self.pairing.capabilities["operations"]:
            raise PairedRefusal("unsupported", f"the paired service does not offer the {operation} operation for this client")

    def _url(self, wire_key: str, run_id: Optional[str] = None, query: Optional[Mapping[str, str]] = None) -> str:
        path = WIRE[wire_key].format(run_id=run_id)
        url = self.pairing.address + path
        if query:
            url += "?" + urlencode(query)
        return url

    def _scope_query(self, *, after: Optional[str] = None) -> Dict[str, str]:
        query = {
            "client_id": self.pairing.client_id,
            "workspace_id": self.pairing.workspace_id,
            "location_id": self.pairing.location_id,
        }
        if after is not None:
            query["after"] = after
        return query

    def _check_scope(self, body: Any) -> None:
        if not isinstance(body, dict):
            return
        for key in ("client_id", "workspace_id", "location_id"):
            if key in body and body[key] != getattr(self.pairing, key):
                raise PairedRefusal("conflict", "the paired service answered for another client scope")

    def _cache_key(self, run_id: str) -> Tuple[str, str, str, str]:
        return (self.pairing.client_id, self.pairing.workspace_id, self.pairing.location_id, run_id)

    def _remember_run(self, view: Dict[str, Any]) -> None:
        self._last_known[self._cache_key(view["run_id"])] = {
            "state": view.get("state"),
            "observed_at": view.get("observed_at"),
            "mode": view.get("mode"),
            "pending_actions": view.get("pending_actions"),
            "events": view.get("events"),
            "app": view.get("app"),
            "open_path": view.get("open_path"),
        }

    def _unavailable_run(self, run_id: str) -> Dict[str, Any]:
        cached = self._last_known.get(self._cache_key(run_id))
        p = self.pairing
        return {
            "schema": "ufa.paired.run_status/1",
            "operation": "status",
            "run_id": run_id,
            "client_id": p.client_id,
            "workspace_id": p.workspace_id,
            "location_id": p.location_id,
            "state": "unavailable",
            "last_known": True,
            "last_known_state": cached["state"] if cached else None,
            "last_known_at": cached["observed_at"] if cached else None,
            "mode": cached.get("mode") if cached else None,
            "pending_actions": cached.get("pending_actions") if cached else None,
            "events": cached.get("events") if cached else None,
            "app": cached.get("app") if cached else None,
            "open_path": cached.get("open_path") if cached else None,
            "observed_at": _time_text(self._now()),
            "failure_code": "unavailable",
            "next_supported_action": "status",
            "local_fallback": False,
            "message": "Connection lost. Showing the last known state and its time; reconnect with a status read. Nothing was replayed and nothing was written locally.",
        }

    # ---- reads -----------------------------------------------------------------------------------
    def _fetch_run(self, run_id: str, *, after: Optional[str] = None, remember: bool = True) -> Dict[str, Any]:
        _require_id("run_id", run_id)
        if after is not None:
            _require_id("after", after)
        request = HttpRequest(
            "GET",
            self._url("run", run_id, self._scope_query(after=after)),
            _auth_headers(self.pairing.credential_ref, self._environ),
        )
        response = self._transport(request)
        _check_header_versions(response)
        body = _decode_json(response)
        if response.status != 200:
            raise _refusal_from_response(response, body, "the paired service refused the run read")
        if not isinstance(body, dict):
            raise PairedRefusal("provider_refused", "the paired service returned an unusable run view")
        self._check_scope(body)
        observed_at = body.get("observed_at")
        if not isinstance(observed_at, str) or not TIME_RE.fullmatch(observed_at):
            observed_at = _time_text(self._now())
        view = {
            "schema": "ufa.paired.run_status/1",
            "run_id": run_id,
            "client_id": self.pairing.client_id,
            "workspace_id": self.pairing.workspace_id,
            "location_id": self.pairing.location_id,
            "state": body.get("state", "unknown"),
            "mode": body.get("mode"),
            "pending_actions": body.get("pending_actions"),
            "events": body.get("events"),
            "app": body.get("app"),
            "open_path": body.get("open_path"),
            "observed_at": observed_at,
            "last_known": False,
            "failure_code": None,
            "next_supported_action": body.get("next_supported_action") or "status",
            "message": _status_message(body, "Run status read from the paired service."),
        }
        if remember:
            self._remember_run(view)
        return view

    def status(self, run_id: str) -> Dict[str, Any]:
        _require_id("run_id", run_id)
        self._require_operation("status")
        try:
            return self._fetch_run(run_id)
        except TransportFailure:
            return self._unavailable_run(run_id)

    def reopen_run(self, run_id: str) -> Dict[str, Any]:
        _require_id("run_id", run_id)
        self._require_operation("reopen")
        try:
            view = self._fetch_run(run_id)
        except TransportFailure:
            view = self._unavailable_run(run_id)
        answer = dict(view)
        answer["operation"] = "reopen"
        answer["reopened"] = True
        return answer

    def read_events(self, run_id: str, *, after: Optional[str] = None) -> Dict[str, Any]:
        _require_id("run_id", run_id)
        if after is not None:
            _require_id("after", after)
        self._require_operation("events")
        try:
            view = self._fetch_run(run_id, after=after, remember=after is None)
            return {
                "schema": "ufa.paired.events/1",
                "operation": "events",
                "run_id": run_id,
                "client_id": self.pairing.client_id,
                "state": "done",
                "events": view.get("events"),
                "after": after,
                "observed_at": view["observed_at"],
                "last_known": False,
                "failure_code": None,
                "message": "Events read from the paired service.",
            }
        except TransportFailure:
            cached = self._last_known.get(self._cache_key(run_id))
            return {
                "schema": "ufa.paired.events/1",
                "operation": "events",
                "run_id": run_id,
                "client_id": self.pairing.client_id,
                "state": "unavailable",
                "events": cached.get("events") if cached else None,
                "after": after,
                "observed_at": _time_text(self._now()),
                "last_known": True,
                "failure_code": "unavailable",
                "message": "Connection lost. Events are not known now; reconnect with a status read.",
            }

    def read_reports(self, run_id: str) -> Dict[str, Any]:
        _require_id("run_id", run_id)
        self._require_operation("reports")
        request = HttpRequest(
            "GET",
            self._url("reports", run_id, self._scope_query()),
            _auth_headers(self.pairing.credential_ref, self._environ),
        )
        try:
            response = self._transport(request)
        except TransportFailure:
            return {
                "schema": "ufa.paired.reports/1",
                "operation": "reports",
                "run_id": run_id,
                "state": "unavailable",
                "reports": None,
                "observed_at": _time_text(self._now()),
                "failure_code": "unavailable",
                "message": "Connection lost. Reports are not known now; reconnect with a status read.",
            }
        _check_header_versions(response)
        body = _decode_json(response)
        if response.status != 200:
            refusal = _refusal_from_response(response, body, "the paired service refused the report read")
            return {
                "schema": "ufa.paired.reports/1",
                "operation": "reports",
                "run_id": run_id,
                "state": "failed" if response.status >= 500 else "refused",
                "reports": None,
                "observed_at": _time_text(self._now()),
                "failure_code": refusal.code,
                "message": refusal.message,
                "next_supported_action": "reports",
            }
        if not isinstance(body, dict):
            raise PairedRefusal("provider_refused", "the paired service returned an unusable report answer")
        self._check_scope(body)
        observed_at = body.get("observed_at")
        if not isinstance(observed_at, str) or not TIME_RE.fullmatch(observed_at):
            observed_at = _time_text(self._now())
        return {
            "schema": "ufa.paired.reports/1",
            "operation": "reports",
            "run_id": run_id,
            "state": "done",
            "reports": body.get("reports"),
            "observed_at": observed_at,
            "failure_code": None,
            "message": "Reports read from the paired service.",
        }

    # ---- command and event validation ------------------------------------------------------------
    def _derive_command_id(self, request_key: str) -> str:
        seed = f"{self.pairing.client_id}|{self.pairing.workspace_id}|{self.pairing.location_id}|{request_key}"
        return "cmd-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]

    def _validate_command(self, command: Any) -> Dict[str, Any]:
        if not isinstance(command, dict):
            raise PairedRefusal("invalid_input", "a command must be a JSON object")
        envelope = SCHEMA["command_envelope"]
        required = set(envelope["required"])
        required_for_call = required - {"origin"}
        unknown = sorted(set(command) - required)
        if unknown:
            raise PairedRefusal("invalid_input", "command field(s) outside the shared command schema: " + ", ".join(unknown[:8]))
        missing = sorted(required_for_call - set(command))
        if missing:
            raise PairedRefusal("invalid_input", "command is missing required field(s): " + ", ".join(missing))
        if command.get("schema_version") not in envelope["schema_versions"]:
            raise PairedRefusal("unsupported_version", "command schema_version is not 1.0")
        p = self.pairing
        for key in ("client_id", "workspace_id", "location_id", "binding_id"):
            _require_id(key, command.get(key))
            if command[key] != getattr(p, key):
                raise PairedRefusal("conflict", f"command {key} conflicts with the paired client selection")
        run_id = _require_id("run_id", command["run_id"])
        command_id = _require_id("command_id", command["command_id"])
        request_key = _require_id("request_key", command["request_key"])
        if command.get("source_channel") not in envelope["source_channels"]:
            raise PairedRefusal("invalid_input", "command source_channel is not one of the four doors")
        principal = command.get("principal")
        if not isinstance(principal, dict) or set(principal) != {"kind", "id"} or principal.get("kind") not in envelope["principal_kinds"]:
            raise PairedRefusal("invalid_input", "command principal must hold kind and id")
        _require_id("principal.id", principal.get("id"))
        if principal.get("kind") != "agent" or principal.get("id") != p.operator_id:
            raise PairedRefusal("not_authorized", "the paired adapter binds commands to the paired operator identity; a caller or model cannot change it")
        action = command.get("action")
        if not isinstance(action, str) or not ACTION_RE.fullmatch(action):
            raise PairedRefusal("invalid_input", "command action is not a valid action name")
        if action not in p.capabilities["actions"]:
            raise PairedRefusal("unsupported", "the paired service does not allow this action for this client")
        if p.capabilities["approval_service"] != "available" and action in p.capabilities["approval_required_actions"]:
            raise PairedRefusal("missing_prerequisite", "the approval service is unavailable; this live action stays blocked")
        self._validate_target(command.get("target"))
        expected_revision = command.get("expected_revision")
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
            raise PairedRefusal("invalid_input", "expected_revision must be an integer of 0 or more")
        if not isinstance(command.get("inputs"), dict):
            raise PairedRefusal("invalid_input", "command inputs must be an object")
        approval_refs = command.get("approval_refs")
        if not isinstance(approval_refs, list) or any(not isinstance(ref, str) or not ID_RE.fullmatch(ref) for ref in approval_refs):
            raise PairedRefusal("invalid_input", "approval_refs must be a list of opaque ids")
        if len(set(approval_refs)) != len(approval_refs):
            raise PairedRefusal("invalid_input", "approval_refs repeats an id")
        origin = _validate_origin(command.get("origin"), allow_missing=True)
        if origin is None:
            origin = {"door": ORIGIN_DOOR}
        normalized = dict(command)
        normalized.update({
            "run_id": run_id,
            "command_id": command_id,
            "request_key": request_key,
            "origin": origin,
            "approval_refs": list(approval_refs),
        })
        return normalized

    def _validate_target(self, target: Any) -> None:
        if not isinstance(target, dict):
            raise PairedRefusal("invalid_input", "command target must be an object")
        allowed = set(SCHEMA["command_envelope"]["target_keys"])
        if set(target) - allowed or "kind" not in target or "id" not in target:
            raise PairedRefusal("invalid_input", "command target needs kind and id and nothing else")
        if target["kind"] not in SCHEMA["object_kinds"]:
            raise PairedRefusal("invalid_input", "command target kind is not in the frozen list")
        _require_id("target.id", target["id"])
        if "revision" in target:
            revision = target["revision"]
            if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
                raise PairedRefusal("invalid_input", "target revision must be 1 or more")

    def _event_allowed_keys(self, event_type: Any) -> List[str]:
        envelope = SCHEMA["event_envelope"]
        if event_type == "step":
            return envelope["step_allowed"]
        if event_type == "card":
            return envelope["card_allowed"]
        return envelope["named_allowed"]

    def _prepare_event(self, run_id: str, event: Any) -> Dict[str, Any]:
        envelope = SCHEMA["event_envelope"]
        if not isinstance(event, dict):
            raise PairedRefusal("invalid_input", "an event must be a JSON object")
        event_type = event.get("event_type")
        if not isinstance(event_type, str) or not event_type:
            raise PairedRefusal("invalid_input", "event event_type is required")
        if event_type not in ("step", "card"):
            if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", event_type) or event_type in ("step", "card"):
                raise PairedRefusal("invalid_input", "event event_type is not a valid named event type")
        allowed = set(self._event_allowed_keys(event_type))
        unknown = sorted(set(event) - allowed)
        if unknown:
            raise PairedRefusal("invalid_input", "event field(s) outside the frozen event schema: " + ", ".join(unknown[:8]))
        prepared = dict(event)
        if prepared.get("schema_version") is None:
            prepared["schema_version"] = "1.0"
        elif prepared["schema_version"] not in envelope["schema_versions"]:
            raise PairedRefusal("unsupported_version", "event schema_version is not 1.0")
        p = self.pairing
        for key in ("client_id", "workspace_id", "location_id"):
            if key not in prepared:
                prepared[key] = getattr(p, key)
            elif prepared[key] != getattr(p, key):
                raise PairedRefusal("conflict", f"event {key} conflicts with the paired client selection")
        if "run_id" not in prepared:
            prepared["run_id"] = run_id
        elif prepared["run_id"] != run_id:
            raise PairedRefusal("conflict", "event run_id conflicts with the run being addressed")
        _require_id("run_id", run_id)
        _require_id("event_id", prepared.get("event_id"))
        if "occurred_at" not in prepared:
            prepared["occurred_at"] = _time_text(self._now())
        _require_time("occurred_at", prepared["occurred_at"])
        origin = _validate_origin(prepared.get("origin"), allow_missing=True)
        prepared["origin"] = origin if origin is not None else {"door": ORIGIN_DOOR}
        if event_type == "step":
            self._check_step_event(prepared)
        elif event_type == "card":
            self._check_card_event(prepared)
        else:
            self._check_named_event(prepared)
        return prepared

    def _check_step_event(self, event: Dict[str, Any]) -> None:
        envelope = SCHEMA["event_envelope"]
        for field_name in envelope["step_required"]:
            if field_name not in event:
                raise PairedRefusal("invalid_input", f"step event is missing {field_name}")
        if not isinstance(event["step"], str) or not STEP_RE.fullmatch(event["step"]):
            raise PairedRefusal("invalid_input", "step event step is not a valid step name")
        if event["state"] not in envelope["step_states"]:
            raise PairedRefusal("invalid_input", "step event state is not waiting, now, done or failed")
        _require_line("line", event["line"])
        has_command = "command_id" in event
        has_outcome = "command_outcome" in event
        if has_command != has_outcome:
            raise PairedRefusal("invalid_input", "a step event carries command_id and command_outcome together")
        if has_command:
            _require_id("command_id", event["command_id"])
            if event["command_outcome"] not in envelope["command_outcomes"]:
                raise PairedRefusal("invalid_input", "command_outcome must be done or refused")
        if "stage" in event and event["stage"] not in envelope["stages"]:
            raise PairedRefusal("invalid_input", "stage is not one of the five stages")
        if "stage_state" in event and event["stage_state"] not in envelope["stage_states"]:
            raise PairedRefusal("invalid_input", "stage_state is not one of the six stage states")
        if "approval_id" in event:
            _require_id("approval_id", event["approval_id"])
        if "result_ref" in event:
            _require_result_ref("result_ref", event["result_ref"])
        if "links" in event:
            links = event["links"]
            if not isinstance(links, dict) or set(links) - set(envelope["link_keys"]):
                raise PairedRefusal("invalid_input", "step event links may hold only ad_job_id and build_card_id")
            for key, value in links.items():
                _require_id(f"links.{key}", value)

    def _check_card_event(self, event: Dict[str, Any]) -> None:
        envelope = SCHEMA["event_envelope"]
        for field_name in envelope["card_required"]:
            if field_name not in event:
                raise PairedRefusal("invalid_input", f"card event is missing {field_name}")
        if event["card_kind"] not in envelope["card_kinds"]:
            raise PairedRefusal("invalid_input", "card_kind is not one of the frozen card kinds")
        if event["state"] not in envelope["card_states"]:
            raise PairedRefusal("invalid_input", "card state is not one of the frozen card states")
        _require_line("title", event["title"])
        record = event["record"]
        if not isinstance(record, dict) or set(record) - {"kind", "id", "revision"} or "kind" not in record or "id" not in record:
            raise PairedRefusal("invalid_input", "card record must be an object_ref with kind and id")
        if record["kind"] not in SCHEMA["object_kinds"]:
            raise PairedRefusal("invalid_input", "card record kind is not in the frozen list")
        _require_id("record.id", record["id"])
        if "revision" in record and (isinstance(record["revision"], bool) or not isinstance(record["revision"], int) or record["revision"] < 1):
            raise PairedRefusal("invalid_input", "card record revision must be 1 or more")
        if event["card_kind"] == "page":
            if "html_file" not in event:
                raise PairedRefusal("invalid_input", "a page card needs html_file")
            _require_workspace_path("html_file", event["html_file"])
            if "revision" not in record:
                raise PairedRefusal("invalid_input", "a page card record needs its revision")
        pictures = event["pictures"]
        if not isinstance(pictures, list):
            raise PairedRefusal("invalid_input", "card pictures must be a list")
        for picture in pictures:
            if not isinstance(picture, dict) or set(picture) != {"view", "file"} or picture.get("view") not in envelope["picture_views"]:
                raise PairedRefusal("invalid_input", "each card picture needs view and file")
            _require_workspace_path("picture.file", picture["file"])
        content = event["content"]
        if not isinstance(content, dict) or set(content) - {"text", "lines", "audiences", "choices"}:
            raise PairedRefusal("invalid_input", "card content holds only text, lines, audiences and choices")
        next_actions = event["next_actions"]
        if not isinstance(next_actions, list):
            raise PairedRefusal("invalid_input", "card next_actions must be a list")
        for item in next_actions:
            if not isinstance(item, dict) or set(item) != {"action", "label"}:
                raise PairedRefusal("invalid_input", "each next action needs action and label")
            if not isinstance(item["action"], str) or not ACTION_RE.fullmatch(item["action"]):
                raise PairedRefusal("invalid_input", "next action name is not valid")
            _require_line("next_actions.label", item["label"])

    def _check_named_event(self, event: Dict[str, Any]) -> None:
        envelope = SCHEMA["event_envelope"]
        if "body" not in event or not isinstance(event["body"], dict):
            raise PairedRefusal("invalid_input", "a named event needs a body object")
        body = event["body"]
        if event["event_type"] == "mode":
            if set(body) != {"working_mode"} or body.get("working_mode") not in envelope["working_modes"]:
                raise PairedRefusal("invalid_input", "a mode event body holds only working_mode")
        elif event["event_type"] == "run":
            if set(body) != {"campaign"} or not isinstance(body.get("campaign"), dict):
                raise PairedRefusal("invalid_input", "a run event body holds only the campaign")

    # ---- writes ----------------------------------------------------------------------------------
    def _write_result(self, *, operation: str, state: str, run_id: str, command_id: Optional[str] = None,
                      request_key: Optional[str] = None, action: Optional[str] = None,
                      failure_code: Optional[str] = None, retry: str = "never",
                      next_supported_action: Optional[str] = None, message: str = "",
                      evidence: Any = None, observed_state: Any = None, expiry: Any = None,
                      details: Optional[Dict[str, Any]] = None, recovery_action: Optional[str] = None) -> Dict[str, Any]:
        if state in ("refused", "failed", "unknown") and not recovery_action:
            recovery_action = {
                "unknown": "Read the run status before sending anything again; nothing was replayed and nothing was written locally.",
                "refused": "Read the refusal and the run status before trying a different request.",
                "failed": "Read the run status, then retry only the same request when the service is reachable.",
            }[state]
        return {
            "schema": "ufa.paired.result/1",
            "operation": operation,
            "state": state,
            "run_id": run_id,
            "command_id": command_id,
            "request_key": request_key,
            "action": action,
            "origin": {"door": ORIGIN_DOOR},
            "evidence": evidence,
            "observed_state": observed_state,
            "expiry": expiry,
            "next_supported_action": next_supported_action or ("status" if state in ("unknown", "running", "waiting_on_owner") else operation),
            "failure_code": failure_code,
            "retry": retry,
            "recovery_action": recovery_action,
            "message": message,
            "details": details or {},
            "writer": "paired-service-only",
            "local_fallback": False,
            "observed_at": _time_text(self._now()),
        }

    def _result_from_http_error(self, response: HttpResponse, body: Any, command: Dict[str, Any]) -> Dict[str, Any]:
        state = "failed" if response.status >= 500 else "refused"
        if isinstance(body, dict) and body.get("state") in SCHEMA["service_result_states"]:
            state = body["state"]
        code = _status_code(body)
        if code is None:
            if response.status in (401, 403):
                code = "not_authorized"
            elif response.status == 409:
                code = "conflict"
            elif response.status in (400, 404, 422):
                code = "invalid_input"
            elif response.status >= 500:
                code = "unavailable"
            else:
                code = "provider_refused"
        retry = body.get("retry") if isinstance(body, dict) and body.get("retry") in {
            "never", "same_request", "after_fresh_diff", "after_reconcile", "after_owner"} else None
        if retry is None:
            retry = {
                "not_authorized": "after_owner", "stale_revision": "after_fresh_diff", "conflict": "after_fresh_diff",
                "unavailable": "same_request", "unknown_outcome": "after_reconcile",
            }.get(code, "never")
        next_action = "status" if retry in ("after_reconcile", "after_fresh_diff") else "submit"
        message = _status_message(body, f"the paired service answered with status {response.status}")
        return self._write_result(
            operation="submit", state=state, run_id=command["run_id"], command_id=command["command_id"],
            request_key=command["request_key"], action=command["action"], failure_code=code, retry=retry,
            next_supported_action=next_action, message=message,
            recovery_action=(body.get("recovery_action") if isinstance(body, dict) and isinstance(body.get("recovery_action"), str) else None),
        )

    def _normalize_service_result(self, body: Any, command: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(body, dict) or body.get("state") not in SCHEMA["service_result_states"]:
            return self._write_result(
                operation="submit", state="failed", run_id=command["run_id"], command_id=command["command_id"],
                request_key=command["request_key"], action=command["action"], failure_code="provider_refused",
                retry="after_reconcile", next_supported_action="status",
                message="The paired service returned an unusable answer; read the run status before trying again.",
            )
        state = body["state"]
        for key in ("client_id", "workspace_id", "location_id"):
            if key in body and body[key] != getattr(self.pairing, key):
                return self._write_result(
                    operation="submit", state="failed", run_id=command["run_id"], command_id=command["command_id"],
                    request_key=command["request_key"], action=command["action"], failure_code="conflict",
                    retry="after_reconcile", next_supported_action="status",
                    message="The paired service answered for another client scope; nothing from that answer was used.",
                )
        for key in ("run_id", "command_id", "request_key"):
            if key in body and body[key] != command[key]:
                return self._write_result(
                    operation="submit", state="failed", run_id=command["run_id"], command_id=command["command_id"],
                    request_key=command["request_key"], action=command["action"], failure_code="conflict",
                    retry="after_reconcile", next_supported_action="status",
                    message="The paired service answered for another command; nothing from that answer was used.",
                )
        failure_code = body.get("failure_code") if state in ("refused", "failed", "unknown") else None
        if state in ("refused", "failed", "unknown") and not isinstance(failure_code, str):
            failure_code = {"refused": "invalid_input", "failed": "provider_refused", "unknown": "unknown_outcome"}[state]
        retry = body.get("retry") if body.get("retry") in {
            "never", "same_request", "after_fresh_diff", "after_reconcile", "after_owner"} else None
        if retry is None:
            retry = {
                "done": "never", "running": "after_reconcile", "waiting_on_owner": "after_owner",
                "refused": "never", "failed": "same_request", "cancelled": "never", "unknown": "after_reconcile",
            }[state]
        observed_at = body.get("observed_at")
        if not isinstance(observed_at, str) or not TIME_RE.fullmatch(observed_at):
            observed_at = _time_text(self._now())
        message = _status_message(body, "The paired service answered.")
        next_action = body.get("next_supported_action")
        if not isinstance(next_action, str) or not next_action:
            next_action = "status"
        result = {
            "schema": "ufa.paired.result/1",
            "operation": "submit",
            "state": state,
            "run_id": command["run_id"],
            "command_id": command["command_id"],
            "request_key": command["request_key"],
            "action": command["action"],
            "origin": command["origin"],
            "evidence": body.get("evidence"),
            "observed_state": body.get("observed_state", body.get("observed_version")),
            "expiry": body.get("expiry"),
            "next_supported_action": next_action,
            "failure_code": failure_code,
            "retry": retry,
            "recovery_action": (body.get("recovery_action") if isinstance(body.get("recovery_action"), str) else None),
            "message": message,
            "details": body.get("details") if isinstance(body.get("details"), dict) else {},
            "writer": "paired-service-only",
            "local_fallback": False,
            "observed_at": observed_at,
        }
        if state in ("refused", "failed", "unknown") and not result["recovery_action"]:
            result["recovery_action"] = {
                "unknown": "Read the run status before sending anything again; the action was not sent again.",
                "refused": "Read the refusal and the run status before trying a different request.",
                "failed": "Read the run status, then retry only the same request when the service is reachable.",
            }[state]
        return result

    def submit_command(self, command: Any) -> Dict[str, Any]:
        normalized = self._validate_command(command)
        self._require_operation("submit")
        request = HttpRequest(
            "POST",
            self._url("actions", normalized["run_id"]),
            _auth_headers(self.pairing.credential_ref, self._environ, with_body=True),
            json.dumps(normalized, sort_keys=True),
        )
        try:
            response = self._transport(request)
        except ServiceUnavailable:
            return self._write_result(
                operation="submit", state="failed", run_id=normalized["run_id"], command_id=normalized["command_id"],
                request_key=normalized["request_key"], action=normalized["action"], failure_code="unavailable",
                retry="same_request", next_supported_action="submit",
                message="Could not reach the paired service; the action was not sent. Nothing was written locally and there is no fallback writer.",
            )
        except ConnectionLost:
            return self._write_result(
                operation="submit", state="unknown", run_id=normalized["run_id"], command_id=normalized["command_id"],
                request_key=normalized["request_key"], action=normalized["action"], failure_code="unknown_outcome",
                retry="after_reconcile", next_supported_action="status",
                message="Connection was lost after the action was sent. Read the run status; the action was not sent again and nothing was written locally.",
            )
        _check_header_versions(response)
        body = _decode_json(response)
        if response.status != 200:
            result = self._result_from_http_error(response, body, normalized)
        else:
            result = self._normalize_service_result(body, normalized)
        if result["state"] in ("done", "running", "waiting_on_owner", "cancelled"):
            self._last_known[self._cache_key(normalized["run_id"])] = {
                "state": result["state"],
                "observed_at": result["observed_at"],
                "mode": None,
                "pending_actions": None,
                "events": None,
                "app": None,
                "open_path": None,
            }
        return result

    def submit_action(self, run_id: str, action: str, inputs: Any, *, request_key: str,
                      expected_revision: int, approval_refs: Sequence[str] = (),
                      source_channel: str = "command_line", command_id: Optional[str] = None,
                      target: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        _require_id("run_id", run_id)
        _require_id("request_key", request_key)
        if command_id is not None:
            _require_id("command_id", command_id)
        if not isinstance(inputs, dict):
            raise PairedRefusal("invalid_input", "inputs must be an object")
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
            raise PairedRefusal("invalid_input", "expected_revision must be an integer of 0 or more")
        if isinstance(approval_refs, (str, bytes)) or not isinstance(approval_refs, Sequence):
            raise PairedRefusal("invalid_input", "approval_refs must be a list of opaque ids")
        command = {
            "schema_version": "1.0",
            "client_id": self.pairing.client_id,
            "workspace_id": self.pairing.workspace_id,
            "location_id": self.pairing.location_id,
            "run_id": run_id,
            "command_id": command_id or self._derive_command_id(request_key),
            "request_key": request_key,
            "source_channel": source_channel,
            "principal": {"kind": "agent", "id": self.pairing.operator_id},
            "binding_id": self.pairing.binding_id,
            "action": action,
            "target": json.loads(json.dumps(target)) if target is not None else {"kind": "campaign", "id": run_id},
            "expected_revision": expected_revision,
            "inputs": json.loads(json.dumps(inputs)),
            "approval_refs": list(approval_refs),
            "origin": {"door": ORIGIN_DOOR},
        }
        return self.submit_command(command)

    def send_event(self, run_id: str, event: Any) -> Dict[str, Any]:
        prepared = self._prepare_event(run_id, event)
        self._require_operation("send_event")
        request = HttpRequest(
            "POST",
            self._url("events", run_id),
            _auth_headers(self.pairing.credential_ref, self._environ, with_body=True),
            json.dumps(prepared, sort_keys=True),
        )
        try:
            response = self._transport(request)
        except ServiceUnavailable:
            return {
                "schema": "ufa.paired.event_answer/1",
                "operation": "send_event",
                "state": "failed",
                "run_id": run_id,
                "event_id": prepared["event_id"],
                "event_type": prepared["event_type"],
                "origin": prepared["origin"],
                "queued": False,
                "failure_code": "unavailable",
                "retry": "same_request",
                "next_supported_action": "send_event",
                "message": "Could not reach the paired service; the event was not sent. Nothing was written locally.",
                "observed_at": _time_text(self._now()),
            }
        except ConnectionLost:
            return {
                "schema": "ufa.paired.event_answer/1",
                "operation": "send_event",
                "state": "unknown",
                "run_id": run_id,
                "event_id": prepared["event_id"],
                "event_type": prepared["event_type"],
                "origin": prepared["origin"],
                "queued": False,
                "failure_code": "unknown_outcome",
                "retry": "same_request",
                "next_supported_action": "status",
                "message": "Connection was lost after the event was sent. Read the run status; the same event id was not sent again.",
                "observed_at": _time_text(self._now()),
            }
        _check_header_versions(response)
        body = _decode_json(response)
        if response.status != 200:
            refusal = _refusal_from_response(response, body, "the paired service refused the event")
            return {
                "schema": "ufa.paired.event_answer/1",
                "operation": "send_event",
                "state": "failed" if response.status >= 500 else "refused",
                "run_id": run_id,
                "event_id": prepared["event_id"],
                "event_type": prepared["event_type"],
                "origin": prepared["origin"],
                "queued": False,
                "failure_code": refusal.code,
                "retry": "same_request",
                "next_supported_action": "status",
                "message": refusal.message,
                "observed_at": _time_text(self._now()),
            }
        if not isinstance(body, dict):
            raise PairedRefusal("provider_refused", "the paired service returned an unusable event answer")
        self._check_scope(body)
        state = body.get("state") if isinstance(body.get("state"), str) else "stored"
        queued = bool(body.get("queued")) or state == "queued_projection"
        message = _status_message(body, "Event stored by the paired service.")
        return {
            "schema": "ufa.paired.event_answer/1",
            "operation": "send_event",
            "state": state,
            "run_id": run_id,
            "event_id": prepared["event_id"],
            "event_type": prepared["event_type"],
            "origin": prepared["origin"],
            "queued": queued,
            "failure_code": None,
            "message": message,
            "observed_at": body.get("observed_at") if isinstance(body.get("observed_at"), str) else _time_text(self._now()),
        }


def _json_load_argument(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError as exc:
        raise PairedRefusal("invalid_input", "the JSON argument could not be read") from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="paired_adapter.py", description="Ultimate Funnel AI paired adapter (Skill 86, 999)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ops", help="print the shared operation list from command_schema.json")
    p = sub.add_parser("pair", help="pair with the campaign service at an explicit https address")
    p.add_argument("--address", required=True)
    p.add_argument("--client-id")
    p.add_argument("--workspace-id")
    p.add_argument("--location-id")
    p.add_argument("--binding-id")
    p.add_argument("--credential-ref", default=DEFAULT_CREDENTIAL_REF)
    p.add_argument("--config")
    p = sub.add_parser("capabilities", help="print the local capability report")
    p.add_argument("--config", required=True)
    p.add_argument("--refresh", action="store_true")
    for name in ("status", "reopen", "events", "reports"):
        p = sub.add_parser(name)
        p.add_argument("--config", required=True)
        p.add_argument("--run-id", required=True)
        if name == "events":
            p.add_argument("--after")
    p = sub.add_parser("submit", help="submit one scoped action with the original request key")
    p.add_argument("--config", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--action", required=True)
    p.add_argument("--request-key", required=True)
    p.add_argument("--expected-revision", required=True, type=int)
    p.add_argument("--inputs", default="{}")
    p.add_argument("--approval-ref", action="append", default=[])
    p.add_argument("--source-channel", default="command_line")
    p.add_argument("--target")
    p = sub.add_parser("send_event", help="send one event with origin door claude-nine")
    p.add_argument("--config", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--event", required=True)
    return parser


def main(argv: Optional[Sequence[str]] = None, *, transport: Optional[Callable[[HttpRequest], HttpResponse]] = None,
         environ: Optional[Mapping[str, str]] = None, now: Optional[Callable[[], datetime]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "ops":
            answer: Any = {
                "schema": "ufa.paired.operations/1",
                "protocol": PROTOCOL,
                "pinned_service_version": PINNED_SERVICE_VERSION,
                "origin_door": ORIGIN_DOOR,
                "operations": list(SCHEMA["operations"].keys()),
                "command_schema": SCHEMA["schema"],
            }
        elif args.command == "pair":
            adapter = PairedAdapter.pair(
                args.address, client_id=args.client_id, workspace_id=args.workspace_id,
                location_id=args.location_id, binding_id=args.binding_id,
                credential_ref=args.credential_ref, transport=transport, environ=environ, now=now,
            )
            if args.config:
                adapter.save_pairing(args.config)
            answer = adapter.report()
        else:
            adapter = PairedAdapter.load_pairing(args.config, transport=transport, environ=environ, now=now)
            if args.command == "capabilities":
                answer = adapter.report(refresh=args.refresh)
            elif args.command == "status":
                answer = adapter.status(args.run_id)
            elif args.command == "reopen":
                answer = adapter.reopen_run(args.run_id)
            elif args.command == "events":
                answer = adapter.read_events(args.run_id, after=args.after)
            elif args.command == "reports":
                answer = adapter.read_reports(args.run_id)
            elif args.command == "submit":
                target = _json_load_argument(args.target) if args.target else None
                answer = adapter.submit_action(
                    args.run_id, args.action, _json_load_argument(args.inputs),
                    request_key=args.request_key, expected_revision=args.expected_revision,
                    approval_refs=args.approval_ref, source_channel=args.source_channel, target=target,
                )
            elif args.command == "send_event":
                answer = adapter.send_event(args.run_id, _json_load_argument(args.event))
            else:
                raise PairedRefusal("invalid_input", "unknown command")
    except PairedRefusal as exc:
        answer = {"state": "refused", "failure_code": exc.code, "message": exc.message}
        print(json.dumps(answer, indent=2, sort_keys=True))
        return 1
    print(json.dumps(answer, indent=2, sort_keys=True))
    if isinstance(answer, dict) and answer.get("state") in ("refused", "failed", "unknown"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
