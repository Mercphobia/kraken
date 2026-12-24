"""Images attached to a prompt: bytes read and sniffed, base64 on the wire.

A prompt with images becomes a list of parts in history instead of a bare
string: `{"type": "text", "text": ...}` plus one
`{"type": "image", "media_type": ..., "data": base64}` per file. Each provider
translates that into its own wire shape (OpenAI `image_url`, Anthropic
`image` source, Responses `input_image`). The media type is sniffed from the
bytes, never trusted from the file name; the cap and the count are named so a
too-large or wrong file fails with a sentence, not a crash.
"""

from __future__ import annotations

import base64
from pathlib import Path

# why: a prompt is a request, not a file transfer; ten mebibytes and four
# images per prompt is past what a vision model will take anyway.
IMAGE_MAX_BYTES = 10 * 1024 * 1024
IMAGE_MAX_COUNT = 4


class ImageError(ValueError):
    """An attached image that cannot be sent: missing, huge, or not an image."""


def sniff_media_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise ImageError("not a PNG, JPEG, GIF or WebP image")


def read_image(path: str | Path) -> dict[str, str]:
    target = Path(path).expanduser()
    try:
        data = target.read_bytes()
    except OSError as error:
        raise ImageError(f"{target}: {error}") from error
    if not data:
        raise ImageError(f"{target}: empty file")
    if len(data) > IMAGE_MAX_BYTES:
        raise ImageError(f"{target}: larger than {IMAGE_MAX_BYTES} bytes")
    media_type = sniff_media_type(data)
    return {
        "type": "image",
        "path": str(target),
        "media_type": media_type,
        "data": base64.b64encode(data).decode("ascii"),
    }


def content_parts(
    text: str, image_paths: list[str | Path]
) -> str | list[dict[str, str]]:
    """The user content for a prompt: a bare string with no images, else parts."""
    paths = list(image_paths)
    if not paths:
        return text
    if len(paths) > IMAGE_MAX_COUNT:
        raise ImageError(f"at most {IMAGE_MAX_COUNT} images per prompt, got {len(paths)}")
    parts: list[dict[str, str]] = [{"type": "text", "text": text}]
    for path in paths:
        parts.append(read_image(path))
    return parts


def data_url(part: dict[str, object]) -> str:
    return f"data:{part.get('media_type')};base64,{part.get('data')}"


__all__ = [
    "IMAGE_MAX_BYTES",
    "IMAGE_MAX_COUNT",
    "ImageError",
    "content_parts",
    "data_url",
    "read_image",
    "sniff_media_type",
]
