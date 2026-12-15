"""Media controllers — avatar / logo upload, serving, removal.

- ``POST /api/media/avatar``                      — own avatar (PNG/JPEG/GIF/WEBP/SVG ≤ 10 MB,
  auto-downscaled to ≤ 512px server-side; the web UI also crops + downscales
  client-side before it ever uploads). GIF uploads convert to WebP in place
  (animation + per-frame durations preserved) so the frontend's motion
  preferences control every avatar uniformly — see ``app.lib.media_convert``
  and ``scripts/convert_animated_avatars_to_webp.py`` (existing-stock backfill).
- ``DELETE /api/media/avatar``                    — clear own avatar
- ``POST /api/media/teams/{id}/logo``             — team admin/owner/superuser (PNG/SVG ≤ 10 MB, auto-resized)
- ``DELETE /api/media/teams/{id}/logo``
- ``POST /api/media/streams/{id}/logo``           — stream owner/superuser (PNG/SVG ≤ 10 MB, auto-resized)
- ``DELETE /api/media/streams/{id}/logo``
- ``GET /api/media/{key}``                        — stream bytes (authenticated like
  attachment raws: Bearer for fetches, the ``token`` cookie for ``<img>``).

Every upload replaces the previous file (new storage key ⇒ cache-safe URLs)
and returns ``{"url": ...}``.
"""

from __future__ import annotations

import asyncio
import mimetypes
from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from litestar import Controller, Response, delete, get, post
from litestar.datastructures import UploadFile
from litestar.enums import RequestEncodingType
from litestar.exceptions import HTTPException, NotFoundException
from litestar.params import Body
from litestar.response import File

from app.db import models as m
from app.domain.media.services import (
    _MIME_BY_KIND,
    AUTO_RESIZE_MAX_DIM,
    AVATAR_KINDS,
    LOGO_KINDS,
    MEDIA_UPLOAD_MAX_BYTES,
    MediaValidationError,
    auto_resize_raster,
    delete_media_at,
    logger,
    media_url,
    set_media_column,
    validate_image,
)
from app.domain.teams.guards import requires_team_admin
from app.lib import storage
from app.lib.media_convert import gif_to_webp


async def _read_upload(data: dict[str, UploadFile]) -> tuple[bytes, str]:
    upload = data.get("file")
    if upload is None:
        raise HTTPException(status_code=400, detail="Missing 'file' part")
    return await upload.read(), upload.filename or "file"


async def _fresh_avatar_url(user_id: UUID) -> str | None:
    """Current ``avatar_url`` straight from the DB — never the auth cache.

    The per-worker user cache (10s TTL) can serve a superseded URL; a
    re-upload that trusted it would delete a file other requests/session
    caches still reference (avatar 404s until every cache rolls over).
    """
    import sqlalchemy as sa

    from app.lib.settings import get_settings

    engine = get_settings().db.get_engine()
    async with engine.connect() as conn:
        return (await conn.execute(sa.select(m.User.avatar_url).where(m.User.id == user_id))).scalar_one_or_none()


async def _replace_media(
    *,
    data: dict[str, UploadFile],
    allowed_kinds: tuple[str, ...],
    current_url: str | None,
    apply: Callable[[str], Awaitable[None]],
    max_dim: int | None = AUTO_RESIZE_MAX_DIM,
) -> dict:
    """Shared upload flow: validate → gif→webp → auto-resize → store → replace old → persist."""
    payload, filename = await _read_upload(data)
    try:
        kind, mime, safe_name = validate_image(payload, filename, allowed_kinds, max_bytes=MEDIA_UPLOAD_MAX_BYTES)
    except MediaValidationError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    # avatars land as WebP so the frontend's motion preferences control every
    # avatar uniformly (2026-10): every GIF upload converts in place —
    # animation + per-frame durations preserved (app.lib.media_convert).
    # Keeps NEW uploads off the one-time backfill script.
    if kind == "gif":
        try:
            # PIL WebP encode is sync CPU — off the loop (avatar uploads run
            # on the same worker loop as every socket + request)
            payload, _animated = await asyncio.to_thread(gif_to_webp, payload)
        except Exception:  # noqa: BLE001 — keep the original GIF rather than fail the upload
            logger.warning("media.gif_to_webp_upload_failed", exc_info=True)
        else:
            kind, mime = "webp", _MIME_BY_KIND["webp"]
            safe_name = f"{safe_name.rsplit('.', 1)[0]}.webp"
    # server-side auto-resize backstop — the client crop editor already
    # sends ≤ 512px images, this catches every other client (API scripts,
    # mobile, old tabs) so a 12MP photo can never land as an avatar
    if max_dim:
        payload, kind = await asyncio.to_thread(auto_resize_raster, payload, kind, max_dim)
    key, _size = await storage.save_bytes_async(payload, safe_name)
    url = media_url(key)
    try:
        await apply(url)
    except Exception as e:
        await storage.delete_file_async(key)
        raise HTTPException(status_code=500, detail="Failed to attach image") from e
    delete_media_at(current_url)
    return {"url": url, "kind": kind, "mime": mime}


class MediaController(Controller):
    """Upload and serve avatars / stream logos / team logos."""

    tags = ["Media"]

    # ------------------------------------------------------------------ avatar
    @post(operation_id="UploadAvatar", path="/api/media/avatar")
    async def upload_avatar(
        self,
        current_user: m.User,
        data: Annotated[dict[str, UploadFile], Body(media_type=RequestEncodingType.MULTI_PART)],
    ) -> dict:
        """Upload the current user's avatar."""
        return await _replace_media(
            data=data,
            allowed_kinds=AVATAR_KINDS,
            current_url=await _fresh_avatar_url(current_user.id),
            apply=lambda url: set_media_column(m.User, current_user.id, "avatar_url", url),
        )

    @delete(operation_id="DeleteAvatar", path="/api/media/avatar", status_code=200)
    async def delete_avatar(self, current_user: m.User) -> dict:
        """Remove the current user's avatar."""
        await set_media_column(m.User, current_user.id, "avatar_url", None)
        delete_media_at(current_user.avatar_url)
        return {"url": None}

    # --------------------------------------------------------------- team logo
    @post(operation_id="UploadTeamLogo", path="/api/media/teams/{team_id:uuid}/logo", guards=[requires_team_admin])
    async def upload_team_logo(
        self,
        current_user: m.User,
        team_id: UUID,
        data: Annotated[dict[str, UploadFile], Body(media_type=RequestEncodingType.MULTI_PART)],
    ) -> dict:
        """Upload a team logo (team admin / owner / superuser)."""
        import uuid as _uuid

        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.lib.settings import get_settings

        engine = get_settings().db.get_engine()
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session:
            row = (await session.execute(select(m.Team.logo_url).where(m.Team.id == _uuid.UUID(str(team_id))))).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Team not found")
        return await _replace_media(
            data=data,
            allowed_kinds=LOGO_KINDS,
            current_url=row.logo_url,
            apply=lambda url: set_media_column(m.Team, team_id, "logo_url", url),
        )

    @delete(
        operation_id="DeleteTeamLogo",
        path="/api/media/teams/{team_id:uuid}/logo",
        guards=[requires_team_admin],
        status_code=200,
    )
    async def delete_team_logo(self, team_id: UUID) -> dict:
        """Remove a team logo."""
        import uuid as _uuid

        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.lib.settings import get_settings

        engine = get_settings().db.get_engine()
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session:
            row = (await session.execute(select(m.Team.logo_url).where(m.Team.id == _uuid.UUID(str(team_id))))).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Team not found")
        await set_media_column(m.Team, team_id, "logo_url", None)
        delete_media_at(row.logo_url)
        return {"url": None}

    # ------------------------------------------------------------- stream logo
    @post(operation_id="UploadStreamLogo", path="/api/media/streams/{stream_id:uuid}/logo")
    async def upload_stream_logo(
        self,
        current_user: m.User,
        stream_id: UUID,
        data: Annotated[dict[str, UploadFile], Body(media_type=RequestEncodingType.MULTI_PART)],
    ) -> dict:
        """Upload a stream logo (stream owner / superuser only)."""
        row = await self._get_stream(stream_id, current_user)
        return await _replace_media(
            data=data,
            allowed_kinds=LOGO_KINDS,
            current_url=row["logo_url"],
            apply=lambda url: set_media_column(m.Stream, stream_id, "logo_url", url),
        )

    @delete(operation_id="DeleteStreamLogo", path="/api/media/streams/{stream_id:uuid}/logo", status_code=200)
    async def delete_stream_logo(self, current_user: m.User, stream_id: UUID) -> dict:
        """Remove a stream logo (stream owner / superuser only)."""
        row = await self._get_stream(stream_id, current_user)
        await set_media_column(m.Stream, stream_id, "logo_url", None)
        delete_media_at(row["logo_url"])
        return {"url": None}

    async def _get_stream(self, stream_id: UUID, current_user: m.User) -> dict:
        import uuid as _uuid

        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.lib.settings import get_settings

        engine = get_settings().db.get_engine()
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session:
            row = (
                await session.execute(
                    select(m.Stream.id, m.Stream.owner_id, m.Stream.logo_url).where(
                        m.Stream.id == _uuid.UUID(str(stream_id))
                    )
                )
            ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Stream not found")
        if not current_user.is_superuser and str(row.owner_id) != str(current_user.id):
            raise HTTPException(status_code=403, detail="Only the stream owner can manage the logo")
        return {"logo_url": row.logo_url}

    # ----------------------------------------------------------------- serving
    @get(operation_id="GetMedia", path="/api/media/{key:path}")
    async def get_media(self, key: str) -> File | Response:
        """Stream stored media bytes (avatars / logos).

        Authenticated like attachment raws — Bearer for fetch(), the
        ``token`` cookie for native ``<img>`` tags. SVG responses carry a
        locked-down CSP so a hostile SVG can't script when opened directly.
        """
        safe_key = key.replace("..", "").strip("/")
        if not safe_key:
            raise HTTPException(status_code=404, detail="Media not found")
        try:
            payload, name = await storage.read_file_async(safe_key)
        except (NotFoundException, FileNotFoundError):
            # A missing object is an EXPECTED 404, not a server fault:
            # <img> tags re-request on every render and raising logged a
            # full traceback at ERROR per retry (journal flood, prod
            # 2026-11). Same 404 body, no traceback.
            return Response(status_code=404, content={"detail": "Media not found"})
        except Exception as e:  # noqa: BLE001 — broad on purpose: stay 404, never leak backend state
            # Unexpected storage failure — stay 404 for the client (never
            # leak backend state, never invite retry storms) but keep a
            # compact one-line signal in the log.
            logger.warning("media.serve_failed key=%s error=%s", safe_key, e)
            return Response(status_code=404, content={"detail": "Media not found"})

        media_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        headers: dict[str, str] = {
            # unique storage key per upload ⇒ content never changes under a URL
            "Cache-Control": "private, max-age=86400, immutable",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": 'inline; filename="' + name.replace('"', "") + '"',
        }
        if media_type == "image/svg+xml":
            headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
        if isinstance(payload, bytes):
            headers["Content-Length"] = str(len(payload))
            return Response(content=payload, media_type=media_type, headers=headers)
        return File(path=payload, filename=name, media_type=media_type, headers=headers)
