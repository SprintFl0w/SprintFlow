/**
 * Global ambient-background renderer preference.
 *
 * "auto" keeps the layered WebGPU → WebGL2 → Canvas2D capability probe;
 * the other values pin one backend for the whole app (useful for
 * debugging scene differences or dodging a driver bug) with a graceful
 * step-down when the browser can't provide it: webgpu → webgl2 →
 * canvas2d, webgl2 → canvas2d.
 *
 * Persisted in localStorage alongside the theme; consumed by
 * AmbientBackground.svelte (engine re-creation + canvas remount) and
 * edited from Settings → Appearance → Ambient renderer.
 */

export type { AmbientRendererSetting } from "$lib/services/ambient-background/_themes";

import type { AmbientRendererSetting } from "$lib/services/ambient-background/_themes";

const STORAGE_KEY = "sprintflow-ambient-renderer";
const VALID: AmbientRendererSetting[] = ["auto", "webgpu", "webgl2", "canvas2d"];

export const ambientRenderer: { setting: AmbientRendererSetting } = $state({ setting: "auto" });

/** Hydrate the persisted choice (called once from the ambient mount). */
export function loadAmbientRendererSetting(): void {
	if (typeof window === "undefined") return;
	try {
		const saved = localStorage.getItem(STORAGE_KEY);
		if (saved && (VALID as string[]).includes(saved)) {
			ambientRenderer.setting = saved as AmbientRendererSetting;
		}
	} catch (e) {
		console.warn("Failed to load ambient renderer setting:", e);
	}
}

export function setAmbientRendererSetting(setting: AmbientRendererSetting): void {
	if (!VALID.includes(setting)) return;
	ambientRenderer.setting = setting;
	try {
		localStorage.setItem(STORAGE_KEY, setting);
	} catch (e) {
		console.warn("Failed to save ambient renderer setting:", e);
	}
}

export const AMBIENT_RENDERER_OPTIONS: {
	value: AmbientRendererSetting;
	label: string;
	hint: string;
}[] = [
	{ value: "auto", label: "Auto", hint: "WebGPU → WebGL → Canvas2D, probed per browser" },
	{ value: "webgpu", label: "WebGPU", hint: "Force the WebGPU scene shader (falls back to WebGL)" },
	{ value: "webgl2", label: "WebGL", hint: "Force the WebGL2 shader (falls back to Canvas2D)" },
	{ value: "canvas2d", label: "Canvas 2D", hint: "Force the lightweight 2D fallback" },
];
