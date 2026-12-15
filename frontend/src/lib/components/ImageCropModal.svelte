<!--
	ImageCropModal.svelte — dependency-free crop editor on a native <dialog>.

	Opened whenever an image is picked for upload (avatar, team/stream logo,
	chat attachments): the user crops/zooms/rotates ONCE at upload time and the
	confirmed result is handed to the caller as a ready-to-post File. Auto-resize
	is baked into the export: the crop is downscaled (never upscaled) so its
	longest side fits `maxSize` (avatar 512, logos 512, chat 2048) — big photos
	never hit the wire at full size.

	Modes:
	- Circle  — 1:1 square crop with a circular mask; the exported PNG carries
	            real alpha so avatars render perfectly round everywhere.
	- Rect    — free-form (or aspect-locked: 1:1 / 4:3 / 16:9) crop.

	Interactions: drag inside the box to move it, drag a handle to resize
	(aspect locks while held), drag the image outside the box to pan when
	zoomed, wheel / slider to zoom, buttons to rotate in 90° steps.

	Split: pure zoom/pan/crop coordinate math + image decoding live in
	`crop/crop-math.ts`; the toolbar is `crop/CropControls.svelte`. This file
	keeps state, canvas painting and the pointer/export glue.

	Uses Modal.svelte (top-layer <dialog>); the dialog host itself sets
	`margin: 0` on a full-viewport flex host, so no app.css `* { margin: 0 }`
	pinning applies here.

	Usage:
		{#if pendingFile}
			<ImageCropModal
				file={pendingFile}
				title="Set your avatar"
				shape="circle"
				aspect={1}
				maxSize={512}
				confirmLabel="Crop & set avatar"
				secondaryLabel="Use original"
				onconfirm={uploadCropped}
				onuseoriginal={uploadOriginal}
				oncancel={() => (pendingFile = null)}
			/>
		{/if}
-->
<script lang="ts">
	import { browser } from "$app/environment";
	import Modal from "$lib/components/Modal.svelte";
	import CropControls from "$lib/components/crop/CropControls.svelte";
	import { isTouchLike } from "$lib/utils/mobile";
	import {
		aspectValue,
		clampCropBox,
		clampPan,
		croppedFileName,
		decodeFile,
		exportDimsLabel,
		fitSize,
		handlePoints,
		hitHandle,
		HANDLE_HIT,
		HANDLE_HIT_TOUCH,
		initialCrop,
		MAX_ZOOM,
		outputDims,
		pointInCrop,
		pointInRect,
		resizeBox,
		resolveMime,
		rotateCanvas,
		sourceRect,
		VIEW_H,
		VIEW_W,
		viewPoint,
		viewScaleFor,
		type AspectChoice,
		type CropMode,
		type DragState,
		type HandleDir,
		type Rect,
	} from "$lib/components/crop/crop-math";

	interface Props {
		/** The picked image file — the modal decodes + edits it. */
		file: File;
		open?: boolean;
		title?: string;
		/** Initial mask shape ("circle" forces a 1:1 crop box). */
		shape?: "circle" | "rect";
		/** Show the Circle/Rect segmented control. */
		allowShapeToggle?: boolean;
		/** Fixed aspect ratio for the rect crop (1 = square); null = free. */
		aspect?: number | null;
		/** Hide the aspect selector (circle/1:1-only surfaces like avatars). */
		lockAspect?: boolean;
		/** Auto-resize cap for the exported image's longest side (0 = keep pixels). */
		maxSize?: number;
		/** Export mime; "auto" keeps jpeg→jpeg / png→png / webp→webp, else png. */
		outputType?: "auto" | "image/png" | "image/jpeg" | "image/webp";
		confirmLabel?: string;
		/** Optional escape hatch that hands back the untouched file. */
		secondaryLabel?: string;
		/** Third action for animated sources (2026-10): "Convert to WebP" —
		 *  the parent runs the browser-side encoder and gets the result. */
		convertLabel?: string;
		onconvert?: (file: File) => void;
		/** Parent-driven spinner state (upload in flight after confirm). */
		busy?: boolean;
		onconfirm?: (file: File) => void;
		onuseoriginal?: (file: File) => void;
		oncancel?: () => void;
	}

	let {
		file,
		open = true,
		title = "Crop image",
		shape = "rect",
		allowShapeToggle = true,
		aspect = null,
		lockAspect = false,
		maxSize = 512,
		outputType = "auto",
		confirmLabel = "Crop & upload",
		secondaryLabel = "",
		convertLabel = "",
		onconvert,
		busy = false,
		onconfirm,
		onuseoriginal,
		oncancel,
	}: Props = $props();

	/** Thumb-sized handles on touch-first devices (see crop-math HANDLE_HIT_*);
	 *  desktop keeps the original 9-view-px grab. */
	const touchFirst = isTouchLike();

	// initial-value captures are deliberate — these props seed the editor once
	// svelte-ignore state_referenced_locally
	let mode = $state<CropMode>(shape);
	// svelte-ignore state_referenced_locally
	let aspectChoice = $state<AspectChoice>(
		// svelte-ignore state_referenced_locally
		aspect && Math.abs(aspect - 1) < 1e-6 ? "1" : "free",
	);
	let rotation = $state(0);
	let zoom = $state(1);
	let imgDims = $state({ w: 0, h: 0 }); // effective (rotated) source dims
	let crop = $state<Rect>({ x: 0, y: 0, w: 0, h: 0 });
	let loaded = $state(false);
	let error = $state("");
	let exporting = $state(false);
	let zoomPct = $derived(Math.round(zoom * 100));
	// rotating a gif only ever yields its first frame
	let gifNote = $derived(file?.type === "image/gif" && secondaryLabel !== "");

	// Non-reactive render state (mutated freely inside draw/pointer handlers).
	let canvasEl = $state<HTMLCanvasElement | null>(null);
	let srcCanvas: HTMLCanvasElement | null = null; // decoded, size-capped source
	let rotCanvas: HTMLCanvasElement | null = null; // rotation applied
	let drawX = 0;
	let drawY = 0;
	let drawW = 0;
	let drawH = 0;
	let ro: ResizeObserver | null = null;

	function effectiveAspect(): number | null {
		return aspectValue(mode, aspect, aspectChoice);
	}

	/** The displayed (panned) image rect in view coordinates. */
	function imageRect(): Rect {
		return { x: drawX, y: drawY, w: drawW, h: drawH };
	}

	// ---------------------------------------------------------------- loading
	async function loadSource() {
		if (!browser || !file) return;
		loaded = false;
		error = "";
		try {
			srcCanvas = await decodeFile(file);
			rotation = 0;
			zoom = 1;
			drawX = VIEW_W / 2;
			drawY = VIEW_H / 2;
			applyRotation();
			loaded = true;
			resetCropBox();
		} catch {
			error = "Could not read this image — try a different file.";
		}
	}

	/** Rebuild the rotation-baked bitmap; crop math treats it as the source. */
	function applyRotation() {
		if (!srcCanvas) return;
		rotCanvas = rotateCanvas(srcCanvas, rotation);
		imgDims = { w: rotCanvas.width, h: rotCanvas.height };
	}

	function rotateBy(deg: number) {
		rotation = (rotation + deg + 360) % 360;
		applyRotation();
		zoom = 1;
		resetCropBox();
	}

	// ------------------------------------------------------------- crop box
	/** Centered crop box covering most of the image, honoring the aspect. */
	function resetCropBox() {
		if (!rotCanvas) return;
		syncDrawRect();
		crop = initialCrop(imageRect(), effectiveAspect());
	}

	/** Recompute the displayed size from zoom and clamp the pan so the image
	 *  never fully leaves the viewport (centered whenever it fits). */
	function syncDrawRect() {
		if (!rotCanvas) return;
		const fit = fitSize(rotCanvas.width, rotCanvas.height, zoom);
		drawW = fit.w;
		drawH = fit.h;
		const p = clampPan(drawX, drawY, drawW, drawH);
		drawX = p.x;
		drawY = p.y;
	}

	/** Clamp a crop box inside the displayed (panned) image rect, re-locking
	 *  the aspect when one is active (circle must stay a perfect square). */
	function clampCrop(next: Rect): Rect {
		return clampCropBox(next, effectiveAspect(), imageRect());
	}

	function setShape(next: CropMode) {
		if (mode === next) return;
		mode = next;
		if (next === "circle") {
			// re-square the box around its current center
			const c = { x: crop.x, y: crop.y, w: Math.min(crop.w, crop.h), h: Math.min(crop.w, crop.h) };
			crop = clampCrop(c);
		}
	}

	function setAspectChoice(next: AspectChoice) {
		aspectChoice = next;
		if (next !== "free") {
			const ratio = effectiveAspect() ?? 1;
			let w = crop.w;
			let h = w / ratio;
			if (h > crop.h) {
				h = crop.h;
				w = h * ratio;
			}
			crop = clampCrop({ x: crop.x, y: crop.y, w, h });
		}
	}

	// ------------------------------------------------------------------ draw
	function draw() {
		const canvas = canvasEl;
		if (!canvas || !rotCanvas || !browser) return;
		const dpr = Math.min(window.devicePixelRatio || 1, 2);
		if (canvas.width !== VIEW_W * dpr || canvas.height !== VIEW_H * dpr) {
			canvas.width = VIEW_W * dpr;
			canvas.height = VIEW_H * dpr;
		}
		const ctx = canvas.getContext("2d");
		if (!ctx) return;
		ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
		ctx.clearRect(0, 0, VIEW_W, VIEW_H);

		syncDrawRect();
		drawX = Math.round(drawX);
		drawY = Math.round(drawY);
		drawW = Math.round(drawW);
		drawH = Math.round(drawH);

		// checkerboard behind the image so transparency is visible
		ctx.save();
		ctx.fillStyle = "#1a1d23";
		ctx.fillRect(0, 0, VIEW_W, VIEW_H);
		ctx.restore();

		ctx.drawImage(rotCanvas, drawX, drawY, drawW, drawH);

		// darken everything outside the crop window (even-odd fill)
		ctx.save();
		ctx.beginPath();
		ctx.rect(0, 0, VIEW_W, VIEW_H);
		if (mode === "circle") {
			ctx.arc(crop.x + crop.w / 2, crop.y + crop.h / 2, crop.w / 2, 0, Math.PI * 2, true);
		} else {
			ctx.rect(crop.x, crop.y, crop.w, crop.h);
		}
		ctx.fillStyle = "rgba(6, 8, 12, 0.62)";
		ctx.fill("evenodd");
		ctx.restore();

		// crop outline + thirds guides
		ctx.save();
		ctx.strokeStyle = "rgba(255, 255, 255, 0.9)";
		ctx.lineWidth = 1.5;
		if (mode === "circle") {
			ctx.beginPath();
			ctx.arc(crop.x + crop.w / 2, crop.y + crop.h / 2, crop.w / 2, 0, Math.PI * 2);
			ctx.stroke();
		} else {
			ctx.strokeRect(crop.x + 0.5, crop.y + 0.5, crop.w - 1, crop.h - 1);
			ctx.strokeStyle = "rgba(255, 255, 255, 0.22)";
			ctx.lineWidth = 1;
			ctx.beginPath();
			for (let i = 1; i <= 2; i++) {
				ctx.moveTo(crop.x + (crop.w * i) / 3, crop.y);
				ctx.lineTo(crop.x + (crop.w * i) / 3, crop.y + crop.h);
				ctx.moveTo(crop.x, crop.y + (crop.h * i) / 3);
				ctx.lineTo(crop.x + crop.w, crop.y + (crop.h * i) / 3);
			}
			ctx.stroke();
		}
		// resize handles
		ctx.fillStyle = "#ffffff";
		for (const hx of handlePoints(crop, mode)) {
			ctx.fillRect(hx.x - 4, hx.y - 4, 8, 8);
			ctx.strokeStyle = "rgba(0,0,0,0.55)";
			ctx.lineWidth = 1;
			ctx.strokeRect(hx.x - 4, hx.y - 4, 8, 8);
		}
		ctx.restore();
	}

	// --------------------------------------------------------------- pointers
	let drag: DragState | null = null;

	function toView(e: PointerEvent): { x: number; y: number } {
		return viewPoint(e, canvasEl!.getBoundingClientRect());
	}

	function onPointerDown(e: PointerEvent) {
		if (!canvasEl || exporting || busy) return;
		const p = toView(e);
		const dir = hitHandle(p, handlePoints(crop, mode), touchFirst ? HANDLE_HIT_TOUCH : HANDLE_HIT);
		if (dir) {
			drag = { kind: "resize", dir, startX: p.x, startY: p.y, orig: { ...crop }, origDraw: { x: drawX, y: drawY } };
		} else if (pointInCrop(p, crop, mode)) {
			drag = { kind: "move", startX: p.x, startY: p.y, orig: { ...crop }, origDraw: { x: drawX, y: drawY } };
		} else if (pointInRect(p, imageRect()) && zoom > 1) {
			drag = { kind: "pan", startX: p.x, startY: p.y, orig: { ...crop }, origDraw: { x: drawX, y: drawY } };
		} else {
			return;
		}
		canvasEl.setPointerCapture(e.pointerId);
		e.preventDefault();
	}

	function onPointerMove(e: PointerEvent) {
		if (!drag || !canvasEl) return;
		const p = toView(e);
		const dx = p.x - drag.startX;
		const dy = p.y - drag.startY;
		if (drag.kind === "move") {
			crop = clampCrop({ x: drag.orig.x + dx, y: drag.orig.y + dy, w: drag.orig.w, h: drag.orig.h });
		} else if (drag.kind === "pan") {
			drawX = drag.origDraw.x + dx;
			drawY = drag.origDraw.y + dy;
			syncDrawRect();
			draw();
			return;
		} else if (drag.kind === "resize" && drag.dir) {
			resizeTo(drag.dir, drag.orig, dx, dy);
		}
		draw();
	}

	function onPointerUp(e: PointerEvent) {
		if (drag && canvasEl?.hasPointerCapture(e.pointerId)) canvasEl.releasePointerCapture(e.pointerId);
		drag = null;
	}

	function resizeTo(dir: HandleDir, orig: Rect, dx: number, dy: number) {
		crop = resizeBox(dir, orig, dx, dy, effectiveAspect(), imageRect());
	}

	$effect(() => {
		if (!browser || !canvasEl || !loaded) return;
		const canvas = canvasEl;
		ro = new ResizeObserver(() => draw());
		ro.observe(canvas);
		// wheel zoom needs a non-passive listener so preventDefault sticks
		const onWheel = (e: WheelEvent) => {
			if (exporting || busy) return;
			e.preventDefault();
			setZoom(zoom * (e.deltaY < 0 ? 1.12 : 1 / 1.12));
		};
		canvas.addEventListener("wheel", onWheel, { passive: false });
		return () => {
			ro?.disconnect();
			ro = null;
			canvas.removeEventListener("wheel", onWheel);
		};
	});

	function setZoom(next: number) {
		const clamped = Math.min(Math.max(next, 1), MAX_ZOOM);
		if (clamped === zoom) return;
		// zoom around the viewport center, preserving the current pan offset
		const cx = VIEW_W / 2;
		const cy = VIEW_H / 2;
		const factor = clamped / zoom;
		drawX = cx + (drawX - cx) * factor;
		drawY = cy + (drawY - cy) * factor;
		zoom = clamped;
		syncDrawRect();
		crop = clampCrop({ ...crop });
		draw();
	}

	// ---------------------------------------------------------------- export
	/** Display-px-per-source-px — PURE derived from reactive inputs only
	 *  (fit scale × zoom). Never write this from draw(): $state written
	 *  inside the draw effect left the footer text stale in real runs. */
	const viewScale = $derived.by(() => {
		const iw = imgDims.w;
		const ih = imgDims.h;
		const z = zoom;
		if (!iw || !ih) return 0;
		return viewScaleFor(iw, ih, z);
	});

	/** Export dims after auto-resize (downscale-only), as footer text.
	 *  MUST be a bare $derived interpolated directly in the template, and
	 *  it MUST read every reactive input BEFORE any guard that could
	 *  short-circuit on the non-reactive `rotCanvas` — an early
	 *  `!rotCanvas ||` short-circuit left crop/viewScale/imgDims untracked
	 *  on first evaluation and the label went permanently stale. */
	const dimsLabel = $derived.by(() => {
		const cw = crop.w;
		const ch = crop.h;
		const iw = imgDims.w;
		const vs = viewScale;
		const cap = maxSize;
		if (!rotCanvas || cw <= 0 || ch <= 0 || vs <= 0 || iw <= 0) return "";
		return exportDimsLabel(cw, ch, iw, vs, cap);
	});

	async function exportFile(): Promise<File> {
		if (!rotCanvas) throw new Error("not loaded");
		const src = sourceRect(crop, imageRect(), imgDims.w, imgDims.h);
		const out = outputDims(src.w, src.h, maxSize);
		const outCanvas = document.createElement("canvas");
		outCanvas.width = out.w;
		outCanvas.height = out.h;
		const octx = outCanvas.getContext("2d");
		if (!octx) throw new Error("canvas unavailable");
		if (mode === "circle") {
			octx.beginPath();
			octx.arc(out.w / 2, out.h / 2, Math.min(out.w, out.h) / 2, 0, Math.PI * 2);
			octx.clip();
		}
		octx.imageSmoothingQuality = "high";
		octx.drawImage(rotCanvas, src.x, src.y, src.w, src.h, 0, 0, out.w, out.h);

		const mime = resolveMime(file?.type || "", outputType, mode);
		const quality = mime === "image/jpeg" ? 0.92 : undefined;
		const blob = await new Promise<Blob | null>((resolve) => outCanvas.toBlob(resolve, mime, quality));
		if (!blob) throw new Error("Export failed");
		return new File([blob], croppedFileName(file.name, mime), { type: mime });
	}

	async function confirm() {
		if (exporting || busy) return;
		exporting = true;
		error = "";
		try {
			const out = await exportFile();
			onconfirm?.(out);
		} catch (e: any) {
			error = e?.message || "Crop failed";
		} finally {
			exporting = false;
		}
	}

	function useOriginal() {
		onuseoriginal?.(file);
	}

	function convert() {
		if (file) onconvert?.(file);
	}

	function cancel() {
		oncancel?.();
	}

	// -------------------------------------------------------------- lifecycle
	$effect(() => {
		if (open && browser && file) void loadSource();
	});

	$effect(() => {
		if (!loaded) return;
		draw();
	});
</script>

<Modal {open} onclose={cancel}>
	<div class="crop-panel" role="dialog" aria-label={title}>
		<header class="crop-head">
			<h2>{title}</h2>
			<button type="button" class="crop-close" onclick={cancel} aria-label="Close" disabled={busy}>
				<span class="ph ph-x" aria-hidden="true"></span>
			</button>
		</header>

		<CropControls
			{mode}
			{aspectChoice}
			{allowShapeToggle}
			{lockAspect}
			{busy}
			{setShape}
			{setAspectChoice}
			{rotateBy}
			resetZoom={() => setZoom(1)}
		/>

		<div class="crop-stage">
			{#if error}
				<div class="crop-error"><span class="ph ph-warning-circle" aria-hidden="true"></span> {error}</div>
			{:else if !loaded}
				<div class="crop-loading"><span class="ph ph-spinner-gap" aria-hidden="true"></span> Loading image…</div>
			{:else}
				<!-- Uniform scale: the logical view space shrinks to fit a phone
				     panel and keeps its 560:400 shape. The old fixed
				     `height: 400px` stretched the bitmap horizontally on any panel
				     narrower than the view space — a squashed preview, and a crop
				     box that did not match what was exported. -->
				<canvas
					bind:this={canvasEl}
					class="crop-canvas"
					style="width: min({VIEW_W}px, 100%); aspect-ratio: {VIEW_W} / {VIEW_H}; height: auto;"
					onpointerdown={onPointerDown}
					onpointermove={onPointerMove}
					onpointerup={onPointerUp}
					onpointercancel={onPointerUp}
				></canvas>
			{/if}
		</div>

		<div class="crop-zoomrow">
			<span class="zoom-label">{zoomPct}%</span>
			<input
				type="range"
				min="1"
				max="{MAX_ZOOM}"
				step="0.01"
				value={zoom}
				oninput={(e) => setZoom(Number(e.currentTarget.value))}
				aria-label="Zoom"
			/>
			<span class="dims">{dimsLabel}</span>
		</div>

		{#if gifNote}
			<p class="crop-note">Animated GIF — cropping keeps only the first frame. Use the original to keep the animation, or convert it to a much smaller animated WebP.</p>
		{/if}

		<footer class="crop-foot">
			{#if secondaryLabel}
				<button type="button" class="btn-secondary" onclick={useOriginal} disabled={busy || exporting}>{secondaryLabel}</button>
			{/if}
			{#if convertLabel && onconvert}
				<button type="button" class="btn-secondary convert-btn" onclick={convert} disabled={busy || exporting}>
					{#if busy}<span class="ph ph-spinner-gap spin" aria-hidden="true"></span>{:else}<span class="ph ph-file-avc" aria-hidden="true"></span>{/if}
					{convertLabel}
				</button>
			{/if}
			<span class="foot-spacer"></span>
			<button type="button" class="btn-ghost" onclick={cancel} disabled={busy}>Cancel</button>
			<button type="button" class="btn-primary" onclick={confirm} disabled={!loaded || busy || exporting}>
				{#if exporting || busy}<span class="ph ph-spinner-gap spin" aria-hidden="true"></span>{:else}<span class="ph ph-crop" aria-hidden="true"></span>{/if}
				{confirmLabel}
			</button>
		</footer>
	</div>
</Modal>

<style>
	.crop-panel {
		margin: auto; /* app.css zeroes <dialog> child margins — re-center explicitly */
		width: min(660px, calc(100vw - 32px));
		max-height: calc(100vh - 48px);
		overflow-y: auto;
		/* OPAQUE popup rule (2026-10, user mandate): --bg-surface is ~60%
		   alpha in frost/glass themes — the dialog showed the animated
		   field through. --popover-tint carries an alpha-1 base layer in
		   every theme (classic themes fall through to --bg-surface). */
		background: var(--popover-tint, var(--bg-surface));
		border: 1px solid var(--border-default);
		border-radius: 12px;
		box-shadow: 0 24px 64px rgba(0, 0, 0, 0.5);
		display: flex;
		flex-direction: column;
		padding: 16px;
		gap: 12px;
	}

	.crop-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
	}

	.crop-head h2 {
		font-size: var(--text-body-lg, 16px);
		font-weight: var(--font-semibold);
		color: var(--text-primary);
	}

	.crop-close {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		padding: 6px;
		border-radius: 6px;
		display: flex;
		align-items: center;
	}

	.crop-close:hover {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	.foot-spacer {
		flex: 1;
	}

	.crop-stage {
		position: relative;
		display: flex;
		align-items: center;
		justify-content: center;
		border-radius: 10px;
		overflow: hidden;
		background: #0d0f14;
		border: 1px solid var(--border-default);
	}

	.crop-canvas {
		display: block;
		touch-action: none; /* pointer events own all gestures */
		user-select: none;
	}

	.crop-loading,
	.crop-error {
		display: flex;
		align-items: center;
		gap: 8px;
		color: var(--text-tertiary);
		font-size: 13px;
		padding: 48px 24px;
	}

	.crop-error {
		color: var(--status-blocked);
	}

	.crop-zoomrow {
		display: flex;
		align-items: center;
		gap: 10px;
	}

	.zoom-label {
		font-size: 11px;
		color: var(--text-tertiary);
		min-width: 38px;
		font-variant-numeric: tabular-nums;
	}

	.crop-zoomrow input[type="range"] {
		flex: 1;
		accent-color: var(--accent);
		cursor: pointer;
	}

	.dims {
		font-size: 11px;
		color: var(--text-tertiary);
		white-space: nowrap;
		font-variant-numeric: tabular-nums;
	}

	.crop-note {
		font-size: 11px;
		color: var(--text-tertiary);
		margin: 0;
	}

	.crop-foot {
		display: flex;
		align-items: center;
		gap: 8px;
	}

	.crop-foot button {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 13px;
		padding: 8px 14px;
		border-radius: 8px;
		cursor: pointer;
		border: 1px solid transparent;
		transition: background 0.15s, color 0.15s, opacity 0.15s;
	}

	.crop-foot button:disabled {
		opacity: 0.55;
		cursor: not-allowed;
	}

	.btn-primary {
		background: var(--accent);
		color: white;
		font-weight: var(--font-semibold);
	}

	.btn-primary:hover:not(:disabled) {
		filter: brightness(1.1);
	}

	.btn-secondary {
		background: transparent;
		border-color: var(--border-default) !important;
		color: var(--text-secondary);
	}

	.btn-secondary:hover:not(:disabled) {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	.btn-ghost {
		background: transparent;
		color: var(--text-tertiary);
	}

	.btn-ghost:hover:not(:disabled) {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	.spin {
		animation: crop-spin 0.9s linear infinite;
	}

	@keyframes crop-spin {
		to {
			transform: rotate(360deg);
		}
	}

  @media (max-width: 767px) {
    .crop-panel { max-height: calc(100dvh - 24px); }
    .crop-foot, .crop-zoomrow { flex-wrap: wrap; }
    .crop-canvas { height: auto !important; }
  }
</style>
