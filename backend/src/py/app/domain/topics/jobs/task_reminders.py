"""Background jobs for task reminders and notifications.

⚠️ PRE-EXISTING RUNTIME BUG (2026-10-04 audit, unchanged here on purpose):
both jobs are registered as hourly/daily SAQ cron jobs (``app/lib/settings.py``)
but call Active-Record APIs the models do not have (``Model.find``,
``activity.save``) and an ``EmailService`` constructor/``send`` API that
lib/email does not implement (it exposes ``send_email`` via ``AppEmailService``).
Every scheduled execution raises ``AttributeError``/``TypeError`` at the first
model query. Fixing them would CHANGE runtime behavior (crash → actually
sending mail), which this typecheck-only pass must not do — so the broken
call sites carry reasoned ``type: ignore`` comments instead. See the
refactor report; a dedicated fix task should rewrite these against the
repository/service layer.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, cast

from structlog import get_logger

from app.db import models as m
from app.lib.email.service import EmailService  # type: ignore[attr-defined]  # plugin-hook-only re-export

if TYPE_CHECKING:
    from saq.types import Context

logger = get_logger()


async def send_task_reminders(_: Context) -> dict[str, int]:
    """Send reminder emails for tasks due within 24 hours.

    This job runs hourly to notify users about upcoming task deadlines.

    Returns:
        Summary of emails sent
    """
    now = datetime.now(UTC)
    cutoff = now + timedelta(hours=24)
    reminder_sent = 0

    # Get all topics with due dates in the next 24 hours
    # (pre-existing bug: no Model.find Active-Record API — see module docstring)
    topics = await m.Topic.find(  # type: ignore[attr-defined]  # pre-existing broken Active-Record call; see module docstring
        m.Topic.due_date.is_not(None),
        m.Topic.due_date <= cutoff,
        m.Topic.status != "completed",
        m.Topic.status != "cancelled",
    ).all()

    for topic in topics:
        # Get assignee if exists
        if topic.assignee_id:
            user = await m.User.find(m.User.id == topic.assignee_id).first()  # type: ignore[attr-defined]  # pre-existing broken Active-Record call; see module docstring
            if user and user.email:
                # Send reminder email
                try:
                    await send_reminder_email(user, topic)
                    reminder_sent += 1
                    await logger.ainfo(
                        "Task reminder sent",
                        user_id=user.id,
                        topic_id=topic.id,
                        task_id=topic.task_id,
                    )
                except Exception as e:  # noqa: BLE001  # cron job: log-and-continue is intentional
                    await logger.aerror(
                        "Failed to send task reminder",
                        user_id=user.id,
                        topic_id=topic.id,
                        error=str(e),
                    )

    result = {"reminder_sent": reminder_sent}
    await logger.ainfo("Task reminder job complete", **result)
    return result


async def check_overdue_tasks(_: Context) -> dict[str, int]:
    """Check for overdue tasks and update their status.

    This job runs daily to identify overdue tasks.

    Returns:
        Summary of overdue tasks found
    """
    now = datetime.now(UTC)
    overdue_count = 0

    # Get all overdue topics
    # (pre-existing bug: no Model.find Active-Record API — see module docstring)
    topics = await m.Topic.find(  # type: ignore[attr-defined]  # pre-existing broken Active-Record call; see module docstring
        m.Topic.due_date.is_not(None),
        m.Topic.due_date < now,
        m.Topic.status != "completed",
        m.Topic.status != "cancelled",
    ).all()

    for topic in topics:
        # Create activity log for overdue status
        activity = m.TaskActivity(
            topic_id=topic.id,
            user_id=None,  # System action
            activity_type="overdue_check",
            field_changed="status",
            old_value=topic.status,
            new_value="blocked",  # Mark as blocked when overdue
        )
        await activity.save()  # type: ignore[attr-defined]  # pre-existing broken Active-Record call; see module docstring
        overdue_count += 1

        await logger.ainfo(
            "Task marked overdue",
            topic_id=topic.id,
            task_id=topic.task_id,
            due_date=topic.due_date,
        )

    result = {"overdue_count": overdue_count}
    await logger.ainfo("Overdue task check complete", **result)
    return result


async def send_reminder_email(user: m.User, topic: m.Topic) -> None:
    """Send a task reminder email to a user.

    Args:
        user: User to send reminder to
        topic: Task/topic to remind about
    """

    email_service = EmailService()  # type: ignore[call-arg]  # pre-existing bug: EmailService requires EmailConfig; see module docstring

    subject = f"⏰ Task Reminder: {topic.task_id or 'Task'} due soon"

    task_status_map = {
        "not_started": "not started yet",
        "in_progress": "in progress",
        "checked-in": "checked in",
        "completed": "completed",
        "blocked": "blocked",
        "cancelled": "cancelled",
    }
    status_text = task_status_map.get(topic.status, topic.status)

    body = f"""
Hi {user.name or "there"},

This is a reminder that you have a task coming up:

**Task**: {topic.task_id or "TBD"}
**Subject**: {topic.subject}
**Due**: {cast("datetime", topic.due_date).strftime("%Y-%m-%d %H:%M")} UTC
**Status**: {status_text}

Please make sure to complete this task on time.

Best regards,
SprintFlow Team
    """

    await email_service.send(  # type: ignore[attr-defined]  # pre-existing bug: no EmailService.send API; see module docstring
        to=[user.email],
        subject=subject,
        html=body,
    )


__all__ = ["check_overdue_tasks", "send_task_reminders"]
