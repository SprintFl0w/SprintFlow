"""Media upload service — validation, auto-resize, storage keys, column updates.

Avatars and logos are stored through the same storage backend as message
attachments (``app.lib.storage``) but are NOT attachment rows: the target
model (``user_account.avatar_url`` / ``team.logo_url`` / ``stream.logo_url``)
holds the media URL directly, and ``GET /api/media/{key}`` streams the bytes.

Validation is content-SNIFFED (magic bytes), never trusted from the
browser's Content-Type:
- avatars: PNG / JPEG / GIF / WEBP / SVG — ≤ 10 MB before auto-resize
- logos (team + stream): PNG / SVG — ≤ 10 MB before auto-resize

AUTO-RESIZE: raster uploads are downscaled (LANCZOS, EXIF-orientation-aware)
so their longest side fits the endpoint's ``max_dim`` (512px for avatars and
logos) — a 12MP phone photo lands as a small web-ready image instead of
blowing past the old 2 MB cap or rendering heavy in the sidebar. SVGs are
vector and untouched; animated GIFs are untouched (resizing the first frame
would silently drop the animation). The crop editor on the frontend already
downloads nothing bigger than it needs — this is the server-side backstop.

SVGs containing ``<script`` are rejected outright, and the serving route
adds a locked-down CSP (see controllers) — defense in depth for the
scriptable image format.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 2 * 1024 * 1024  # 2 MB — generic floor (unchanged contract)
# media endpoints accept large photos PRE-resize; the stored artifact is
# small because auto_resize_raster() runs before storage.save_bytes()
MEDIA_UPLOAD_MAX_BYTES = 10 * 1024 * 1024  # 10 MB
AUTO_RESIZE_MAX_DIM = 512  # avatars/logos never render larger than this

AVATAR_KINDS = ("png", "jpeg", "gif", "webp", "svg")
LOGO_KINDS = ("png", "svg")

_MIME_BY_KIND = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "svg": "image/svg+xml",
}


class MediaValidationError(ValueError):
    """Raised for rejected uploads (kind/size)."""


def sniff_image_kind(data: bytes) -> str | None:
    """Content-sniff an image's kind from magic bytes (svg by markup)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    # SVG: textual — decode a chunk and look for the root tag
    head = data[:8192].decode("utf-8", errors="replace").lstrip("\ufeff \t\r\n").lower()
    if (head.startswith(("<?xml", "<"))) and "<svg" in head[:2048]:
        if "<script" in head:
            msg = "SVG must not contain <script> tags"
            raise MediaValidationError(msg)
        return "svg"
    return None


def validate_image(
    data: bytes,
    filename: str,
    allowed_kinds: tuple[str, ...],
    *,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> tuple[str, str, str]:
    """Validate an upload; returns ``(kind, mime, safe_filename)``.

    The stored filename's extension is forced to the sniffed kind so the
    serving route's extension-based Content-Type always matches the bytes.
    """
    if not data:
        msg = "Empty file"
        raise MediaValidationError(msg)
    if len(data) > max_bytes:
        msg = f"Image exceeds the {max_bytes // (1024 * 1024)} MB limit"
        raise MediaValidationError(msg)
    kind = sniff_image_kind(data)
    if kind is None:
        msg = "Unrecognized image format"
        raise MediaValidationError(msg)
    if kind not in allowed_kinds:
        allowed = ", ".join(k.upper() for k in allowed_kinds)
        msg = f"Only {allowed} images are allowed here (got {kind.upper()})"
        raise MediaValidationError(msg)
    # rebuild the filename with a truthful extension
    from app.lib.storage import sanitize_filename

    base = sanitize_filename(filename or "image").rsplit(".", 1)[0] or "image"
    return kind, _MIME_BY_KIND[kind], f"{base[:80]}.{kind}"


def media_url(storage_key: str) -> str:
    """Public URL for a stored media key."""
    return f"/api/media/{storage_key.lstrip('/')}"


def auto_resize_raster(data: bytes, kind: str, max_dim: int = AUTO_RESIZE_MAX_DIM) -> tuple[bytes, str]:
    """Downscale a raster image so its longest side fits ``max_dim``.

    Returns ``(bytes, kind)`` — the kind never changes, only the pixel count:

    - svg: untouched (vector — scaling is the viewer's job)
    - animated GIFs: untouched (a first-frame resize would drop the animation)
    - already within bounds: original bytes returned as-is
    - PNG/WEBP/GIF keep their alpha channel; JPEG is flattened to RGB
    - EXIF orientation is applied first so phone photos come out upright

    Undecodable payloads (sniffed OK but Pillow can't parse them) pass
    through unchanged — the sniffing gate is the security boundary, this is
    a size optimization.
    """
    if kind == "svg" or max_dim <= 0 or not data:
        return data, kind
    try:
        from io import BytesIO

        from PIL import Image, ImageOps

        img = Image.open(BytesIO(data))
        img.load()
    except Exception:  # noqa: BLE001 — serve undecodable input as-is
        logger.debug("media.auto_resize_decode_failed kind=%s", kind, exc_info=True)
        return data, kind
    try:
        if getattr(img, "n_frames", 1) > 1:
            return data, kind  # animated — keep every frame
        width, height = img.size
        if max(width, height) <= max_dim:
            return data, kind
        # fresh names (not rebinding `img`) keep the PIL types distinct:
        # exif_transpose/resize return plain Image, the opened file an ImageFile
        transposed = ImageOps.exif_transpose(img)
        width, height = transposed.size  # transpose swaps the dims — re-read them
        scale = max_dim / max(width, height)
        new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
        buf = BytesIO()
        if kind == "jpeg":
            resized = transposed.convert("RGB").resize(new_size, Image.Resampling.LANCZOS)
            resized.save(buf, format="JPEG", quality=88, optimize=True)
        else:
            resized = transposed.convert("RGBA").resize(new_size, Image.Resampling.LANCZOS)
            resized.save(buf, format={"png": "PNG", "webp": "WEBP", "gif": "GIF"}[kind])
        out = buf.getvalue()
        logger.info(
            "media.auto_resized kind=%s %dx%d -> %dx%d (%d -> %d bytes)",
            kind,
            width,
            height,
            *new_size,
            len(data),
            len(out),
        )
    except Exception:  # noqa: BLE001 — resize is best-effort
        logger.debug("media.auto_resize_failed kind=%s", kind, exc_info=True)
        return data, kind
    else:
        return out, kind


def delete_media_at(url: str | None, grace_seconds: float = 15.0) -> None:
    """Best-effort delete of a previously stored media file — DELAYED.

    The per-worker auth cache serves user objects for up to 10s, so the
    request AFTER an upload can still carry the superseded avatar URL.
    Deleting the old file immediately 404s every cached session that still
    references it (broken avatars until each cache rolls over). The delete
    is therefore scheduled past the cache window; a lost task (process
    restart within the grace period) only leaks a file.
    """
    if not url or not url.startswith("/api/media/"):
        return
    key = url[len("/api/media/") :]
    if not key or ".." in key:
        return

    import asyncio

    from app.lib import storage

    async def _late_delete() -> None:
        await asyncio.sleep(grace_seconds)
        try:
            # off-loop: the delayed task still runs on the serving worker's loop
            await storage.delete_file_async(key)
        except Exception:  # noqa: BLE001 — cleanup is best-effort
            logger.debug("media.delete_failed key=%s", key, exc_info=True)

    try:
        asyncio.get_running_loop().create_task(_late_delete())
    except RuntimeError:
        # no running loop (scripts/tools) — delete inline
        try:
            storage.delete_file(key)
        except Exception:  # noqa: BLE001 — cleanup is best-effort
            logger.debug("media.delete_failed key=%s", key, exc_info=True)


async def set_media_column(model: Any, row_id: Any, column: str, value: str | None) -> None:
    """Persist a media URL column on a row (sessionless engine).

    Bypasses the AA service layer deliberately: the media endpoints only
    flip one URL column, and loading the full User/Team/Stream graphs for
    that is waste. Same sessionless pattern as the omni handler's lookups.
    """
    import uuid as _uuid

    from sqlalchemy import update

    from app.lib.settings import get_settings

    uid = _uuid.UUID(str(row_id))
    engine = get_settings().db.get_engine()
    async with engine.begin() as conn:
        await conn.execute(update(model).where(model.id == uid).values(**{column: value}))


__all__ = (
    "AUTO_RESIZE_MAX_DIM",
    "AVATAR_KINDS",
    "LOGO_KINDS",
    "MAX_UPLOAD_BYTES",
    "MEDIA_UPLOAD_MAX_BYTES",
    "MediaValidationError",
    "auto_resize_raster",
    "delete_media_at",
    "media_url",
    "set_media_column",
    "validate_image",
)
