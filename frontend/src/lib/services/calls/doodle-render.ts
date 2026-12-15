/**
 * Doodle stroke rendering primitives — shared by DoodleCanvas (the live
 * incremental renderer) and any other surface that paints stroke sets.
 * Pure canvas math, no Svelte imports.
 *
 * 2026-10-30 rework:
 *  - the arrowhead was drawn with barbs sweeping PAST the tip (a reversed
 *    "feather" head) — now a filled triangle pointing the travel way;
 *  - closed shapes honor a per-stroke fill mode (outline/translucent/solid);
 *  - `smooth` renders freehand as quadratic curves through point midpoints;
 *  - `text` draws free text anchored at points[0];
 *  - `connector` / `connector-elbow` route between (optionally anchored)
 *    shapes and trim to their edges.
 */
import {
	clamp01,
	denormalizeX,
	denormalizeY,
	type DoodleStroke,
	type DoodleTool,
} from "./doodle-protocol";

/** Two-point shape tools — geometry from points[0] + the LAST point. */
export const SHAPE_TOOLS: ReadonlySet<DoodleTool> = new Set([
	"rect",
	"rrect",
	"ellipse",
	"arrow",
	"arrow-text",
	"rect-text",
]);

/** Closed shapes that can carry a fill (arrows are open — never filled). */
export const FILLABLE_TOOLS: ReadonlySet<DoodleTool> = new Set([
	"rect",
	"rrect",
	"ellipse",
	"rect-text",
]);

/** Shapes/text a connector can attach to (bbox anchorable). */
export const ANCHORABLE_TOOLS: ReadonlySet<DoodleTool> = new Set([
	"rect",
	"rrect",
	"ellipse",
	"rect-text",
	"text",
]);

/** Tools whose silhouette changes as points stream in (elastic drag) —
 * the incremental renderer repaints them WHOLESALE every batch instead
 * of tracing new tails (ghost outlines would stack otherwise). */
export const WHOLESALE_TOOLS: ReadonlySet<DoodleTool> = new Set([
	...SHAPE_TOOLS,
	"connector",
	"connector-elbow",
]);

/** Font size (px) for labels / free text — driven by the width slider.
 * The floor IS the default: width 3 (the slider default) → 14px, the
 * readable minimum the board ships with. */
export function fontSizeOf(s: DoodleStroke): number {
	return Math.max(14, Math.round(s.width * 4));
}

/** Line height multiplier for text. */
const TEXT_LINE_HEIGHT = 1.25;

/** Who can hand the renderer other strokes (connectors resolve anchors). */
export type StrokeResolver = (id: string) => DoodleStroke | undefined;

/** Pick a readable label color on top of a SOLID fill (null = unknown
 * color syntax — keep the stroke color). */
function readableOn(color: string): string | null {
	const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(color.trim());
	if (!m) return null;
	let hex = m[1];
	if (hex.length === 3) hex = hex.split("").map((c) => c + c).join("");
	const r = parseInt(hex.slice(0, 2), 16) / 255;
	const g = parseInt(hex.slice(2, 4), 16) / 255;
	const b = parseInt(hex.slice(4, 6), 16) / 255;
	const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
	return lum > 0.55 ? "#101014" : "#ffffff";
}

/** Paint text with a contrasting OUTLINE halo so it stays legible over
 * ANY background (busy video, light or dark boards) — the halo color is
 * the complement of the glyph color, so the glyph edge always pops.
 * Draw the outline FIRST (it straddles the glyph edge; the fill then
 * covers its inner half). Round joins — miter spikes on glyph corners. */
function fillTextWithHalo(
	ctx: CanvasRenderingContext2D,
	text: string,
	x: number,
	y: number,
	fs: number,
	color: string,
): void {
	ctx.lineJoin = "round";
	ctx.lineCap = "round";
	ctx.lineWidth = Math.max(2, Math.round(fs / 6));
	ctx.strokeStyle = readableOn(color) ?? "rgba(11, 11, 16, 0.85)";
	ctx.strokeText(text, x, y);
	ctx.fillStyle = color;
	ctx.fillText(text, x, y);
}

/** Paint one stroke with its tool style (eraser/highlighter/pen). */
export function drawStrokeOn(
	ctx: CanvasRenderingContext2D,
	s: DoodleStroke,
	w: number,
	h: number,
	fromIndex = 0,
	resolve?: StrokeResolver,
): void {
	const pts = s.points;
	if (pts.length === 0) return;
	// INSERTED IMAGE: the decoded bitmap painted into its two-point rect
	// (placeholder tint while the async decode is in flight — the
	// image-load listeners repaint when it lands).
	if (s.tool === "image") {
		if (!s.src) return;
		const img = doodleImageEl(s.src);
		const x1 = denormalizeX(pts[0][0], w);
		const y1 = denormalizeY(pts[0][1], h);
		const x2 = denormalizeX(pts[pts.length - 1][0], w);
		const y2 = denormalizeY(pts[pts.length - 1][1], h);
		const left = Math.min(x1, x2);
		const top = Math.min(y1, y2);
		const rw = Math.abs(x2 - x1);
		const rh = Math.abs(y2 - y1);
		ctx.save();
		ctx.globalCompositeOperation = "source-over";
		ctx.globalAlpha = 1;
		if (img) {
			ctx.drawImage(img, left, top, rw, rh);
		} else {
			ctx.globalAlpha = 0.15;
			ctx.fillStyle = "#8a8f98";
			ctx.fillRect(left, top, rw, rh);
		}
		ctx.restore();
		return;
	}
	// FREE TEXT: invisible until labeled (the dialog may still be open)
	if (s.tool === "text") {
		if (!s.text) return;
		ctx.save();
		applyToolStyleTo(ctx, s);
		const fs = fontSizeOf(s);
		ctx.font = `600 ${fs}px ui-sans-serif, system-ui, sans-serif`;
		ctx.textAlign = "center";
		ctx.textBaseline = "middle";
		fillTextWithHalo(ctx, s.text, denormalizeX(pts[0][0], w), denormalizeY(pts[0][1], h), fs, s.color);
		ctx.restore();
		return;
	}
	// CONNECTORS: routed + trimmed against their anchored shapes
	if (s.tool === "connector" || s.tool === "connector-elbow") {
		ctx.save();
		applyToolStyleTo(ctx, s);
		drawConnector(ctx, s, w, h, resolve);
		ctx.restore();
		return;
	}
	ctx.save();
	applyToolStyleTo(ctx, s);
	if (SHAPE_TOOLS.has(s.tool)) {
		drawShape(ctx, s, w, h);
		ctx.restore();
		return;
	}
	if (s.tool === "smooth" && pts.length > 2) {
		drawSmooth(ctx, s, w, h, fromIndex);
		ctx.restore();
		return;
	}
	if (pts.length === 1) {
		// a tap: fill a dot
		const [nx, ny] = pts[0];
		ctx.beginPath();
		ctx.arc(denormalizeX(nx, w), denormalizeY(ny, h), effectiveDotRadiusOf(s), 0, Math.PI * 2);
		ctx.fill();
	} else {
		const start = Math.min(Math.max(0, fromIndex), pts.length - 1);
		ctx.beginPath();
		ctx.moveTo(denormalizeX(pts[start][0], w), denormalizeY(pts[start][1], h));
		for (let i = start + 1; i < pts.length; i += 1) {
			ctx.lineTo(denormalizeX(pts[i][0], w), denormalizeY(pts[i][1], h));
		}
		ctx.stroke();
	}
	ctx.restore();
}

/** Tool style for one stroke (painter's order: erasers erase what came
 * before; highlighter alpha stays uniform when a stroke is ONE path). */
export function applyToolStyleTo(ctx: CanvasRenderingContext2D, s: DoodleStroke): void {
	if (s.tool === "eraser") {
		ctx.globalCompositeOperation = "destination-out";
		ctx.globalAlpha = 1;
		ctx.strokeStyle = "#000";
		ctx.fillStyle = "#000";
		ctx.lineWidth = Math.max(2, s.width * 3);
	} else if (s.tool === "highlighter") {
		ctx.globalCompositeOperation = "source-over";
		ctx.globalAlpha = 0.35;
		ctx.strokeStyle = s.color;
		ctx.fillStyle = s.color;
		ctx.lineWidth = Math.max(6, s.width * 4);
	} else {
		ctx.globalCompositeOperation = "source-over";
		ctx.globalAlpha = 1;
		ctx.strokeStyle = s.color;
		ctx.fillStyle = s.color;
		ctx.lineWidth = s.width;
	}
	ctx.lineCap = "round";
	ctx.lineJoin = "round";
}

/** Fill the CURRENT path per the stroke's fill mode (call between
 * path construction and stroke()). Filled shapes need their label in a
 * contrasting color when the fill is solid — handled in drawShape. */
function fillIfAny(ctx: CanvasRenderingContext2D, s: DoodleStroke): void {
	if (!s.fill || s.fill === "none" || !FILLABLE_TOOLS.has(s.tool)) return;
	const baseAlpha = ctx.globalAlpha;
	ctx.globalAlpha = baseAlpha * (s.fill === "translucent" ? 0.3 : 1);
	ctx.fill();
	ctx.globalAlpha = baseAlpha;
}

/** Filled triangular arrowhead at (tipX,tipY) arriving FROM (fromX,fromY)
 * — the barbs trail BEHIND the tip (the old ±2.6rad math swept them
 * forward past it, drawing a reversed feather). */
export function drawArrowHead(
	ctx: CanvasRenderingContext2D,
	fromX: number,
	fromY: number,
	tipX: number,
	tipY: number,
	width: number,
): void {
	const head = Math.max(9, width * 3.5);
	const ang = Math.atan2(tipY - fromY, tipX - fromX);
	const spread = 0.45; // ~26° half-angle
	ctx.beginPath();
	ctx.moveTo(tipX, tipY);
	ctx.lineTo(tipX - head * Math.cos(ang - spread), tipY - head * Math.sin(ang - spread));
	ctx.lineTo(tipX - head * Math.cos(ang + spread), tipY - head * Math.sin(ang + spread));
	ctx.closePath();
	ctx.fill();
}

/** Draw a two-point SHAPE (rect / rounded rect / ellipse / arrow, with
 * an optional centered label for the text-bearing kinds). */
function drawShape(ctx: CanvasRenderingContext2D, s: DoodleStroke, w: number, h: number): void {
	const pts = s.points;
	if (pts.length === 0) return;
	const x1 = denormalizeX(pts[0][0], w);
	const y1 = denormalizeY(pts[0][1], h);
	const x2 = denormalizeX(pts[pts.length - 1][0], w);
	const y2 = denormalizeY(pts[pts.length - 1][1], h);
	const left = Math.min(x1, x2);
	const top = Math.min(y1, y2);
	const rw = Math.abs(x2 - x1);
	const rh = Math.abs(y2 - y1);
	const radius = Math.max(2, Math.min(14, rw / 4, rh / 4));

	if (s.tool === "rect" || s.tool === "rect-text") {
		ctx.beginPath();
		ctx.rect(left, top, rw, rh);
		fillIfAny(ctx, s);
		ctx.stroke();
	} else if (s.tool === "rrect") {
		ctx.beginPath();
		if (typeof ctx.roundRect === "function") ctx.roundRect(left, top, rw, rh, radius);
		else ctx.rect(left, top, rw, rh); // older browsers: plain rect
		fillIfAny(ctx, s);
		ctx.stroke();
	} else if (s.tool === "ellipse") {
		ctx.beginPath();
		ctx.ellipse(left + rw / 2, top + rh / 2, Math.max(rw / 2, 0.5), Math.max(rh / 2, 0.5), 0, 0, Math.PI * 2);
		fillIfAny(ctx, s);
		ctx.stroke();
	} else {
		// arrow + arrow-text: shaft + a proper head at the drag end
		ctx.beginPath();
		ctx.moveTo(x1, y1);
		ctx.lineTo(x2, y2);
		ctx.stroke();
		drawArrowHead(ctx, x1, y1, x2, y2, s.width);
	}

	// the label
	if (!s.text) return;
	const fs = fontSizeOf(s);
	ctx.font = `600 ${fs}px ui-sans-serif, system-ui, sans-serif`;
	ctx.textAlign = "center";
	ctx.textBaseline = "middle";
	// a SOLID fill swallows a same-color label — flip to a readable one
	const labelColor = s.fill === "solid" ? (readableOn(s.color) ?? s.color) : s.color;
	if (s.tool === "arrow-text") {
		fillTextWithHalo(ctx, s.text, (x1 + x2) / 2, (y1 + y2) / 2 - fs, fs, labelColor);
	} else {
		fillTextWithHalo(ctx, s.text, left + rw / 2, top + rh / 2, fs, labelColor);
	}
}

/** Smooth freehand — quadratic curves through the point midpoints (the
 * classic technique). `fromIndex` = last already-drawn point: the
 * subpath RESUMES at the midpoint of (fromIndex-1, fromIndex) — exactly
 * where the previous batch's true curve ended — so batched pieces tile
 * the final curve with no gaps or shifted vertices; the finished stroke
 * is restroked from 0 (structureEpoch) into one uniform path. */
function drawSmooth(
	ctx: CanvasRenderingContext2D,
	s: DoodleStroke,
	w: number,
	h: number,
	fromIndex: number,
): void {
	const pts = s.points;
	const start = Math.min(Math.max(0, fromIndex), pts.length - 1);
	ctx.beginPath();
	if (start === 0) {
		ctx.moveTo(denormalizeX(pts[0][0], w), denormalizeY(pts[0][1], h));
	} else {
		const px = (denormalizeX(pts[start - 1][0], w) + denormalizeX(pts[start][0], w)) / 2;
		const py = (denormalizeY(pts[start - 1][1], h) + denormalizeY(pts[start][1], h)) / 2;
		ctx.moveTo(px, py);
	}
	for (let i = start + 1; i < pts.length; i += 1) {
		const cx = denormalizeX(pts[i - 1][0], w);
		const cy = denormalizeY(pts[i - 1][1], h);
		const mx = (cx + denormalizeX(pts[i][0], w)) / 2;
		const my = (cy + denormalizeY(pts[i][1], h)) / 2;
		ctx.quadraticCurveTo(cx, cy, mx, my);
	}
	const last = pts[pts.length - 1];
	ctx.lineTo(denormalizeX(last[0], w), denormalizeY(last[1], h));
	ctx.stroke();
}

// ── connectors ───────────────────────────────────────────────────────────

/** Normalized bounding box of a stroke (text uses a measure-free
 * heuristic — canvas px dims sharpen it). */
export interface DoodleBounds {
	x1: number;
	y1: number;
	x2: number;
	y2: number;
}

export function strokeBoundsNorm(
	s: DoodleStroke,
	surfaceW = 0,
	surfaceH = 0,
): DoodleBounds | null {
	const pts = s.points;
	if (pts.length === 0) return null;
	if (s.tool === "text") {
		const fs = fontSizeOf(s);
		const wPx = Math.max((s.text?.length ?? 1) * fs * 0.58, fs);
		const hPx = fs * TEXT_LINE_HEIGHT;
		const [nx, ny] = pts[0];
		const halfW = wPx / 2 / Math.max(1, surfaceW);
		const halfH = hPx / 2 / Math.max(1, surfaceH);
		return {
			x1: clamp01(nx - halfW),
			y1: clamp01(ny - halfH),
			x2: clamp01(nx + halfW),
			y2: clamp01(ny + halfH),
		};
	}
	if (
		WHOLESALE_TOOLS.has(s.tool) ||
		s.tool === "image" // inserted images: two-point rect, same geometry
	) {
		// two-point geometry: endpoints define the box
		return {
			x1: Math.min(pts[0][0], pts[pts.length - 1][0]),
			y1: Math.min(pts[0][1], pts[pts.length - 1][1]),
			x2: Math.max(pts[0][0], pts[pts.length - 1][0]),
			y2: Math.max(pts[0][1], pts[pts.length - 1][1]),
		};
	}
	// freehand: bbox over every point
	let x1 = 1;
	let y1 = 1;
	let x2 = 0;
	let y2 = 0;
	for (const [x, y] of pts) {
		x1 = Math.min(x1, x);
		y1 = Math.min(y1, y);
		x2 = Math.max(x2, x);
		y2 = Math.max(y2, y);
	}
	return { x1, y1, x2, y2 };
}

/** The point where the segment (center → toward) EXITS a bounds rect,
 * in px space — the connector trim point. Affine-safe: normalized-space
 * incidence maps exactly onto screen space. */
export function boundaryPointOn(
	b: DoodleBounds,
	w: number,
	h: number,
	towardX: number,
	towardY: number,
): [number, number] {
	const x1 = b.x1 * w;
	const y1 = b.y1 * h;
	const x2 = b.x2 * w;
	const y2 = b.y2 * h;
	const cx = (x1 + x2) / 2;
	const cy = (y1 + y2) / 2;
	const dx = towardX - cx;
	const dy = towardY - cy;
	if (dx === 0 && dy === 0) return [cx, cy];
	const tx = dx > 0 ? (x2 - cx) / dx : dx < 0 ? (x1 - cx) / dx : Infinity;
	const ty = dy > 0 ? (y2 - cy) / dy : dy < 0 ? (y1 - cy) / dy : Infinity;
	const t = Math.min(tx, ty);
	return [cx + dx * t, cy + dy * t];
}

/** Resolve a connector's ROUTE in px space (renderer + hit tests share
 * it). Anchored ends trim to their shape's edge; the elbow routes via
 * the vertical midline of THIS surface (clean orthogonal on every
 * client's own aspect). */
export function connectorPathPoints(
	s: DoodleStroke,
	w: number,
	h: number,
	resolve?: StrokeResolver,
): Array<[number, number]> {
	const pts = s.points;
	if (pts.length === 0) return [];
	let ax = denormalizeX(pts[0][0], w);
	let ay = denormalizeY(pts[0][1], h);
	let bx = denormalizeX(pts[pts.length - 1][0], w);
	let by = denormalizeY(pts[pts.length - 1][1], h);
	const boundOf = (id: string | undefined) => {
		if (!id) return null;
		const target = resolve?.(id);
		return target ? strokeBoundsNorm(target, w, h) : null;
	};
	const boundA = boundOf(s.anchorA);
	const boundB = boundOf(s.anchorB);
	if (boundA) [ax, ay] = boundaryPointOn(boundA, w, h, bx, by);
	if (boundB) [bx, by] = boundaryPointOn(boundB, w, h, ax, ay);
	if (s.tool !== "connector-elbow") return [[ax, ay], [bx, by]];
	const midX = (ax + bx) / 2;
	return [[ax, ay], [midX, ay], [midX, by], [bx, by]];
}

function drawConnector(
	ctx: CanvasRenderingContext2D,
	s: DoodleStroke,
	w: number,
	h: number,
	resolve?: StrokeResolver,
): void {
	const route = connectorPathPoints(s, w, h, resolve);
	if (route.length < 2) return;
	ctx.beginPath();
	ctx.moveTo(route[0][0], route[0][1]);
	for (let i = 1; i < route.length; i += 1) ctx.lineTo(route[i][0], route[i][1]);
	ctx.stroke();
	const [tx, ty] = route[route.length - 1];
	const [fx, fy] = route[route.length - 2];
	if (Math.abs(tx - fx) + Math.abs(ty - fy) > 2) {
		drawArrowHead(ctx, fx, fy, tx, ty, s.width);
	}
}

// ── inserted-image decode cache ──────────────────────────────────────────

/** src (data URL) → decoded element. FIFO-capped — a board holds a
 * handful of images, and undo snapshots reuse the same srcs. */
const imageCache = new Map<string, HTMLImageElement>();
const imageLoadListeners = new Set<() => void>();

/** Register a repaint callback fired whenever a pending image finishes
 * decoding (each canvas surface registers its own). Returns the
 * unregister fn. */
export function onDoodleImageLoaded(fn: () => void): () => void {
	imageLoadListeners.add(fn);
	return () => {
		imageLoadListeners.delete(fn);
	};
}

/** Cached decoded image for a stroke src, priming the decode on first
 * use. Returns null until the bitmap is ready (the renderer paints a
 * placeholder meanwhile). */
function doodleImageEl(src: string): HTMLImageElement | null {
	const cached = imageCache.get(src);
	if (cached) return cached.complete && cached.naturalWidth > 0 ? cached : null;
	if (imageCache.size > 64) {
		const oldest = imageCache.keys().next().value;
		if (oldest !== undefined) imageCache.delete(oldest);
	}
	const img = new Image();
	img.decoding = "async";
	img.onload = () => {
		for (const fn of imageLoadListeners) fn();
	};
	img.src = src;
	imageCache.set(src, img);
	return null;
}

// ── hit-testing helpers (select tool) ────────────────────────────────────

/** Size (px) of the select-tool RESIZE handle on inserted images. */
export const IMAGE_HANDLE_PX = 10;

/** Whether a px point sits on the bottom-right resize handle of a
 * two-point rect (inserted images). */
export function onImageHandle(
	b: DoodleBounds | null,
	w: number,
	h: number,
	px: number,
	py: number,
): boolean {
	if (!b) return false;
	const cx = b.x2 * w;
	const cy = b.y2 * h;
	const half = IMAGE_HANDLE_PX / 2 + 3; // slop for touch pointers
	return Math.abs(px - cx) <= half && Math.abs(py - cy) <= half;
}

/** Squared px distance from point p to segment ab. */
export function distPointToSegSq(
	px: number,
	py: number,
	ax: number,
	ay: number,
	bx: number,
	by: number,
): number {
	const dx = bx - ax;
	const dy = by - ay;
	const lenSq = dx * dx + dy * dy;
	const t = lenSq === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq));
	const ex = ax + dx * t - px;
	const ey = ay + dy * t - py;
	return ex * ex + ey * ey;
}

/** Px-space distance from a point to a stroke's drawn path — polyline
 * for freehand/connectors/arrows, bbox edge test is done by the caller
 * for boxes. Returns Infinity for empty strokes. */
export function distPointToStrokePx(
	s: DoodleStroke,
	px: number,
	py: number,
	w: number,
	h: number,
	resolve?: StrokeResolver,
): number {
	const pts = s.points;
	if (pts.length === 0) return Infinity;
	if (pts.length === 1) {
		const dx = denormalizeX(pts[0][0], w) - px;
		const dy = denormalizeY(pts[0][1], h) - py;
		return Math.sqrt(dx * dx + dy * dy);
	}
	let best = Infinity;
	if (s.tool === "connector" || s.tool === "connector-elbow") {
		const route = connectorPathPoints(s, w, h, resolve);
		for (let i = 1; i < route.length; i += 1) {
			best = Math.min(
				best,
				distPointToSegSq(px, py, route[i - 1][0], route[i - 1][1], route[i][0], route[i][1]),
			);
		}
		return Math.sqrt(best);
	}
	let prevX = denormalizeX(pts[0][0], w);
	let prevY = denormalizeY(pts[0][1], h);
	for (let i = 1; i < pts.length; i += 1) {
		const x = denormalizeX(pts[i][0], w);
		const y = denormalizeY(pts[i][1], h);
		best = Math.min(best, distPointToSegSq(px, py, prevX, prevY, x, y));
		prevX = x;
		prevY = y;
	}
	return Math.sqrt(best);
}

/** Dot radius for single-point (tap) strokes. */
export function effectiveDotRadiusOf(s: DoodleStroke): number {
	const w =
		s.tool === "eraser"
			? Math.max(2, s.width * 3)
			: s.tool === "highlighter"
				? Math.max(6, s.width * 4)
				: s.width;
	return Math.max(w / 2, 0.6);
}

/** Full redraw of the whole stroke set (clear + paint every stroke). */
export function redrawAllOn(
	ctx: CanvasRenderingContext2D,
	strokes: DoodleStroke[],
	w: number,
	h: number,
	resolve?: StrokeResolver,
): void {
	ctx.clearRect(0, 0, w, h);
	for (const s of strokes) drawStrokeOn(ctx, s, w, h, 0, resolve);
}
