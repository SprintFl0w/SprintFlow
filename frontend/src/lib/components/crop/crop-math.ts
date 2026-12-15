/**
 * crop-math.ts — pure coordinate / zoom / crop math + image decode helpers
 * for ImageCropModal.svelte. No Svelte imports: every function receives its
 * inputs explicitly, so the component stays a thin state + paint shell.
 *
 * All geometry lives in "logical view space" — a VIEW_W×VIEW_H canvas that
 * CSS may scale down (max-width: 100%); pointer math converts through
 * getBoundingClientRect, so it stays correct at any rendered size.
 */

/** Logical viewport the crop editor paints into. */
export const VIEW_W = 560;
export const VIEW_H = 400;
export const PAD = 24; // image padding inside the viewport
export const MIN_BOX = 32; // smallest crop box, in view px
export const MAX_SRC_DIM = 4096; // decode cap — crop precision needs no more
export const MAX_ZOOM = 8;

export type CropMode = "circle" | "rect";
export type AspectChoice = "free" | "1" | "4/3" | "16/9";
export type HandleDir = "nw" | "ne" | "sw" | "se" | "n" | "s" | "e" | "w";

export interface Rect {
	x: number;
	y: number;
	w: number;
	h: number;
}

export interface DragState {
	kind: "move" | "resize" | "pan";
	dir?: HandleDir;
	startX: number;
	startY: number;
	orig: Rect;
	origDraw: { x: number; y: number };
}

// ---------------------------------------------------------------- decoding

/** Draw a decoded image into a canvas capped at MAX_SRC_DIM on its long side. */
export function decodeToCanvas(source: ImageBitmap | HTMLImageElement, w: number, h: number): HTMLCanvasElement {
	const cap = MAX_SRC_DIM / Math.max(w, h);
	const s = cap < 1 ? cap : 1;
	const c = document.createElement("canvas");
	c.width = Math.max(1, Math.round(w * s));
	c.height = Math.max(1, Math.round(h * s));
	const ctx = c.getContext("2d");
	if (ctx) ctx.drawImage(source, 0, 0, c.width, c.height);
	return c;
}

/** Decode a File to a size-capped canvas: createImageBitmap first, falling
 *  back to an <img> decode for inputs it can't handle (e.g. SVG). */
export async function decodeFile(file: File): Promise<HTMLCanvasElement> {
	try {
		const bmp = await createImageBitmap(file);
		const canvas = decodeToCanvas(bmp, bmp.width, bmp.height);
		bmp.close();
		return canvas;
	} catch {
		const url = URL.createObjectURL(file);
		try {
			const img = new Image();
			img.src = url;
			await img.decode();
			return decodeToCanvas(img, img.naturalWidth, img.naturalHeight);
		} finally {
			URL.revokeObjectURL(url);
		}
	}
}

/** Bake a rotation (90° steps) into a new canvas; crop math treats the
 *  result as the source. */
export function rotateCanvas(src: HTMLCanvasElement, rotation: number): HTMLCanvasElement {
	if (rotation % 360 === 0) return src;
	const swap = rotation % 180 !== 0;
	const c = document.createElement("canvas");
	c.width = swap ? src.height : src.width;
	c.height = swap ? src.width : src.height;
	const ctx = c.getContext("2d");
	if (ctx) {
		ctx.translate(c.width / 2, c.height / 2);
		ctx.rotate((rotation * Math.PI) / 180);
		ctx.drawImage(src, -src.width / 2, -src.height / 2);
	}
	return c;
}

// ------------------------------------------------------------- crop box

/** Effective aspect ratio for the current mode/props/choice (null = free). */
export function aspectValue(mode: CropMode, aspect: number | null, choice: AspectChoice): number | null {
	if (mode === "circle") return 1;
	if (aspect != null) return aspect;
	if (choice === "free") return null;
	if (choice === "1") return 1;
	if (choice === "4/3") return 4 / 3;
	return 16 / 9;
}

/** Display-px-per-source-px at the current zoom (contain-fit × zoom). */
export function viewScaleFor(imgW: number, imgH: number, zoom: number): number {
	const availW = VIEW_W - PAD * 2;
	const availH = VIEW_H - PAD * 2;
	return Math.min(availW / imgW, availH / imgH) * zoom;
}

/** Contain-fit displayed size of the source at the given zoom. */
export function fitSize(imgW: number, imgH: number, zoom: number): { w: number; h: number } {
	const s = viewScaleFor(imgW, imgH, zoom);
	return { w: imgW * s, h: imgH * s };
}

/** Clamp the pan so the image never fully leaves the viewport (centered
 *  whenever it fits). */
export function clampPan(x: number, y: number, w: number, h: number): { x: number; y: number } {
	const cx = w <= VIEW_W - PAD * 2 ? (VIEW_W - w) / 2 : Math.min(Math.max(x, VIEW_W - PAD - w), PAD);
	const cy = h <= VIEW_H - PAD * 2 ? (VIEW_H - h) / 2 : Math.min(Math.max(y, VIEW_H - PAD - h), PAD);
	return { x: cx, y: cy };
}

/** Initial centered crop box covering most of the image, honoring the aspect. */
export function initialCrop(image: Rect, ratio: number | null): Rect {
	let w = image.w * 0.8;
	let h = image.h * 0.8;
	if (ratio) {
		if (w / h > ratio) w = h * ratio;
		else h = w / ratio;
	}
	// never exceed the displayed image bounds
	w = Math.min(w, image.w);
	h = Math.min(h, image.h);
	if (ratio) {
		if (w / h > ratio) w = h * ratio;
		else h = w / ratio;
	}
	return {
		x: image.x + (image.w - w) / 2,
		y: image.y + (image.h - h) / 2,
		w,
		h,
	};
}

/** Clamp a crop box inside the displayed (panned) image rect, re-locking
 *  the aspect when one is active (circle must stay a perfect square). */
export function clampCropBox(next: Rect, ratio: number | null, image: Rect): Rect {
	let { x, y, w, h } = next;
	w = Math.min(Math.max(w, MIN_BOX), image.w);
	h = Math.min(Math.max(h, MIN_BOX), image.h);
	if (ratio) {
		if (w / h > ratio) w = h * ratio;
		else h = w / ratio;
	}
	x = Math.min(Math.max(x, image.x), image.x + image.w - w);
	y = Math.min(Math.max(y, image.y), image.y + image.h - h);
	return { x, y, w, h };
}

/** Handle-drag resize: drive from the dominant dimension under an active
 *  aspect (anchoring the opposite corner), then clamp within the image. */
export function resizeBox(dir: HandleDir, orig: Rect, dx: number, dy: number, ratio: number | null, image: Rect): Rect {
	let { x, y, w, h } = orig;
	const east = dir.includes("e");
	const west = dir.includes("w");
	const north = dir.startsWith("n");
	const south = dir.startsWith("s");

	if (east) w = orig.w + dx;
	if (west) {
		w = orig.w - dx;
		x = orig.x + dx;
	}
	if (south) h = orig.h + dy;
	if (north) {
		h = orig.h - dy;
		y = orig.y + dy;
	}

	if (ratio) {
		// aspect-locked: drive from the dominant dimension, anchor opposite corner
		if (east || west) {
			h = w / ratio;
			if (north) y = orig.y + (orig.h - h);
		} else if (north || south) {
			w = h * ratio;
			if (west) x = orig.x + (orig.w - w);
		}
	}

	// clamp within the displayed image rect, keeping anchored edges fixed
	w = Math.min(Math.max(w, MIN_BOX), image.w);
	h = Math.min(Math.max(h, MIN_BOX), image.h);
	if (ratio) {
		if (w / h > ratio) w = h * ratio;
		else h = w / ratio;
	}
	if (west) x = orig.x + orig.w - w;
	if (north) y = orig.y + orig.h - h;
	return { x, y, w, h };
}

// --------------------------------------------------------------- hit tests

export function handlePoints(crop: Rect, mode: CropMode): { x: number; y: number; dir: HandleDir }[] {
	const { x, y, w, h } = crop;
	const pts: { x: number; y: number; dir: HandleDir }[] = [
		{ x, y, dir: "nw" },
		{ x: x + w, y, dir: "ne" },
		{ x, y: y + h, dir: "sw" },
		{ x: x + w, y: y + h, dir: "se" },
		{ x: x + w / 2, y, dir: "n" },
		{ x: x + w / 2, y: y + h, dir: "s" },
		{ x, y: y + h / 2, dir: "w" },
		{ x: x + w, y: y + h / 2, dir: "e" },
	];
	return mode === "circle" ? pts.filter((p) => p.dir.length === 2) : pts;
}

/** Handle grab radius in view px — the mouse value the editor has always used. */
export const HANDLE_HIT = 9;
/** Fingertip grab radius. The view space is scaled DOWN on a phone screen
 *  (`width: min(560px, 100%)`), so 9 view px is a sub-6px target on a phone —
 *  unhittable with a thumb. Callers pass this only on touch-first devices. */
export const HANDLE_HIT_TOUCH = 24;

export function hitHandle(
	p: { x: number; y: number },
	points: { x: number; y: number; dir: HandleDir }[],
	radius = HANDLE_HIT,
): HandleDir | null {
	for (const h of points) {
		if (Math.abs(p.x - h.x) <= radius && Math.abs(p.y - h.y) <= radius) return h.dir;
	}
	return null;
}

export function pointInCrop(p: { x: number; y: number }, crop: Rect, mode: CropMode): boolean {
	if (mode === "circle") {
		const dx = p.x - (crop.x + crop.w / 2);
		const dy = p.y - (crop.y + crop.h / 2);
		return dx * dx + dy * dy <= (crop.w / 2) * (crop.w / 2);
	}
	return p.x >= crop.x && p.x <= crop.x + crop.w && p.y >= crop.y && p.y <= crop.y + crop.h;
}

export function pointInRect(p: { x: number; y: number }, r: Rect): boolean {
	return p.x >= r.x && p.x <= r.x + r.w && p.y >= r.y && p.y <= r.y + r.h;
}

/** Convert a pointer event to logical view coordinates via the canvas rect. */
export function viewPoint(e: PointerEvent, rect: DOMRect): { x: number; y: number } {
	return {
		x: ((e.clientX - rect.left) * VIEW_W) / rect.width,
		y: ((e.clientY - rect.top) * VIEW_H) / rect.height,
	};
}

// ------------------------------------------------------------------ export

/** Source-rect the crop window maps to on the source canvas. */
export function sourceRect(crop: Rect, draw: Rect, imgW: number, imgH: number): Rect {
	const scale = draw.w / imgW;
	const sx = Math.min(Math.max(Math.round((crop.x - draw.x) / scale), 0), imgW - 1);
	const sy = Math.min(Math.max(Math.round((crop.y - draw.y) / scale), 0), imgH - 1);
	const sw = Math.min(Math.max(Math.round(crop.w / scale), 1), imgW - sx);
	const sh = Math.min(Math.max(Math.round(crop.h / scale), 1), imgH - sy);
	return { x: sx, y: sy, w: sw, h: sh };
}

/** Output dims after the auto-resize cap (downscale-only, never upscaled). */
export function outputDims(sw: number, sh: number, maxSize: number): { w: number; h: number } {
	if (maxSize <= 0) return { w: sw, h: sh };
	const s = Math.min(1, maxSize / Math.max(sw, sh));
	return { w: Math.max(1, Math.round(sw * s)), h: Math.max(1, Math.round(sh * s)) };
}

/** Footer label for the export size (empty string while nothing is loaded). */
export function exportDimsLabel(cw: number, ch: number, imgW: number, vs: number, cap: number): string {
	if (cw <= 0 || ch <= 0 || vs <= 0 || imgW <= 0) return "";
	const sw = Math.min(Math.max(Math.round(cw / vs), 1), imgW);
	const sh = Math.min(Math.max(Math.round(ch / vs), 1), imgW);
	const out = outputDims(sw, sh, cap);
	return `Export: ${out.w}×${out.h}px`;
}

/** Export mime for the current mode: circle forces PNG (needs alpha);
 *  "auto" keeps jpeg→jpeg / webp→webp / else png. */
export function resolveMime(srcType: string, outputType: "auto" | "image/png" | "image/jpeg" | "image/webp", mode: CropMode): string {
	if (outputType !== "auto") return mode === "circle" && outputType === "image/jpeg" ? "image/png" : outputType;
	if (mode === "circle") return "image/png";
	if (srcType === "image/jpeg") return "image/jpeg";
	if (srcType === "image/webp") return "image/webp";
	return "image/png";
}

/** `<base>-cropped.<ext>` filename for the exported file. */
export function croppedFileName(name: string, mime: string): string {
	const ext = mime === "image/jpeg" ? "jpg" : mime.split("/")[1] || "png";
	const base = (name.replace(/\.[^.]+$/, "") || "image").slice(0, 60) || "image";
	return `${base}-cropped.${ext}`;
}
