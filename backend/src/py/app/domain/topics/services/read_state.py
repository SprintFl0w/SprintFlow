"""Topic read-state service (F0) + room-list activity helpers (F1)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import Subquery, and_, case, func, literal, or_, select, true
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased
from sqlalchemy.sql.elements import ColumnElement

from app.db import models as m

#: Unread counts are capped at this value. The UI renders anything above 99
#: as "99+" (``formatUnreadCount``), so the exact number is never displayed
#: — and capping turns every unread rollup into a bounded index seek
#: (``LIMIT`` window) instead of an unbounded scan of potentially thousands
#: of unread rows per topic. 100 (not 99) so ``count == 100`` still trips the
#: frontend's ``> 99`` → "99+" rendering.
UNREAD_COUNT_CAP = 100


def _private_topic_containment(topic_ref: Any, user_expr: Any) -> ColumnElement[bool]:
    """The unread-rollup privacy wall for private topics.

    DMs count only for their two participants and the self-note ("Note to
    self", ``reporter == assignee``) only for its owner — both live in the
    hidden DM host stream, so without this clause a rollup would hand out
    other people's private traffic. In-stream notes (``assignee IS NULL``)
    are stream-scoped like any topic and count normally.
    """
    return or_(
        topic_ref.topic_type.not_in(("dm", "note")),
        and_(
            topic_ref.topic_type == "dm",
            or_(topic_ref.reporter_id == user_expr, topic_ref.assignee_id == user_expr),
        ),
        and_(
            topic_ref.topic_type == "note",
            or_(topic_ref.assignee_id.is_(None), topic_ref.reporter_id == user_expr),
        ),
    )


class TopicReadStateService(service.SQLAlchemyAsyncRepositoryService[m.TopicReadState]):
    """Tracks per-user read positions and computes unread summaries.

    Unread semantics (chat-style):
    - messages sent by the user never count as unread
    - a message is unread when ``message.id > last_read_message_id``
      (UUIDv7 IDs are time-ordered)
    - ``has_mention`` matches ``@name`` / ``@username`` in unread content
    """

    class Repo(repository.SQLAlchemyAsyncRepository[m.TopicReadState]):
        """TopicReadState SQLAlchemy Repository."""

        model_type = m.TopicReadState

    repository_type = Repo

    async def mark_read(
        self,
        user_id: UUID,
        topic_id: UUID,
        last_read_message_id: UUID | None = None,
    ) -> m.TopicReadState:
        """Upsert the user's read position for a topic.

        When ``last_read_message_id`` is omitted, advances to the latest
        non-deleted message in the topic (never moves backwards).

        perf(2026-10): ONE ``INSERT .. ON CONFLICT DO UPDATE`` round-trip
        instead of the old SELECT-row-then-UPDATE (2 queries + a row write
        even when nothing moved). The conflict branch guards both columns
        with the monotonicity comparison, so a non-advancing write touches
        nothing. The returned entity carries a transient ``_advanced``
        flag (never persisted) — the controller skips the realtime
        ``topic.read`` publish for no-ops, which removes the per-message
        publish storm when many viewers mark the same busy topic read.

        Returns the state row; ``state._advanced`` tells whether the
        watermark actually moved.
        """
        if last_read_message_id is None:
            result = await self.repository.session.execute(
                select(m.Message.id)
                .where(
                    m.Message.topic_id == str(topic_id),
                    m.Message.is_deleted.is_(False),
                )
                .order_by(m.Message.created_at.desc())
                .limit(1)
            )
            last_read_message_id = result.scalar_one_or_none()

        now = datetime.now(UTC)
        watermark = str(last_read_message_id) if last_read_message_id else None
        # UUID-typed bind param: the column is UUID — a bare str literal would
        # trip asyncpg's `character varying > uuid` operator lookup.
        watermark_uuid = (
            last_read_message_id
            if isinstance(last_read_message_id, UUID)
            else UUID(last_read_message_id)
        ) if last_read_message_id else None

        if watermark is None:
            # Empty (or fully deleted) thread: just stamp the visit. A fresh
            # row carries the NULL watermark; an existing one only refreshes
            # last_read_at (there is no position to advance).
            upsert = pg_insert(m.TopicReadState).values(
                user_id=str(user_id),
                topic_id=str(topic_id),
                last_read_message_id=None,
                last_read_at=now,
            )
            if self.repository.session.bind.dialect.name == "postgresql":
                upsert = upsert.on_conflict_do_update(
                    constraint="uq_topic_read_state_user_topic",
                    set_={"last_read_at": now},
                )
            else:
                # SQLite/other test backends: the old select-then-write form.
                existing = await self.get_one_or_none(user_id=user_id, topic_id=topic_id)
                if existing is None:
                    existing = await self.create(
                        {
                            "user_id": str(user_id),
                            "topic_id": str(topic_id),
                            "last_read_message_id": None,
                            "last_read_at": now,
                        }
                    )
                else:
                    existing.last_read_at = now
                    await self.repository.update(existing)
                existing._advanced = False  # type: ignore[attr-defined]
                return existing
            row = (await self.repository.session.execute(
                upsert.returning(
                    m.TopicReadState.id,
                    m.TopicReadState.user_id,
                    m.TopicReadState.topic_id,
                    m.TopicReadState.last_read_message_id,
                    m.TopicReadState.last_read_at,
                )
            )).one()
            return self._state_from_row(row, advanced=False)

        ahead = or_(
            m.TopicReadState.last_read_message_id.is_(None),
            literal(watermark_uuid, type_=m.TopicReadState.last_read_message_id.type)
            > m.TopicReadState.last_read_message_id,
        )
        upsert = (
            pg_insert(m.TopicReadState)
            .values(
                user_id=str(user_id),
                topic_id=str(topic_id),
                last_read_message_id=watermark_uuid,
                last_read_at=now,
            )
            .on_conflict_do_update(
                constraint="uq_topic_read_state_user_topic",
                # never move backwards: both columns move together only when
                # the incoming watermark wins the comparison
                set_={
                    "last_read_message_id": case(
                        (ahead, literal(watermark_uuid, type_=m.TopicReadState.last_read_message_id.type)),
                        else_=m.TopicReadState.last_read_message_id,
                    ),
                    "last_read_at": case((ahead, now), else_=m.TopicReadState.last_read_at),
                },
            )
            .returning(
                m.TopicReadState.id,
                m.TopicReadState.user_id,
                m.TopicReadState.topic_id,
                m.TopicReadState.last_read_message_id,
                m.TopicReadState.last_read_at,
            )
        )
        try:
            row = (await self.repository.session.execute(upsert)).one()
        except IntegrityError:
            await self.repository.session.rollback()
            # The watermark FK was refused. Two distinct causes:
            #  1. RACE — the watermark is the `message.created` fanout's
            #     brand-new message and the sender's transaction has not
            #     committed yet (the fanout fires before the send request's
            #     autocommit). The row exists: wait a moment and retry the
            #     same upsert once.
            #  2. GHOST — the message was hard-deleted (delete-for-everyone)
            #     but the reader's client still holds it as its watermark
            #     and re-POSTs it on every view (prod 2026-11-27: one
            #     deleted id 500'd thousands of times over two days).
            #     The position it referred to is gone; catch up to the
            #     topic's newest message instead of failing every attempt.
            still_exists = await self.repository.session.scalar(
                select(m.Message.id).where(
                    m.Message.id == watermark_uuid,
                    m.Message.topic_id == str(topic_id),
                )
            )
            if still_exists:
                await asyncio.sleep(0.1)
                row = (await self.repository.session.execute(upsert)).one()
            else:
                return await self.mark_read(user_id=user_id, topic_id=topic_id)
        # The RETURNING row reflects POST-update values, so "advanced" is:
        # the new watermark equals what we sent (inserts always do; updates
        # only when the comparison let it through). Equal-id re-marks are
        # correctly NOT an advancement.
        advanced = str(row.last_read_message_id) == watermark if row.last_read_message_id else False
        return self._state_from_row(row, advanced=advanced)

    @staticmethod
    def _state_from_row(row: Any, advanced: bool) -> m.TopicReadState:
        """Materialize the RETURNING row as a detached entity (+ transient
        ``_advanced`` flag). Never added to a session — the upsert already
        wrote the row.
        """
        state = m.TopicReadState()
        state.id = row.id
        state.user_id = row.user_id
        state.topic_id = row.topic_id
        state.last_read_message_id = row.last_read_message_id
        state.last_read_at = row.last_read_at
        state._advanced = advanced  # type: ignore[attr-defined]
        return state

    # ── unread rollup SQL (perf 2026-10-07) ─────────────────────────────
    #
    # The original rollup joined messages to read states and counted with
    # ``(last_read_message_id IS NULL OR message.id > last_read_message_id)``
    # — a predicate the planner cannot push into an index, so EVERY summary
    # call sequential-scanned the whole ``message`` table (verified with
    # EXPLAIN on a 400k-message fixture: Parallel Seq Scan on message every
    # time). Sidebar refreshes run this per stream on every ``message.created``,
    # so the badge update lagged and the DB burned CPU on each message.
    #
    # The rewrite drives from ``topic`` (scoped, small), left-joins the
    # caller's single read-state row, and computes each topic's unread count
    # with a CASE-guarded, LIMIT-capped scalar subquery:
    #
    #   no watermark  -> count(messages of the topic)          LIMIT cap
    #   watermark     -> count(messages with id > watermark)   LIMIT cap
    #
    # Both windows are pure ``(topic_id, id)`` index ranges (see the
    # ``ix_message_topic_id_id`` migration): a caught-up topic is a 3-buffer
    # seek that touches zero rows, and a hoarded topic reads at most
    # ``UNREAD_COUNT_CAP`` rows. The mention flag gets the same treatment
    # (split by watermark presence — the OR form blocked the index again).
    # Verified: identical per-topic results on the fixture, 400k messages
    # 25-31ms/7k buffers → 16ms/3k buffers, and the old plan's cost grew
    # linearly with the message table while this one is O(topics in scope).

    @staticmethod
    def _unread_exprs(
        topic_ref: Any,
        trs_ref: Any,
        user_id_str: str,
        patterns: list[ColumnElement[bool]],
    ) -> tuple[ColumnElement[Any], ColumnElement[Any]]:
        """Build ``(unread_count, has_mention)`` scalar subqueries for one topic row.

        ``topic_ref`` / ``trs_ref`` are the driving ``topic`` /
        ``topic_read_state`` FROM elements the subqueries correlate to.
        """

        def _window(watermark: ColumnElement[bool], mention: bool) -> Subquery:
            cols: list[ColumnElement[Any]] = (
                [case((or_(*patterns), 1), else_=0).label("hm")] if mention else [literal(1).label("x")]
            )
            # correlate() is REQUIRED on the inner select: without it the
            # window re-lists topic/trs in its own FROM — a self-contained
            # join over every topic instead of a reference to the driving row.
            stmt = (
                select(*cols)
                .where(
                    m.Message.topic_id == topic_ref.id,
                    watermark,
                    m.Message.is_deleted.is_(False),
                    m.Message.sender_id != user_id_str,
                )
                .correlate(topic_ref, trs_ref)
            )
            if mention:
                # mentions scan NEWEST-first: a fresh @mention always flags
                # even when the user is deep past the count cap (a backward
                # walk of the same (topic_id, id) index — same cost).
                stmt = stmt.order_by(m.Message.id.desc())
            return stmt.limit(UNREAD_COUNT_CAP).subquery()

        def _count(window: Subquery) -> ColumnElement[Any]:
            return select(func.count()).select_from(window).correlate(topic_ref, trs_ref).scalar_subquery()

        def _mention(window: Subquery) -> ColumnElement[Any]:
            return (
                select(func.coalesce(func.max(window.c.hm), 0))
                .select_from(window)
                .correlate(topic_ref, trs_ref)
                .scalar_subquery()
            )

        no_watermark = literal(True)
        with_watermark = m.Message.id > trs_ref.last_read_message_id

        unread_count = case(
            (trs_ref.last_read_message_id.is_(None), _count(_window(no_watermark, mention=False))),
            else_=_count(_window(with_watermark, mention=False)),
        )
        has_mention = case(
            (trs_ref.last_read_message_id.is_(None), _mention(_window(no_watermark, mention=True))),
            else_=_mention(_window(with_watermark, mention=True)),
        )
        return unread_count, has_mention

    @staticmethod
    def _mention_patterns(user: m.User | None) -> list[ColumnElement[bool]]:
        """``@<username>`` / ``@<name>`` ILIKE matchers for one user."""
        if user is None:
            return []
        needles = [n for n in (user.username, user.name) if n]
        patterns: list[ColumnElement[bool]] = []
        for needle in needles:
            escaped = needle.replace("%", r"\%").replace("_", r"\_")
            patterns.append(m.Message.content.ilike(f"%@{escaped}%", escape="\\"))
        return patterns

    async def unread_summary(
        self,
        user_id: UUID,
        stream_id: UUID | None = None,
        topic_ids: list[UUID] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Unread counts + mention flags per topic for one user.

        Returns ``{topic_id: {"unread_count": int, "has_mention": bool,
        "last_read_message_id": str | None}}``. Only topics with unread
        messages appear; absent topic id means fully read.

        ``unread_count`` is capped at :data:`UNREAD_COUNT_CAP` — the UI
        renders the overflow as "99+", so badges are unaffected.
        """
        user_id_str = str(user_id)
        # perf(2026-11): UUID pk — str pks never hit the identity map
        from app.lib.utils.pk import coerce_pk

        user = await self.repository.session.get(m.User, coerce_pk(user_id_str))
        patterns = self._mention_patterns(user)

        topic_ref = aliased(m.Topic)
        trs_ref = aliased(m.TopicReadState)
        unread_count, has_mention = self._unread_exprs(topic_ref, trs_ref, user_id_str, patterns)

        stmt = (
            select(
                topic_ref.id.label("topic_id"),
                unread_count.label("unread_count"),
                has_mention.label("has_mention"),
                trs_ref.last_read_message_id.label("last_read_message_id"),
            )
            .select_from(topic_ref)
            .join(
                trs_ref,
                and_(
                    trs_ref.topic_id == topic_ref.id,
                    trs_ref.user_id == user_id_str,
                ),
                isouter=True,
            )
        )
        # DM privacy: a topic the caller is not part of never appears (the
        # aggregate used to hand out other people's DM traffic — see the
        # notes below; the containment lives on the driving topic row now).
        # Self-notes count only for their owner (same hidden container).
        stmt = stmt.where(_private_topic_containment(topic_ref, user_id_str))
        if stream_id is not None:
            stmt = stmt.where(topic_ref.stream_id == str(stream_id))
        if topic_ids:
            stmt = stmt.where(topic_ref.id.in_([str(t) for t in topic_ids]))

        rows = await self.repository.session.execute(stmt)
        out: dict[str, dict[str, Any]] = {}
        for topic_id, count, mention, last_read_message_id in rows.all():
            n = min(int(count or 0), UNREAD_COUNT_CAP)
            if n <= 0:
                continue  # fully read — only Python filters, SQL stays seek-only
            out[str(topic_id)] = {
                "unread_count": n,
                "has_mention": bool(mention),
                "last_read_message_id": str(last_read_message_id) if last_read_message_id else None,
            }
        return out

    async def unread_counts_by_stream(
        self,
        user_id: UUID,
        stream_ids: list[UUID],
        exclude_topic_types: tuple[str, ...] = ("transcript",),
    ) -> dict[str, int]:
        """The caller's unread message count per stream (sidebar badge).

        Same sargable shape as :meth:`unread_summary` (per-topic capped
        index seeks instead of a whole-table scan), rolled up per stream.
        DM threads count only for their participants.

        The LOBBY counts (2026-10 user request): its topic read-state is
        advanced on every lobby visit (StreamLobby → ``markRead``) and by
        stream Read-all, so lobby unread always clears — the old
        "visits never advance the lobby, so it badges forever" concern is
        gone. TRANSCRIPTS stay excluded: they are call artifacts with no
        mark-read path at all (``NON_READ_TOPIC_TYPES``), so counting them
        would badge the stream permanently.
        """
        if not stream_ids:
            return {}
        user_id_str = str(user_id)
        # perf(2026-11): UUID pk — str pks never hit the identity map
        from app.lib.utils.pk import coerce_pk

        user = await self.repository.session.get(m.User, coerce_pk(user_id_str))
        patterns = self._mention_patterns(user)

        topic_ref = aliased(m.Topic)
        trs_ref = aliased(m.TopicReadState)
        unread_count, _mention = self._unread_exprs(topic_ref, trs_ref, user_id_str, patterns)

        conds: list[ColumnElement[bool]] = [
            topic_ref.stream_id.in_([str(s) for s in stream_ids]),
            # DM privacy: a caller who is not part of a DM thread never
            # contributes to any stream rollup through it; the self-note
            # counts only for its owner (same hidden container).
            _private_topic_containment(topic_ref, user_id_str),
        ]
        if exclude_topic_types:
            # never badge on surfaces nobody reads as chat
            conds.append(topic_ref.topic_type.not_in(list(exclude_topic_types)))

        per_topic = (
            select(
                topic_ref.stream_id.label("stream_id"),
                unread_count.label("n"),
            )
            .select_from(topic_ref)
            .join(
                trs_ref,
                and_(
                    trs_ref.topic_id == topic_ref.id,
                    trs_ref.user_id == user_id_str,
                ),
                isouter=True,
            )
            .where(*conds)
            .subquery()
        )
        stmt = select(
            per_topic.c.stream_id,
            func.sum(per_topic.c.n).label("n"),
        ).group_by(per_topic.c.stream_id)

        rows = await self.repository.session.execute(stmt)
        return {str(row.stream_id): int(row.n or 0) for row in rows if int(row.n or 0) > 0}

    async def unread_counts_for_users(
        self,
        user_ids: list[str],
        topic_ids: list[UUID | str] | None = None,
        stream_id: UUID | str | None = None,
    ) -> dict[str, dict[str, int]]:
        """Batched per-user unread counts — {user_id: {topic_id: count}}.

        Read-receipt surfaces need the SAME rollup for MANY users at once
        (the receipts audience, the admin read matrix). Calling
        :meth:`unread_summary` per user is an N+1: N sequential round-trips,
        N query plans, N user fetches — with a ~50-member audience that is
        the visible ~1s lag on the receipts UI. This method computes every
        user's counts in ONE query: the driving rows are (user × topic)
        pairs from a join over ``user``, and each row's count is the same
        CASE-guarded, LIMIT-capped index-range window the single-user
        rollup uses, correlated to that row's topic / read-state / user.

        Semantics match :meth:`unread_summary` exactly:
        - the user's own messages never count as unread
        - no read-state row ⇒ everything unread; else ``id > watermark``
        - counts cap at :data:`UNREAD_COUNT_CAP`
        - DM privacy is per summarized user (a DM only appears for its two
          participants)
        - only topics with ``count > 0`` are returned (absent = fully read)

        ``has_mention`` is intentionally NOT computed — the receipts and
        read-matrix surfaces never consume it (status/unread-count only),
        and dropping the mention window halves the per-row seek work.

        One of ``topic_ids`` / ``stream_id`` is REQUIRED: an unbounded
        user×topic cross product is never a query this method should plan.
        """
        if not user_ids or (topic_ids is None and stream_id is None):
            return {}

        users_ref = aliased(m.User)
        topic_ref = aliased(m.Topic)
        trs_ref = aliased(m.TopicReadState)

        def _window(watermark: ColumnElement[bool]) -> Subquery:
            stmt = (
                select(literal(1).label("x"))
                .where(
                    m.Message.topic_id == topic_ref.id,
                    watermark,
                    m.Message.is_deleted.is_(False),
                    m.Message.sender_id != users_ref.id,
                )
                # correlate() REQUIRED (see _unread_exprs): pin the window to
                # THIS driving row's topic/read-state/user, not a self-join.
                .correlate(topic_ref, trs_ref, users_ref)
            )
            return stmt.limit(UNREAD_COUNT_CAP).subquery()

        def _count(window: Subquery) -> ColumnElement[Any]:
            return select(func.count()).select_from(window).correlate(topic_ref, trs_ref, users_ref).scalar_subquery()

        no_watermark = literal(True)
        with_watermark = m.Message.id > trs_ref.last_read_message_id
        unread_count = case(
            (trs_ref.last_read_message_id.is_(None), _count(_window(no_watermark))),
            else_=_count(_window(with_watermark)),
        )

        stmt = (
            select(
                users_ref.id.label("user_id"),
                topic_ref.id.label("topic_id"),
                unread_count.label("n"),
            )
            .select_from(users_ref)
            # no FK joins user→topic — the scope predicate is the ON clause
            .join(topic_ref, true())
            .join(
                trs_ref,
                and_(
                    trs_ref.topic_id == topic_ref.id,
                    trs_ref.user_id == users_ref.id,
                ),
                isouter=True,
            )
            .where(
                users_ref.id.in_(user_ids),
                # DM privacy, per summarized user (same shape as unread_summary);
                # self-notes count only for their owner.
                _private_topic_containment(topic_ref, users_ref.id),
            )
        )
        if stream_id is not None:
            stmt = stmt.where(topic_ref.stream_id == str(stream_id))
        if topic_ids:
            stmt = stmt.where(topic_ref.id.in_([str(t) for t in topic_ids]))

        rows = await self.repository.session.execute(stmt)
        out: dict[str, dict[str, int]] = {}
        for uid, tid, n in rows.all():
            count = min(int(n or 0), UNREAD_COUNT_CAP)
            if count <= 0:
                continue  # fully read — absent keys mean caught up
            out.setdefault(str(uid), {})[str(tid)] = count
        return out

    async def last_message_info(self, topic_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Latest non-deleted message per topic (F1 room-list preview).

        Returns ``{topic_id: {"last_message_at", "last_message_preview",
        "last_message_sender_id", "last_message_sender_name"}}``.
        """
        if not topic_ids:
            return {}
        ranked = (
            select(
                m.Message.topic_id,
                m.Message.id,
                m.Message.content,
                m.Message.sender_id,
                m.Message.created_at,
                func.row_number()
                .over(partition_by=m.Message.topic_id, order_by=m.Message.created_at.desc())
                .label("rn"),
            )
            .where(
                m.Message.topic_id.in_(topic_ids),
                m.Message.is_deleted.is_(False),
            )
            .subquery()
        )
        stmt = select(ranked).where(ranked.c.rn == 1)
        rows = (await self.repository.session.execute(stmt)).all()

        sender_ids = {str(row.sender_id) for row in rows}
        senders: dict[str, str] = {}
        if sender_ids:
            user_rows = await self.repository.session.execute(
                select(m.User.id, m.User.name).where(m.User.id.in_(sender_ids))
            )
            # Display name = profile name only — username is for login/
            # mentions and must never surface as a person's name.
            for uid, name in user_rows.all():
                senders[str(uid)] = name or "Unknown"

        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            out[str(row.topic_id)] = {
                "last_message_id": str(row.id),
                "last_message_at": row.created_at.isoformat() if row.created_at else None,
                "last_message_preview": (row.content or "")[:140],
                "last_message_sender_id": str(row.sender_id),
                "last_message_sender_name": senders.get(str(row.sender_id), "Unknown"),
            }
        return out
