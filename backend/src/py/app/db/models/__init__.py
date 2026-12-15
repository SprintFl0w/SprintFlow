"""Database models for SprintFlow."""

from __future__ import annotations

from app.db.models._attachment import Attachment
from app.db.models._audit_log import AuditLog
from app.db.models._bot import Bot
from app.db.models._checkin_prompt import CheckinPrompt
from app.db.models._doc_topic_ref import DocTopicRef
from app.db.models._dm_thread_state import DmThreadState
from app.db.models._email_verification_token import EmailVerificationToken
from app.db.models._message import Message
from app.db.models._message_reaction import MessageReaction
from app.db.models._monthly_payroll import MonthlyPayroll
from app.db.models._muted_stream import MutedStream
from app.db.models._moderation_warning import ModerationWarning
from app.db.models._notification import Notification
from app.db.models._oauth_account import UserOAuthAccount
from app.db.models._password_reset_token import PasswordResetToken
from app.db.models._payroll_bank_account import PayrollBankAccount
from app.db.models._payroll_employee import PayrollEmployee
from app.db.models._payslip import Payslip
from app.db.models._pinned_message import PinnedMessage
from app.db.models._pinned_stream import PinnedStream
from app.db.models._points_award import PointsAward
from app.db.models._refresh_token import RefreshToken
from app.db.models._agent_scheduled_job import AgentScheduledJob
from app.db.models._role import Role
from app.db.models._scheduled_message import ScheduledMessage
from app.db.models._saved_item import SavedItem
from app.db.models._sprint import Sprint
from app.db.models._sprinty_session import SprintySession
from app.db.models._stream import Stream
from app.db.models._stream_ban import StreamBan
from app.db.models._stream_library_item import StreamLibraryItem
from app.db.models._stream_lobby_read_state import StreamLobbyReadState
from app.db.models._stream_pin import StreamPin
from app.db.models._stream_subscription import StreamSubscription
from app.db.models._stream_team import stream_team
from app.db.models._stream_user_restriction import StreamUserRestriction
from app.db.models._system_setting import SystemSetting
from app.db.models._tag import Tag
from app.db.models._task_activity import TaskActivity
from app.db.models._team import Team
from app.db.models._team_invitation import TeamInvitation
from app.db.models._team_member import TeamMember
from app.db.models._team_rejoin_request import TeamRejoinRequest
from app.db.models._team_roles import TeamRoles
from app.db.models._time_entry import TimeEntry
from app.db.models._custom_bot import CustomBot
from app.db.models._classroom import (
    Attendance,
    ClassroomLesson,
    Quiz,
    QuizAttempt,
    QuizQuestion,
    ScoreLedger,
)
from app.db.models._topic import Topic, topic_tags
from app.db.models._topic_read_state import TopicReadState
from app.db.models._topic_relation import TopicRelation
from app.db.models._user import User
from app.db.models._user_role import UserRole
from app.db.models._webhook_delivery import WebhookDelivery

__all__ = (
    "AgentScheduledJob",
    "Attachment",
    "AuditLog",
    "Bot",
    "CheckinPrompt",
    "DocTopicRef",
    "DmThreadState",
    "EmailVerificationToken",
    "Message",
    "MessageReaction",
    "ModerationWarning",
    "MonthlyPayroll",
    "MutedStream",
    "Notification",
    "PasswordResetToken",
    "PayrollBankAccount",
    "PayrollEmployee",
    "Payslip",
    "PinnedMessage",
    "PinnedStream",
    "PointsAward",
    "RefreshToken",
    "Role",
    "SavedItem",
    "ScheduledMessage",
    "Sprint",
    "SprintySession",
    "Stream",
    "StreamBan",
    "StreamLibraryItem",
    "StreamLobbyReadState",
    "StreamPin",
    "StreamSubscription",
    "StreamUserRestriction",
    "SystemSetting",
    "Tag",
    "TaskActivity",
    "Team",
    "TeamInvitation",
    "TeamMember",
    "TeamRejoinRequest",
    "TeamRoles",
    "TimeEntry",
    "CustomBot",
    "Topic",
    "topic_tags",
    "TopicReadState",
    "TopicRelation",
    "User",
    "UserOAuthAccount",
    "UserRole",
    "WebhookDelivery",
    "stream_team",
)
