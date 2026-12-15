"""Dependency providers for the notes domain."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.notes.services import NoteService


def provide_note_service(db_session: AsyncSession) -> NoteService:
    """Build a NoteService bound to the request's session.

    ``db_session`` is the dependency key registered by the Advanced
    Alchemy Litestar plugin.
    """
    return NoteService(db_session)
