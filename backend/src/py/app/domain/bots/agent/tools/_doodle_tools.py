"""Sprinty doodle tool — DRAW a picture and attach it to the reply (2026-11).

The browser doodle engine (``frontend/src/lib/services/calls/doodles*``)
is peer-to-peer over LiveKit data channels and dies with its call, so a
server-side agent could never touch it. What Sprinty CAN do is exactly
what the chat composer's DoodleModal produces: a static image attached to
a chat message. This module renders the SAME stroke vocabulary (pen /
smooth / highlighter / shapes / arrows / connectors / text, same palette,
same per-tool style rules as ``doodle-render.ts``) into a small SVG and
rides the existing ``attach_files`` staging path — the row is created
DETACHED (uploader = requester) and claimed onto the reply by
``BotService.post_message`` via a zero-copy share; ``service.py`` purges
the draft source row after the claim (ATT-015 purge).

The renderer is a PURE function (str in, str out) so it is testable
without a database; the handler is a thin staging wrapper.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _as_pk

# ── vocabulary (mirrors doodle-protocol.ts / doodle-render.ts) ──────────

#: The engine's fixed 6-color palette; any ``#rgb``/``#rrggbb`` is also
#: accepted. Names keep the LLM's output short and always on-palette.
DOODLE_PALETTE: dict[str, str] = {
    "red": "#ef4444",
    "amber": "#f59e0b",
    "green": "#22c55e",
    "sky": "#38bdf8",
    "violet": "#a78bfa",
    "pink": "#ec4899",
}

#: Paper presets — the BG_PRESETS list in DoodleToolbar.svelte.
DOODLE_PAPERS: dict[str, str] = {
    "white": "#ffffff",
    "cream": "#f8f4e8",
    "slate": "#171a21",
    "black": "#0b0b10",
}

#: Tools the LLM may drive. ``eraser`` / ``image`` / ``select`` are
#: deliberately absent: an SVG has no destination-out compositing, the bot
#: attaches real images with ``attach_files``, and select is a local-only
#: UI affordance.
DOODLE_TOOLS: frozenset[str] = frozenset(
    {
        "pen",
        "smooth",
        "highlighter",
        "rect",
        "rrect",
        "ellipse",
        "arrow",
        "arrow-text",
        "rect-text",
        "text",
        "connector",
        "connector-elbow",
    }
)

FILLABLE_TOOLS: frozenset[str] = frozenset({"rect", "rrect", "ellipse", "rect-text"})

DEFAULT_COLOR = "#ef4444"
DEFAULT_WIDTH = 3.0
MIN_WIDTH, MAX_WIDTH = 1.0, 24.0
MIN_CANVAS, MAX_CANVAS = 100, 2000
DEFAULT_CANVAS = (1000, 750)
MAX_STROKES = 120
MAX_POINTS_PER_STROKE = 300
MAX_TEXT_LEN = 120
DEFAULT_FONT = 14  # fontSizeOf floor in doodle-render.ts
HIGHLIGHTER_ALPHA = 0.35  # applyToolStyleTo in doodle-render.ts
#: _readable_on's luminance threshold (0.2126/0.7152/0.0722 weights below).
READABLE_LUMINANCE = 0.55
#: Shapes need exactly two points; a point is an [x, y] pair.
MIN_SHAPE_POINTS = 2
POINT_PAIR_LEN = 2
#: ``#rgb`` shorthand expands to ``#rrggbb``.
SHORT_HEX_LEN = 3

_HEX_RE = re.compile(r"^#(?:[0-9a-f]{3}|[0-9a-f]{6})$", re.IGNORECASE)


class DoodleError(ValueError):
    """A fatal input problem — the message is shown to the model verbatim."""


def _esc(text: str) -> str:
    """XML-escape attribute/text content (text comes from the LLM)."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def _num(value: Any, default: float) -> float:
    """Coerce to a finite float, falling back on junk (LLM output)."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def resolve_color(raw: Any) -> str:
    """Named palette entry or hex; anything else falls back to red."""
    if isinstance(raw, str):
        key = raw.strip().lower()
        if key in DOODLE_PALETTE:
            return DOODLE_PALETTE[key]
        if _HEX_RE.match(key):
            return key
    return DEFAULT_COLOR


def resolve_paper(raw: Any) -> str | None:
    """Paper color hex, or ``None`` for a transparent canvas."""
    if raw is None:
        return DOODLE_PAPERS["white"]
    key = str(raw).strip().lower()
    if key == "transparent":
        return None
    if key in DOODLE_PAPERS:
        return DOODLE_PAPERS[key]
    if _HEX_RE.match(key):
        return key
    return DOODLE_PAPERS["white"]


def _readable_on(color: str) -> str:
    """Contrasting ink for labels on SOLID fills (readableOn in the engine)."""
    hex6 = color[1:]
    if len(hex6) == SHORT_HEX_LEN:
        hex6 = "".join(c + c for c in hex6)
    r = int(hex6[0:2], 16) / 255
    g = int(hex6[2:4], 16) / 255
    b = int(hex6[4:6], 16) / 255
    return "#101014" if 0.2126 * r + 0.7152 * g + 0.0722 * b > READABLE_LUMINANCE else "#ffffff"


def _f(value: float) -> str:
    """Format a coordinate — 2 decimals keeps the SVG slim."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _font_size(width: float) -> int:
    return max(DEFAULT_FONT, round(width * 4))


def _mid(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)


def _polyline(points: list[tuple[float, float]], color: str, width: float, *, opacity: float | None = None) -> str:
    pts = " ".join(f"{_f(x)},{_f(y)}" for x, y in points)
    attrs = (
        f'stroke="{color}" stroke-width="{_f(width)}" stroke-linecap="round" stroke-linejoin="round" fill="none"'
        if opacity is None
        else f'stroke="{color}" stroke-opacity="{opacity}" stroke-width="{_f(width)}" '
        'stroke-linecap="round" stroke-linejoin="round" fill="none"'
    )
    return f'<polyline {attrs} points="{pts}"/>'


def _smooth_path(points: list[tuple[float, float]]) -> str:
    """Quadratic curve through the point midpoints (drawSmooth in the engine)."""
    if len(points) == 1:
        return ""
    d = [f"M {_f(points[0][0])} {_f(points[0][1])}"]
    for i in range(1, len(points) - 1):
        mx, my = _mid(points[i], points[i + 1])
        d.append(f"Q {_f(points[i][0])} {_f(points[i][1])} {_f(mx)} {_f(my)}")
    d.append(f"L {_f(points[-1][0])} {_f(points[-1][1])}")
    return " ".join(d)


def _arrow_head(a: tuple[float, float], b: tuple[float, float], width: float, color: str) -> str:
    """Filled triangular head at ``b`` arriving FROM ``a`` (drawArrowHead)."""
    head = max(9.0, width * 3.5)
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    spread = 0.45
    p1 = (b[0] - head * math.cos(ang - spread), b[1] - head * math.sin(ang - spread))
    p2 = (b[0] - head * math.cos(ang + spread), b[1] - head * math.sin(ang + spread))
    pts = f"{_f(b[0])},{_f(b[1])} {_f(p1[0])},{_f(p1[1])} {_f(p2[0])},{_f(p2[1])}"
    return f'<polygon fill="{color}" points="{pts}"/>'


def _label(x: float, y: float, text: str, color: str, width: float) -> str:
    """Centered label with a contrasting halo (fillTextWithHalo analog —
    SVG ``paint-order`` paints the stroke before the fill).
    """
    fs = _font_size(width)
    return (
        f'<text x="{_f(x)}" y="{_f(y)}" fill="{color}" stroke="{_readable_on(color)}" '
        f'stroke-width="{_f(max(2.0, fs / 6))}" stroke-linejoin="round" paint-order="stroke fill" '
        f'font-family="ui-sans-serif, system-ui, sans-serif" font-weight="600" font-size="{fs}" '
        f'text-anchor="middle" dominant-baseline="central">{_esc(text)}</text>'
    )


def _box(stroke: dict[str, Any], points: list[tuple[float, float]]) -> tuple[float, float, float, float] | None:
    """Normalized rect from a two-point shape's first + last point."""
    if len(points) < MIN_SHAPE_POINTS:
        return None
    (x1, y1), (x2, y2) = points[0], points[-1]
    return min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)


def _fill_attrs(fill: str, color: str) -> str:
    if fill == "solid":
        return f'fill="{color}"'
    if fill == "translucent":
        return f'fill="{color}" fill-opacity="0.3"'
    return 'fill="none"'


def _stroke_svg(index: int, stroke: dict[str, Any], w: int, h: int, warnings: list[str]) -> str | None:
    """One stroke → SVG element(s), or None when it is skipped."""
    tool = str(stroke.get("tool") or "").strip().lower()
    if tool not in DOODLE_TOOLS:
        msg = f"stroke {index}: unknown tool '{tool}' — use one of: {', '.join(sorted(DOODLE_TOOLS))}"
        raise DoodleError(msg)
    raw_points = stroke.get("points")
    if not isinstance(raw_points, list) or not raw_points:
        warnings.append(f"stroke {index} ({tool}) had no points and was skipped")
        return None
    if len(raw_points) > MAX_POINTS_PER_STROKE:
        warnings.append(f"stroke {index} ({tool}) exceeded {MAX_POINTS_PER_STROKE} points — the rest were dropped")
        raw_points = raw_points[:MAX_POINTS_PER_STROKE]
    points: list[tuple[float, float]] = []
    for pair in raw_points:
        if not isinstance(pair, (list, tuple)) or len(pair) < POINT_PAIR_LEN:
            continue
        points.append((max(0.0, min(float(w), _num(pair[0], 0.0))), max(0.0, min(float(h), _num(pair[1], 0.0)))))
    if not points:
        warnings.append(f"stroke {index} ({tool}) had no valid [x, y] points and was skipped")
        return None

    color = resolve_color(stroke.get("color"))
    width = max(MIN_WIDTH, min(MAX_WIDTH, _num(stroke.get("width"), DEFAULT_WIDTH)))
    fill = str(stroke.get("fill") or "none").strip().lower()
    if fill not in ("none", "translucent", "solid"):
        fill = "none"
    text = str(stroke.get("text") or "").strip()
    if len(text) > MAX_TEXT_LEN:
        text = text[:MAX_TEXT_LEN]
        warnings.append(f"stroke {index} label was truncated to {MAX_TEXT_LEN} characters")

    # FREEHAND + bands ---------------------------------------------------
    if tool == "pen":
        if len(points) == 1:
            x, y = points[0]
            return f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{_f(max(2.0, width / 2))}" fill="{color}"/>'
        return _polyline(points, color, width)
    if tool == "smooth":
        if len(points) == 1:
            x, y = points[0]
            return f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{_f(max(2.0, width / 2))}" fill="{color}"/>'
        return (
            f'<path d="{_smooth_path(points)}" fill="none" stroke="{color}" stroke-width="{_f(width)}" '
            'stroke-linecap="round" stroke-linejoin="round"/>'
        )
    if tool == "highlighter":
        return _polyline(points, color, max(6.0, width * 4), opacity=HIGHLIGHTER_ALPHA)

    # TWO-POINT SHAPES ---------------------------------------------------
    if tool in ("rect", "rrect", "ellipse", "rect-text", "arrow", "arrow-text"):
        box = _box(stroke, points)
        if box is None:
            warnings.append(f"stroke {index} ({tool}) needs two points — skipped")
            return None
        left, top, rw, rh = box
        if tool in ("rect", "rect-text"):
            body = f'<rect x="{_f(left)}" y="{_f(top)}" width="{_f(max(rw, 0.5))}" height="{_f(max(rh, 0.5))}" {_fill_attrs(fill, color)} stroke="{color}" stroke-width="{_f(width)}"/>'
        elif tool == "rrect":
            radius = max(2.0, min(14.0, rw / 4, rh / 4))
            body = f'<rect x="{_f(left)}" y="{_f(top)}" width="{_f(max(rw, 0.5))}" height="{_f(max(rh, 0.5))}" rx="{_f(radius)}" {_fill_attrs(fill, color)} stroke="{color}" stroke-width="{_f(width)}"/>'
        elif tool == "ellipse":
            body = (
                f'<ellipse cx="{_f(left + rw / 2)}" cy="{_f(top + rh / 2)}" rx="{_f(max(rw / 2, 0.5))}" '
                f'ry="{_f(max(rh / 2, 0.5))}" {_fill_attrs(fill, color)} stroke="{color}" stroke-width="{_f(width)}"/>'
            )
        else:  # arrow / arrow-text
            a, b = points[0], points[-1]
            body = (
                f'<line x1="{_f(a[0])}" y1="{_f(a[1])}" x2="{_f(b[0])}" y2="{_f(b[1])}" '
                f'stroke="{color}" stroke-width="{_f(width)}" stroke-linecap="round"/>'
                + _arrow_head(a, b, width, color)
            )
        if tool in ("rect-text", "arrow-text") and text:
            if tool == "rect-text":
                body += _label(left + rw / 2, top + rh / 2, text, _readable_on(color) if fill == "solid" else color, width)
            else:
                mx, my = _mid(points[0], points[-1])
                body += _label(mx, my, text, color, width)
        return body

    # FREE TEXT ----------------------------------------------------------
    if tool == "text":
        if not text:
            warnings.append(f"stroke {index} (text) had no label and was skipped")
            return None
        x, y = points[0]
        return _label(x, y, text, color, width)

    # CONNECTORS ---------------------------------------------------------
    (x1, y1), (x2, y2) = points[0], points[-1]
    if tool == "connector-elbow":
        mx = (x1 + x2) / 2
        return _polyline([(x1, y1), (mx, y1), (mx, y2), (x2, y2)], color, width)
    return (
        f'<line x1="{_f(x1)}" y1="{_f(y1)}" x2="{_f(x2)}" y2="{_f(y2)}" '
        f'stroke="{color}" stroke-width="{_f(width)}" stroke-linecap="round"/>'
    )


def render_doodle_svg(
    *,
    strokes: list[Any],
    width: Any = None,
    height: Any = None,
    paper: Any = None,
) -> tuple[str, list[str]]:
    """Render validated strokes to an SVG document. Pure — no I/O.

    Returns ``(svg, warnings)``; raises :class:`DoodleError` for fatal
    input the model must fix (bad shape, unknown tool). Junk that can be
    clamped or skipped instead is surfaced through ``warnings`` so the
    model can correct its next call.
    """
    w = int(max(MIN_CANVAS, min(MAX_CANVAS, _num(width, DEFAULT_CANVAS[0]))))
    h = int(max(MIN_CANVAS, min(MAX_CANVAS, _num(height, DEFAULT_CANVAS[1]))))
    if not isinstance(strokes, list) or not strokes:
        msg = "'strokes' must be a non-empty list of stroke objects"
        raise DoodleError(msg)
    working = strokes
    warnings: list[str] = []
    if len(working) > MAX_STROKES:
        warnings.append(f"more than {MAX_STROKES} strokes — only the first {MAX_STROKES} were drawn")
        working = working[:MAX_STROKES]

    body: list[str] = []
    paper_hex = resolve_paper(paper)
    if paper_hex:
        body.append(f'<rect x="0" y="0" width="{w}" height="{h}" fill="{paper_hex}"/>')
    for index, stroke in enumerate(working):
        if not isinstance(stroke, dict):
            msg = f"stroke {index} must be an object with 'tool' and 'points'"
            raise DoodleError(msg)
        element = _stroke_svg(index, stroke, w, h, warnings)
        if element:
            body.append(element)
    if len(body) == (1 if paper_hex else 0):
        msg = "nothing could be drawn from those strokes"
        raise DoodleError(msg)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="0 0 {w} {h}">' + "".join(body) + "</svg>",
        warnings,
    )


def _slug(title: Any) -> str:
    """Filename stem — safe chars only; ``storage.sanitize_filename`` re-checks."""
    raw = str(title or "").strip().lower()
    slug = re.sub(r"[^a-z0-9_-]+", "-", raw).strip("-")[:60]
    return slug or "doodle"


# ── the tool handler ───────────────────────────────────────────────────


async def tool_draw_doodle(
    ctx: AgentContext,
    strokes: list[Any],
    title: str = "doodle",
    width: int = DEFAULT_CANVAS[0],
    height: int = DEFAULT_CANVAS[1],
    paper: str = "white",
) -> str:
    """Draw an SVG picture from strokes and stage it onto your reply."""
    requester = await ctx.session.get(m.User, _as_pk(ctx.requester_id))
    if requester is None:
        return "Requester not found — cannot act."

    try:
        svg, warnings = render_doodle_svg(strokes=strokes, width=width, height=height, paper=paper)
    except DoodleError as exc:
        return f"Could not draw that: {exc}"

    from app.domain.files.services import AttachmentService

    filename = f"{_slug(title)}.svg"
    att = await AttachmentService(session=ctx.session).create_upload(
        uploader_id=_as_pk(requester.id),  # type: ignore[arg-type]
        filename=filename,
        mime_type="image/svg+xml",
        data=svg.encode("utf-8"),
        width=int(_num(width, DEFAULT_CANVAS[0])),
        height=int(_num(height, DEFAULT_CANVAS[1])),
    )
    # Commit the draft NOW (attach_files' topic path does the same): a
    # later tool call failing must not roll the render away, and the
    # reply-time claim SELECTs the row.
    await ctx.session.commit()

    # Stage for the reply (zero-copy claim in BotService.post_message) and
    # mark the source row as THIS run's draft — service.py purges it after
    # the claim so no orphan row outlives the run.
    ctx.notes.setdefault("reply_attachment_ids", []).append(str(att.id))
    ctx.notes.setdefault("doodle_draft_ids", []).append(str(att.id))

    summary = (
        f'Doodle "**{_slug(title)}**" rendered ({att.width}×{att.height}, '
        f"{len(svg) // 1024 + 1} KB) and staged for your reply as `{filename}`."
    )
    if warnings:
        summary += " Notes: " + "; ".join(warnings) + "."
    return summary
