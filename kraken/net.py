"""One hardened opener for the requests that carry a credential.

Python's redirect handler copies every request header, `Authorization`
included, onto whatever Location a 30x names. A provider, or anything that
can answer for it, replying to a request with a redirect to another host
therefore receives the API key. This opener refuses to follow that: a
redirect is followed only when scheme, host and port stay the same, and a
refused redirect surfaces as a transport error that names both origins.
"""

from __future__ import annotations

import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPMessage, HTTPResponse
from typing import IO, cast

_DEFAULT_PORTS = {"http": 80, "https": 443}


class RedirectRefused(OSError):
    """A redirect that would carry the request off the origin it was for."""


def origin(url: str) -> tuple[str, str, int]:
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port if parts.port is not None else _DEFAULT_PORTS.get(scheme, 0)
    return scheme, host, port


class SameOriginRedirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only within one origin; otherwise refuse loudly."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes] | None,
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        old = origin(req.full_url)
        new = origin(newurl)
        if new != old:
            raise RedirectRefused(
                f"refused a redirect from {old[0]}://{old[1]} to {new[0]}://{new[1]}: "
                "request headers (Authorization) do not leave the origin they were sent to"
            )
        return super().redirect_request(req, cast(IO[bytes], fp), code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(SameOriginRedirects())


def open_url(request: urllib.request.Request, timeout: float) -> HTTPResponse:
    """Open a request whose credential must not follow a redirect off-origin."""
    response = cast(HTTPResponse, _OPENER.open(request, timeout=timeout))
    return response


__all__ = ["RedirectRefused", "SameOriginRedirects", "open_url", "origin"]
