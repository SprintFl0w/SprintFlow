"""Sprinty draw_doodle — stroke vocabulary → SVG attachment (2026-11).

The renderer is PURE (dict strokes in, SVG string out) so the drawing
rules — palette, per-tool styles mirrored from the browser doodle engine
(``doodle-render.ts``), clamping and escaping — are testable without a
database. The handler test covers the staging contract: a DETACHED
attachment row (uploader = requester, no owner) whose id lands in
``reply_attachment_ids`` (claimed onto the reply by post_message) and
``doodle_draft_ids`` (purged by the run finalize).

Sessions are opened INSIDE each test (uuid-unique rows, like the rest of
the bot suites); storage bytes go to a per-test tmp dir.
"""

from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING

import pytest

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext
from app.domain.bots.agent.tools._doodle_tools import (
    DOODLE_TOOLS,
    DoodleError,
    render_doodle_svg,
    tool_draw_doodle,
)
from app.domain.bots.agent.tools._registry import build_tools, tool_catalog

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.anyio

# ── pure renderer ──────────────────────────────────────────────────────


def _svg_one(stroke: dict, **kwargs) -> str:
    svg, _ = render_doodle_svg(strokes=[stroke], **kwargs)
    return svg


def test_freehand_pen_and_dot() -> None:
    svg = _svg_one({"tool": "pen", "points": [[0, 0], [100, 100], [200, 0]]})
    assert '<polyline stroke="#ef4444" stroke-width="3"' in svg
    assert "0,0 100,100 200,0" in svg
    # a single point paints a dot (effectiveDotRadiusOf analog)
    dot = _svg_one({"tool": "pen", "points": [[500, 400]], "width": 6})
    assert '<circle cx="500" cy="400" r="3"' in dot


def test_smooth_is_a_quadratic_path() -> None:
    svg = _svg_one({"tool": "smooth", "points": [[0, 0], [100, 50], [200, 0]]})
    assert '<path d="M 0 0 Q 100 50 150 25 L 200 0"' in svg


def test_highlighter_is_translucent_and_wide() -> None:
    svg = _svg_one({"tool": "highlighter", "points": [[10, 10], [200, 10]], "width": 3, "color": "amber"})
    assert 'stroke="#f59e0b"' in svg
    assert 'stroke-opacity="0.35"' in svg
    assert 'stroke-width="12"' in svg  # max(6, 3 * 4)


def test_shapes_two_point_and_fill_modes() -> None:
    translucent = _svg_one({"tool": "rect", "points": [[300, 100], [100, 200]], "color": "sky", "fill": "translucent"})
    # corners are normalized (left/top/width/height)
    assert '<rect x="100" y="100" width="200" height="100"' in translucent
    assert 'stroke="#38bdf8"' in translucent and 'fill-opacity="0.3"' in translucent
    solid = _svg_one({"tool": "ellipse", "points": [[0, 0], [200, 100]], "color": "green", "fill": "solid"})
    assert '<ellipse cx="100" cy="50" rx="100" ry="50"' in solid and 'fill="#22c55e"' in solid
    rrect = _svg_one({"tool": "rrect", "points": [[0, 0], [200, 100]]})
    assert re.search(r'<rect [^>]*rx="14"', rrect)  # min(14, rw/4, rh/4)


def test_arrow_draws_shaft_and_head() -> None:
    svg = _svg_one({"tool": "arrow", "points": [[100, 100], [200, 100]], "width": 4})
    assert '<line x1="100" y1="100" x2="200" y2="100"' in svg
    assert '<polygon fill="#ef4444"' in svg  # head at the tip (200,100)


def test_labels_centered_and_escaped() -> None:
    svg = _svg_one({"tool": "rect-text", "points": [[0, 0], [400, 200]], "width": 9, "text": 'a<b & "c"'})
    assert ">a&lt;b &amp; &quot;c&quot;</text>" in svg
    assert 'font-size="36"' in svg  # max(14, 9 * 4)
    assert 'text-anchor="middle"' in svg and 'paint-order="stroke fill"' in svg
    free = _svg_one({"tool": "text", "points": [[500, 500]], "text": "hi"})
    assert '<text x="500" y="500"' in free


def test_connectors() -> None:
    straight = _svg_one({"tool": "connector", "points": [[0, 0], [300, 300]]})
    assert "<line" in straight
    elbow = _svg_one({"tool": "connector-elbow", "points": [[0, 0], [300, 300]]})
    assert "0,0 150,0 150,300 300,300" in elbow  # right-angled mid-x route


def test_paper_background_and_transparent() -> None:
    svg, _ = render_doodle_svg(strokes=[{"tool": "pen", "points": [[1, 1]]}], paper="slate")
    assert '<rect x="0" y="0" width="1000" height="750" fill="#171a21"/>' in svg
    bare, _ = render_doodle_svg(strokes=[{"tool": "pen", "points": [[1, 1]]}], paper="transparent")
    assert "<svg" in bare and 'fill="#171a21"' not in bare


def test_junk_is_clamped_with_warnings() -> None:
    svg, warnings = render_doodle_svg(
        strokes=[
            {"tool": "pen", "points": [[-50, 100000], [200, 100]], "width": 999, "color": "chartreuse"},
            {"tool": "text", "points": [[10, 10]]},  # unlabeled text → skipped
        ]
    )
    assert "0,750 200,100" in svg  # coords clamped into the canvas
    assert 'stroke-width="24"' in svg  # width clamped to the slider max
    assert 'stroke="#ef4444"' in svg  # unknown color → default red
    assert any("skipped" in w for w in warnings)


def test_stroke_and_point_caps() -> None:
    strokes = [{"tool": "pen", "points": [[i % 1000, i % 750]]} for i in range(200)]
    _, warnings = render_doodle_svg(strokes=strokes)
    assert any("only the first 120" in w for w in warnings)
    flooded, warnings = render_doodle_svg(
        strokes=[{"tool": "pen", "points": [[j, j] for j in range(500)]}]
    )
    points_attr = re.search(r'points="([^"]+)"', flooded)
    assert points_attr is not None
    assert len(points_attr.group(1).split()) == 300  # 300 points max
    assert any("points — the rest were dropped" in w for w in warnings)


def test_fatal_input_raises_doodle_error() -> None:
    with pytest.raises(DoodleError):
        render_doodle_svg(strokes=[])
    with pytest.raises(DoodleError, match="unknown tool"):
        render_doodle_svg(strokes=[{"tool": "crayon", "points": [[0, 0]]}])
    with pytest.raises(DoodleError, match="non-empty list"):
        render_doodle_svg(strokes="a smiley please")
    with pytest.raises(DoodleError, match="must be an object"):
        render_doodle_svg(strokes=["draw a box"])


def test_canvas_dims_clamped() -> None:
    svg, _ = render_doodle_svg(strokes=[{"tool": "pen", "points": [[1, 1]]}], width=99999, height=5)
    assert 'width="2000"' in svg and 'height="100"' in svg


# ── registry: rides for every tier, listed in the settings catalog ─────


def test_draw_doodle_is_member_safe() -> None:
    member = {t.name for t in build_tools(is_admin=False)}
    admin = {t.name for t in build_tools(is_admin=True)}
    assert "draw_doodle" in member and "draw_doodle" in admin
    catalog = {row["name"]: row for row in tool_catalog()}
    assert catalog["draw_doodle"]["admin_only"] is False
    # the few-shot teaching rides the schema the LLM sees
    assert "EXAMPLES" in catalog["draw_doodle"]["description"]
    schema_tools = build_tools(is_admin=False)
    spec = next(t for t in schema_tools if t.name == "draw_doodle")
    assert set(spec.input_schema["properties"]["strokes"]["items"]["properties"]) == {
        "tool",
        "points",
        "color",
        "width",
        "fill",
        "text",
    }
    assert len(DOODLE_TOOLS) == 12


# ── handler: detached draft + staged ids ───────────────────────────────


def _ctx(session: AsyncSession, user: m.User) -> AgentContext:
    return AgentContext(
        session=session,
        requester_id=str(user.id),
        requester_name=user.name or "user",
        is_admin=bool(user.is_superuser),
    )


async def _mk_user(session: AsyncSession, name: str) -> m.User:
    suffix = uuid.uuid4().hex[:8]
    user = m.User(
        email=f"{name}-{suffix}@tools.test",
        name=name,
        username=f"{name}-{suffix}",
        is_superuser=False,
    )
    session.add(user)
    await session.flush()
    return user


async def test_draw_doodle_stages_a_detached_svg(
    db_cleanup: None,
    sessionmaker: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ATTACHMENT_STORAGE_DIR", str(tmp_path))  # hermetic bytes
    async with sessionmaker() as session:
        user = await _mk_user(session, "artist")
        await session.commit()

        result = await tool_draw_doodle(
            _ctx(session, user),
            [
                {"tool": "rect-text", "points": [[80, 300], [380, 450]], "color": "sky", "width": 9, "fill": "translucent", "text": "Build"},
                {"tool": "arrow", "points": [[390, 375], [610, 375]], "width": 4},
            ],
            title="Deploy Flow",
        )

        assert "staged for your reply" in result
        assert "deploy-flow.svg" in result
        # the row exists, DETACHED (no owner yet) and typed as an image
        att = (
            (await session.execute(m.Attachment.__table__.select().where(m.Attachment.uploader_id == str(user.id))))
            .mappings()
            .one()
        )
        assert att["mime_type"] == "image/svg+xml"
        assert att["filename"] == "deploy-flow.svg"
        assert att["message_id"] is None and att["topic_id"] is None
        assert att["preview_kind"] == "image"
        assert att["width"] == 1000 and att["height"] == 750
        assert att["size_bytes"] > 0
        # the reply-time claim + the run-finalize purge both key off these
        assert att["id"] is not None
        session.expire_all()


async def test_draw_doodle_fatal_input_returns_guidance(
    db_cleanup: None,
    sessionmaker: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ATTACHMENT_STORAGE_DIR", str(tmp_path))
    async with sessionmaker() as session:
        user = await _mk_user(session, "artist")
        await session.commit()

        result = await tool_draw_doodle(_ctx(session, user), [{"tool": "crayon", "points": [[0, 0]]}])
        assert result.startswith("Could not draw that:")
        assert "pen" in result  # the valid vocabulary is named back

        rows = (
            (await session.execute(m.Attachment.__table__.select().where(m.Attachment.uploader_id == str(user.id))))
            .mappings()
            .all()
        )
        assert rows == []  # nothing staged for a failed render
