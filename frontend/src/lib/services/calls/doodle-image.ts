/**
 * doodle-image.ts — inserted-image preparation for the doodle surfaces.
 *
 * Pure browser canvas work: decode a picked file, downscale to a sane
 * board resolution and encode a compact data URL that fits the wire's
 * DOODLE_IMAGE_MAX_CHARS budget (the data channel carries it in
 * chunks). No Svelte imports — UI calls `prepareDoodleImage(file)` and
 * places the result through the store / editor. Paste support (2026-11)
 * shares this exact pipeline: `imageFileFromPaste` extracts the file
 * from a ClipboardEvent and the caller prepares + places it.
 */
import { DOODLE_IMAGE_MAX_CHARS } from "./doodle-protocol";

export interface PreparedDoodleImage {
	/** Encoded data URL (image/png or image/jpeg). */
	src: string;
	/** Natural pixel dims of the ENCODED image (aspect-true placement). */
	width: number;
	height: number;
}

/** Longest edge of an inserted image — screenshots stay crisp, photos
 * get downscaled before they ever hit the wire. */
const MAX_EDGE = 1280;

/** Try PNG first (alpha + flat-color screenshots compress well), then
 * fall back to JPEG on white — JPEG has no alpha channel. */
function encodeCanvas(canvas: HTMLCanvasElement, keepAlpha: boolean): string {
	if (keepAlpha) return canvas.toDataURL("image/png");
	// JPEG: matte onto white first (transparency → black otherwise)
	const flat = document.createElement("canvas");
	flat.width = canvas.width;
	flat.height = canvas.height;
	const fc = flat.getContext("2d");
	if (fc) {
		fc.fillStyle = "#ffffff";
		fc.fillRect(0, 0, flat.width, flat.height);
		fc.drawImage(canvas, 0, 0);
	}
	return flat.toDataURL("image/jpeg", 0.85);
}

async function decodeFile(file: File): Promise<{ bitmap: ImageBitmap | HTMLImageElement; w: number; h: number }> {
	if (typeof createImageBitmap === "function") {
		try {
			const bitmap = await createImageBitmap(file);
			return { bitmap, w: bitmap.width, h: bitmap.height };
		} catch {
			/* fall through to the <img> path */
		}
	}
	const url = URL.createObjectURL(file);
	try {
		const img = new Image();
		img.decoding = "async";
		await new Promise<void>((resolve, reject) => {
			img.onload = () => resolve();
			img.onerror = () => reject(new Error("Unsupported image"));
			img.src = url;
		});
		return { bitmap: img, w: img.naturalWidth, h: img.naturalHeight };
	} finally {
		URL.revokeObjectURL(url);
	}
}

/**
 * Decode → downscale (≤ MAX_EDGE on the long edge) → encode, shrinking
 * until the data URL fits the wire budget. Throws when the file cannot
 * be decoded at all.
 */
export async function prepareDoodleImage(file: File): Promise<PreparedDoodleImage> {
	const { bitmap, w: natW, h: natH } = await decodeFile(file);
	const keepAlpha = file.type === "image/png" || file.type === "image/webp" || file.type === "image/gif";
	let scale = Math.min(1, MAX_EDGE / Math.max(natW, natH));
	for (let attempt = 0; attempt < 7; attempt += 1) {
		const w = Math.max(1, Math.round(natW * scale));
		const h = Math.max(1, Math.round(natH * scale));
		const canvas = document.createElement("canvas");
		canvas.width = w;
		canvas.height = h;
		const ctx = canvas.getContext("2d");
		if (!ctx) throw new Error("Canvas unavailable");
		ctx.imageSmoothingQuality = "high";
		ctx.drawImage(bitmap as CanvasImageSource, 0, 0, w, h);
		const src = encodeCanvas(canvas, keepAlpha && attempt === 0);
		if (src.length <= DOODLE_IMAGE_MAX_CHARS) {
			return { src, width: w, height: h };
		}
		scale *= 0.8; // still over budget: shrink and re-encode
	}
	// Never fit (absurdly noisy image): fail loudly — an over-budget
	// payload would be silently dropped by every receiver's cap check.
	throw new Error("Image is too large to place on the board");
}

/**
 * The first image file carried by a paste event, or `null` when the
 * paste has no image — a TEXT paste must fall through untouched (the
 * handler never calls preventDefault for it). `dt.files` is checked
 * first (screenshots, editor copies), then `dt.items` (some apps only
 * populate items).
 */
export function imageFileFromPaste(e: ClipboardEvent): File | null {
	const dt = e.clipboardData;
	if (!dt) return null;
	for (const file of dt.files) {
		if (file.type.startsWith("image/")) return file;
	}
	for (const item of dt.items) {
		if (item.kind === "file" && item.type.startsWith("image/")) {
			const f = item.getAsFile();
			if (f) return f;
		}
	}
	return null;
}

/**
 * Whether the paste landed in a text-editing context (input, textarea,
 * contenteditable). Image-paste handlers SKIP those — pasting into the
 * label dialog's field or the composer is that surface's business, and
 * an image on the clipboard there must never be hijacked onto the board.
 */
export function pasteTargetIsEditable(e: Event): boolean {
	const t = e.target;
	return (
		t instanceof HTMLElement &&
		(t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)
	);
}
