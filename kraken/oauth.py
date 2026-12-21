"""OAuth device-code login (RFC 8628), for providers Hermes signs in with.

One provider is wired: `nous` (Nous Portal at portal.nousresearch.com, client
id `hermes-cli`, scope `inference:invoke`, inference at
inference-api.nousresearch.com/v1, the same values hermes_cli/auth_constants
uses). The flow is the standard one: ask for a device code, show the user the
code and URL, poll the token endpoint until approved, cache the token pair in
`<home>/auth/<name>.json` (mode 0600). `access_token` refreshes through the
refresh grant when the token is within a minute of expiry.

Everything network-facing goes through an injectable `post(url, data, headers)`
so the flow is tested against a local HTTP server and nothing here reaches the
internet during a test run.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
REFRESH_SKEW_S = 60

OAUTH_PROVIDERS: dict[str, dict[str, str]] = {
    "nous": {
        "portal": "https://portal.nousresearch.com",
        "client_id": "hermes-cli",
        "scope": "inference:invoke",
        "device_path": "/api/oauth/device/code",
        "token_path": "/api/oauth/token",
        "refresh_header": "x-nous-refresh-token",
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


def _post_form(
    url: str,
    data: dict[str, str],
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, object]]:
    body = urllib.parse.urlencode(data).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            **(headers or {}),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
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


def request_device(name: str, post=_post_form) -> dict[str, object]:
    entry = spec(name)
    status, payload = post(
        entry["portal"] + entry["device_path"],
        {"client_id": entry["client_id"], "scope": entry["scope"]},
        None,
    )
    if status != 200:
        raise OAuthError(f"oauth: device code request failed (HTTP {status}): {payload}")
    missing = [key for key in ("device_code", "user_code") if key not in payload]
    if missing:
        raise OAuthError(f"oauth: device code response is missing {', '.join(missing)}")
    return payload


def poll_token(
    name: str,
    device_code: str,
    *,
    interval: int = 5,
    expires_in: int = 600,
    post=_post_form,
    sleep=time.sleep,
    monotonic=time.monotonic,
) -> dict[str, object]:
    """Poll until the user approves, the code expires, or the deadline passes."""
    entry = spec(name)
    deadline = monotonic() + max(1, expires_in)
    wait = max(1, interval)
    while monotonic() < deadline:
        status, payload = post(
            entry["portal"] + entry["token_path"],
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


def write_tokens(home: Path, name: str, payload: dict[str, object], now: float | None = None) -> Path:
    entry = spec(name)
    file = token_file(home, name)
    file.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.time() if now is None else now
    expires_in = payload.get("expires_in")
    record: dict[str, object] = {
        "provider": name,
        "access_token": str(payload.get("access_token") or ""),
        "refresh_token": str(payload.get("refresh_token") or ""),
        "token_type": str(payload.get("token_type") or "Bearer"),
        "scope": str(payload.get("scope") or entry["scope"]),
        "obtained_at": stamp,
        "expires_at": (stamp + float(expires_in)) if isinstance(expires_in, (int, float)) else None,
        "portal": entry["portal"],
        "client_id": entry["client_id"],
    }
    tmp = file.with_name(file.name + ".tmp")
    tmp.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(file)
    return file


def read_tokens(home: Path, name: str) -> dict[str, object] | None:
    file = token_file(home, name)
    if not file.exists():
        return None
    try:
        loaded = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return loaded if isinstance(loaded, dict) else None


def login(
    home: Path,
    name: str,
    *,
    post=_post_form,
    sleep=time.sleep,
    monotonic=time.monotonic,
    now=None,
    output=None,
) -> dict[str, object]:
    entry = spec(name)
    device = request_device(name, post=post)
    url = str(device.get("verification_uri_complete") or device.get("verification_uri") or "")
    user_code = str(device.get("user_code") or "")
    if output is not None:
        output(f"open {url}")
        if device.get("verification_uri_complete") is None:
            output(f"and enter the code: {user_code}")
    payload = poll_token(
        name,
        str(device.get("device_code") or ""),
        interval=_as_int(device.get("interval"), 5),
        expires_in=_as_int(device.get("expires_in"), 600),
        post=post,
        sleep=sleep,
        monotonic=monotonic,
    )
    write_tokens(home, name, payload, now=now)
    if output is not None:
        output(f"logged in to {entry['portal']}; tokens stored in {token_file(home, name)}")
    return payload


def refresh(home: Path, name: str, *, post=_post_form, now=None) -> dict[str, object]:
    entry = spec(name)
    stored = read_tokens(home, name)
    if stored is None:
        raise OAuthError(f"oauth: {name} is not logged in; run `kraken auth login {name}`")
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
    write_tokens(home, name, payload, now=now)
    return payload


def access_token(home: Path, name: str, *, post=_post_form, now=None) -> str:
    spec(name)
    stored = read_tokens(home, name)
    if stored is None:
        raise OAuthError(f"{name} is not logged in; run `kraken auth login {name}`")
    token = str(stored.get("access_token") or "")
    expires_at = stored.get("expires_at")
    stamp = time.time() if now is None else now
    if isinstance(expires_at, (int, float)) and stamp + REFRESH_SKEW_S >= expires_at:
        if stored.get("refresh_token"):
            payload = refresh(home, name, post=post, now=stamp)
            return str(payload.get("access_token") or "")
        raise OAuthError(f"{name} token expired; run `kraken auth login {name}`")
    if not token:
        raise OAuthError(f"{name} token file has no access_token; run `kraken auth login {name}`")
    return token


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
    "read_tokens",
    "refresh",
    "request_device",
    "spec",
    "status",
    "token_file",
    "write_tokens",
]
