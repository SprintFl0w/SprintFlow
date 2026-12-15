/**
 * doodle-modal-config.ts — static configuration for the composer whiteboard
 * (DoodleModal + its toolbar bar). Pure data + tiny helpers — no Svelte.
 */
import type { DoodleTool } from "$lib/services/calls/doodle-protocol";

/** Stroke palette (the modal's 8-color set; the accent swatch rides the
 * meeting toolbar's own palette). */
export const COLORS: { value: string; label: string }[] = [
	{ value: "#111318", label: "Black" },
	{ value: "#ffffff", label: "White" },
	{ value: "#e5484d", label: "Red" },
	{ value: "#3b82f6", label: "Blue" },
	{ value: "#22c55e", label: "Green" },
	{ value: "#eab308", label: "Yellow" },
	{ value: "#f97316", label: "Orange" },
	{ value: "#a855f7", label: "Purple" },
];

/** Width slider range — the MEETING whiteboard's (CSS px). */
export const MIN_WIDTH = 1;
export const MAX_WIDTH = 24;

export type TemplateId = "blank" | "grid" | "lines" | "axes";

export const TEMPLATES: { id: TemplateId; label: string }[] = [
	{ id: "blank", label: "Blank" },
	{ id: "grid", label: "Grid" },
	{ id: "lines", label: "Lines" },
	{ id: "axes", label: "Axes" },
];

export interface ToolDef {
	id: DoodleTool;
	icon: string;
	label: string;
	/** Suffix glyph for the text-bearing shapes ("A"). */
	mini?: string;
}

export const TOOLS: ToolDef[] = [
	{ id: "select", icon: "ph-cursor", label: "Select / move (Delete removes)" },
	{ id: "pen", icon: "ph-pen", label: "Pen" },
	{ id: "smooth", icon: "ph-path", label: "Smooth pen" },
	{ id: "highlighter", icon: "ph-highlighter-circle", label: "Highlighter" },
	{ id: "eraser", icon: "ph-eraser", label: "Eraser" },
	{ id: "text", icon: "ph-text-aa", label: "Text (click, then type)" },
	{ id: "rect", icon: "ph-rectangle", label: "Rectangle" },
	{ id: "rrect", icon: "ph-selection-background", label: "Rounded rectangle" },
	{ id: "ellipse", icon: "ph-circle", label: "Ellipse" },
	{ id: "arrow", icon: "ph-arrow-up-right", label: "Arrow" },
	{ id: "arrow-text", icon: "ph-arrow-up-right", label: "Labelled arrow", mini: "A" },
	{ id: "rect-text", icon: "ph-rectangle", label: "Labelled box", mini: "A" },
	{ id: "connector", icon: "ph-flow-arrow", label: "Connector (snaps to shapes)" },
	{ id: "connector-elbow", icon: "ph-arrow-elbow-down-right", label: "Elbow connector" },
];

// ── canvas size presets (2026-11) ───────────────────────────────────────
// Strokes are stored NORMALIZED (0..1), so the canvas is resolution-
// independent: switching size re-scales the BUFFER (working resolution
// AND export size) and the strokes stretch proportionally — like
// resizing a frame in any vector editor. The display keeps the preset's
// aspect (WYSIWYG), and the export is always the buffer itself.
export interface CanvasSize {
	id: string;
	label: string;
	w: number;
	h: number;
}

export const CANVAS_SIZES: CanvasSize[] = [
	{ id: "small", label: "Small · 700×450", w: 700, h: 450 },
	{ id: "medium", label: "Medium · 1050×675", w: 1050, h: 675 },
	{ id: "large", label: "Large · 1400×900", w: 1400, h: 900 },
	{ id: "wide", label: "Wide 16:9 · 1280×720", w: 1280, h: 720 },
	{ id: "presentation", label: "4:3 · 1000×750", w: 1000, h: 750 },
	{ id: "square", label: "Square · 900×900", w: 900, h: 900 },
];

// ── paper color (2026-10-31) — "auto" follows the theme ─────────────────
export type BgColor = "auto" | string;

export const BG_PRESETS: { color: BgColor; label: string }[] = [
	{ color: "auto", label: "Theme" },
	{ color: "#ffffff", label: "White" },
	{ color: "#f8f4e8", label: "Cream" },
	{ color: "#fde68a", label: "Butter" },
	{ color: "#bbf7d0", label: "Mint" },
	{ color: "#bfdbfe", label: "Sky" },
	{ color: "#171a21", label: "Slate" },
	{ color: "#0b0b10", label: "Black" },
];

/** Perceived luminance of a #rgb/#rrggbb color (null = unknown syntax). */
export function luminanceOf(color: string): number | null {
	const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(color.trim());
	if (!m) return null;
	let hex = m[1];
	if (hex.length === 3) hex = hex.split("").map((c) => c + c).join("");
	const r = parseInt(hex.slice(0, 2), 16) / 255;
	const g = parseInt(hex.slice(2, 4), 16) / 255;
	const b = parseInt(hex.slice(4, 6), 16) / 255;
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
