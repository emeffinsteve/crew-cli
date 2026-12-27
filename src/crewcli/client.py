"""HTTP + GraphQL client for the Crew individual API.

* The transport is a swappable object (``TRANSPORT``) so tests can mock HTTP.
* The rotated ``Authorization`` response header is persisted after EVERY
  response (success or error) before anything else happens with the body.
* HTTP 401 marks the stored session unusable and raises a clear re-login error.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import uuid
import urllib.request
from dataclasses import dataclass, field

from . import __version__, store

BASE = "https://api.trycrew.com/willow"
GRAPHQL_URL = BASE + "/graphql"
AUTH_URL = BASE + "/auth"
USER_AGENT = f"crew-cli/{__version__} (unofficial)"
TIMEOUT = 30.0

EXIT_GENERIC = 1
EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_REFUSED = 4


class CrewError(Exception):
    def __init__(self, message: str, *, code: str = "error", hint: str = "",
                 exit_code: int = EXIT_GENERIC, details=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.hint = hint
        self.exit_code = exit_code
        self.details = details


class AuthRequired(CrewError):
    def __init__(self, message: str, hint: str = ""):
        super().__init__(
            message, code="auth_required", exit_code=EXIT_AUTH,
            hint=hint or "not logged in: run crew login")


@dataclass
class Response:
    status: int
    headers: dict = field(default_factory=dict)  # lower-cased keys
    text: str = ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # never forward credentials on a redirect
        return None


class HttpTransport:
    def __init__(self):
        self._open = urllib.request.build_opener(_NoRedirect()).open

    def post(self, url: str, headers: dict, body: bytes, timeout: float = TIMEOUT) -> Response:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with self._open(req, timeout=timeout) as r:
                return Response(r.status, {k.lower(): v for k, v in r.headers.items()},
                                r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            try:
                text = e.read().decode("utf-8", "replace")
            except Exception:
                text = ""
            hdrs = {k.lower(): v for k, v in (e.headers.items() if e.headers else [])}
            e.close()
            return Response(e.code, hdrs, text)


TRANSPORT = HttpTransport()
VERBOSE = False


def _log(msg: str) -> None:
    if VERBOSE:
        print(f"[crew] {msg}", file=sys.stderr)


def strip_bearer(value: str) -> str:
    v = (value or "").strip()
    if v.lower().startswith("authorization:"):
        v = v.split(":", 1)[1].strip()
    if v.lower().startswith("bearer "):
        v = v[7:].strip()
    return v


class Client:
    # ---- internals -------------------------------------------------------
    def _headers(self, token: str | None) -> dict:
        h = {"Content-Type": "application/json", "Accept": "*/*", "User-Agent": USER_AGENT}
        if token:
            h["Authorization"] = "Bearer " + token
        return h

    def _post(self, url: str, headers: dict, body: bytes, *, what: str) -> Response:
        _log(f"POST {url} ({what})")
        try:
            resp = TRANSPORT.post(url, headers, body, TIMEOUT)
        except CrewError:
            raise
        except Exception as e:  # network / timeout: outcome of a write is UNKNOWN
            raise CrewError(
                f"Network error talking to Crew ({what}): {type(e).__name__}: {e}",
                code="network_error",
                hint="If this was a write (transfer/assign/receipt upload), do NOT blindly retry: check "
                     "the current state first (for a receipt: crew transactions show <txn-id>).") from None
        _log(f"-> HTTP {resp.status}")
        self._persist_rotation(resp, had_token="Authorization" in headers)
        if resp.status == 401:
            store.update_session(usable=False)
            raise AuthRequired(
                "Crew rejected the session token (HTTP 401): you need to re-login.")
        return resp

    def _send(self, url: str, payload: dict, token: str | None, *, what: str) -> Response:
        body = json.dumps(payload).encode()
        return self._post(url, self._headers(token), body, what=what)

    @staticmethod
    def _persist_rotation(resp: Response, had_token: bool) -> None:
        """Save the rotated Authorization header immediately (after every response)."""
        if resp.status == 401:
            return
        new = strip_bearer(resp.headers.get("authorization", ""))
        if not new:
            return
        s = store.load_session()
        if not had_token:
            # login step 2: caller sets the real flags right after; never inherit an old
            # session's complete/usable flags for a brand new token
            store.save_session(new, complete=False, stage="sms-token")
        elif s and s.get("token") != new:
            store.update_session(token=new)

    # ---- auth REST -------------------------------------------------------
    def auth_post(self, step: str, body: dict, *, use_token: bool) -> tuple[dict, Response]:
        token = None
        if use_token:
            s = store.load_session()
            token = s.get("token") if s else None
            if not token:
                raise AuthRequired("No partial login token on disk for this step.",
                                   hint="crew auth sms-send --phone +15551234567")
        resp = self._send(f"{AUTH_URL}/{step}", body, token, what=f"auth/{step}")
        if resp.status >= 300:
            raise CrewError(
                f"Crew auth step '{step}' failed: HTTP {resp.status} {resp.text[:200]!r}",
                code="auth_step_failed",
                hint="Codes expire; start over with: crew auth sms-send --phone +15551234567")
        try:
            data = json.loads(resp.text) if resp.text.strip() else {}
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}, resp

    # ---- GraphQL ---------------------------------------------------------
    def _session_token(self) -> str:
        s = store.load_session()
        if not s or not s.get("token"):
            raise AuthRequired("not logged in: run crew login")
        if not s.get("complete"):
            raise AuthRequired(
                f"Login is incomplete (stage: {s.get('stage') or 'unknown'}).",
                hint="crew auth status   # shows the next step to run")
        if not s.get("usable", True):
            raise AuthRequired("The stored Crew session was rejected earlier (401): you need to re-login.")
        return s["token"]

    def graphql(self, query: str, variables: dict | None = None, *,
                operation: str | None = None, partial: bool = False):
        """Run a GraphQL operation. Returns data, or (data, errors) when partial=True."""
        token = self._session_token()
        payload = {"query": query, "variables": variables or {}}
        if operation:
            payload["operationName"] = operation
        resp = self._send(GRAPHQL_URL, payload, token, what=operation or "graphql")
        return self._parse_graphql(resp, operation=operation, partial=partial)

    def graphql_upload(self, query: str, variables: dict, *, file_path: str,
                       filename: str, content_type: str, data: bytes,
                       operation: str | None = None):
        """Run a GraphQL mutation that carries one file.

        PROVENANCE: reverse-engineered from the app.trycrew.com web bundle (undocumented).
        The web app uses its own multipart link, not the GraphQL multipart request spec:
        when any variable is a file, it POSTs multipart/form-data with
          query      = the printed operation
          variables  = the variables JSON, with each file replaced by its dotted path
          <path>     = the file part, named by that dotted path (e.g. "input.receiptImage")
        ``file_path`` is that dotted path.
        """
        token = self._session_token()
        variables = json.loads(json.dumps(variables))
        target = variables
        parts = file_path.split(".")
        for key in parts[:-1]:
            target = target[key]
        target[parts[-1]] = file_path
        boundary = "----crewcli" + uuid.uuid4().hex
        safe_name = "".join(ch if ch.isprintable() and ch not in '"\\' else "_" for ch in filename) or "receipt"
        chunks: list[bytes] = []

        def field(name: str, value: str) -> None:
            chunks.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
                + value.encode() + b"\r\n")

        field("query", query)
        field("variables", json.dumps(variables))
        if operation:
            field("operationName", operation)
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{file_path}"; filename="{safe_name}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n".encode() + data + b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode())
        headers = self._headers(token)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        resp = self._post(GRAPHQL_URL, headers, b"".join(chunks), what=operation or "graphql upload")
        return self._parse_graphql(resp, operation=operation, partial=False)

    def _parse_graphql(self, resp: Response, *, operation: str | None, partial: bool):
        try:
            doc = json.loads(resp.text)
        except ValueError:
            raise CrewError(
                f"Crew returned a non-JSON response (HTTP {resp.status}): {resp.text[:200]!r}",
                code="bad_response",
                hint="Server-side 500s happen on malformed pagination args; re-run with --verbose.") from None
        if resp.status >= 300 and not isinstance(doc, dict):
            raise CrewError(f"Crew HTTP {resp.status}", code="http_error")
        errors = doc.get("errors") if isinstance(doc, dict) else None
        data = doc.get("data") if isinstance(doc, dict) else None
        if isinstance(errors, dict):  # non-GraphQL error body: {"errors":{"detail":"..."}}
            errors = [{"message": json.dumps(errors)}]
        if errors and (data is None or not partial):
            msgs = "; ".join(str(e.get("message")) for e in errors[:5])
            raise CrewError(
                f"GraphQL error in {operation or 'operation'}: {msgs}",
                code="graphql_error", details=errors,
                hint="See docs/api-operations.md for which calls were checked live, "
                     "and re-run with --verbose.")
        if partial:
            return data or {}, errors or []
        return data or {}



def run_sections(client: Client, sections: list[tuple[str, str, dict]]):
    """Run independent read queries; one bad field cannot sink the others.

    sections: [(name, query, variables)]. Returns (results, errors) where errors maps
    section name -> message. Auth errors still propagate.
    """
    results, errors = {}, {}
    for name, query, variables in sections:
        try:
            results[name] = client.graphql(query, variables, operation=_opname(query))
        except AuthRequired:
            raise
        except CrewError as e:
            errors[name] = e.message
    return results, errors


def _opname(query: str) -> str | None:
    parts = query.split()
    for i, w in enumerate(parts):
        if w in ("query", "mutation") and i + 1 < len(parts):
            return parts[i + 1].split("(")[0].split("{")[0] or None
    return None
