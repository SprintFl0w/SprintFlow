"""Comprehensive tests for Chat/Message functionality.

Tests cover:
1. Creating/sending new messages
2. Creating tasks from slash commands
3. Updating tasks via slash commands (/status, /progress, /priority, /assign, /due)
4. Updating/editing messages
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Stream, TaskActivity, Topic, User
from app.domain.messages.schemas import MessageCreate
from app.domain.messages.services import MessageService
from app.lib.utils.slash_commands import parse_slash_command

pytestmark = [pytest.mark.anyio, pytest.mark.integration, pytest.mark.messages, pytest.mark.chat]


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
async def message_service(session: AsyncSession) -> MessageService:
    """Create MessageService instance for testing."""
    return MessageService(session)


@pytest.fixture
async def test_user(session: AsyncSession) -> User:
    """Create a test user."""
    user = User(
        email=f"testuser{uuid4().hex[:8]}@example.com",
        name=f"Test User {uuid4().hex[:8]}",
        username=f"testuser{uuid4().hex[:8]}",
        hashed_password="hashed_test_password",
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


@pytest.fixture
async def test_stream(session: AsyncSession, test_user: User) -> Stream:
    """Create a test stream."""
    stream = Stream(
        name=f"test-stream-{uuid4().hex[:8]}",
        description="Test stream for chat messages",
        slug=f"test-stream-{uuid4().hex[:8]}",
        owner_id=test_user.id,  # Required field
    )
    session.add(stream)
    await session.commit()
    await session.refresh(stream)
    return stream


@pytest.fixture
async def test_topic(session: AsyncSession, test_user: User, test_stream: Stream) -> Topic:
    """Create a test topic."""
    topic = Topic(
        stream_id=str(test_stream.id),
        subject=f"⬜🟡 S6-{uuid4().hex[:4]} Test Topic ☀️",
        reporter_id=str(test_user.id),
        status="not_started",
        priority="normal",
        progress="empty",
    )
    session.add(topic)
    await session.commit()
    await session.refresh(topic)
    return topic


# =============================================================================
# Test: Creating/Sending New Messages
# =============================================================================


async def test_create_message_success(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test successful message creation."""
    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="Hello, this is a test message!",
        is_first_message=False,
    )

    message = await message_service.create(data, test_user.id)

    assert message is not None
    assert str(message.topic_id) == str(test_topic.id)
    assert str(message.sender_id) == str(test_user.id)
    assert message.content == "Hello, this is a test message!"
    assert message.is_edited is False
    assert message.is_deleted is False
    assert message.is_first_message is False
    assert message.created_at is not None


async def test_create_message_gets_timestamp(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test that created message gets proper timestamps."""
    before = datetime.now(UTC)

    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="Timestamp test",
    )

    message = await message_service.create(data, test_user.id)

    after = datetime.now(UTC)
    assert before <= message.created_at <= after


async def test_list_messages_for_topic(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test listing messages for a topic."""
    # Create multiple messages
    for i in range(3):
        data = MessageCreate(
            topic_id=str(test_topic.id),
            content=f"Message {i + 1}",
        )
        await message_service.create(data, test_user.id)

    messages = await message_service.list_for_topic(test_topic.id, limit=10)

    assert len(messages) == 3
    assert all(str(m.topic_id) == str(test_topic.id) for m in messages)
    assert messages[0].content == "Message 1"
    assert messages[1].content == "Message 2"
    assert messages[2].content == "Message 3"


# =============================================================================
# Test: Creating Tasks from Slash Commands
# =============================================================================


async def test_create_task_from_slash_command(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test creating a task using /task slash command."""
    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="/task S6-2_1 FE: Implement user authentication --priority high",
    )

    message = await message_service.create(data, test_user.id)

    assert message is not None
    # Verify message was created
    assert message.content == "/task S6-2_1 FE: Implement user authentication --priority high"


async def test_parse_task_command_basic(
    session: AsyncSession,
) -> None:
    """Test parsing basic task creation command."""
    text = "/task S6-1_1 FE Implement feature"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "task_create"
    assert cmd.args["task_id"] == "S6-1_1"
    assert cmd.args["task_type"] == "FE"
    assert cmd.args["title"] == "Implement feature"


# =============================================================================
# Test: Updating Tasks via Slash Commands
# =============================================================================


async def test_update_task_status_via_slash_command(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test updating task status using /status command."""
    # First create the topic with a task
    test_topic.task_id = "S6-4_1"
    test_topic.status = "not_started"
    session.add(test_topic)
    await session.commit()

    # Update status via slash command
    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="/status S6-4_1 in_progress",
    )

    message = await message_service.create(data, test_user.id)

    assert message is not None

    # Refresh topic to check status update
    await session.refresh(test_topic)
    assert test_topic.status == "in_progress"


async def test_parse_status_command_basic(
    session: AsyncSession,
) -> None:
    """Test parsing basic status update command."""
    text = "/status S6-1_1 completed"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "status_update"
    assert cmd.args["task_id"] == "S6-1_1"
    assert cmd.args["status"] == "completed"


async def test_parse_status_command_short_form(
    session: AsyncSession,
) -> None:
    """Test parsing short form status command."""
    text = "/s S6-3_3 done"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "status_update"
    assert cmd.args["task_id"] == "S6-3_3"
    assert cmd.args["status"] == "completed"


async def test_update_task_priority_via_slash_command(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test updating task priority using /priority command."""
    test_topic.task_id = "S6-6_1"
    test_topic.priority = "normal"
    session.add(test_topic)
    await session.commit()

    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="/priority S6-6_1 urgent",
    )

    message = await message_service.create(data, test_user.id)

    assert message is not None
    await session.refresh(test_topic)
    assert test_topic.priority == "urgent"


async def test_parse_priority_command_basic(
    session: AsyncSession,
) -> None:
    """Test parsing basic priority command."""
    text = "/priority S6-1_1 high"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "priority_update"
    assert cmd.args["task_id"] == "S6-1_1"
    assert cmd.args["priority"] == "high"


async def test_update_task_due_date_via_slash_command(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test updating task due date using /due command."""
    test_topic.task_id = "S6-8_1"
    test_topic.due_date = None
    session.add(test_topic)
    await session.commit()

    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="/due S6-8_1 2024-12-31",
    )

    message = await message_service.create(data, test_user.id)

    assert message is not None
    await session.refresh(test_topic)
    assert test_topic.due_date is not None


async def test_parse_due_command(
    session: AsyncSession,
) -> None:
    """Test parsing due date command."""
    text = "/due S6-1_1 2024-12-31"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "due_date"
    assert cmd.args["task_id"] == "S6-1_1"
    assert cmd.args["due_date"] == "2024-12-31"


async def test_task_activity_logged_on_status_change(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test that task activity is logged when status changes via slash command."""
    test_topic.task_id = "S6-9_1"
    test_topic.status = "not_started"
    session.add(test_topic)
    await session.commit()

    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="/status S6-9_1 completed",
    )

    await message_service.create(data, test_user.id)

    # Check activity log
    stmt = (
        select(TaskActivity)
        .where(TaskActivity.topic_id == str(test_topic.id))
        .where(TaskActivity.field_changed == "status")
    )
    result = await session.execute(stmt)
    activities = result.scalars().all()

    assert len(activities) == 1
    assert activities[0].old_value == "not_started"
    assert activities[0].new_value == "completed"
    assert str(activities[0].user_id) == str(test_user.id)


# =============================================================================
# Test: Updating/Editing Messages
# =============================================================================


async def test_update_message_success(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test successful message update."""
    # Create a message first
    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="Original message content",
    )
    message = await message_service.create(data, test_user.id)

    # Update the message
    updated_content = "Updated message content"
    updated_message = await message_service.update(message.id, updated_content)

    assert updated_message is not None
    assert updated_message.content == updated_content
    assert updated_message.is_edited is True
    assert updated_message.edited_at is not None


async def test_update_message_sets_edited_flag(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test that updating a message sets the edited flag."""
    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="Test message",
    )
    message = await message_service.create(data, test_user.id)

    assert message.is_edited is False

    updated_message = await message_service.update(message.id, "Edited content")

    assert updated_message.is_edited is True


async def test_update_message_sets_edited_timestamp(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test that updating a message sets the edited_at timestamp."""
    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="Test message",
    )
    message = await message_service.create(data, test_user.id)

    assert message.edited_at is None

    updated_message = await message_service.update(message.id, "Edited content")

    assert updated_message.edited_at is not None
    assert updated_message.edited_at >= message.created_at


async def test_edit_message_preserves_other_fields(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test that editing a message preserves other fields."""
    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="Original content",
    )
    message = await message_service.create(data, test_user.id)

    original_topic_id = message.topic_id
    original_sender_id = message.sender_id
    original_created_at = message.created_at

    updated_message = await message_service.update(message.id, "New content")

    assert updated_message.topic_id == original_topic_id
    assert updated_message.sender_id == original_sender_id
    assert updated_message.created_at == original_created_at
    assert updated_message.content == "New content"


# =============================================================================
# Test: Message CRUD Operations
# =============================================================================


async def test_get_message_by_id(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test retrieving a message by ID."""
    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="Get me by ID",
    )
    message = await message_service.create(data, test_user.id)

    retrieved = await message_service.get(message.id)

    assert retrieved is not None
    assert retrieved.id == message.id
    assert retrieved.content == "Get me by ID"


async def test_soft_delete_message(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test soft deleting a message."""
    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="To be deleted",
    )
    message = await message_service.create(data, test_user.id)

    assert message.is_deleted is False

    await message_service.delete(message.id)

    # Message should still exist but be marked as deleted
    deleted_message = await message_service.get(message.id)
    assert deleted_message is not None
    assert deleted_message.is_deleted is True


async def test_list_messages_excludes_deleted(
    session: AsyncSession,
    message_service: MessageService,
    test_user: User,
    test_topic: Topic,
) -> None:
    """Test that listing messages excludes deleted messages."""
    # Create 2 active messages
    for i in range(2):
        data = MessageCreate(
            topic_id=str(test_topic.id),
            content=f"Active message {i + 1}",
        )
        await message_service.create(data, test_user.id)

    # Create 1 deleted message
    data = MessageCreate(
        topic_id=str(test_topic.id),
        content="Deleted message",
    )
    message = await message_service.create(data, test_user.id)
    await message_service.delete(message.id)

    messages = await message_service.list_for_topic(test_topic.id, limit=10)

    assert len(messages) == 2
    assert all(m.content.startswith("Active message") for m in messages)
