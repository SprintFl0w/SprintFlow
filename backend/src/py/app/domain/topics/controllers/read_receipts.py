"""Read-receipt controllers — admin visibility into who read what.

- ``GET /api/topics/{topic_id}/read-receipts``  per-topic receipts
  (superuser or the stream's owner). DMs are refused outright: read
  activity of a private conversation is part of that conversation.
- ``GET /api/admin/streams/{stream_id}/read-status``  the whole stream's
  member × task-topic read matrix (superuser).

Both reuse :meth:`TopicReadStateService.unread_counts_for_users` — the
capped, index-seek unread rollup run ONCE for the whole audience (the
original per-member ``unread_summary`` loop was an N+1 that made the
receipts UI visibly lag) — instead of inventing a second unread engine.
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from litestar import Controller, get
from litestar.exceptions import HTTPException
from litestar.params import Parameter
from sqlalchemy import select

from app.db import models as m
from app.domain.accounts.guards import requires_superuser
from app.domain.topics.deps import provide_topic_read_state_service
from app.domain.topics.services import TopicReadStateService

#: Receipt audiences are bounded — an admin surface must never turn into
#: an unbounded member scan.
RECEIPTS_MEMBER_CAP = 200
#: Read-status matrix caps the listed topics (newest first); member rollups
#: still count unread across ALL the stream's task topics.
READ_STATUS_TOPIC_CAP = 100

#: Topic types that never carry chat to read (badges exclude them too).
NON_READ_TOPIC_TYPES = ("dm", "lobby", "doc", "transcript")


def _status_for(row: m.TopicReadState | None, unread_count: int) -> str:
    """Never opened → unread; opened but behind → catching_up; caught up → read."""
    if row is None:
        return "unread"
    return "read" if unread_count <= 0 else "catching_up"


class TopicReadReceiptsController(Controller):
    """Who read this topic / this stream — admin + stream-owner surfaces."""

    tags = ["Topics"]

    dependencies = {
        "read_state_service": provide_topic_read_state_service,
    }

    @get(
        operation_id="GetTopicReadReceipts",
        path="/api/topics/{topic_id:uuid}/read-receipts",
    )
    async def topic_receipts(
        self,
        read_state_service: TopicReadStateService,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> dict:
        """Who read this topic — participants with per-person read state.

        Audience: the topic's reporter + assignee plus the host stream's
        participants (direct subscribers ∪ assigned-team members ∪ owner),
        capped. Callers: superusers and the stream owner only.

        DM threads are refused with 404 — read activity of a private
        conversation is part of that conversation, and the admin surface
        must not become a side channel into it (matching the house rule
        that DM rows are filtered out of every stream-level surface).
        """
        session = read_state_service.repository.session
        topic = await session.get(m.Topic, str(topic_id))
        if topic is None:
            raise HTTPException(status_code=404, detail="Topic not found")
        if topic.topic_type == "dm":
            raise HTTPException(status_code=404, detail="Topic not found")

        # Access: superuser or the host stream's owner.
        if not current_user.is_superuser:
            stream = await session.get(m.Stream, str(topic.stream_id)) if topic.stream_id else None
            if stream is None or stream.owner_id != current_user.id:
                raise HTTPException(status_code=404, detail="Topic not found")

        # ── audience ────────────────────────────────────────────────────
        member_ids: list[str] = []
        seen: set[str] = set()

        def _add(uid: object | None) -> None:
            if uid is None:
                return
            key = str(uid)
            if key not in seen and len(seen) < RECEIPTS_MEMBER_CAP:
                seen.add(key)
                member_ids.append(key)

        _add(topic.reporter_id)
        _add(topic.assignee_id)
        if topic.stream_id:
            sub_rows = await session.execute(
                select(m.StreamSubscription.user_id).where(m.StreamSubscription.stream_id == str(topic.stream_id))
            )
            for (uid,) in sub_rows.all():
                _add(uid)
            team_rows = await session.execute(
                select(m.TeamMember.user_id)
                .join(m.stream_team, m.stream_team.c.team_id == m.TeamMember.team_id)
                .where(m.stream_team.c.stream_id == str(topic.stream_id))
            )
            for (uid,) in team_rows.all():
                _add(uid)
            stream = await session.get(m.Stream, str(topic.stream_id))
            _add(stream.owner_id if stream else None)

        # ── read state for the whole audience in ONE query ─────────────
        state_rows = (
            (
                await session.execute(
                    select(m.TopicReadState).where(
                        m.TopicReadState.topic_id == str(topic_id),
                        m.TopicReadState.user_id.in_(member_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        states = {str(row.user_id): row for row in state_rows}

        # ── people ──────────────────────────────────────────────────────
        user_rows = (
            await session.execute(
                select(m.User.id, m.User.name, m.User.email, m.User.avatar_url).where(m.User.id.in_(member_ids))
            )
        ).all()
        people = {
            str(row.id): {"name": row.name or row.email or "Unknown", "avatar_url": row.avatar_url} for row in user_rows
        }

        # ── unread counts for the WHOLE audience in ONE query ───────────
        # (was: unread_summary() per member — N sequential round-trips,
        # N query plans, N user fetches; a ~50-member audience took ~1s
        # and the "Read by" panel visibly lagged. The batched query keeps
        # identical semantics — counts only; receipts never read mentions.)
        counts = await read_state_service.unread_counts_for_users(member_ids, topic_ids=[topic_id])

        receipts: list[dict[str, Any]] = []
        for uid in member_ids:
            unread = int(counts.get(uid, {}).get(str(topic_id), 0))
            row = states.get(uid)
            role = "member"
            if uid == str(topic.reporter_id):
                role = "reporter"
            elif uid == str(topic.assignee_id):
                role = "assignee"
            person = people.get(uid, {})
            receipts.append(
                {
                    "user_id": uid,
                    "name": person.get("name"),
                    "avatar_url": person.get("avatar_url"),
                    "role": role,
                    "status": _status_for(row, unread),
                    "unread_count": unread,
                    "last_read_message_id": (
                        str(row.last_read_message_id) if row and row.last_read_message_id else None
                    ),
                    "last_read_at": row.last_read_at.isoformat() if row and row.last_read_at else None,
                }
            )

        # unread first, then by name — the actionable rows on top
        receipts.sort(key=lambda r: (0 if r["status"] != "read" else 1, (r["name"] or "").lower()))
        return {
            "topic_id": str(topic_id),
            "subject": topic.subject,
            "receipts": receipts,
            "read_count": sum(1 for r in receipts if r["status"] == "read"),
            "total": len(receipts),
        }


class AdminStreamReadStatusController(Controller):
    """The whole stream's read matrix — superuser only."""

    tags = ["Admin"]
    path = "/api/admin/streams"
    guards = [requires_superuser]
    dependencies = {
        "read_state_service": provide_topic_read_state_service,
    }

    @get(operation_id="AdminStreamReadStatus", path="/{stream_id:uuid}/read-status")
    async def stream_read_status(
        self,
        read_state_service: TopicReadStateService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """Member × task-topic read matrix for one stream.

        Members = direct subscribers ∪ assigned-team members ∪ owner.
        Listed topics = the stream's task topics (DMs/lobby/docs/transcripts
        never carry chat to read), newest activity first, capped. Member
        rollups count unread across ALL of the stream's task topics — the
        cap only bounds the per-topic listing.
        """
        session = read_state_service.repository.session
        stream = await session.get(m.Stream, str(stream_id))
        if stream is None:
            raise HTTPException(status_code=404, detail="Stream not found")

        # ── members ─────────────────────────────────────────────────────
        member_ids: list[str] = []
        seen: set[str] = set()

        def _add(uid: object | None) -> None:
            if uid is None:
                return
            key = str(uid)
            if key not in seen and len(seen) < RECEIPTS_MEMBER_CAP:
                seen.add(key)
                member_ids.append(key)

        _add(stream.owner_id)
        sub_rows = await session.execute(
            select(m.StreamSubscription.user_id).where(m.StreamSubscription.stream_id == str(stream_id))
        )
        for (uid,) in sub_rows.all():
            _add(uid)
        team_rows = await session.execute(
            select(m.TeamMember.user_id)
            .join(m.stream_team, m.stream_team.c.team_id == m.TeamMember.team_id)
            .where(m.stream_team.c.stream_id == str(stream_id))
        )
        for (uid,) in team_rows.all():
            _add(uid)

        # ── topics (newest activity first) ──────────────────────────────
        topic_rows = (
            await session.execute(
                select(m.Topic.id, m.Topic.subject, m.Topic.topic_type)
                .where(
                    m.Topic.stream_id == str(stream_id),
                    m.Topic.topic_type.not_in(list(NON_READ_TOPIC_TYPES)),
                )
                .order_by(m.Topic.last_activity_at.desc().nulls_last())
                .limit(READ_STATUS_TOPIC_CAP)
            )
        ).all()
        topics = [{"id": str(row.id), "subject": row.subject, "topic_type": row.topic_type} for row in topic_rows]
        listed_ids = {t["id"] for t in topics}

        # ── per-member unread (reuses the optimized rollup) ─────────────
        people_rows = (
            await session.execute(
                select(m.User.id, m.User.name, m.User.email, m.User.avatar_url).where(m.User.id.in_(member_ids))
            )
        ).all()
        people = {
            str(row.id): {"name": row.name or row.email or "Unknown", "avatar_url": row.avatar_url}
            for row in people_rows
        }

        members_out: list[dict[str, Any]] = []
        unread_by_topic: dict[str, list[str]] = {}
        # per-member unread for ALL members in ONE query (was: unread_summary()
        # per member over the stream's whole topic set — N sequential round-
        # trips that made the admin matrix crawl). Same semantics: summary
        # keys = ALL stream topics with unread (DM-safe already, no type
        # filter); intersect with the listed set for the displayed matrix.
        counts = await read_state_service.unread_counts_for_users(member_ids, stream_id=stream_id)
        for uid in member_ids:
            summary = counts.get(uid, {})
            # summary keys = ALL stream topics with unread (DM-safe already);
            # intersect with the listed set for the displayed matrix.
            unread_listed = sorted(tid for tid in summary if tid in listed_ids)
            for tid in unread_listed:
                unread_by_topic.setdefault(tid, []).append(uid)
            read_count = len(listed_ids) - len(unread_listed)
            person = people.get(uid, {})
            members_out.append(
                {
                    "user_id": uid,
                    "name": person.get("name"),
                    "avatar_url": person.get("avatar_url"),
                    "read_count": read_count,
                    "total": len(listed_ids),
                    "unread_count_all": len(summary),
                    "unread_topic_ids": unread_listed,
                }
            )

        members_out.sort(key=lambda r: (-(r["total"] - r["read_count"]), (r["name"] or "").lower()))
        return {
            "stream_id": str(stream_id),
            "stream_name": stream.name,
            "topics": topics,
            "members": members_out,
            "unread_by_topic": unread_by_topic,
        }
