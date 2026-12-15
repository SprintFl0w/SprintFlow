/**
 * The engine: field simulation + renderer lifecycle, the capped-fps
 * frame loop, resize and the static single-frame render. The component
 * owns theme gating, visibility pause and reduced-motion handling.
 */
import { AmbientField, MAX_DT } from "./_field";
import { Canvas2DRenderer } from "./_canvas2d";
import { WebGL2Renderer } from "./_webgl2";
import { WebGPURenderer } from "./_webgpu";
import {
	markWebgpuFailed,
	pickRendererKind,
	probeCapabilities,
} from "./_capabilities";
import type { AmbientRendererSetting } from "./_themes";
import type { AmbientRenderer } from "./_renderer";
import type { AmbientRendererKind, AmbientThemeConfig } from "./_themes";
export class AmbientEngine {
	/** resize() takes BUFFER px (renderScale-scaled). The PixiJS engine
	 *  flips this (cssSized: true) so the component can branch. */
	readonly cssSized = false;
	private field: AmbientField;
	private renderer: AmbientRenderer;
	private raf = 0;
	private lastT = 0;
	private lastRender = 0;
	private running = false;
	private maxFps: number;
	/** Frames actually rendered since start() — pacing probe for tests. */
	renderCount = 0;
	/** Timestamps of renders in the last ~1s (rolling render fps). */
	private renderTimes: number[] = [];

	/** Renders over the last ~1 second — live pacing probe. On a healthy
	 *  loop this reads ≈maxFps (e.g. ~30); if the GPU is loaded but this
	 *  still reads ~30, the cost is compositor-side, not extra frames. */
	get renderFps(): number {
		return this.renderTimes.length;
	}

	private constructor(
		private canvas: HTMLCanvasElement,
		field: AmbientField,
		renderer: AmbientRenderer,
		maxFps: number,
	) {
		this.field = field;
		this.renderer = renderer;
		this.maxFps = maxFps;
	}

	/** Async because renderer selection probes WebGPU (adapter + device +
	 *  shader module) before touching the real canvas — a failing probe
	 *  can never poison the element for the fallback backends. */
	static async create(
		canvas: HTMLCanvasElement,
		config: AmbientThemeConfig,
		bufferW: number,
		bufferH: number,
		rendererOverride?: AmbientRendererSetting,
	): Promise<AmbientEngine> {
		const field = new AmbientField(config, bufferW, bufferH);
		canvas.width = field.width;
		canvas.height = field.height;
		const caps = await probeCapabilities();
		const kind = pickRendererKind(config, caps, rendererOverride);
		let renderer: AmbientRenderer | null = null;
		if (kind === "webgpu") {
			renderer = await WebGPURenderer.create(canvas, config).catch(() => null);
			if (!renderer) {
				// The canvas now carries a webgpu context — remember the
				// failure so the component remounts the element and the
				// retry selects webgl2/canvas2d deterministically.
				markWebgpuFailed();
			}
		}
		if (!renderer && kind !== "canvas2d" && caps.webgl2) {
			const gl = new WebGL2Renderer(canvas, config);
			if (gl.usable) {
				renderer = gl;
			} else {
				gl.destroy();
			}
		}
		if (!renderer) renderer = new Canvas2DRenderer(canvas, config);
		return new AmbientEngine(canvas, field, renderer, config.maxFps ?? 30);
	}

	get rendererKind(): AmbientRendererKind {
		return this.renderer.kind;
	}

	resize(bufferW: number, bufferH: number) {
		this.field.resize(bufferW, bufferH);
		this.canvas.width = this.field.width;
		this.canvas.height = this.field.height;
	}

	start() {
		if (this.running) return;
		this.running = true;
		this.lastT = 0;
		this.lastRender = 0;
		this.renderTimes = [];
		this.raf = requestAnimationFrame(this.frame);
	}

	stop() {
		this.running = false;
		if (this.raf) cancelAnimationFrame(this.raf);
		this.raf = 0;
	}

	/** One calm composed frame — reduced-motion / paused states. */
	renderStatic() {
		this.field.layoutStatic();
		this.renderer.render(this.field);
	}

	/**
	 * Frame loop with an fps cap: rAF still ticks at display rate, but
	 * step+render (and therefore the compositor blur of the canvas
	 * layer) only run at ~maxFps. Ambient scenes are visually identical
	 * at 30 fps — the GPU is not.
	 */
	private frame = (t: number) => {
		if (!this.running) return;
		this.raf = requestAnimationFrame(this.frame);
		const interval = 1000 / this.maxFps;
		if (this.lastRender && t - this.lastRender < interval - 1.5) return;
		const dt = this.lastT ? Math.min(MAX_DT, (t - this.lastT) / 1000) : 0.016;
		this.lastT = t;
		this.lastRender = t;
		this.field.step(dt);
		this.renderer.render(this.field);
		this.renderCount++;
		this.renderTimes.push(t);
		while (this.renderTimes.length > 0 && t - this.renderTimes[0] > 1000) {
			this.renderTimes.shift();
		}
	};

	destroy() {
		this.stop();
		this.renderer.destroy();
	}
}
