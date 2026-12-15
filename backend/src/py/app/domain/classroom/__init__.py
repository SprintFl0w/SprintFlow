"""Classroom edition — domain package (docs/EDITIONS.md §1 contract)."""

from app.domain.classroom.policy import (
    CLASSROOM_SETTINGS_KEY,
    ClassroomSettings,
    classroom_enabled,
    classroom_enabled_for_stream,
    get_classroom_settings,
    set_classroom_settings,
)
from app.domain.classroom.services.attendance import AttendanceService
from app.domain.classroom.services.quizzes import QuizError, QuizService

__all__ = (
    "CLASSROOM_SETTINGS_KEY",
    "AttendanceService",
    "ClassroomSettings",
    "QuizError",
    "QuizService",
    "classroom_enabled",
    "classroom_enabled_for_stream",
    "get_classroom_settings",
    "set_classroom_settings",
)
