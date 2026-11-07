"""Sign in with ChatGPT for one benchmark run (ChatGPT plan usage, open-source flow).

Protocol checked 2026-11-07 against
https://developers.openai.com/siwc/token-sharing-open-source (sign-in,
accounts and sessions, token reference, errors and recovery).

Credential lifetime
-------------------
Access, refresh and ID tokens exist only in this process's memory. They are
never written to disk, never placed in a URL, and are registered with
``harness/redact.py`` the moment they arrive, so no artifact can contain
them. ``ChatGPTSession.close()`` (always reached through ``with`` or
``try/finally`` at the end of a bench, including on errors and Ctrl+C)
revokes the refresh token at OpenAI and drops every token. If the process is
killed outright, the tokens vanish with it; the refresh token then stays
valid remotely until it expires (30 days) or the user disconnects the app in
ChatGPT Settings.

Only the non-secret registration is saved, so later sign-ins reuse the same
OAuth client instead of registering a new one: the issued ``client_id``, this
host's opaque ``ext_agent_host_id`` and the account's ``sub``. It lives in the
user config directory (never in the repository or ``runs/``).
"""
import base64
import hashlib
import hmac
import http.server
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from datetime import datetime
from pathlib import Path

from harness import redact

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = ISSUER + "/api/accounts/authorize"
TOKEN_URL = ISSUER + "/api/accounts/oauth/token"
REVOKE_URL = ISSUER + "/api/accounts/oauth/revoke"
JWKS_URL = ISSUER + "/.well-known/jwks.json"
RESOURCE = "https://api.openai.com/v1"
DYNAMIC_CLIENT = "dynamic_agent_client"
AGENT_NAME = "OpenAgentBench"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = "openid profile email offline_access resource.invoke " + PLAN_SCOPE
CALLBACK_PATH = "/auth/callback"
DEFAULT_PORT = 1455
LOGIN_TIMEOUT_S = 300
REFRESH_MARGIN_S = 300
HTTP_TIMEOUT_S = 30
MAX_BODY = 1024 * 1024
USER_AGENT = "OpenAgentBench"
REGISTRATION_SCHEMA = "1"
REGISTRATION_FILE = "chatgpt-registration.json"
# Refresh failures that mean the token set is dead and the user must sign in again.
UNUSABLE_REFRESH = frozenset({"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
                              "refresh_token_invalidated", "refresh_token_reused"})
_CODE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
# DER DigestInfo prefix for SHA-256 (RFC 8017, section 9.2).
_SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


class AuthError(RuntimeError):
    """Sign-in, token or revocation failure. Messages never contain token values."""
    def __init__(self, message, transient=False):
        super().__init__(message)
        self.transient = transient


def safe_code(value):
    """A machine-readable error code, or None; never free-form provider text."""
    return value if isinstance(value, str) and _CODE.match(value) else None


def error_code(body):
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    if isinstance(error, dict):
        return safe_code(error.get("code")) or safe_code(error.get("type"))
    return safe_code(error) or safe_code(body.get("code"))


# --------------------------------------------------------------------------- #
# Non-secret registration (client_id, host id, account subject)
# --------------------------------------------------------------------------- #

def config_dir():
    override = os.environ.get("OPENAGENTBENCH_CONFIG_DIR")
    if override:
        return Path(override)
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "OpenAgentBench"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "openagentbench"


def registration_path():
    return config_dir() / REGISTRATION_FILE


def load_registration(path):
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise AuthError(f"ChatGPT registration {path} is unreadable; delete it to register again") from None
    host = data.get("ext_agent_host_id") if isinstance(data, dict) else None
    if (not isinstance(data, dict) or data.get("schema_version") != REGISTRATION_SCHEMA
            or data.get("issuer") != ISSUER or not isinstance(host, str) or not host.startswith("urn:uuid:")
            or not all(data.get(k) is None or isinstance(data.get(k), str) for k in ("client_id", "subject"))
            or set(data) - {"schema_version", "issuer", "ext_agent_host_id", "client_id", "subject"}):
        raise AuthError(f"ChatGPT registration {path} is invalid; delete it to register again")
    return data


def save_registration(path, registration):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(path.parent, 0o700)
    body = json.dumps(registration, indent=2, sort_keys=True) + "\n"
    fd, temp = tempfile.mkstemp(prefix=".chatgpt-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(body)
        if os.name != "nt":
            os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def new_registration():
    # Chosen and saved before the first sign-in, then reused for this host.
    return {"schema_version": REGISTRATION_SCHEMA, "issuer": ISSUER,
            "ext_agent_host_id": "urn:uuid:" + str(uuid.uuid4()), "client_id": None, "subject": None}


# --------------------------------------------------------------------------- #
# HTTP helpers (stdlib only; bodies bounded; tokens never in URLs)
# --------------------------------------------------------------------------- #

def _json_or_none(raw):
    try:
        value = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _request(url, data=None, headers=None, timeout=HTTP_TIMEOUT_S):
    """(status, JSON object or None). Network failures raise AuthError(transient=True)."""
    request = urllib.request.Request(url, data=data, headers={
        "Accept": "application/json", "User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, _json_or_none(response.read(MAX_BODY))
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(MAX_BODY)
        except OSError:
            raw = b""
        return exc.code, _json_or_none(raw)
    except OSError as exc:
        raise AuthError(f"network failure contacting {urllib.parse.urlsplit(url).hostname} "
                        f"({type(exc).__name__})", transient=True) from None


def _post_form(url, fields, timeout=HTTP_TIMEOUT_S):
    data = urllib.parse.urlencode(fields).encode("ascii")
    return _request(url, data, {"Content-Type": "application/x-www-form-urlencoded"}, timeout)


def _register_tokens(body):
    redact.register(*(body.get(k) for k in ("access_token", "refresh_token", "id_token")))


# --------------------------------------------------------------------------- #
# ID token validation (RS256 against OpenAI's published JWKS)
# --------------------------------------------------------------------------- #

def _b64url_decode(text):
    if not isinstance(text, str):
        raise AuthError("ID token is malformed")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError):
        raise AuthError("ID token is malformed") from None


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def verify_rs256(message, signature, n_b64, e_b64):
    """RSASSA-PKCS1-v1_5 with SHA-256 (RFC 8017 8.2.2), keys of at least 2048 bits."""
    n = int.from_bytes(_b64url_decode(n_b64), "big")
    e = int.from_bytes(_b64url_decode(e_b64), "big")
    k = (n.bit_length() + 7) // 8
    if k < 256 or e < 3 or len(signature) != k:
        raise AuthError("ID token signature is invalid")
    s = int.from_bytes(signature, "big")
    if s >= n:
        raise AuthError("ID token signature is invalid")
    encoded = pow(s, e, n).to_bytes(k, "big")
    digest_info = _SHA256_DIGEST_INFO + hashlib.sha256(message).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(digest_info) - 3) + b"\x00" + digest_info
    if not hmac.compare_digest(encoded, expected):
        raise AuthError("ID token signature is invalid")


def fetch_jwks():
    status, body = _request(JWKS_URL)
    keys = body.get("keys") if status == 200 and body else None
    if not isinstance(keys, list):
        raise AuthError(f"could not load OpenAI signing keys (HTTP {status})", transient=True)
    return keys


def validate_id_token(id_token, client_id, nonce, jwks, now=None):
    """Return the verified claims or raise AuthError."""
    now = time.time() if now is None else now
    parts = id_token.split(".") if isinstance(id_token, str) else []
    if len(parts) != 3:
        raise AuthError("ID token is malformed")
    try:
        header = json.loads(_b64url_decode(parts[0]))
        claims = json.loads(_b64url_decode(parts[1]))
    except (ValueError, UnicodeDecodeError):
        raise AuthError("ID token is malformed") from None
    if not isinstance(header, dict) or not isinstance(claims, dict) or header.get("alg") != "RS256":
        raise AuthError("ID token must be signed with RS256")
    candidates = [k for k in jwks if isinstance(k, dict) and k.get("kty") == "RSA"
                  and k.get("use", "sig") == "sig" and k.get("alg", "RS256") == "RS256"]
    kid = header.get("kid")
    if kid is not None:
        candidates = [k for k in candidates if k.get("kid") == kid]
    if len(candidates) != 1:
        raise AuthError("ID token signing key is not in OpenAI's published keys")
    verify_rs256((parts[0] + "." + parts[1]).encode("ascii"), _b64url_decode(parts[2]),
                 candidates[0].get("n"), candidates[0].get("e"))
    if claims.get("iss") != ISSUER:
        raise AuthError("ID token issuer is not OpenAI")
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    if client_id not in audiences or (len(audiences) > 1 and claims.get("azp") != client_id):
        raise AuthError("ID token was issued to a different client")
    exp = claims.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or exp <= now - 60:
        raise AuthError("ID token has expired")
    if not isinstance(claims.get("nonce"), str) or not hmac.compare_digest(claims["nonce"], nonce):
        raise AuthError("ID token nonce does not match this sign-in")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise AuthError("ID token has no subject")
    return claims


# --------------------------------------------------------------------------- #
# Loopback callback
# --------------------------------------------------------------------------- #

_DONE_PAGE = (b"<!doctype html><meta charset=utf-8><title>OpenAgentBench</title>"
              b"<p>Sign-in finished. You can close this tab and return to the terminal.</p>")


class _Callback(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (http.server naming)
        parts = urllib.parse.urlsplit(self.path)
        if parts.path != CALLBACK_PATH:
            self.send_error(404)
            return
        self.server.result = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(_DONE_PAGE)))
        self.end_headers()
        self.wfile.write(_DONE_PAGE)

    def log_message(self, *args):
        # The default handler logs the request line, which carries the code.
        pass


def _listen(port):
    for candidate in (port, 0):
        try:
            server = http.server.HTTPServer(("127.0.0.1", candidate), _Callback)
        except OSError:
            continue
        server.result = None
        server.timeout = 1
        return server
    raise AuthError("could not open a loopback port for the sign-in callback")


# --------------------------------------------------------------------------- #
# Session
# --------------------------------------------------------------------------- #

def _expiry(body, now):
    expires_in = body.get("expires_in")
    if isinstance(expires_in, bool) or not isinstance(expires_in, (int, float)) or expires_in <= 0:
        expires_in = 3600  # documented access-token lifetime
    earliest = body.get("earliest_refresh_at")
    if isinstance(earliest, str):
        try:
            earliest = datetime.fromisoformat(earliest.replace("Z", "+00:00")).timestamp()
        except ValueError:
            earliest = None
    if isinstance(earliest, bool) or not isinstance(earliest, (int, float)):
        earliest = None
    return now + expires_in, earliest


class ChatGPTSession:
    """One signed-in ChatGPT account for the duration of a bench.

    Use as a context manager; ``close()`` revokes and forgets the tokens.
    """

    def __init__(self, path=None, open_browser=None, port=DEFAULT_PORT, out=None,
                 login_timeout=LOGIN_TIMEOUT_S):
        self.path = Path(path) if path is not None else registration_path()
        self.open_browser = open_browser if open_browser is not None else webbrowser.open
        self.port = port
        self.out = out if out is not None else sys.stderr
        self.login_timeout = login_timeout
        self.client_id = None
        self._access = None
        self._refresh = None
        self._expires_at = 0.0
        self._earliest_refresh = None
        self._lock = threading.Lock()
        self.revocation = None

    def __enter__(self):
        return self.sign_in()

    def __exit__(self, *exc):
        self.close()
        return False

    def _say(self, text):
        print(text, file=self.out, flush=True)

    @property
    def signed_in(self):
        return self._access is not None

    def sign_in(self):
        registration = load_registration(self.path)
        if registration is None:
            registration = new_registration()
            save_registration(self.path, registration)
        try:
            self._authorize(registration)
        except BaseException:
            self.close(quiet=True)
            raise
        return self

    def _authorize(self, registration):
        registering = registration["client_id"] is None
        client_id = DYNAMIC_CLIENT if registering else registration["client_id"]
        state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        redact.register(verifier)
        challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
        server = _listen(self.port)
        try:
            redirect = f"http://127.0.0.1:{server.server_address[1]}{CALLBACK_PATH}"
            params = {"client_id": client_id, "ext_agent_host_id": registration["ext_agent_host_id"],
                      "response_type": "code", "redirect_uri": redirect, "scope": SCOPES,
                      "resource": RESOURCE, "state": state, "nonce": nonce,
                      "code_challenge_method": "S256", "code_challenge": challenge}
            if registering:
                params["agent_name_hint"] = AGENT_NAME
            url = AUTHORIZE_URL + "?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
            self._say("Continue with ChatGPT: approve OpenAgentBench in your browser to use your ChatGPT plan "
                      "for this bench. If no browser opened, visit:\n  " + url)
            try:
                self.open_browser(url)
            except Exception:
                pass
            deadline = time.monotonic() + self.login_timeout
            while server.result is None:
                if time.monotonic() > deadline:
                    raise AuthError("timed out waiting for the ChatGPT sign-in")
                server.handle_request()
            result = server.result
        finally:
            server.server_close()
        if not hmac.compare_digest(result.get("state", ""), state):
            raise AuthError("sign-in callback state does not match; refusing it")
        if "error" in result:
            code = safe_code(result["error"]) or "error"
            if code == "access_denied":
                raise AuthError("ChatGPT plan usage was declined in the browser")
            raise AuthError(f"ChatGPT sign-in failed ({code})")
        code = result.get("code")
        if not isinstance(code, str) or not code:
            raise AuthError("sign-in callback has no authorization code")
        redact.register(code)
        returned = result.get("client_id")
        if registering:
            if not isinstance(returned, str) or not returned or returned == DYNAMIC_CLIENT:
                raise AuthError("registration did not return an issued client_id; sign in again")
            client_id = returned
        elif returned is not None and returned != client_id:
            raise AuthError("sign-in returned a different client than the registered one; refusing it")
        status, body = _post_form(TOKEN_URL, {"grant_type": "authorization_code", "client_id": client_id,
                                              "code": code, "code_verifier": verifier,
                                              "redirect_uri": redirect, "resource": RESOURCE})
        if body:
            _register_tokens(body)
        if status != 200 or not body or not isinstance(body.get("access_token"), str):
            raise AuthError(f"code exchange failed (HTTP {status}, {error_code(body) or 'no code'})")
        self.client_id = client_id
        self._store(body, require_refresh=True)
        claims = validate_id_token(body.get("id_token"), client_id, nonce, fetch_jwks())
        scopes = body.get("scope").split() if isinstance(body.get("scope"), str) else []
        if PLAN_SCOPE not in scopes:
            raise AuthError("ChatGPT plan usage was not granted (scope chatgpt.tokens.use.direct missing); "
                            "approve plan usage when signing in")
        if registration["subject"] is not None and claims["sub"] != registration["subject"]:
            raise AuthError(f"signed in to a different ChatGPT account than the one registered in {self.path}; "
                            "delete that file to register another account")
        registration.update(client_id=client_id, subject=claims["sub"])
        save_registration(self.path, registration)
        self._say("ChatGPT sign-in complete. Tokens are held in memory and revoked when the bench ends.")

    def _store(self, body, require_refresh=False):
        refresh = body.get("refresh_token")
        if require_refresh and not isinstance(refresh, str):
            raise AuthError("token response has no refresh token (offline_access not granted)")
        expires_at, earliest = _expiry(body, time.time())
        # Access token, refresh token and expiry are replaced together.
        self._access = body["access_token"]
        if isinstance(refresh, str):
            self._refresh = refresh
        self._expires_at, self._earliest_refresh = expires_at, earliest

    def access_token(self):
        """A valid access token, refreshed near expiry. Raises AuthError."""
        with self._lock:
            if self._access is None:
                raise AuthError("ChatGPT session is closed or was never signed in")
            now = time.time()
            due = now >= self._expires_at - REFRESH_MARGIN_S
            if due and self._earliest_refresh is not None and now < self._earliest_refresh \
                    and now < self._expires_at:
                due = False
            if due:
                try:
                    self._refresh_tokens()
                except AuthError as exc:
                    # A temporary failure keeps a still-valid token in use.
                    if not exc.transient or time.time() >= self._expires_at - 30:
                        raise
            return self._access

    def _refresh_tokens(self):
        if self._refresh is None:
            raise AuthError("ChatGPT session has no refresh token; sign in again")
        status, body = _post_form(TOKEN_URL, {"grant_type": "refresh_token", "client_id": self.client_id,
                                              "refresh_token": self._refresh, "resource": RESOURCE})
        if body:
            _register_tokens(body)
        if status == 200 and body and isinstance(body.get("access_token"), str):
            self._store(body)
            return
        code = error_code(body)
        if code in UNUSABLE_REFRESH or status in (400, 401):
            self._access = self._refresh = None
            raise AuthError(f"ChatGPT session expired or was disconnected ({code or status}); sign in again")
        raise AuthError(f"ChatGPT token refresh failed (HTTP {status}, {code or 'no code'})",
                        transient=status >= 500 or status == 429)

    def models(self):
        """[{slug, display_name}] the signed-in account may use, in server order."""
        status, body = _request(RESOURCE + "/models", headers={"Authorization": "Bearer " + self.access_token()})
        rows = body.get("models") if status == 200 and body else None
        if not isinstance(rows, list):
            raise AuthError(f"model list failed (HTTP {status}, {error_code(body) or 'no code'})")
        return [{"slug": m["slug"], "display_name": m.get("display_name")} for m in rows
                if isinstance(m, dict) and isinstance(m.get("slug"), str) and m.get("visibility", "list") == "list"]

    def close(self, quiet=False, attempts=3):
        """Revoke the refresh token, then forget every token. Safe to call twice."""
        refresh, client_id = self._refresh, self.client_id
        with self._lock:
            self._access = self._refresh = None
            self._expires_at, self._earliest_refresh = 0.0, None
        if refresh is None or client_id is None:
            return self.revocation
        outcome = "not confirmed"
        for attempt in range(attempts):
            try:
                status, _ = _post_form(REVOKE_URL, {"token": refresh, "token_type_hint": "refresh_token",
                                                    "client_id": client_id})
            except AuthError:
                status = None
            if status == 200:
                outcome = "revoked"
                break
            if status is not None and status < 500 and status != 429:
                outcome = f"not confirmed (HTTP {status})"
                break
            if attempt + 1 < attempts:
                time.sleep(2 ** attempt)
        self.revocation = outcome
        if not quiet:
            if outcome == "revoked":
                self._say("ChatGPT session ended: refresh token revoked at OpenAI; no tokens were written to disk.")
            else:
                self._say(f"ChatGPT session ended: remote revocation {outcome}. Local tokens were discarded and "
                          "never written to disk; to be certain, disconnect OpenAgentBench in "
                          "ChatGPT Settings.")
        return outcome
