/**
 * AmbientBackground engine — theme-driven abstract background animation.
 *
 * One engine, three renderers, any theme:
 *  - a theme opts in by adding an entry to AMBIENT_THEMES (palette, motion
 *    feel, blur); the engine handles everything else.
 *  - renderer selection is automatic and layered: WebGPU (WGSL scene
 *    shader) when the adapter+device+shader probe passes, WebGL2
 *    fragment-shader next, Canvas2D additive fallback last. Both GPU
 *    backends share the same scene math and the same low-resolution
 *    overscanned buffer the CSS blur upscales, so the visual output
 *    matches whichever backend is active.
 *  - scenes: "blob" (metaball field), "hexagon" / "neural" (Canvas2D
 *    geometry), "starfield" (procedural stars around a central black
 *    hole, GPU shader) and "flow" (neon liquid streaming through an
 *    S-shaped trench, GPU shader).
 *  - motion is theme-agnostic and seamless: wax blobs rise for half a
 *    heat cycle and sink for the other (sine-coupled, no snap), breathe
 *    ±6% on an independent slow phase, and softly repel each other.
 *  - frame pacing: the loop renders at a capped fps (config.maxFps,
 *    default 30). Ambient motion is far below what the eye can follow,
 *    so the cap is visually free — and it proportionally cuts the
 *    dominant GPU cost of a full-viewport animated background, the
 *    per-frame compositor blur of the canvas layer (the "30% GPU at
 *    idle" fix: a 144 Hz display was re-blurring the layer 144×/s).
 *
 * The engine is framework-free; AmbientBackground.svelte owns the
 * lifecycle (theme gating, visibility pause, reduced-motion, cleanup).
 *
 * Implementation lives in ./ambient-background/ — this file is the
 * public barrel; the internal modules' exports are NOT public API.
 */

export { AMBIENT_THEMES } from "./ambient-background/_themes";
export type {
	AmbientRendererKind,
	AmbientRendererSetting,
	AmbientScene,
	AmbientThemeConfig,
	PixiSceneConfig,
} from "./ambient-background/_themes";

export { AmbientField, flowPathPoints } from "./ambient-background/_field";
export type { AmbientBlob, SceneParams } from "./ambient-background/_field";

export type { AmbientRenderer } from "./ambient-background/_renderer";

export type { GpuCaps } from "./ambient-background/_capabilities";
export {
	expectedRendererKind,
	pickRendererKind,
	probeCapabilities,
	webgl2Available,
} from "./ambient-background/_capabilities";

export { AmbientEngine } from "./ambient-background/_engine";

/**
 * The PixiJS engine (travel scenes), loaded lazily so pixi.js only
 * enters the bundle when a pixi theme is actually mounted. Never
 * import `_pixi-engine` statically from the component.
 */
export function loadPixiEngine(): Promise<typeof import("./ambient-background/_pixi-engine")> {
	return import("./ambient-background/_pixi-engine");
}
