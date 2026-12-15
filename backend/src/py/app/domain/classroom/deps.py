"""Classroom domain dependencies — DI providers (create_service_provider pattern)."""

from __future__ import annotations

from app.domain.classroom.services.attendance import AttendanceService
from app.domain.classroom.services.quizzes import QuizService
from app.lib.deps import create_service_provider

provide_attendance_service = create_service_provider(AttendanceService)
provide_quiz_service = create_service_provider(QuizService)

__all__ = (
    "provide_attendance_service",
    "provide_quiz_service",
)
