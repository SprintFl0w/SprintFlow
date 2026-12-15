<!--
	Mount (lead): NOT mounted directly — it is the shared renderer inside
	DoodleOverlay (annotation layer: inside .call-stage / .share-fullstage
	→ <DoodleOverlay />) and DoodleBoard (maximized main →
	{#if doodleStore.boardOpen}<DoodleBoard />{/if}). Dock control button
	"✏️ Doodles" → onclick={() => doodleStore.boardOpen = !doodleStore.boardOpen}
-->
<script lang="ts">
	/**
	 * DoodleCanvas — the shared stroke renderer + pointer input.
	 *
	 * Binds the `doodleStore.strokes` engine onto a <canvas>. Rendering is
	 * INCREMENTAL (only new points of known strokes; a single rAF-batched
	 * pass per store revision) with a FULL redraw whenever the stroke set
	 * structurally changes (undo/clear/move/label), when a stroke finishes
	 * (so completed strokes restroke as ONE path — highlighter alpha stays
	 * uniform) and on resize. devicePixelRatio-aware.
	 *
	 * When `interactive` the canvas accepts pointer input and emits
	 * NORMALIZED coordinates (0..1 relative to the canvas box — every
	 * client scales strokes to its own surface). Batches move points and
	 * publishes `stroke.points` ~every animation frame.
	 *
	 * Tool behaviors (2026-10-30):
	 *  - draw tools (pen/highlighter/shapes/smooth/connectors): drag;
	 *  - connectors additionally SNAP both ends to shapes under them and
	 *    ride `stroke.end { anchorA, anchorB }`;
	 *  - text: a CLICK places an (initially invisible) text stroke and
	 *    opens the label dialog — canceling removes the stroke;
	 *  - select: hit-test, drag to move (rAF-batched `stroke.update`
	 *    publishes), Delete/Backspace removes, Escape deselects; a dashed
	 *    box marks the selection.
	 */
	import { doodleStore } from "$lib/services/calls/doodles.svelte";
	import { callStore } from "$lib/services/calls.svelte";
	import {
		ANCHORABLE_TOOLS,
		WHOLESALE_TOOLS,
		distPointToStrokePx,
		drawStrokeOn,
		onDoodleImageLoaded,
		redrawAllOn,
		strokeBoundsNorm,
		onImageHandle,
		IMAGE_HANDLE_PX,
	} from "$lib/services/calls/doodle-render";
	import DoodleLabelDialog from "./DoodleLabelDialog.svelte";
	import { dock } from "../dock-state.svelte";
	import { imageFileFromPaste, pasteTargetIsEditable, prepareDoodleImage } from "$lib/services/calls/doodle-image";
	import {
		clamp01,
		normalizeX,
		normalizeY,
		type DoodlePoint,
		type DoodleStroke,
	} from "$lib/services/calls/doodle-protocol";

	interface Props {
		/** Accept pointer input (annotation layer / standalone board). */
		interactive?: boolean;
		/** INPUT-ONLY mode (2026-10-27): while a PEER's whiteboard is live
		 * the stage video ALREADY shows every stroke within LiveKit's fast
		 * round-trip — painting anything locally (the full set OR just the
		 * in-flight stroke) double-draws it at a different scale. Capture
		 * input, paint nothing; the video is the single renderer. */
		inputOnly?: boolean;
	}

	let { interactive = false, inputOnly = false }: Props = $props();

	let canvas = $state<HTMLCanvasElement | null>(null);
	let ctx: CanvasRenderingContext2D | null = null;
	let observer: ResizeObserver | null = null;

	// ── render bookkeeping (non-reactive) ─────────────────────────────────
	let renderedIds: string[] = [];
	let renderedPoints = new Map<string, number>();
	let lastStructureEpoch = -1;
	let lastSelectedId: string | null = null;
	let needsFullRedraw = true;
	let renderScheduled = false;

	// ── input bookkeeping (non-reactive) ──────────────────────────────────
	let labelKind = $state<"arrow-text" | "rect-text" | "text">("arrow-text");
	let labelStrokeId = $state<string | null>(null);
	/** FREE TEXT only: canceling the dialog removes the empty stroke. */
	let labelRemoveOnCancel = false;
	let drawing = false;
	let currentId = "";
	let pendingPoints: DoodlePoint[] = [];
	let flushScheduled = false;
	// SELECT-move
	let moving = false;
	let moveId = "";
	let moveOriginal: DoodlePoint[] = [];
	let moveStart: DoodlePoint = [0, 0];
	let latestPoint: DoodlePoint = [0, 0];
	let movePublishScheduled = false;
	// SELECT-resize (inserted images: drag the bbox corner)
	let resizing = false;
	let resizeId = "";

	/** Anchor/hit resolution — the LIVE stroke set is the source of truth. */
	const resolveStroke = (id: string): DoodleStroke | undefined =>
		doodleStore.strokes.find((s) => s.id === id);

	// ── rendering engine ─────────────────────────────────────────────────

	function scheduleRender(): void {
		if (renderScheduled) return;
		renderScheduled = true;
		requestAnimationFrame(() => {
			renderScheduled = false;
			renderFrame();
		});
	}

	function renderFrame(): void {
		if (!ctx || !canvas) return;
		if (inputOnly) return; // the stage video is the ONLY renderer here
		const strokes = doodleStore.strokes;
		if (doodleStore.structureEpoch !== lastStructureEpoch) {
			// a stroke ended/moved/lost its label (or the board was wiped) —
			// restroke completed strokes as single paths so highlighter alpha
			// stays uniform
			lastStructureEpoch = doodleStore.structureEpoch;
			needsFullRedraw = true;
		}
		if (doodleStore.selectedId !== lastSelectedId) {
			lastSelectedId = doodleStore.selectedId;
			needsFullRedraw = true; // the dashed selection box rides redraws
		}
		const ids = strokes.map((s) => s.id);
		// an in-flight ELASTIC tool (shapes/connectors) repaints WHOLESALE
		// every batch — the drag would otherwise stack ghost outlines
		const elasticTail = strokes.some(
			(s) => WHOLESALE_TOOLS.has(s.tool) && s.points.length > (renderedPoints.get(s.id) ?? 0),
		);
		const structuralChange =
			needsFullRedraw ||
			elasticTail ||
			ids.length !== renderedIds.length ||
			ids.some((id, i) => renderedIds[i] !== id);
		if (structuralChange) {
			redrawAll(strokes);
			renderedIds = ids;
			renderedPoints = new Map(strokes.map((s) => [s.id, s.points.length]));
			needsFullRedraw = false;
			return;
		}
		// incremental: only the NEW tail of each stroke
		for (const s of strokes) {
			const drawn = renderedPoints.get(s.id) ?? 0;
			if (s.points.length > drawn) {
				drawStroke(s, Math.max(0, drawn - 1));
				renderedPoints.set(s.id, s.points.length);
			}
		}
	}

	function redrawAll(strokes: DoodleStroke[]): void {
		if (!ctx || !canvas) return;
		redrawAllOn(ctx, strokes, canvas.clientWidth || 1, canvas.clientHeight || 1, resolveStroke);
		drawSelectionBox();
	}

	/** Dashed box around the selected stroke (SELECT tool feedback); an
	 * inserted image additionally gets a SOLID resize handle at the
	 * bbox's bottom-right corner. */
	function drawSelectionBox(): void {
		if (!ctx || !canvas || !doodleStore.selectedId) return;
		const s = resolveStroke(doodleStore.selectedId);
		if (!s) return;
		const w = canvas.clientWidth || 1;
		const h = canvas.clientHeight || 1;
		const b = strokeBoundsNorm(s, w, h);
		if (!b) return;
		const pad = 6 + s.width / 2;
		const accent =
			getComputedStyle(canvas).getPropertyValue("--accent").trim() || "#38bdf8";
		ctx.save();
		ctx.globalCompositeOperation = "source-over";
		ctx.globalAlpha = 0.9;
		ctx.strokeStyle = accent;
		ctx.lineWidth = 1.5;
		ctx.setLineDash([5, 4]);
		ctx.strokeRect(b.x1 * w - pad, b.y1 * h - pad, (b.x2 - b.x1) * w + pad * 2, (b.y2 - b.y1) * h + pad * 2);
		if (s.tool === "image") {
			ctx.setLineDash([]);
			ctx.fillStyle = accent;
			ctx.fillRect(b.x2 * w - IMAGE_HANDLE_PX / 2, b.y2 * h - IMAGE_HANDLE_PX / 2, IMAGE_HANDLE_PX, IMAGE_HANDLE_PX);
			ctx.strokeStyle = "#ffffff";
			ctx.lineWidth = 1;
			ctx.strokeRect(b.x2 * w - IMAGE_HANDLE_PX / 2, b.y2 * h - IMAGE_HANDLE_PX / 2, IMAGE_HANDLE_PX, IMAGE_HANDLE_PX);
		}
		ctx.restore();
	}

	/** Resolve a LiveKit identity to a display name (the roster is the
	 * source of truth; the identity string is the fallback). */
	function participantName(identity: string): string {
		return callStore.participants.find((p) => p.identity === identity)?.name ?? identity;
	}

	/** THE SHARED RENDERER — identical to every other surface:
	 * freehand tails, shapes, text labels and connectors all come from
	 * doodle-render.ts so sender and receivers never diverge. */
	function drawStroke(s: DoodleStroke, fromIndex: number): void {
		if (!ctx || !canvas) return;
		drawStrokeOn(ctx, s, canvas.clientWidth || 1, canvas.clientHeight || 1, fromIndex, resolveStroke);
	}

	// ── surface sizing (devicePixelRatio-aware) ───────────────────────────

	function resize(): void {
		if (!canvas) return;
		const rect = canvas.getBoundingClientRect();
		const dpr = Math.max(1, window.devicePixelRatio || 1);
		const w = Math.max(1, Math.round(rect.width));
		const h = Math.max(1, Math.round(rect.height));
		if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
			canvas.width = Math.round(w * dpr);
			canvas.height = Math.round(h * dpr);
		}
		ctx = canvas.getContext("2d");
		ctx?.setTransform(dpr, 0, 0, dpr, 0, 0);
		needsFullRedraw = true;
		scheduleRender();
	}

	$effect(() => {
		if (!canvas) return;
		ctx = canvas.getContext("2d");
		resize();
		observer = new ResizeObserver(() => resize());
		observer.observe(canvas);
		doodleStore.ensureWired();
		// an inserted image finishing its async decode needs a repaint
		const offImage = onDoodleImageLoaded(() => scheduleRender());
		return () => {
			observer?.disconnect();
			observer = null;
			offImage();
		};
	});

	// store revisions (and structure changes) schedule one batched render
	$effect(() => {
		void doodleStore.revision;
		void doodleStore.structureEpoch;
		scheduleRender();
	});

	// INSERTED IMAGE placement (2026-10-31): the toolbar only stages the
	// prepared src; THIS surface (it knows its own aspect) computes an
	// aspect-true centered rect and publishes it.
	$effect(() => {
		const pending = doodleStore.pendingImage;
		if (!pending || !canvas) return;
		doodleStore.pendingImage = null; // consume once
		const rect = canvas.getBoundingClientRect();
		const boxW = rect.width || 1;
		const boxH = rect.height || 1;
		const imgAspect = pending.w / Math.max(1, pending.h);
		let pxW = boxW * 0.4;
		let pxH = pxW / imgAspect;
		if (pxH > boxH * 0.6) {
			pxH = boxH * 0.6;
			pxW = pxH * imgAspect;
		}
		const nw = Math.min(0.9, pxW / boxW);
		const nh = Math.min(0.9, pxH / boxH);
		const x = clamp01((1 - nw) / 2);
		const y = clamp01((1 - nh) / 2);
		doodleStore.insertImage(pending.src, [
			[x, y],
			[clamp01(x + nw), clamp01(y + nh)],
		]);
	});

	// IMAGE PASTE (2026-11): ⌘/Ctrl+V an image anywhere while an
	// interactive doodle surface is up (the whiteboard OR the annotation
	// overlay) — the SAME prepare → pendingImage pipeline as the toolbar's
	// picker, so placement is the surface's aspect-true centered rect.
	// Text pastes fall through untouched, and a paste into a text field
	// (the label dialog, the composer) is never hijacked onto the board.
	$effect(() => {
		if (!interactive) return;
		const handler = (e: ClipboardEvent): void => {
			if (pasteTargetIsEditable(e)) return;
			const file = imageFileFromPaste(e);
			if (!file || !canvas) return;
			e.preventDefault();
			prepareDoodleImage(file)
				.then((prepared) => {
					doodleStore.pendingImage = { src: prepared.src, w: prepared.width, h: prepared.height };
				})
				.catch((err: unknown) => {
					dock.showCallToast(err instanceof Error ? err.message : "Could not paste that image");
				});
		};
		window.addEventListener("paste", handler);
		return () => window.removeEventListener("paste", handler);
	});

	// ── pointer input → normalized points ────────────────────────────────

	function normalizedFromEvent(e: PointerEvent): DoodlePoint {
		const rect = canvas!.getBoundingClientRect();
		return [
			normalizeX(e.clientX - rect.left, rect.width),
			normalizeY(e.clientY - rect.top, rect.height),
		];
	}

	function flushPending(): void {
		flushScheduled = false;
		if (!drawing || pendingPoints.length === 0) return;
		const batch = pendingPoints;
		pendingPoints = [];
		doodleStore.strokePoints(currentId, batch);
	}

	function scheduleFlush(): void {
		if (flushScheduled) return;
		flushScheduled = true;
		requestAnimationFrame(flushPending);
	}

	// ── SELECT: hit-testing + move ────────────────────────────────────────

	const BOX_HIT_TOOLS = new Set(["rect", "rrect", "ellipse", "rect-text", "text", "image"]);
	const HIT_TOLERANCE_PX = 8;

	/** Topmost stroke under a NORMALIZED point (erasers aren't selectable;
	 * boxes hit by padded bbox, paths by px distance). */
	function hitTest(nx: number, ny: number): DoodleStroke | null {
		if (!canvas) return null;
		const rect = canvas.getBoundingClientRect();
		const px = nx * rect.width;
		const py = ny * rect.height;
		const strokes = doodleStore.strokes;
		for (let i = strokes.length - 1; i >= 0; i -= 1) {
			const s = strokes[i];
			if (s.tool === "eraser") continue;
			if (BOX_HIT_TOOLS.has(s.tool)) {
				const b = strokeBoundsNorm(s, rect.width, rect.height);
				if (!b) continue;
				const pad = (s.tool === "text" ? 4 : HIT_TOLERANCE_PX) + s.width / 2;
				if (
					px >= b.x1 * rect.width - pad &&
					px <= b.x2 * rect.width + pad &&
					py >= b.y1 * rect.height - pad &&
					py <= b.y2 * rect.height + pad
				) {
					return s;
				}
			} else {
				const d = distPointToStrokePx(s, px, py, rect.width, rect.height, resolveStroke);
				if (d <= HIT_TOLERANCE_PX + s.width / 2) return s;
			}
		}
		return null;
	}

	function shiftedPoints(dx: number, dy: number): DoodlePoint[] {
		return moveOriginal.map(([px, py]) => [clamp01(px + dx), clamp01(py + dy)] as DoodlePoint);
	}

	function scheduleMovePublish(): void {
		if (movePublishScheduled) return;
		movePublishScheduled = true;
		requestAnimationFrame(() => {
			movePublishScheduled = false;
			if (!moving) return;
			// last packet wins on the wire; locally it IS the render pass
			// (stroke.update bumps structureEpoch → full redraw, no ghosts)
			doodleStore.updateStrokePoints(moveId, shiftedPoints(latestPoint[0] - moveStart[0], latestPoint[1] - moveStart[1]));
		});
	}

	/** IMAGE RESIZE (drag the bbox corner): keep points[0] anchored,
	 * move points[1] to the pointer (≥0.01 size so the rect never
	 * inverts). Rides the SAME stroke.update wire shape as a move. */
	function scheduleResizePublish(): void {
		if (movePublishScheduled) return;
		movePublishScheduled = true;
		requestAnimationFrame(() => {
			movePublishScheduled = false;
			if (!resizing) return;
			const s = resolveStroke(resizeId);
			if (!s || s.points.length === 0) return;
			const [x1, y1] = s.points[0];
			doodleStore.updateStrokePoints(resizeId, [
				[x1, y1],
				[clamp01(Math.max(x1 + 0.01, latestPoint[0])), clamp01(Math.max(y1 + 0.01, latestPoint[1]))],
			] as DoodlePoint[]);
		});
	}

	// ── CONNECTORS: snap release points to shapes ─────────────────────────

	/** Stroke id of the ANCHORABLE shape under a NORMALIZED point (±10px
	 * slop), topmost first — null when the end stays unattached. */
	function findAnchorAt(p: DoodlePoint, ignoreId: string): string | null {
		if (!canvas) return null;
		const rect = canvas.getBoundingClientRect();
		const px = p[0] * rect.width;
		const py = p[1] * rect.height;
		const PAD = 10;
		const strokes = doodleStore.strokes;
		for (let i = strokes.length - 1; i >= 0; i -= 1) {
			const s = strokes[i];
			if (!ANCHORABLE_TOOLS.has(s.tool) || s.id === ignoreId) continue;
			const b = strokeBoundsNorm(s, rect.width, rect.height);
			if (!b) continue;
			if (
				px >= b.x1 * rect.width - PAD &&
				px <= b.x2 * rect.width + PAD &&
				py >= b.y1 * rect.height - PAD &&
				py <= b.y2 * rect.height + PAD
			) {
				return s.id;
			}
		}
		return null;
	}

	// ── pointer handlers (tool-branched) ──────────────────────────────────

	function onPointerDown(e: PointerEvent): void {
		if (!interactive || !canvas) return;
		if (e.pointerType === "mouse" && e.button !== 0) return;
		e.preventDefault();
		const tool = doodleStore.tool;
		const [x, y] = normalizedFromEvent(e);
		latestPoint = [clamp01(x), clamp01(y)];
		if (tool === "select") {
			canvas.setPointerCapture(e.pointerId);
			// RESIZE first: the handle of the CURRENTLY selected image
			// wins over re-hit-testing (so the corner stays grabbable).
			const rect = canvas.getBoundingClientRect();
			const sel = doodleStore.selectedId ? resolveStroke(doodleStore.selectedId) : null;
			if (sel?.tool === "image") {
				const b = strokeBoundsNorm(sel, rect.width, rect.height);
				if (onImageHandle(b, rect.width, rect.height, latestPoint[0] * rect.width, latestPoint[1] * rect.height)) {
					resizing = true;
					resizeId = sel.id;
					return;
				}
			}
			const hit = hitTest(latestPoint[0], latestPoint[1]);
			if (!hit) {
				doodleStore.selectedId = null;
				return;
			}
			doodleStore.selectedId = hit.id;
			moving = true;
			moveId = hit.id;
			moveOriginal = hit.points.map((p) => [p[0], p[1]] as DoodlePoint);
			moveStart = [latestPoint[0], latestPoint[1]];
			return;
		}
		if (tool === "text") {
			// FREE TEXT: click → an (invisible until labeled) text stroke +
			// the label dialog; canceling removes the stroke again.
			const id = doodleStore.beginStroke(latestPoint[0], latestPoint[1]);
			doodleStore.endStroke(id);
			labelKind = "text";
			labelStrokeId = id;
			labelRemoveOnCancel = true;
			return;
		}
		canvas.setPointerCapture(e.pointerId);
		drawing = true;
		currentId = "";
		pendingPoints = [];
		currentId = doodleStore.beginStroke(latestPoint[0], latestPoint[1]);
	}

	function onPointerMove(e: PointerEvent): void {
		if (!interactive) return;
		const [x, y] = normalizedFromEvent(e);
		latestPoint = [clamp01(x), clamp01(y)];
		// POINTER CURSOR (data-only board): ride the unreliable channel —
		// publishCursor throttles to ~20Hz internally; hovering counts too
		doodleStore.publishCursor(latestPoint[0], latestPoint[1]);
		if (moving) {
			scheduleMovePublish();
			return;
		}
		if (resizing) {
			scheduleResizePublish();
			return;
		}
		if (!drawing) return;
		// clamp in-box: pointer capture keeps events flowing past the edges
		pendingPoints.push(latestPoint);
		scheduleFlush();
	}

	function onPointerUp(e: PointerEvent): void {
		if (moving) {
			e.preventDefault();
			// final position (the rAF publish may not have fired for the
			// last delta yet)
			doodleStore.updateStrokePoints(
				moveId,
				shiftedPoints(latestPoint[0] - moveStart[0], latestPoint[1] - moveStart[1]),
			);
			moving = false;
			moveId = "";
			return;
		}
		if (resizing) {
			e.preventDefault();
			// final corner position (the rAF publish may not have fired)
			const s = resolveStroke(resizeId);
			if (s && s.points.length > 0) {
				const [x1, y1] = s.points[0];
				doodleStore.updateStrokePoints(resizeId, [
					[x1, y1],
					[clamp01(Math.max(x1 + 0.01, latestPoint[0])), clamp01(Math.max(y1 + 0.01, latestPoint[1]))],
				] as DoodlePoint[]);
			}
			resizing = false;
			resizeId = "";
			return;
		}
		if (!drawing) return;
		e.preventDefault();
		if (pendingPoints.length > 0) flushPending();
		const tool = doodleStore.tool;
		const strokeId = currentId;
		// CONNECTORS: resolve both endpoint snaps NOW — the anchors ride
		// stroke.end so every client trims to the same shapes.
		if (tool === "connector" || tool === "connector-elbow") {
			const stroke = resolveStroke(strokeId);
			const last = stroke?.points[stroke.points.length - 1];
			const first = stroke?.points[0];
			doodleStore.endStroke(
				strokeId,
				(first ? findAnchorAt(first, strokeId) : null) ?? undefined,
				(last ? findAnchorAt(last, strokeId) : null) ?? undefined,
			);
		} else {
			doodleStore.endStroke(strokeId);
		}
		drawing = false;
		currentId = "";
		// TEXT-BEARING SHAPES: a proper native <dialog> asks for the label
		// right after the drag ends (NEVER window.prompt — 2026-10-27).
		if ((tool === "arrow-text" || tool === "rect-text") && strokeId) {
			labelKind = tool;
			labelStrokeId = strokeId;
			labelRemoveOnCancel = false;
		}
	}

	function onPointerCancel(): void {
		if (moving) {
			moving = false;
			moveId = "";
			return;
		}
		if (resizing) {
			resizing = false;
			resizeId = "";
			return;
		}
		if (!drawing) return;
		if (pendingPoints.length > 0) flushPending();
		doodleStore.endStroke(currentId);
		drawing = false;
		currentId = "";
	}

	// ── keyboard (SELECT tool): Delete removes, Escape deselects ─────────

	function onKeyDown(e: KeyboardEvent): void {
		if (!interactive) return;
		const target = e.target as HTMLElement | null;
		if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable)) {
			return;
		}
		if (e.key === "Escape") {
			doodleStore.selectedId = null;
			return;
		}
		if ((e.key === "Delete" || e.key === "Backspace") && doodleStore.selectedId) {
			e.preventDefault();
			doodleStore.deleteStroke(doodleStore.selectedId);
			doodleStore.selectedId = null;
		}
	}

	// ── label dialog wiring ───────────────────────────────────────────────

	function onLabelSubmit(text: string): void {
		if (labelStrokeId) doodleStore.setStrokeText(labelStrokeId, text);
		labelStrokeId = null;
		labelRemoveOnCancel = false;
	}

	function onLabelCancel(): void {
		if (labelStrokeId && labelRemoveOnCancel) doodleStore.deleteStroke(labelStrokeId);
		labelStrokeId = null;
		labelRemoveOnCancel = false;
	}

	const cursor = $derived(
		!interactive
			? "default"
			: doodleStore.tool === "select"
				? "default"
				: doodleStore.tool === "text"
					? "text"
					: "crosshair",
	);
</script>

<!-- A finished stroke fires a click that would bubble to .call-stage's
     maximize toggle (pointer events do not suppress click) — swallow it
     here; the canvas is pointer-transparent when not interactive. -->
<canvas
	bind:this={canvas}
	class="doodle-canvas"
	class:interactive
	style:cursor={cursor}
	onpointerdown={onPointerDown}
	onpointermove={onPointerMove}
	onpointerup={onPointerUp}
	onpointercancel={onPointerCancel}
	onclick={(e) => e.stopPropagation()}
	aria-label="Doodles canvas"
></canvas>

<svelte:window onkeydown={onKeyDown} />

{#if canvas}
	{#each Object.entries(doodleStore.remoteCursors) as [identity, cur] (identity)}
		{#if identity !== doodleStore.localIdentity}
			<div
				class="remote-cursor"
				style="left: {cur.x * 100}%; top: {cur.y * 100}%;"
				data-identity={identity}
			>
				<span class="ph ph-cursor-fill"></span>
				<span class="cursor-name">{participantName(identity)}</span>
			</div>
		{/if}
	{/each}
{/if}

{#if labelStrokeId}
	<DoodleLabelDialog
		kind={labelKind}
		onSubmit={onLabelSubmit}
		onCancel={onLabelCancel}
	/>
{/if}

<style>
	/* REMOTE POINTER CURSORS (data-only board) — pure DOM, no canvas
	 * repaint; the store prunes after 2.5s of silence. */
	.remote-cursor {
		position: absolute;
		display: flex;
		align-items: center;
		gap: 2px;
		pointer-events: none;
		transform: translate(-2px, -2px);
		z-index: 5;
		color: var(--accent);
		filter: drop-shadow(0 1px 2px rgba(0, 0, 0, 0.45));
	}

	.remote-cursor .cursor-name {
		font-size: 10px;
		font-weight: 700;
		color: var(--text-primary);
		background: var(--popover-tint, var(--bg-surface));
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 1px 6px;
		white-space: nowrap;
	}

	.doodle-canvas {
		display: block;
		width: 100%;
		height: 100%;
		touch-action: none;
		/* transparent by default — the surface beneath shows through */
		pointer-events: none;
		cursor: default;
	}
	.doodle-canvas.interactive {
		pointer-events: auto;
	}
</style>
