/**
 * doodle-editor.svelte.ts — LOCAL whiteboard engine for the composer
 * DoodleModal (2026-11).
 *
 * The MEETING whiteboard's store (services/calls/doodles.svelte.ts) is
 * hardwired to LiveKit channels — the composer needs the same mutation
 * surface (`beginStroke` / `strokePoints` / `endStroke` /
 * `updateStrokePoints` / `deleteStroke` / `setStrokeText`) WITHOUT the
 * wire. Strokes use the SHARED `DoodleStroke` type so the SHARED renderer
 * (`services/calls/doodle-render.ts`) paints them exactly like the
 * meeting board — composer and calls never diverge.
 *
 * Undo/redo are serialized snapshot stacks (capped) — a doodle's lifetime
 * is one modal session, so full snapshots beat per-stroke inverse ops and
 * survive every tool (shape labels, moves, deletes, clear).
 */
import {
	FILLABLE_TOOLS,
} from "$lib/services/calls/doodle-render";
import {
	clamp01,
	newStrokeId,
	type DoodleFill,
	type DoodlePoint,
	type DoodleStroke,
	type DoodleTool,
} from "$lib/services/calls/doodle-protocol";

const MAX_UNDO_SNAPSHOTS = 60;
/** Author tag on every stroke — a local editor has exactly one author. */
export const COMPOSER_AUTHOR = "composer";

export class DoodleEditor {
	/** All strokes, oldest first (the renderer paints in array order). */
	strokes = $state<DoodleStroke[]>([]);
	tool = $state<DoodleTool>("pen");
	color = $state("#111318");
	width = $state(3);
	fill = $state<DoodleFill>("none");
	/** SELECT tool: the hit stroke (dashed box + Delete target). */
	selectedId = $state<string | null>(null);
	/** Bumped on ANY render-visible change (rAF-batched repaints). */
	revision = $state(0);
	/** Bumped on STRUCTURAL changes (end/move/delete/label/undo/redo/clear)
	 * — the renderer restrokes everything as single paths so highlighter
	 * alpha stays uniform and eraser holes never ghost. */
	structureEpoch = $state(0);
	/** Reactive history flags (toolbar disabled states). */
	canUndo = $state(false);
	canRedo = $state(false);

	private undoStack: string[] = [];
	private redoStack: string[] = [];

	private touch(structural: boolean): void {
		this.revision += 1;
		if (structural) this.structureEpoch += 1;
	}

	private snapshot(): string {
		return JSON.stringify(this.strokes);
	}

	private syncHistoryFlags(): void {
		this.canUndo = this.undoStack.length > 0;
		this.canRedo = this.redoStack.length > 0;
	}

	/** Capture an undo point BEFORE a mutation (public: the modal calls it
	 * once at SELECT-drag start so a whole move is ONE undo step). */
	pushUndo(): void {
		this.undoStack.push(this.snapshot());
		if (this.undoStack.length > MAX_UNDO_SNAPSHOTS) this.undoStack.shift();
		this.redoStack = [];
		this.syncHistoryFlags();
	}

	findById(id: string): DoodleStroke | undefined {
		return this.strokes.find((s) => s.id === id);
	}

	// ── input API (mirrors the meeting board's store) ───────────────────

	/** Start a stroke at NORMALIZED (x, y) — returns the id for point batches. */
	beginStroke(x: number, y: number): string {
		this.pushUndo();
		const stroke: DoodleStroke = {
			id: newStrokeId(),
			author: COMPOSER_AUTHOR,
			color: this.color,
			width: this.width,
			tool: this.tool,
			points: [[clamp01(x), clamp01(y)]],
			done: false,
			fill: FILLABLE_TOOLS.has(this.tool) ? this.fill : undefined,
		};
		this.strokes = [...this.strokes, stroke];
		this.touch(false);
		return stroke.id;
	}

	/** Append a batch of NORMALIZED points (rAF-batched by the canvas). */
	strokePoints(id: string, points: DoodlePoint[]): void {
		if (points.length === 0) return;
		const stroke = this.findById(id);
		if (!stroke) return;
		for (const [x, y] of points) stroke.points.push([clamp01(x), clamp01(y)] as DoodlePoint);
		this.touch(false);
	}

	/** Finish a stroke — CONNECTORS pass the shapes their ends snapped to. */
	endStroke(id: string, anchorA?: string, anchorB?: string): void {
		const stroke = this.findById(id);
		if (!stroke) return;
		stroke.done = true;
		if (anchorA) stroke.anchorA = anchorA;
		if (anchorB) stroke.anchorB = anchorB;
		this.touch(true);
	}

	/** SELECT-move: REPLACE a stroke's points (drag publishes per rAF). */
	updateStrokePoints(id: string, points: DoodlePoint[]): void {
		const stroke = this.findById(id);
		if (!stroke) return;
		stroke.points = points.map(([x, y]) => [clamp01(x), clamp01(y)] as DoodlePoint);
		this.touch(true);
	}

	/** Remove any stroke (SELECT+Delete). */
	deleteStroke(id: string): void {
		if (!this.findById(id)) return;
		this.pushUndo();
		this.strokes = this.strokes.filter((s) => s.id !== id);
		if (this.selectedId === id) this.selectedId = null;
		this.touch(true);
	}

	/** Attach a LABEL to a text-bearing shape (arrow-text / rect-text / text). */
	setStrokeText(id: string, text: string): void {
		const clean = text.trim().slice(0, 240);
		if (!clean) return;
		const stroke = this.findById(id);
		if (!stroke) return;
		stroke.text = clean;
		this.touch(true);
	}

	/**
	 * INSERT AN IMAGE (2026-10-31): a finished image stroke — the caller
	 * (DoodleModal) computes the aspect-true normalized rect because only
	 * it knows the canvas box.
	 */
	insertImage(src: string, points: DoodlePoint[]): void {
		this.pushUndo();
		this.strokes = [
			...this.strokes,
			{
				id: newStrokeId(),
				author: COMPOSER_AUTHOR,
				color: "#ffffff",
				width: 2,
				tool: "image",
				points,
				done: true,
				src,
			},
		];
		this.touch(true);
	}

	/** SELECT-tool recolor of one stroke (its own undo step). */
	restyleStroke(id: string, color: string): void {
		const stroke = this.findById(id);
		if (!stroke || stroke.color === color) return;
		this.pushUndo();
		stroke.color = color;
		this.touch(true);
	}

	// ── history ─────────────────────────────────────────────────────────

	undo(): void {
		const prev = this.undoStack.pop();
		if (prev === undefined) return;
		this.redoStack.push(this.snapshot());
		this.strokes = JSON.parse(prev) as DoodleStroke[];
		if (this.selectedId && !this.findById(this.selectedId)) this.selectedId = null;
		this.touch(true);
		this.syncHistoryFlags();
	}

	redo(): void {
		const next = this.redoStack.pop();
		if (next === undefined) return;
		this.undoStack.push(this.snapshot());
		this.strokes = JSON.parse(next) as DoodleStroke[];
		if (this.selectedId && !this.findById(this.selectedId)) this.selectedId = null;
		this.touch(true);
		this.syncHistoryFlags();
	}

	/** Wipe the board (toolbar asks for confirmation first). */
	clearAll(): void {
		if (this.strokes.length === 0) return;
		this.pushUndo();
		this.strokes = [];
		this.selectedId = null;
		this.touch(true);
		this.syncHistoryFlags();
	}
}
