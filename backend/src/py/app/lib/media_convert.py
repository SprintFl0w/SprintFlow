"""GIF → WebP conversion for media uploads (avatars, 2026-10).

Avatars land as WebP so the frontend's motion preferences can control every
avatar uniformly (loop-pause, freeze). Both the avatar upload path
(`domain/media` `_replace_media`) and the one-time backfill script
(`scripts/convert_animated_avatars_to_webp.py`) share this converter.

Pillow round-trips per-frame GIF durations into the WebP ANMF chunks
(verified: a 100/250/400ms GIF converts to an animated WebP with identical
ANMF durations — the client's animation parser and the server's
``media_probe._walk_webp_anim`` both rely on that).
"""

from __future__ import annotations

import logging
from io import BytesIO

from PIL import Image

logger = logging.getLogger(__name__)

WEBP_QUALITY = 82
"""Per-frame WebP quality for converted avatars — small files, chat-sized art."""


def gif_to_webp(data: bytes, *, quality: int = WEBP_QUALITY) -> tuple[bytes, bool]:
    """Convert GIF bytes to WebP, preserving animation and timing.

    Returns ``(webp_bytes, animated)``:

    - animated GIF → animated WebP (every frame, per-frame durations, loop count)
    - static GIF → single-frame WebP (alpha preserved)
    - undecodable input raises ``ValueError`` — the caller decides whether to
      fail the upload or keep the original bytes (the sniffing gate is the
      security boundary; this converter is a normalization step).
    """
    try:
        img = Image.open(BytesIO(data))
        img.load()
    except Exception as e:
        raise ValueError(f"undecodable GIF payload: {e}") from e

    frame_count = getattr(img, "n_frames", 1)
    if frame_count <= 1:
        buf = BytesIO()
        img.convert("RGBA").save(buf, format="WEBP", quality=quality, method=4)
        return buf.getvalue(), False

    # collect per-frame durations (ms) + loop count before re-saving
    durations: list[int] = []
    for idx in range(frame_count):
        img.seek(idx)
        durations.append(int(img.info.get("duration") or 0) or 100)
    loop = int(img.info.get("loop") or 0)
    img.seek(0)

    buf = BytesIO()
    img.save(buf, format="WEBP", save_all=True, quality=quality, method=4, duration=durations, loop=loop)
    logger.info("media.gif_to_webp animated frames=%d bytes_in=%d bytes_out=%d", frame_count, len(data), buf.tell())
    return buf.getvalue(), True
