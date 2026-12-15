"""Background job for sending notification digests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from structlog import get_logger

from app.db import models as m

if TYPE_CHECKING:
    from saq.types import Context

logger = get_logger()


async def send_notification_digest(_: Context) -> dict[str, int]:
    """Send daily notification digest to users.

    This job runs daily at 9 AM to summarize user activity.

    Returns:
        Summary of digests sent
    """
    now = datetime.now(UTC)
    yesterday = now - timedelta(days=1)
    digest_sent = 0

    # Get all active users
    # NOTE: kept verbatim — `find` does not exist on the SQLAlchemy models
    # (SQLModel-era leftover), so this registered daily job fails today.
    # Making it query correctly would START sending org-wide digest emails,
    # a behavior change that is out of scope for the typing cleanup.
    users = await m.User.find(m.User.is_active).all()  # type: ignore[attr-defined]  # pre-existing broken API — see note above

    for user in users:
        if not user.email:
            continue

        # Get user's activities from yesterday
        activities = await m.TaskActivity.find(  # type: ignore[attr-defined]  # pre-existing broken API — see note above
            m.TaskActivity.user_id == user.id,
            m.TaskActivity.created_at >= yesterday,
            m.TaskActivity.created_at <= now,
        ).all()

        if activities:
            # Send digest email
            try:
                await send_digest_email(user, activities)
                digest_sent += 1
                await logger.ainfo(
                    "Notification digest sent",
                    user_id=user.id,
                    activity_count=len(activities),
                )
            except Exception as e:  # noqa: BLE001 — one user's failed digest must not abort the remaining users
                await logger.aerror(
                    "Failed to send digest",
                    user_id=user.id,
                    error=str(e),
                )

    result = {"digest_sent": digest_sent}
    await logger.ainfo("Notification digest job complete", **result)
    return result


async def send_digest_email(user: m.User, activities: list[m.TaskActivity]) -> None:
    """Send a notification digest email to a user.

    Args:
        user: User to send digest to
        activities: List of activities to include in digest
    """
    # not explicitly exported by the module; call kept verbatim (pre-existing broken job — see send_notification_digest)
    from app.lib.email.service import EmailService  # type: ignore[attr-defined]

    email_service = EmailService()  # type: ignore[call-arg]  # EmailService now requires an EmailConfig; job kept verbatim (pre-existing broken job)

    subject = f"📬 Your SprintFlow Activity Digest - {datetime.now().strftime('%Y-%m-%d')}"  # noqa: DTZ005 — keeps the historical naive-local-date subject (a tz would shift the date near midnight)

    activity_list = [f"- {activity.activity_type}: {activity.field_changed or 'N/A'}" for activity in activities]

    body = f"""
Hi {user.name or "there"},

Here's your daily activity digest for SprintFlow:

**Recent Activities ({len(activities)} total):**

{chr(10).join(activity_list)}

Keep up the great work!

Best regards,
SprintFlow Team
    """

    await email_service.send(  # type: ignore[attr-defined]  # EmailService exposes send_email/send_messages, not send; call kept verbatim (pre-existing broken job — see send_notification_digest)
        to=[user.email],
        subject=subject,
        html=body,
    )


__all__ = ["send_notification_digest"]
