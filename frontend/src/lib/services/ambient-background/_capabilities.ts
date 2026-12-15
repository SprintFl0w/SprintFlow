/**
 * Backend capability detection and renderer selection: the offscreen
 * WebGPU/WebGL2 probe (cached), the failure mark used after a late
 * WebGPU loss, and the layered WebGPU → WebGL2 → Canvas2D choice.
 */
import type {
	AmbientRendererKind,
	AmbientRendererSetting,
	AmbientThemeConfig,
} from "./_themes";
import { FRAG_SRC, VERT_SRC, WGSL_SRC } from "./_shaders";
import type { GPUAdapterLike, GPUDeviceLike, NavigatorGpu } from "./_webgpu";
export interface GpuCaps {
	webgpu: boolean;
	webgl2: boolean;
	/** Probe finished (the component delays canvas mount on this). */
	settled: boolean;
}

let cachedCaps: GpuCaps = { webgpu: false, webgl2: true, settled: false };
let capsPromise: Promise<GpuCaps> | null = null;

/** Compile/link probe on an offscreen canvas — never poisons the real one. */
export function webgl2Available(): boolean {
	try {
		const test = document.createElement("canvas");
		const gl = test.getContext("webgl2");
		if (!gl) return false;
		const vs = gl.createShader(gl.VERTEX_SHADER)!;
		gl.shaderSource(vs, VERT_SRC);
		gl.compileShader(vs);
		const fs = gl.createShader(gl.FRAGMENT_SHADER)!;
		gl.shaderSource(fs, FRAG_SRC);
		gl.compileShader(fs);
		const prog = gl.createProgram()!;
		gl.attachShader(prog, vs);
		gl.attachShader(prog, fs);
		gl.linkProgram(prog);
		const ok = gl.getProgramParameter(prog, gl.LINK_STATUS) as boolean;
		gl.getExtension("WEBGL_lose_context")?.loseContext();
		return ok;
	} catch {
		return false;
	}
}

/** Probe WebGPU on an OFFSCREEN canvas: adapter + device + shader module
 *  compilation. Cached; never touches the real canvas. */
export async function probeCapabilities(): Promise<GpuCaps> {
	if (cachedCaps.settled) return cachedCaps;
	if (!capsPromise) {
		capsPromise = (async () => {
			const webgl2 = webgl2Available();
			let webgpu = false;
			try {
				const gpu = (navigator as NavigatorGpu).gpu;
				if (gpu) {
					const adapter = await Promise.race([
						gpu.requestAdapter({ powerPreference: "low-power" }),
						new Promise<null>((r) => setTimeout(() => r(null), 3000)),
					]);
					if (adapter) {
						const device = await adapter.requestDevice();
						const mod = device.createShaderModule({ code: WGSL_SRC });
						const info = mod.getCompilationInfo ? await mod.getCompilationInfo() : null;
						const ok = !info || !info.messages.some((m) => m.type === "error");
						if (ok) webgpu = true;
						device.destroy();
					}
				}
			} catch {
				webgpu = false;
			}
			cachedCaps = { webgpu, webgl2, settled: true };
			return cachedCaps;
		})();
	}
	return capsPromise;
}

export function markWebgpuFailed() {
	cachedCaps = { ...cachedCaps, webgpu: false };
	capsPromise = Promise.resolve(cachedCaps);
}

/**
 * The renderer a theme WANTS, given probed capabilities. The component
 * keys the canvas remount on this so a canvas poisoned by a previous
 * context type never sticks.
 */
export function pickRendererKind(
	config: AmbientThemeConfig,
	caps: GpuCaps,
	override?: AmbientRendererSetting,
): AmbientRendererKind {
	// PixiJS scenes run on their own engine (`pixi:<scene>` kind, built
	// in the component) — they never fall back to the field renderers.
	if (config.pixi) return "pixi";
	const canvasOnly = config.renderer === "canvas2d" || config.shape === "hexagon" || config.shape === "neural";
	// A user-forced GPU backend may run canvas-only themes too (they fall
	// back to the blob shader path); a forced canvas2d always wins.
	if (override === "canvas2d") return "canvas2d";
	if (override === "webgl2") return caps.webgl2 ? "webgl2" : "canvas2d";
	if (override === "webgpu") {
		if (caps.webgpu) return "webgpu";
		return caps.webgl2 ? "webgl2" : "canvas2d";
	}
	if (canvasOnly) return "canvas2d";
	if (caps.webgpu) return "webgpu";
	if (caps.webgl2) return "webgl2";
	return "canvas2d";
}

/** Sync convenience (uses the cached caps; blob scenes assume WebGL2
 *  until the async probe settles). */
export function expectedRendererKind(config: AmbientThemeConfig): AmbientRendererKind {
	return pickRendererKind(config, cachedCaps);
}
