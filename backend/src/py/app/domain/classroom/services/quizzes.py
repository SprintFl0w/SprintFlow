"""Quiz engine — launch, answer, grade, append-only score ledger.

Gradebook contract (docs/EDITIONS.md §3): the ScoreLedger is
append-only. Grading INSERTs; corrections INSERT a superseding row; nothing
is updated or deleted. The gamification ``points`` system is NEVER touched
here — participation currency and academic records are different ledgers
with different immutability.

Privacy contract: ``correct_index`` and grading verdicts ride LECTURER
channels only. The student payload exposes prompt/options only, and the
verdict arrives on the student channel only AFTER the quiz closes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog
from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import select

from app.db import models as m

if TYPE_CHECKING:
    from uuid import UUID

logger = structlog.get_logger()


class QuizError(Exception):
    """Validation refusal for quiz lifecycle operations."""


class QuizService(service.SQLAlchemyAsyncRepositoryService[m.Quiz]):
    """Quiz lifecycle + grading + ledger writes."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.Quiz]):
        model_type = m.Quiz

    repository_type = Repo

    # ── lifecycle ────────────────────────────────────────────────────────

    async def create_quiz(
        self,
        *,
        topic_id: UUID,
        title: str,
        questions: list[dict[str, Any]],
        created_by: UUID,
        auto_close_seconds: int | None = None,
    ) -> m.Quiz:
        """Create a draft quiz with its questions (correct_index included —
        never sent to students)."""
        if not questions:
            msg = "A quiz needs at least one question"
            raise QuizError(msg)
        quiz = m.Quiz(
            topic_id=str(topic_id),
            title=(title or "Quiz").strip()[:200],
            created_by=str(created_by),
            status="draft",
            auto_close_seconds=auto_close_seconds,
        )
        self.repository.session.add(quiz)
        await self.repository.session.flush()
        for i, q in enumerate(questions):
            opts = [str(o) for o in (q.get("options") or [])]
            correct = int(q.get("correct_index", 0))
            if not opts or not (0 <= correct < len(opts)):
                msg = f"Question {i + 1}: options must include the correct index"
                raise QuizError(msg)
            self.repository.session.add(
                m.QuizQuestion(
                    quiz_id=str(quiz.id),
                    position=i,
                    prompt=str(q.get("prompt", "")).strip(),
                    options=opts,
                    correct_index=correct,
                    points=int(q.get("points", 0) or 0),
                )
            )
        await self.repository.session.commit()
        return quiz

    async def open_quiz(self, quiz_id: UUID, *, actor_id: UUID) -> m.Quiz:
        """draft → live. Students may answer while live."""
        quiz = await self.get(quiz_id)
        if quiz.status not in ("draft",):
            msg = f"Quiz is {quiz.status}, cannot open"
            raise QuizError(msg)
        quiz.status = "live"
        quiz.opened_at = datetime.now(UTC)
        await self.repository.session.commit()
        await logger.ainfo("classroom.quiz_opened", quiz_id=str(quiz_id), actor=str(actor_id))
        return quiz

    async def close_quiz(self, quiz_id: UUID, *, actor_id: UUID | None = None) -> dict[str, Any]:
        """live → closed: grade all attempts, write the ledger (idempotent —
        a second close finds no gradeable questions), return the summary."""
        quiz = await self.get(quiz_id)
        if quiz.status == "closed":
            return {"closed": True, "graded": 0}
        if quiz.status != "live":
            msg = f"Quiz is {quiz.status}, cannot close"
            raise QuizError(msg)
        quiz.status = "closed"
        quiz.closed_at = datetime.now(UTC)
        await self.repository.session.commit()

        graded = await self._grade_quiz(quiz, graded_by=actor_id)
        await logger.ainfo("classroom.quiz_closed", quiz_id=str(quiz_id), graded=graded)
        return {"closed": True, "graded": graded}

    async def _grade_quiz(self, quiz: m.Quiz, *, graded_by: UUID | None) -> int:
        """Write one ledger row per (question, student) attempt — insert only."""
        questions = (
            await self.repository.session.execute(
                select(m.QuizQuestion).where(m.QuizQuestion.quiz_id == quiz.id)
            )
        ).scalars().all()
        graded = 0
        for q in questions:
            attempts = (
                await self.repository.session.execute(
                    select(m.QuizAttempt).where(m.QuizAttempt.question_id == q.id)
                )
            ).scalars().all()
            for a in attempts:
                already = (
                    await self.repository.session.execute(
                        select(m.ScoreLedger).where(
                            m.ScoreLedger.topic_id == quiz.topic_id,
                            m.ScoreLedger.student_id == a.student_id,
                            m.ScoreLedger.question_id == q.id,
                        )
                    )
                ).scalar_one_or_none()
                if already is not None:
                    continue  # idempotent grading
                # grade HERE: correctness was never stored on submit
                # (student payloads must not leak it) — computed at close.
                correct = a.answer_index == q.correct_index
                a.correct = correct
                self.repository.session.add(
                    m.ScoreLedger(
                        topic_id=str(quiz.topic_id),
                        student_id=a.student_id,
                        question_id=q.id,
                        points=float(q.points) if correct else 0.0,
                        max_points=float(q.points),
                        reason="quiz_correct" if correct else "quiz_incorrect",
                        graded_by=str(graded_by) if graded_by else None,
                    )
                )
                graded += 1
        await self.repository.session.commit()
        return graded

    # ── answering (student side) ─────────────────────────────────────────

    async def submit_answer(self, *, question_id: UUID, student_id: UUID, answer_index: int) -> None:
        """Record/replace the student's answer while the quiz is LIVE.
        Correctness is evaluated at close-time grading (never leaked here)."""
        q = await self.repository.session.get(m.QuizQuestion, str(question_id))
        if q is None:
            msg = "Question not found"
            raise QuizError(msg)
        quiz = await self.repository.session.get(m.Quiz, q.quiz_id)
        if quiz is None or quiz.status != "live":
            msg = "Quiz is not open for answers"
            raise QuizError(msg)
        if not (0 <= answer_index < len(q.options or [])):
            msg = "Answer index out of range"
            raise QuizError(msg)
        attempt = (
            await self.repository.session.execute(
                select(m.QuizAttempt).where(
                    m.QuizAttempt.question_id == str(question_id),
                    m.QuizAttempt.student_id == str(student_id),
                )
            )
        ).scalar_one_or_none()
        if attempt is None:
            attempt = m.QuizAttempt(
                question_id=str(question_id),
                student_id=str(student_id),
                answer_index=answer_index,
                answered_at=datetime.now(UTC),
            )
            self.repository.session.add(attempt)
        else:
            attempt.answer_index = answer_index
            attempt.answered_at = datetime.now(UTC)
        await self.repository.session.commit()

    # ── reads ────────────────────────────────────────────────────────────

    async def list_for_lesson(self, topic_id: UUID) -> list[dict[str, Any]]:
        """Quiz index for one lesson — id/title/status only (no questions,
        no answers, no tallies). Powers the lesson's quiz discovery for
        BOTH sides: students learn a quiz went live; lecturers recover
        their authored list after a reload."""
        rows = (
            await self.repository.session.execute(
                select(m.Quiz)
                .where(m.Quiz.topic_id == str(topic_id))
                .order_by(m.Quiz.created_at)
            )
        ).scalars().all()
        return [
            {
                "id": str(q.id),
                "title": q.title,
                "status": q.status,
                "auto_close_seconds": q.auto_close_seconds,
                "opened_at": q.opened_at.isoformat() if q.opened_at else None,
                "closed_at": q.closed_at.isoformat() if q.closed_at else None,
            }
            for q in rows
        ]

    async def student_view(self, quiz_id: UUID, student_id: UUID) -> dict[str, Any]:
        """The STUDENT payload: questions without correct_index, own answers,
        verdicts only after close."""
        quiz = await self.get(quiz_id)
        questions = (
            await self.repository.session.execute(
                select(m.QuizQuestion).where(m.QuizQuestion.quiz_id == quiz.id).order_by(m.QuizQuestion.position)
            )
        ).scalars().all()
        closed = quiz.status == "closed"
        out_q = []
        for q in questions:
            item: dict[str, Any] = {
                "id": str(q.id),
                "position": q.position,
                "prompt": q.prompt,
                "options": q.options,
                "points": q.points,
            }
            attempt = (
                await self.repository.session.execute(
                    select(m.QuizAttempt).where(
                        m.QuizAttempt.question_id == q.id,
                        m.QuizAttempt.student_id == str(student_id),
                    )
                )
            ).scalar_one_or_none()
            if attempt is not None:
                item["my_answer"] = attempt.answer_index
                if closed:
                    item["correct"] = attempt.correct
            elif closed:
                item["correct"] = False
            out_q.append(item)
        return {
            "id": str(quiz.id),
            "title": quiz.title,
            "status": quiz.status,
            "questions": out_q,
        }

    async def lecturer_view(self, quiz_id: UUID) -> dict[str, Any]:
        """The LECTURER payload: everything, plus live answer tallies."""
        quiz = await self.get(quiz_id)
        questions = (
            await self.repository.session.execute(
                select(m.QuizQuestion).where(m.QuizQuestion.quiz_id == quiz.id).order_by(m.QuizQuestion.position)
            )
        ).scalars().all()
        out_q = []
        for q in questions:
            attempts = (
                await self.repository.session.execute(
                    select(m.QuizAttempt).where(m.QuizAttempt.question_id == q.id)
                )
            ).scalars().all()
            tally: dict[str, int] = {}
            for a in attempts:
                key = str(a.answer_index)
                tally[key] = tally.get(key, 0) + 1
            out_q.append(
                {
                    "id": str(q.id),
                    "position": q.position,
                    "prompt": q.prompt,
                    "options": q.options,
                    "correct_index": q.correct_index,
                    "points": q.points,
                    "answers": len(attempts),
                    "tally": tally,
                }
            )
        return {
            "id": str(quiz.id),
            "title": quiz.title,
            "status": quiz.status,
            "topic_id": str(quiz.topic_id),
            "questions": out_q,
        }

    async def score_summary(self, topic_id: UUID) -> dict[str, Any]:
        """Latest-score rollup per student for one lesson (resolves the
        supersede chain by taking the newest row per question)."""
        rows = (
            await self.repository.session.execute(
                select(m.ScoreLedger)
                .where(m.ScoreLedger.topic_id == str(topic_id))
                .order_by(m.ScoreLedger.created_at)
            )
        ).scalars().all()
        by_student: dict[str, dict[str, float]] = {}
        for r in rows:
            slot = by_student.setdefault(r.student_id, {"points": 0.0, "max": 0.0})
            # recompute from scratch per student: replay rows in order,
            # superseding rows replace their predecessor's contribution
            slot["_rows"] = slot.get("_rows", []) + [r]
        # resolve chains per (student, question)
        totals: dict[str, dict[str, float]] = {}
        for student, data in by_student.items():
            latest: dict[str | None, m.ScoreLedger] = {}
            superseded: set[str] = set()
            for r in data["_rows"]:
                if r.supersedes_id:
                    superseded.add(r.supersedes_id)
                latest[r.question_id] = r
            p = 0.0
            mx = 0.0
            for qid, r in latest.items():
                if r.id in superseded:
                    continue
                p += float(r.points)
                mx += float(r.max_points)
            totals[student] = {"points": p, "max": mx}
        return {"topic_id": str(topic_id), "students": totals}
