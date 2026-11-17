"""Web access for the tier-2 tools (docs/06-tools.md).

One rule shapes every function here: a network failure is a `WebError`
whose message starts with `net:` and names the cause -- DNS, refused,
timed out -- because "the network is down" and "the page is slow" ask for
different next steps, and a bare traceback tells the model neither. The
opener is injectable so tests exercise the failure paths without a
network.
"""

from __future__ import annotations

import html
import re
import urllib.error
import urllib.request
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import parse_qs, quote_plus, urlparse

# why: 15 seconds is long enough for a slow page, short enough that an
# offline machine fails while the user is still watching the turn.
DEFAULT_TIMEOUT_S = 15.0

# why: 200k characters bounds what one fetch can charge the context; a page
# past that is truncated and says so, rather than silently complete.
MAX_BODY_CHARS = 200_000

SEARCH_ENDPOINT = "https://html.duckduckgo.com/html/"

Opener = Callable[[str, float], bytes]


class WebError(RuntimeError):
    """A network failure, worded for the model: `net: <cause> (<url>)`."""


def _default_opener(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "kraken-web/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_bytes(
    url: str, *, timeout_s: float = DEFAULT_TIMEOUT_S, opener: Opener | None = None
) -> bytes:
    try:
        return (opener or _default_opener)(url, timeout_s)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise WebError(f"net: {reason} ({url})") from error


def fetch_url(
    url: str, *, timeout_s: float = DEFAULT_TIMEOUT_S, opener: Opener | None = None
) -> str:
    text = fetch_bytes(url, timeout_s=timeout_s, opener=opener).decode("utf-8", errors="replace")
    if len(text) > MAX_BODY_CHARS:
        return text[:MAX_BODY_CHARS] + "\n[truncated]"
    return text


class _TextExtractor(HTMLParser):
    """HTML to plain text: headings keep their level, blocks keep their lines."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._heading = 0
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in ("h1", "h2", "h3"):
            self._heading = int(tag[1])
            self.parts.append("\n" + "#" * self._heading + " ")
        elif tag in ("p", "li", "div", "br", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip > 0:
            self._skip -= 1
        elif tag in ("h1", "h2", "h3"):
            self._heading = 0
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip == 0 and data.strip():
            self.parts.append(data.strip())


def extract_text(
    url: str, *, timeout_s: float = DEFAULT_TIMEOUT_S, opener: Opener | None = None
) -> str:
    parser = _TextExtractor()
    parser.feed(fetch_url(url, timeout_s=timeout_s, opener=opener))
    lines = [line.strip() for line in "".join(parser.parts).splitlines()]
    return "\n".join(line for line in lines if line)


_RESULT_LINK = re.compile(r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_TAG = re.compile(r"<[^>]+>")


def _unwrap(href: str) -> str:
    """Search results route through a redirector; the target rides in `uddg`."""
    parsed = urlparse(href)
    target = parse_qs(parsed.query).get("uddg")
    return target[0] if target else href


def search(
    query: str,
    *,
    endpoint: str = SEARCH_ENDPOINT,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    opener: Opener | None = None,
) -> list[tuple[str, str]]:
    page = fetch_url(f"{endpoint}?q={quote_plus(query)}", timeout_s=timeout_s, opener=opener)
    results = []
    for href, title in _RESULT_LINK.findall(page):
        clean = html.unescape(_TAG.sub("", title)).strip()
        results.append((clean, _unwrap(html.unescape(href))))
    return results
