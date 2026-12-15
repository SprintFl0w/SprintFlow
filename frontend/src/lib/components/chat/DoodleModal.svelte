<!--
	DoodleModal.svelte — chat WHITEBOARD editor on a native <dialog>.

	Full parity with the MEETING whiteboard (calls/doodles): every stroke
	uses the SHARED DoodleStroke type and is painted by the SHARED renderer
	(services/calls/doodle-render.ts) via a local engine
	(chat/doodle-editor.svelte.ts — same mutation surface as the meeting
	store, minus the LiveKit wire). Tools: select (hit-test / move /
	DELETE, corner-resize for images, palette recolors the selection),
	pen, smooth, highlighter, eraser, free text, rect, rounded rect,
	ellipse, arrow, arrow-text, rect-text, connector, elbow connector,
	INSERTED IMAGES (toolbar file picker or ⌘/Ctrl+V paste → downscaled
	data URL stroke) —
	with per-shape fill (none / translucent / solid), labels via the
	SHARED DoodleLabelDialog and connector ends that SNAP to shapes and
	trim to their edges. The PAPER is selectable (theme auto / presets /
	color wheel) and templates draw contrast-aware over it.

	Mirrors ImageCropModal's structure (Modal.svelte top-layer host + an
	OPAQUE panel — the user-mandated popup rule). The canvas runs on a
	CANVAS SIZE PRESET (Small 700×450 up to Large 1400×900, plus 16:9 /
	4:3 / square) scaled by devicePixelRatio — strokes are stored
	NORMALIZED, so switching size re-scales the buffer (working resolution
	AND export size) and the content stretches proportionally; the
	display keeps the preset's aspect.

	ANNOTATE MODE (2026-10-31): pass `annotateFile` and the canvas takes
	the image's own resolution (long edge capped at 1600) with the image
	as the paper — the template / size / paper pickers hide. Export is
	`${original}-annotated.png`, composited opaque (image + strokes).

	Templates: Blank | Grid | Lines | Axes — rendered to an OFFSCREEN
	background layer composed UNDER the stroke layer (the eraser is
	destination-out on the stroke layer only, so it can never punch holes
	in the paper).

	Export: canvas.toBlob("image/png") → File handed to the parent (the
	composer stages it through the existing AttachmentManager pipeline —
	zero new backend). Esc closes via Modal.

	Usage:
		{#if doodleOpen}
			<DoodleModal onsave={(file) => …} oncancel={() => doodleOpen = false} />
		{/if}
-->
<script lang="ts">
	import Modal from "$lib/components/Modal.svelte";
	import DoodleLabelDialog from "$lib/components/calls/doodles/DoodleLabelDialog.svelte";
	import {
		ANCHORABLE_TOOLS,
		FILLABLE_TOOLS,
		IMAGE_HANDLE_PX,
		WHOLESALE_TOOLS,
		distPointToStrokePx,
		onDoodleImageLoaded,
		onImageHandle,
		redrawAllOn,
		strokeBoundsNorm,
	} from "$lib/services/calls/doodle-render";
		import {
		clamp01,
		type DoodleFill,
		type DoodlePoint,
		type DoodleStroke,
		type DoodleTool,
	} from "$lib/services/calls/doodle-protocol";
	import { DoodleEditor } from "./doodle-editor.svelte";
	import DoodleModalBar from "./DoodleModalBar.svelte";
	import {
		BG_PRESETS,
		CANVAS_SIZES,
		TEMPLATES,
		type BgColor,
		type TemplateId,
		luminanceOf,
	} from "./doodle-modal-config";
	import type { PreparedDoodleImage } from "$lib/services/calls/doodle-image";
	import { imageFileFromPaste, pasteTargetIsEditable, prepareDoodleImage } from "$lib/services/calls/doodle-image";

	interface Props {
		title?: string;
		onsave?: (file: File) => void;
		oncancel?: () => void;
		/** ANNOTATE MODE: an uploaded image to draw over — the canvas takes
		 * the image's resolution (capped) and the paper pickers hide. */
		annotateFile?: File | null;
	}

	let { title = "Whiteboard", onsave, oncancel, annotateFile = null }: Props = $props();

	// palette / tools / templates / canvas sizes / paper presets live in
	// doodle-modal-config.ts (shared with DoodleModalBar)

	const editor = new DoodleEditor();

	// ── canvas state (non-reactive internals; $state only where UI reads it) ──
	/** Logical drawing size (buffer px at dpr 1) — changed by the presets. */
	let logicalW = $state(700);
	let logicalH = $state(450);
	let canvasSize = $state("small");
	let dpr = 1;
	let W = 0;
	let H = 0;
	let canvas = $state<HTMLCanvasElement | null>(null);
	let ctx: CanvasRenderingContext2D | null = null;
	/** Offscreen template layer — redrawn on template change, composed under
	 *  the strokes at draw AND export time (bg + strokes, opaque). */
	let bgCanvas: HTMLCanvasElement | null = null;
	/** Offscreen stroke layer — the SHARED renderer paints here (eraser is
	 *  destination-out so it can never punch holes in the template). */
	let strokeCanvas: HTMLCanvasElement | null = null;

	let template = $state<TemplateId>("blank");
	let saving = $state(false);
	/** Insert-image failures surface next to the footer hint. */
	let insertError = $state<string | null>(null);

	// ── paper color (2026-10-31) — "auto" follows the theme ─────────────
	let bgColor = $state<BgColor>("auto");

	// ── ANNOTATE MODE: an uploaded image becomes the paper ──────────────
	/** Decoded background image (plain — read at paint time). */
	let annotateImg: HTMLImageElement | null = null;
	/** Export name base (original file without extension). */
	let annotateBase = "image";
	/** Natural dims, $state so the setup effect re-runs on decode. */
	let annotateDims = $state<{ w: number; h: number } | null>(null);
	const annotating = $derived(annotateFile !== null);

	$effect(() => {
		const file = annotateFile;
		if (!file) {
			annotateDims = null;
			annotateImg = null;
			return;
		}
		const url = URL.createObjectURL(file);
		annotateBase = file.name.replace(/\.[^.]+$/, "") || "image";
		const img = new Image();
		let dead = false;
		img.onload = () => {
			if (dead) return;
			annotateImg = img;
			annotateDims = { w: img.naturalWidth, h: img.naturalHeight };
		};
		img.onerror = () => {
			if (dead) return;
			annotateImg = null;
			annotateDims = { w: 1050, h: 675 }; // undecodable: plain paper
		};
		img.src = url;
		return () => {
			dead = true;
			annotateImg = null;
			URL.revokeObjectURL(url);
		};
	});

	// label-dialog wiring (arrow-text / rect-text / text)
	let labelKind = $state<"arrow-text" | "rect-text" | "text">("text");
	let labelStrokeId = $state<string | null>(null);
	/** FREE TEXT only: canceling the dialog removes the empty stroke. */
	let labelRemoveOnCancel = false;

	// ── input bookkeeping (non-reactive) ──────────────────────────────────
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
	let moveScheduled = false;
	// SELECT-resize (inserted images: drag the bbox corner)
	let resizing = false;
	let resizeId = "";

	const resolveStroke = (id: string): DoodleStroke | undefined => editor.findById(id);

	// ── setup (re-runs when the canvas SIZE preset changes, or the
	//    annotate image decodes) ──────────────────────────────────────────
	$effect(() => {
		if (!canvas) return;
		let pw: number;
		let ph: number;
		if (annotateFile) {
			const dims = annotateDims; // tracked: buffers arrive on this re-run
			if (!dims) return; // still decoding
			const cap = 1600;
			const scale = Math.min(1, cap / Math.max(dims.w, dims.h));
			pw = Math.max(1, Math.round(dims.w * scale));
			ph = Math.max(1, Math.round(dims.h * scale));
		} else {
			// track the preset: a change re-creates the buffers and re-renders
			const preset = CANVAS_SIZES.find((s) => s.id === canvasSize) ?? CANVAS_SIZES[0];
			pw = preset.w;
			ph = preset.h;
		}
		logicalW = pw;
		logicalH = ph;
		dpr = Math.min(2, Math.max(1, window.devicePixelRatio || 1));
		W = Math.round(logicalW * dpr);
		H = Math.round(logicalH * dpr);
		canvas.width = W;
		canvas.height = H;
		ctx = canvas.getContext("2d");
		bgCanvas = document.createElement("canvas");
		bgCanvas.width = W;
		bgCanvas.height = H;
		strokeCanvas = document.createElement("canvas");
		strokeCanvas.width = W;
		strokeCanvas.height = H;
		drawBackground();
		renderFrame();
	});

	// an inserted image finishing its async decode needs a repaint
	$effect(() => {
		return onDoodleImageLoaded(() => scheduleRender());
	});

	// ── rendering: template → stroke layer (SHARED renderer) → composite ──

	function scheduleRender(): void {
		if (renderScheduled) return;
		renderScheduled = true;
		requestAnimationFrame(() => {
			renderScheduled = false;
			renderFrame();
		});
	}
	let renderScheduled = false;

	function renderFrame(): void {
		if (!ctx || !canvas || !strokeCanvas) return;
		// the SHARED renderer paints the stroke layer — composer and meeting
		// board can never diverge on shapes, labels or connectors
		redrawAllOn(strokeCanvas.getContext("2d")!, editor.strokes, W, H, resolveStroke);
		ctx.globalCompositeOperation = "source-over";
		ctx.globalAlpha = 1;
		ctx.clearRect(0, 0, W, H);
		ctx.drawImage(bgCanvas!, 0, 0);
		ctx.drawImage(strokeCanvas, 0, 0);
		drawSelectionBox();
	}

	/** Dashed box around the selected stroke (SELECT tool feedback); an
	 * inserted image additionally gets a SOLID resize handle at the
	 * bbox's bottom-right corner. */
	function drawSelectionBox(): void {
		if (!ctx || !editor.selectedId) return;
		const s = resolveStroke(editor.selectedId);
		if (!s) return;
		const b = strokeBoundsNorm(s, W, H);
		if (!b) return;
		const pad = 6 + s.width / 2;
		ctx.save();
		ctx.globalCompositeOperation = "source-over";
		ctx.globalAlpha = 0.9;
		ctx.strokeStyle = "#38bdf8";
		ctx.lineWidth = 1.5;
		ctx.setLineDash([5, 4]);
		ctx.strokeRect(b.x1 * W - pad, b.y1 * H - pad, (b.x2 - b.x1) * W + pad * 2, (b.y2 - b.y1) * H + pad * 2);
		if (s.tool === "image") {
			ctx.setLineDash([]);
			ctx.fillStyle = "#38bdf8";
			ctx.fillRect(b.x2 * W - IMAGE_HANDLE_PX / 2, b.y2 * H - IMAGE_HANDLE_PX / 2, IMAGE_HANDLE_PX, IMAGE_HANDLE_PX);
			ctx.strokeStyle = "#ffffff";
			ctx.lineWidth = 1;
			ctx.strokeRect(b.x2 * W - IMAGE_HANDLE_PX / 2, b.y2 * H - IMAGE_HANDLE_PX / 2, IMAGE_HANDLE_PX, IMAGE_HANDLE_PX);
		}
		ctx.restore();
	}

	// ── template paper (the same four templates as before) ───────────────

	// The same cheap light-theme check mermaid uses (services/theme.ts is the
	// canonical list): the Light & Bright set gets paper-white, the rest a
	// dark slate. Both are OPAQUE so the exported PNG never carries alpha.
	function isLightTheme(): boolean {
		return [
			"sprintflow-light",
			"github-light",
			"catppuccin-latte",
			"solarized-light",
			"paper-ink",
			"dawn-mist",
			"matcha-cream",
			"sakura-bloom",
		].includes(document.documentElement.getAttribute("data-theme") ?? "");
	}

	function drawBackground(): void {
		if (!bgCanvas) return;
		const c = bgCanvas.getContext("2d");
		if (!c) return;
		c.globalCompositeOperation = "source-over";
		// ANNOTATE MODE: the uploaded image IS the paper (white matte
		// under it keeps the export opaque if the source has alpha).
		if (annotating) {
			c.globalAlpha = 1;
			c.fillStyle = "#ffffff";
			c.fillRect(0, 0, W, H);
			if (annotateImg) c.drawImage(annotateImg, 0, 0, W, H);
			return;
		}
		const light = isLightTheme();
		const bg = bgColor === "auto" ? (light ? "#ffffff" : "#171a21") : bgColor;
		c.globalAlpha = 1;
		c.fillStyle = bg;
		c.fillRect(0, 0, W, H);
		// grid line colors follow the PAPER (a dark paper wants light ink)
		const lum = luminanceOf(bg);
		const dark = lum === null ? !light : lum < 0.45;
		const minor = dark ? "rgba(255,255,255,0.07)" : "rgba(15,23,42,0.08)";
		const major = dark ? "rgba(255,255,255,0.20)" : "rgba(15,23,42,0.20)";
		const ink = dark ? "#94a3b8" : "#475569";
		const cell = 32 * dpr; // minor grid cell (graph paper)
		const line = (x1: number, y1: number, x2: number, y2: number, style: string, width = 1) => {
			c.strokeStyle = style;
			c.lineWidth = width;
			c.beginPath();
			c.moveTo(x1, y1);
			c.lineTo(x2, y2);
			c.stroke();
		};
		if (template === "grid" || template === "lines") {
			const gap = template === "grid" ? cell : 28 * dpr;
			for (let x = gap; x < W; x += gap) line(x, 0, x, H, minor);
			for (let y = gap; y < H; y += gap) line(0, y, W, y, minor);
		}
		if (template === "axes") {
			const row = 48 * dpr;
			for (let y = H / 2; y > 0; y -= row) line(0, y, W, y, minor);
			for (let y = H / 2 + row; y < H; y += row) line(0, y, W, y, minor);
			const cx = Math.round(W / 2);
			const cy = Math.round(H / 2);
			line(0, cy, W, cy, major, 1.5);
			line(cx, 0, cx, H, major, 1.5);
			const head = 10 * dpr;
			c.fillStyle = major;
			c.beginPath();
			c.moveTo(W - 1, cy);
			c.lineTo(W - 1 - head, cy - head / 2);
			c.lineTo(W - 1 - head, cy + head / 2);
			c.closePath();
			c.fill();
			c.beginPath();
			c.moveTo(cx, 1);
			c.lineTo(cx - head / 2, 1 + head);
			c.lineTo(cx + head / 2, 1 + head);
			c.closePath();
			c.fill();
			c.fillStyle = ink;
			c.font = `${11 * dpr}px ui-sans-serif, system-ui, sans-serif`;
			c.fillText("x", W - 16 * dpr, cy + 14 * dpr);
			c.fillText("y", cx + 6 * dpr, 14 * dpr);
		}
	}

	function setTemplate(id: TemplateId): void {
		template = id;
		drawBackground();
		renderFrame();
	}

	/** Paper color → repaint (annotating: no picker, the image rules). */
	function setBgColor(color: BgColor): void {
		bgColor = color;
		drawBackground();
		renderFrame();
	}

	// ── pointer input → normalized points ────────────────────────────────

	function normalizedFromEvent(e: PointerEvent): DoodlePoint {
		const rect = canvas!.getBoundingClientRect();
		return [clamp01((e.clientX - rect.left) / rect.width), clamp01((e.clientY - rect.top) / rect.height)];
	}

	function flushPending(): void {
		flushScheduled = false;
		if (!drawing || pendingPoints.length === 0) return;
		const batch = pendingPoints;
		pendingPoints = [];
		editor.strokePoints(currentId, batch);
	}

	function scheduleFlush(): void {
		if (flushScheduled) return;
		flushScheduled = true;
		requestAnimationFrame(flushPending);
	}

	// ── SELECT: hit-testing + move (same rules as the meeting board) ─────

	const BOX_HIT_TOOLS = new Set<DoodleTool>(["rect", "rrect", "ellipse", "rect-text", "text", "image"]);
	const HIT_TOLERANCE_PX = 8;

	function hitTest(nx: number, ny: number): DoodleStroke | null {
		const px = nx * W;
		const py = ny * H;
		const strokes = editor.strokes;
		for (let i = strokes.length - 1; i >= 0; i -= 1) {
			const s = strokes[i];
			if (s.tool === "eraser") continue;
			if (BOX_HIT_TOOLS.has(s.tool)) {
				const b = strokeBoundsNorm(s, W, H);
				if (!b) continue;
				const pad = (s.tool === "text" ? 4 : HIT_TOLERANCE_PX) + s.width / 2;
				if (px >= b.x1 * W - pad && px <= b.x2 * W + pad && py >= b.y1 * H - pad && py <= b.y2 * H + pad) {
					return s;
				}
			} else {
				const d = distPointToStrokePx(s, px, py, W, H, resolveStroke);
				if (d <= HIT_TOLERANCE_PX + s.width / 2) return s;
			}
		}
		return null;
	}

	function shiftedPoints(dx: number, dy: number): DoodlePoint[] {
		return moveOriginal.map(([px, py]) => [clamp01(px + dx), clamp01(py + dy)] as DoodlePoint);
	}

	function scheduleMove(): void {
		if (moveScheduled) return;
		moveScheduled = true;
		requestAnimationFrame(() => {
			moveScheduled = false;
			if (!moving) return;
			editor.updateStrokePoints(moveId, shiftedPoints(latestPoint[0] - moveStart[0], latestPoint[1] - moveStart[1]));
		});
	}

	/** IMAGE RESIZE (drag the bbox corner): keep points[0] anchored and
	 * move points[1] to the pointer (≥0.01 so the rect never inverts). */
	function applyResize(): void {
		const s = resolveStroke(resizeId);
		if (!s || s.points.length === 0) return;
		const [x1, y1] = s.points[0];
		editor.updateStrokePoints(resizeId, [
			[x1, y1],
			[clamp01(Math.max(x1 + 0.01, latestPoint[0])), clamp01(Math.max(y1 + 0.01, latestPoint[1]))],
		] as DoodlePoint[]);
	}

	function scheduleResize(): void {
		if (moveScheduled) return;
		moveScheduled = true;
		requestAnimationFrame(() => {
			moveScheduled = false;
			if (resizing) applyResize();
		});
	}

	// ── INSERTED IMAGES: the bar downscales the pick; place it centered
	// (aspect-true on the LOGICAL canvas — normalized coords share its aspect).
	function onImagePrepared(prepared: PreparedDoodleImage): void {
		const imgAspect = prepared.width / Math.max(1, prepared.height);
		let nw = 0.4; // 40% of the board width
		let nh = (nw * logicalW) / imgAspect / logicalH;
		if (nh > 0.6) {
			nh = 0.6;
			nw = (nh * imgAspect * logicalH) / logicalW;
		}
		nw = Math.min(0.9, nw);
		nh = Math.min(0.9, nh);
		const x = clamp01((1 - nw) / 2);
		const y = clamp01((1 - nh) / 2);
		editor.insertImage(prepared.src, [
			[x, y],
			[clamp01(x + nw), clamp01(y + nh)],
		]);
	}

	// IMAGE PASTE (2026-11): ⌘/Ctrl+V an image while the editor is open —
	// the SAME prepare → place path as the bar's file picker (the caller
	// owns the aspect-true placement). Text pastes fall through untouched
	// and pastes into a text field (the label dialog) are never hijacked.
	$effect(() => {
		const handler = (e: ClipboardEvent): void => {
			if (pasteTargetIsEditable(e)) return;
			const file = imageFileFromPaste(e);
			if (!file) return;
			e.preventDefault();
			prepareDoodleImage(file)
				.then(onImagePrepared)
				.catch((err: unknown) => {
					insertError = err instanceof Error ? err.message : "Could not paste that image";
				});
		};
		window.addEventListener("paste", handler);
		return () => window.removeEventListener("paste", handler);
	});

	// ── CONNECTORS: snap release points to shapes ─────────────────────────

	function findAnchorAt(p: DoodlePoint, ignoreId: string): string | null {
		const px = p[0] * W;
		const py = p[1] * H;
		const PAD = 10;
		const strokes = editor.strokes;
		for (let i = strokes.length - 1; i >= 0; i -= 1) {
			const s = strokes[i];
			if (!ANCHORABLE_TOOLS.has(s.tool) || s.id === ignoreId) continue;
			const b = strokeBoundsNorm(s, W, H);
			if (!b) continue;
			if (px >= b.x1 * W - PAD && px <= b.x2 * W + PAD && py >= b.y1 * H - PAD && py <= b.y2 * H + PAD) {
				return s.id;
			}
		}
		return null;
	}

	// ── pointer handlers (tool-branched — same contract as DoodleCanvas) ──

	function onPointerDown(e: PointerEvent): void {
		if (!canvas) return;
		if (e.pointerType === "mouse" && e.button !== 0) return;
		e.preventDefault();
		const tool = editor.tool;
		const [x, y] = normalizedFromEvent(e);
		latestPoint = [clamp01(x), clamp01(y)];
		if (tool === "select") {
			canvas.setPointerCapture(e.pointerId);
			// RESIZE first: the handle of the CURRENTLY selected image
			// wins over re-hit-testing (so the corner stays grabbable).
			const sel = editor.selectedId ? resolveStroke(editor.selectedId) : null;
			if (sel?.tool === "image") {
				const b = strokeBoundsNorm(sel, W, H);
				if (onImageHandle(b, W, H, latestPoint[0] * W, latestPoint[1] * H)) {
					resizing = true;
					resizeId = sel.id;
					return;
				}
			}
			const hit = hitTest(latestPoint[0], latestPoint[1]);
			if (!hit) {
				editor.selectedId = null;
				return;
			}
			editor.pushUndo(); // the whole drag is ONE undo step
			editor.selectedId = hit.id;
			moving = true;
			moveId = hit.id;
			moveOriginal = hit.points.map((p) => [p[0], p[1]] as DoodlePoint);
			moveStart = [latestPoint[0], latestPoint[1]];
			return;
		}
		if (tool === "text") {
			// FREE TEXT: click → an (invisible until labeled) text stroke +
			// the label dialog; canceling removes the stroke again.
			const id = editor.beginStroke(latestPoint[0], latestPoint[1]);
			editor.endStroke(id);
			labelKind = "text";
			labelStrokeId = id;
			labelRemoveOnCancel = true;
			return;
		}
		canvas.setPointerCapture(e.pointerId);
		drawing = true;
		currentId = editor.beginStroke(latestPoint[0], latestPoint[1]);
	}

	function onPointerMove(e: PointerEvent): void {
		const [x, y] = normalizedFromEvent(e);
		latestPoint = [clamp01(x), clamp01(y)];
		if (moving) {
			scheduleMove();
			return;
		}
		if (resizing) {
			scheduleResize();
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
			editor.updateStrokePoints(
				moveId,
				shiftedPoints(latestPoint[0] - moveStart[0], latestPoint[1] - moveStart[1]),
			);
			moving = false;
			moveId = "";
			return;
		}
		if (resizing) {
			e.preventDefault();
			applyResize(); // final corner position (the rAF may not have fired)
			resizing = false;
			resizeId = "";
			return;
		}
		if (!drawing) return;
		e.preventDefault();
		if (pendingPoints.length > 0) flushPending();
		const tool = editor.tool;
		const strokeId = currentId;
		// CONNECTORS: resolve both endpoint snaps NOW — the anchors ride
		// stroke.end so the renderer trims to the same shapes.
		if (tool === "connector" || tool === "connector-elbow") {
			const stroke = resolveStroke(strokeId);
			const last = stroke?.points[stroke.points.length - 1];
			const first = stroke?.points[0];
			editor.endStroke(
				strokeId,
				(first ? findAnchorAt(first, strokeId) : null) ?? undefined,
				(last ? findAnchorAt(last, strokeId) : null) ?? undefined,
			);
		} else {
			editor.endStroke(strokeId);
		}
		drawing = false;
		currentId = "";
		// TEXT-BEARING SHAPES: the label dialog opens right after the drag
		// (a native <dialog> — NEVER window.prompt).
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
		editor.endStroke(currentId);
		drawing = false;
		currentId = "";
	}

	// ── keyboard: Delete removes the selection, Esc deselects, undo/redo ──

	function onKeyDown(e: KeyboardEvent): void {
		const target = e.target as HTMLElement | null;
		if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable)) {
			return;
		}
		if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
			e.preventDefault();
			if (e.shiftKey) editor.redo();
			else editor.undo();
			return;
		}
		if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
			e.preventDefault();
			editor.redo();
			return;
		}
		if (e.key === "Escape") {
			editor.selectedId = null;
			return;
		}
		if ((e.key === "Delete" || e.key === "Backspace") && editor.selectedId) {
			e.preventDefault();
			editor.deleteStroke(editor.selectedId);
		}
	}

	// ── label dialog wiring ───────────────────────────────────────────────

	function onLabelSubmit(text: string): void {
		if (labelStrokeId) editor.setStrokeText(labelStrokeId, text);
		labelStrokeId = null;
		labelRemoveOnCancel = false;
	}

	function onLabelCancel(): void {
		if (labelStrokeId && labelRemoveOnCancel) editor.deleteStroke(labelStrokeId);
		labelStrokeId = null;
		labelRemoveOnCancel = false;
	}


	/** doodle-YYYYMMDD-HHMMSS.png (local time, zero-padded) — annotate
	 * mode exports `<original>-annotated.png` instead. */
	function exportFileName(): string {
		if (annotating) return `${annotateBase}-annotated.png`;
		const d = new Date();
		const p = (n: number) => String(n).padStart(2, "0");
		return `doodle-${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}.png`;
	}

	async function save(): Promise<void> {
		if (!canvas || !ctx || saving) return;
		saving = true;
		try {
			// Redraw the composite WITHOUT the selection UI (the dashed box +
			// image resize handle are painted on the live canvas and must
			// never bake into the export), snapshot, then restore.
			ctx.globalCompositeOperation = "source-over";
			ctx.globalAlpha = 1;
			ctx.clearRect(0, 0, W, H);
			ctx.drawImage(bgCanvas!, 0, 0);
			ctx.drawImage(strokeCanvas!, 0, 0);
			const blob = await new Promise<Blob | null>((resolve) => canvas!.toBlob(resolve, "image/png"));
			renderFrame(); // selection UI back on the live canvas
			if (!blob) return;
			onsave?.(new File([blob], exportFileName(), { type: "image/png" }));
		} finally {
			saving = false;
		}
	}

	const cursor = $derived(
		editor.tool === "select" ? "default" : editor.tool === "text" ? "text" : "crosshair",
	);
</script>

<Modal onclose={() => oncancel?.()}>
	<div class="doodle-panel">
		<header class="doodle-head">
			<i class="ph ph-paint-brush" aria-hidden="true"></i>
			<h2>{title}</h2>
		</header>

		<DoodleModalBar
			{editor}
			{annotating}
			{template}
			ontemplate={setTemplate}
			{bgColor}
			onbgcolor={setBgColor}
			onimage={onImagePrepared}
			onimageerror={(message) => (insertError = message)}
			bind:canvasSize
		/>

		<div class="doodle-stage">
			<canvas
				bind:this={canvas}
				class="doodle-canvas"
				style:aspect-ratio="{logicalW} / {logicalH}"
				style:cursor={cursor}
				onpointerdown={onPointerDown}
				onpointermove={onPointerMove}
				onpointerup={onPointerUp}
				onpointercancel={onPointerCancel}
				aria-label="Whiteboard canvas"
			></canvas>
		</div>

		<footer class="doodle-foot">
			<span class="hint">
				{#if annotating}
					Draw over the image · drag to move · corner handle resizes · Delete removes the selection
				{:else}
					Drag for shapes · connectors snap to shapes · Delete removes the selection
				{/if}
			</span>
			{#if insertError}<span class="insert-error" role="alert">{insertError}</span>{/if}
			<div class="foot-actions">
				<button class="btn ghost" onclick={() => oncancel?.()}>Cancel</button>
				<button class="btn primary" disabled={saving} onclick={() => void save()}>
					<i class="ph ph-paper-plane-tilt"></i> {annotating ? "Save annotated copy" : "Save & attach"}
				</button>
			</div>
		</footer>
	</div>
</Modal>

{#if labelStrokeId}
	<DoodleLabelDialog kind={labelKind} onSubmit={onLabelSubmit} onCancel={onLabelCancel} />
{/if}

<style>
	.doodle-panel {
		display: flex;
		flex-direction: column;
		gap: 10px;
		width: min(860px, 94vw);
		padding: 14px;
		border-radius: 16px;
		background: rgb(from var(--bg-surface) r g b / 1);
		border: 1px solid var(--border-subtle);
		box-shadow: var(--shadow-lg, 0 18px 50px rgba(0, 0, 0, 0.4));
	}
	.doodle-head {
		display: flex;
		align-items: center;
		gap: 8px;
		color: var(--text-primary);
	}
	.doodle-head i {
		font-size: 18px;
		color: var(--accent);
	}
	.doodle-head h2 {
		font-size: 14px;
		font-weight: 700;
	}

	.insert-error {
		color: var(--status-blocked, #ef4444);
	}

	.doodle-stage {
		border-radius: 10px;
		overflow: hidden;
		border: 1px solid var(--border-subtle);
		line-height: 0;
		/* center the shrunken canvas when a tall/square preset is capped */
		display: flex;
		justify-content: center;
		background: var(--bg-inset, rgba(127, 127, 127, 0.06));
	}
	.doodle-canvas {
		display: block;
		/* fit ANY preset inside the viewport: the intrinsic buffer size +
		   max constraints scale it down preserving the preset's aspect —
		   the stage never pushes the footer below the fold */
		max-width: 100%;
		max-height: min(60vh, 620px);
		width: auto;
		height: auto;
		/* aspect rides the inline style (bound to the size preset) */
		touch-action: none;
	}

	.doodle-foot {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 10px;
	}
	.hint {
		font-size: 10px;
		color: var(--text-tertiary);
	}
	.foot-actions {
		display: flex;
		gap: 8px;
	}
	.btn {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		border-radius: 8px;
		padding: 7px 14px;
		font-size: 12px;
		font-weight: 600;
		cursor: pointer;
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-primary);
	}
	.btn i {
		font-size: 13px;
	}
	.btn.primary {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--accent-contrast, #fff);
	}
	.btn:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	/* Mobile: the toolbar wraps; the stage keeps its aspect. */
	@media (max-width: 640px) {
		.doodle-panel {
			width: 96vw;
			padding: 10px;
		}
		.hint {
			display: none;
		}
		.doodle-foot { flex-wrap: wrap; }
		.insert-error { flex-basis: 100%; overflow-wrap: anywhere; }
	}
</style>
