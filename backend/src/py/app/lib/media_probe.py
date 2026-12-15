"""Media probing for uploads — mime sniffing + animation metadata.

Attachments used to trust the browser's Content-Type and knew nothing about
animation. That broke two things: ``.webm`` uploads that arrive as
``application/octet-stream`` fell through to the generic "other" file chip
(no video player in chat), and the frontend had no way to know which images
animate (needed for the "disable animated content" preference without
downloading every image twice).

Two pure helpers back the attachment upload path:

- :func:`sniff_media_mime` — magic-byte sniffing for the video containers the
  browser mislabels most often (EBML → ``video/webm``, ``ftyp`` →
  ``video/mp4``). The sniffed value wins over the client's claim: a wrong
  extension label would otherwise downgrade the preview.
- :func:`probe_animation` — Pillow walk of GIF/WebP frame metadata returning
  ``(is_animated, duration_ms)``. Seeking never decodes pixels, so even a
  150 MB GIF costs a header scan, not a full decode. Videos are always
  animated (``True``) with an unknown duration; undecodable payloads return
  ``(None, None)`` and the frontend falls back to a mime heuristic.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# EBML magic — every Matroska-family container (WebM). MP4/MOV boxes start
# with a 4-byte size then the "ftyp" brand.
EBML_MAGIC = b"\x1a\x45\xdf\xa3"


def sniff_media_mime(mime_type: str, data: bytes) -> str:
    """Return the mime for an upload, correcting video containers by magic.

    The browser's Content-Type is kept for everything it labels sensibly;
    the two containers it mislabels (or sends as octet-stream) are forced to
    their true type so ``preview_kind_for`` routes them to the video player
    and the raw endpoint serves the right Content-Type.

    Voice notes (2026-11): an ``audio/*`` claim rides THROUGH the container
    sniff — WebM/Opus and MP4/AAC share their magic bytes with the video
    flavors (EBML DocType is "webm" for audio and video alike), so the
    declared type is the only audio/video signal we have. Forcing those
    payloads to ``video/*`` would route a voice note to the video player.
    The codecs parameter is stripped so ``preview_kind_for`` and the raw
    endpoint see a bare ``audio/<format>``.
    """
    declared = (mime_type or "").split(";", 1)[0].strip().lower()
    if data[:4] == EBML_MAGIC:
        if declared.startswith("audio/"):
            return declared
        return "video/webm"
    if data[4:8] == b"ftyp":
        if declared.startswith("audio/"):
            return declared
        return "video/mp4"
    return declared or "application/octet-stream"


def probe_animation(data: bytes, mime_type: str) -> tuple[bool | None, int | None]:
    """``(is_animated, duration_ms)`` for an uploaded image or video.

    - ``image/gif``: Pillow frame walk (seek never decodes pixels).
    - ``image/webp``: direct RIFF/ANMF byte walk — Pillow's WebP plugin does
      not surface per-frame durations through ``info``, so the container is
      parsed the same way the frontend does it (count ANMF chunks, sum the
      u24 duration at payload offset 12).
    - ``video/*``: always ``True`` (a video IS animation); duration stays
      ``None`` — the <video> element reports it natively.
    - anything else / undecodable: ``(None, None)`` — legacy frontend
      heuristic (treat GIFs as animated) still applies.
    """
    mime = (mime_type or "").lower()
    if mime.startswith("video/"):
        return True, None
    if not data:
        return None, None
    if mime == "image/webp":
        valid, frames, total_ms = _walk_webp_anim(data)
        if not valid:
            return None, None  # undecodable — frontend heuristic applies
        if frames <= 1:
            return False, None  # single-frame webp (no ANMF chunks)
        return True, max(total_ms, frames * 10)
    if mime == "image/gif":
        try:
            from io import BytesIO

            from PIL import Image

            img = Image.open(BytesIO(data))
            frames = int(getattr(img, "n_frames", 1))
            if frames <= 1:
                return False, None
            total_ms = 0
            for i in range(frames):
                img.seek(i)
                total_ms += int(img.info.get("duration") or 0)
            # trust the metadata walk; a 0ms loop would break cycle timing
            return True, max(total_ms, frames * 10)
        except Exception:  # noqa: BLE001 — probing is best-effort metadata
            logger.debug("media_probe.probe_animation_failed mime=%s", mime, exc_info=True)
            return None, None
    return None, None


def _walk_webp_anim(data: bytes) -> tuple[bool, int, int]:
    """``(is_valid_webp, anmf_count, summed_duration_ms)`` — a valid webp
    with no ANMF chunks is single-frame; bytes without the RIFF/WEBP magic
    are undecodable."""
    frames = 0
    total_ms = 0
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return False, 0, 0
    p = 12
    size = len(data)
    while p + 8 <= size:
        fourcc = bytes(data[p : p + 4])
        chunk = int.from_bytes(data[p + 4 : p + 8], "little")
        body = p + 8
        if fourcc == b"ANMF" and body + 15 <= size:
            frames += 1
            total_ms += int.from_bytes(data[body + 12 : body + 15], "little")
        p = body + chunk + (chunk & 1)
    return True, frames, total_ms


__all__ = ("EBML_MAGIC", "probe_animation", "sniff_media_mime")
