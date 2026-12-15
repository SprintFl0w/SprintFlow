/**
 * Shared color math used by the scene-parameter packing, the Canvas2D
 * fallback and both GPU uniform packers.
 */

export function hexToRgb(hex: string): [number, number, number] {
	const n = parseInt(hex.replace("#", ""), 16);
	return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/** Hex `a` blended toward hex `b` by `t` (0–1). */
export function mixHex(a: string, b: string, t: number): string {
	const [ar, ag, ab] = hexToRgb(a);
	const [br, bg, bb] = hexToRgb(b);
	const c = (x: number, y: number) => Math.round(x + (y - x) * t);
	return `#${((1 << 24) | (c(ar, br) << 16) | (c(ag, bg) << 8) | c(ab, bb)).toString(16).slice(1)}`;
}
