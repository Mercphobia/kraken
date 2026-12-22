"""OAuth device-code login (RFC 8628) for the providers that sign in that way.

Three providers, each with its own dialect on top of the same device flow:

- `nous` -- Nous Portal: form-encoded device request with a scope, form poll,
  refresh with `x-nous-refresh-token`. Inference on the OpenAI wire.
- `muse` -- Meta Muse Code: form device request to auth.meta.com (client
  1031625952748946), form poll. The account token the poll returns is not an
  inference key: it is spent once on POST api.meta.ai/muse-code/key
  (x-api-version: 1.0.0) to mint `{api_key}` valid 24h, stored as the access
  token; the account token is kept as the refresh material and the refresh
  is a re-mint.
- `kiro` -- AWS Kiro: JSON device request to the Kiro auth service with
  `{clientId: "Kiro-CLI", loginProvider}` (Google or Github), JSON poll whose
  progress arrives in `status` (authorization_pending until authorized), and
  refresh by POSTing `{refreshToken}` to /refreshToken. The profileArn from
  the login is kept because the runtime calls need it.

Tokens live in `<home>/auth/<name>.json` (mode 0600). Every network call goes
through an injectable `post(url, data, headers, as_json=...)` so the flows
are tested against a local HTTP server and nothing here reaches the network
during a test run.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from kraken import net

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
REFRESH_SKEW_S = 60

OAUTH_PROVIDERS: dict[str, dict[str, str]] = {
    "nous": {
        "style": "form",
        "portal": "https://portal.nousresearch.com",
        "client_id": "hermes-cli",
        "scope": "inference:invoke",
        "device_path": "/api/oauth/device/code",
        "token_path": "/api/oauth/token",
        "refresh_header": "x-nous-refresh-token",
    },
    "muse": {
        "style": "meta",
        "device_url": "https://auth.meta.com/oidc/device/authorization/",
        "token_url": "https://auth.meta.com/oidc/device/token/",
        "client_id": "1031625952748946",
        "mint_url": "https://api.meta.ai/muse-code/key",
        "api_version": "1.0.0",
        "key_lifetime_s": "86400",
    },
    "kiro": {
        "style": "kiro",
        "device_url": "https://prod.us-east-1.auth.desktop.kiro.dev/oauth/device/authorization",
        "poll_url": "https://prod.us-east-1.auth.desktop.kiro.dev/oauth/device/poll",
        "refresh_url": "https://prod.us-east-1.auth.desktop.kiro.dev/refreshToken",
        "client_id": "Kiro-CLI",
        "login_provider": "Google",
    },
}


class OAuthError(RuntimeError):
    pass


def _as_int(value: object, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return default


def spec(name: str) -> dict[str, str]:
    if name not in OAUTH_PROVIDERS:
        known = ", ".join(sorted(OAUTH_PROVIDERS))
        raise OAuthError(f"oauth: {name!r} has no oauth provider (known: {known})")
    return OAUTH_PROVIDERS[name]


def token_file(home: Path, name: str) -> Path:
    return Path(home) / "auth" / f"{name}.json"


def _post(
    url: str,
    data: dict[str, str],
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    *,
    as_json: bool = False,
) -> tuple[int, dict[str, object]]:
    if as_json:
        body = json.dumps(data).encode("utf-8")
        content_type = "application/json"
    else:
        body = urllib.parse.urlencode(data).encode("utf-8")
        content_type = "application/x-www-form-urlencoded"
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": content_type, "Accept": "application/json", **(headers or {})},
        method="POST",
    )
    try:
        with net.open_url(request, timeout) as response:
            status = int(response.status)
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        status = int(error.code)
        raw = error.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError, TimeoutError) as error:
        raise OAuthError(f"oauth: transport: {error}") from error
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return status, {"raw": raw}
    if not isinstance(payload, dict):
        return status, {"raw": raw}
    return status, payload


def request_device(
    name: str, post=_post, *, options: dict[str, str] | None = None
) -> dict[str, object]:
    """Ask the provider for a device code and return one normalised shape."""
    entry = spec(name)
    options = options or {}
    style = entry["style"]
    if style == "form":
        status, payload = post(
            entry["portal"] + entry["device_path"],
            {"client_id": entry["client_id"], "scope": entry["scope"]},
            None,
        )
    elif style == "meta":
        status, payload = post(entry["device_url"], {"client_id": entry["client_id"]}, None)
    else:
        login_provider = options.get("login_provider") or entry["login_provider"]
        status, payload = post(
            entry["device_url"],
            {"clientId": entry["client_id"], "loginProvider": login_provider},
            None,
            as_json=True,
        )
    if status != 200:
        raise OAuthError(f"oauth: device code request failed (HTTP {status}): {payload}")
    if style == "kiro":
        device_code = payload.get("deviceCode")
        user_code = payload.get("userCode")
        uri = payload.get("verificationUriComplete") or payload.get("verificationUri")
        interval = max(1, _as_int(payload.get("intervalInMilliseconds"), 5000) // 1000)
        expires_in = max(1, _as_int(payload.get("expiresInMilliseconds"), 600_000) // 1000)
    else:
        device_code = payload.get("device_code")
        user_code = payload.get("user_code")
        uri = payload.get("verification_uri_complete") or payload.get("verification_uri")
        interval = max(1, _as_int(payload.get("interval"), 5))
        expires_in = max(1, _as_int(payload.get("expires_in"), 600))
    if not device_code or not user_code:
        raise OAuthError(f"oauth: device code response is missing device_code/user_code: {payload}")
    return {
        "device_code": str(device_code),
        "user_code": str(user_code),
        "verification_uri": str(uri or ""),
        "verification_uri_complete": str(uri or ""),
        "interval": interval,
        "expires_in": expires_in,
    }


def poll_token(
    name: str,
    device_code: str,
    *,
    interval: int = 5,
    expires_in: int = 600,
    post=_post,
    sleep=time.sleep,
    monotonic=time.monotonic,
) -> dict[str, object]:
    """Poll until the user approves, the code expires, or the deadline passes."""
    entry = spec(name)
    style = entry["style"]
    deadline = monotonic() + max(1, expires_in)
    wait = max(1, interval)
    while monotonic() < deadline:
        if style == "kiro":
            status, payload = post(
                entry["poll_url"],
                {"deviceCode": device_code, "clientId": entry["client_id"]},
                None,
                as_json=True,
            )
            state = str(payload.get("status") or payload.get("error") or "")
            if state == "authorized" or (status == 200 and payload.get("accessToken")):
                if not payload.get("accessToken"):
                    raise OAuthError(f"oauth: kiro answered authorized without a token: {payload}")
                return payload
            if state == "authorization_pending":
                sleep(wait)
                continue
            if state == "slow_down":
                wait = min(wait + 5, 30)
                sleep(wait)
                continue
            if state in ("expired_token", "invalid_token", "access_denied"):
                raise OAuthError(f"oauth: {state}; run `kraken auth login {name}` again")
            if status >= 500 or status == 429:
                sleep(wait)
                continue
            raise OAuthError(f"oauth: kiro poll failed (HTTP {status}): {payload}")
        url = entry["token_url"] if style == "meta" else entry["portal"] + entry["token_path"]
        status, payload = post(
            url,
            {"grant_type": DEVICE_GRANT, "client_id": entry["client_id"], "device_code": device_code},
            None,
        )
        if status == 200 and "access_token" in payload:
            return payload
        error = str(payload.get("error") or "")
        description = str(payload.get("error_description") or "")
        if error == "authorization_pending":
            sleep(wait)
            continue
        if error == "slow_down":
            wait = min(wait + 5, 30)
            sleep(wait)
            continue
        if error in ("expired_token", "access_denied"):
            raise OAuthError(
                f"oauth: {error}"
                + (f" ({description})" if description else "")
                + f"; run `kraken auth login {name}` again"
            )
        if status >= 500:
            sleep(wait)
            continue
        raise OAuthError(
            f"oauth: token request failed (HTTP {status}): {error or payload}"
            + (f" ({description})" if description else "")
        )
    raise OAuthError(f"oauth: timed out waiting for approval; run `kraken auth login {name}` again")


# ------------------------------------------------------------------ store


def _mint_muse_key(entry: dict[str, str], identity: str, post=_post) -> str:
    """Spend the Meta account token once for an inference API key."""
    status, payload = post(
        entry["mint_url"],
        {},
        {"Authorization": f"Bearer {identity}", "x-api-version": entry["api_version"]},
        as_json=True,
    )
    if status != 200 or not payload.get("api_key"):
        raise OAuthError(
            f"oauth: Meta key mint failed (HTTP {status}): {payload}; check the Muse "
            "Code subscription, then `kraken auth login muse`"
        )
    return str(payload["api_key"])


def _record_from(name: str, payload: dict[str, object], now: float) -> dict[str, object]:
    """Normalise a provider's token answer into the stored record."""
    entry = spec(name)
    style = entry["style"]
    if style == "kiro":
        expires_in = payload.get("expiresIn")
        return {
            "provider": name,
            "access_token": str(payload.get("accessToken") or ""),
            "refresh_token": str(payload.get("refreshToken") or ""),
            "token_type": "Bearer",
            "profile_arn": str(payload.get("profileArn") or ""),
            "identity_provider": str(payload.get("identityProvider") or ""),
            "obtained_at": now,
            "expires_at": (now + float(expires_in)) if isinstance(expires_in, (int, float)) else None,
            "service": "https://prod.us-east-1.auth.desktop.kiro.dev",
            "client_id": entry["client_id"],
        }
    if style == "meta":
        return {
            "provider": name,
            "access_token": str(payload.get("api_key") or ""),
            "refresh_token": str(payload.get("identity") or ""),
            "token_type": "Bearer",
            "scope": "muse-code",
            "obtained_at": now,
            "expires_at": now + float(_as_int(entry["key_lifetime_s"], 86400)),
            "mint_url": entry["mint_url"],
            "client_id": entry["client_id"],
        }
    expires_in = payload.get("expires_in")
    return {
        "provider": name,
        "access_token": str(payload.get("access_token") or ""),
        "refresh_token": str(payload.get("refresh_token") or ""),
        "token_type": str(payload.get("token_type") or "Bearer"),
        "scope": str(payload.get("scope") or entry.get("scope", "")),
        "obtained_at": now,
        "expires_at": (now + float(expires_in)) if isinstance(expires_in, (int, float)) else None,
        "portal": entry.get("portal", ""),
        "client_id": entry["client_id"],
    }


def _write_record(home: Path, name: str, record: dict[str, object]) -> Path:
    file = token_file(home, name)
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(file.name + ".tmp")
    tmp.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(file)
    return file


def write_tokens(home: Path, name: str, payload: dict[str, object], now: float | None = None) -> Path:
    stamp = time.time() if now is None else now
    return _write_record(home, name, _record_from(name, payload, stamp))


def read_tokens(home: Path, name: str) -> dict[str, object] | None:
    file = token_file(home, name)
    if not file.exists():
        return None
    try:
        loaded = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return loaded if isinstance(loaded, dict) else None


# ------------------------------------------------------------------ login


def login(
    home: Path,
    name: str,
    *,
    post=_post,
    sleep=time.sleep,
    monotonic=time.monotonic,
    now=None,
    output=None,
    options: dict[str, str] | None = None,
) -> dict[str, object]:
    entry = spec(name)
    device = request_device(name, post=post, options=options)
    if output is not None:
        output(f"open {device['verification_uri']}")
        output(f"enter code: {device['user_code']}")
    payload = poll_token(
        name,
        str(device["device_code"]),
        interval=_as_int(device["interval"], 5),
        expires_in=_as_int(device["expires_in"], 600),
        post=post,
        sleep=sleep,
        monotonic=monotonic,
    )
    if entry["style"] == "meta":
        identity = str(payload.get("access_token") or "")
        if not identity:
            raise OAuthError(f"oauth: Meta answered without an account token: {payload}")
        api_key = _mint_muse_key(entry, identity, post=post)
        payload = {"api_key": api_key, "identity": identity}
    record = _record_from(name, payload, time.time() if now is None else now)
    _write_record(home, name, record)
    if output is not None:
        output(f"logged in to {name}; tokens stored in {token_file(home, name)}")
    return record


def refresh(home: Path, name: str, *, post=_post, now=None) -> dict[str, object]:
    entry = spec(name)
    stored = read_tokens(home, name)
    if stored is None:
        raise OAuthError(f"oauth: {name} is not logged in; run `kraken auth login {name}`")
    stamp = time.time() if now is None else now
    style = entry["style"]
    if style == "kiro":
        refresh_token = str(stored.get("refresh_token") or "")
        if not refresh_token:
            raise OAuthError("oauth: kiro has no refresh token; run `kraken auth login kiro`")
        status, payload = post(
            entry["refresh_url"], {"refreshToken": refresh_token}, None, as_json=True
        )
        if status != 200 or not payload.get("accessToken"):
            raise OAuthError(
                f"oauth: kiro refresh failed (HTTP {status}): {payload}; "
                "run `kraken auth login kiro`"
            )
        if not payload.get("refreshToken"):
            payload["refreshToken"] = refresh_token
        if not payload.get("profileArn"):
            payload["profileArn"] = stored.get("profile_arn", "")
        record = _record_from(name, payload, stamp)
        _write_record(home, name, record)
        return record
    if style == "meta":
        identity = str(stored.get("refresh_token") or "")
        if not identity:
            raise OAuthError("oauth: muse has no account token stored; run `kraken auth login muse`")
        api_key = _mint_muse_key(entry, identity, post=post)
        record = _record_from(name, {"api_key": api_key, "identity": identity}, stamp)
        _write_record(home, name, record)
        return record
    refresh_token = str(stored.get("refresh_token") or "")
    if not refresh_token:
        raise OAuthError(
            f"oauth: {name} has no refresh token; run `kraken auth login {name}` again"
        )
    status, payload = post(
        entry["portal"] + entry["token_path"],
        {"grant_type": "refresh_token", "client_id": entry["client_id"]},
        {entry["refresh_header"]: refresh_token},
    )
    if status != 200 or "access_token" not in payload:
        raise OAuthError(
            f"oauth: refresh failed (HTTP {status}): {payload.get('error') or payload}; "
            f"run `kraken auth login {name}`"
        )
    if not payload.get("refresh_token"):
        # Providers that do not rotate the refresh token leave it implied.
        payload["refresh_token"] = refresh_token
    record = _record_from(name, payload, stamp)
    _write_record(home, name, record)
    return record


def access_token(home: Path, name: str, *, post=_post, now=None) -> str:
    spec(name)
    stored = read_tokens(home, name)
    if stored is None:
        raise OAuthError(f"{name} is not logged in; run `kraken auth login {name}`")
    token = str(stored.get("access_token") or "")
    expires_at = stored.get("expires_at")
    stamp = time.time() if now is None else now
    if isinstance(expires_at, (int, float)) and stamp + REFRESH_SKEW_S >= expires_at:
        if stored.get("refresh_token"):
            record = refresh(home, name, post=post, now=stamp)
            return str(record.get("access_token") or "")
        raise OAuthError(f"{name} token expired; run `kraken auth login {name}`")
    if not token:
        raise OAuthError(f"{name} token file has no access_token; run `kraken auth login {name}`")
    return token


def profile_arn(home: Path, name: str) -> str:
    """Kiro's profileArn (empty when absent); the responses wire sends it."""
    stored = read_tokens(home, name)
    return str(stored.get("profile_arn") or "") if stored else ""


def status(home: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for name in sorted(OAUTH_PROVIDERS):
        stored = read_tokens(home, name)
        rows.append(
            {
                "provider": name,
                "logged_in": stored is not None,
                "expires_at": stored.get("expires_at") if stored else None,
                "has_refresh": bool(stored and stored.get("refresh_token")),
            }
        )
    return rows


def logout(home: Path, name: str) -> bool:
    spec(name)
    file = token_file(home, name)
    if file.exists():
        file.unlink()
        return True
    return False


__all__ = [
    "OAUTH_PROVIDERS",
    "OAuthError",
    "access_token",
    "login",
    "logout",
    "poll_token",
    "profile_arn",
    "read_tokens",
    "refresh",
    "request_device",
    "spec",
    "status",
    "token_file",
    "write_tokens",
]
