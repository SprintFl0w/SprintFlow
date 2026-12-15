/**
 * WebGPU scene renderer — WGSL mirror of the GLSL scene (field coords,
 * y down) plus the structural WebGPU type shims and uniform packing.
 */
import { sceneParams, SIZE_AMPLITUDE, type AmbientField } from "./_field";
import { hexToRgb } from "./_math";
import type { AmbientRenderer } from "./_renderer";
import { MAX_BLOBS, WGSL_SRC } from "./_shaders";
import type { AmbientRendererKind, AmbientThemeConfig } from "./_themes";
/** Minimal structural WebGPU types (TS lib.dom has no WebGPU yet and we
 *  don't want a types dependency for one background engine). */
interface GpuLike {
	requestAdapter(opts?: { powerPreference?: string }): Promise<GPUAdapterLike | null>;
	getPreferredCanvasFormat(): string;
}
export interface GPUAdapterLike {
	requestDevice(): Promise<GPUDeviceLike>;
}
export interface GPUDeviceLike {
	queue: { writeBuffer(buffer: GPUBufferLike, offset: number, data: Float32Array): void; submit(commands: unknown[]): void };
	createShaderModule(opts: { code: string }): {
		getCompilationInfo?(): Promise<{ messages: { type: string }[] }>;
	};
	createRenderPipeline(opts: unknown): GPUPipelineLike;
	createBuffer(opts: { size: number; usage: number }): GPUBufferLike;
	createBindGroup(opts: unknown): unknown;
	destroy(): void;
	lost: Promise<unknown>;
}
interface GPUPipelineLike {
	getBindGroupLayout(index: number): unknown;
}
interface GPUBufferLike {
	destroy(): void;
}
interface GPUCanvasContextLike {
	configure(opts: unknown): void;
	getCurrentTexture(): { createView(): unknown };
}
export type NavigatorGpu = Omit<Navigator, "gpu"> & { gpu?: GpuLike };

const GPU_BUFFER_USAGE_UNIFORM = 0x40;
const GPU_BUFFER_USAGE_COPY_DST = 0x8;
const GPU_SHADER_STAGE_VERTEX = 0x1;
const GPU_SHADER_STAGE_FRAGMENT = 0x2;

const WGSL_UNIFORM_FLOATS = 44 + MAX_BLOBS * 4 + MAX_BLOBS * 4; // 944 bytes

function packWebgpuUniforms(
	field: AmbientField,
	config: AmbientThemeConfig,
	out: Float32Array,
) {
	const { width: w, height: h } = field;
	const sp = sceneParams(config, w, h, field.t);
	out[0] = w;
	out[1] = h;
	out[2] = Math.min(field.blobs.length, MAX_BLOBS);
	out[3] = sp.scene;
	out[4] = field.t;
	out[5] = config.vignette;
	out[6] = config.softness ?? 2.2;
	out[7] = 0;
	const setHex = (offset: number, hex: string) => {
		const [r, g, b] = hexToRgb(hex);
		out[offset] = r / 255;
		out[offset + 1] = g / 255;
		out[offset + 2] = b / 255;
		out[offset + 3] = 0;
	};
	setHex(8, config.background.top);
	setHex(12, config.background.mid);
	setHex(16, config.background.bottom);
	out.set(sp.a, 20);
	out.set(sp.b, 24);
	out.set(sp.c, 28);
	out.set(sp.d, 32);
	out.set(sp.e, 36);
	out.set(sp.f, 40);
	const unit = Math.min(w, h);
	const posBase = 44;
	const colBase = posBase + MAX_BLOBS * 4;
	for (let i = 0; i < MAX_BLOBS; i++) {
		const b = field.blobs[i];
		if (b) {
			out[posBase + i * 4] = b.x;
			out[posBase + i * 4 + 1] = b.y; // WGSL y is down — field coords as-is
			out[posBase + i * 4 + 2] = unit * b.baseR * (1 + SIZE_AMPLITUDE * Math.sin(b.sizePhase));
			out[posBase + i * 4 + 3] = b.alpha;
			out[colBase + i * 4] = b.color[0];
			out[colBase + i * 4 + 1] = b.color[1];
			out[colBase + i * 4 + 2] = b.color[2];
			out[colBase + i * 4 + 3] = 0;
		} else {
			out[posBase + i * 4 + 3] = 0;
		}
	}
}

export class WebGPURenderer implements AmbientRenderer {
	readonly kind: AmbientRendererKind = "webgpu";
	private device: GPUDeviceLike | null = null;
	private context: GPUCanvasContextLike | null = null;
	private pipeline: GPUPipelineLike | null = null;
	private uniformBuf: GPUBufferLike | null = null;
	private bindGroup: unknown = null;
	private pack = new Float32Array(WGSL_UNIFORM_FLOATS);
	private lost = false;

	constructor(
		private config: AmbientThemeConfig,
		device: GPUDeviceLike,
		context: GPUCanvasContextLike,
		pipeline: GPUPipelineLike,
		uniformBuf: GPUBufferLike,
		bindGroup: unknown,
	) {
		this.device = device;
		this.context = context;
		this.pipeline = pipeline;
		this.uniformBuf = uniformBuf;
		this.bindGroup = bindGroup;
		device.lost.then(() => {
			this.lost = true;
		});
	}

	/** All GPU objects are probed offscreen first (probeCapabilities);
	 *  the real canvas is only touched once adapter+device+shader are
	 *  known good, so a failure here can't poison the element. Returns
	 *  null when WebGPU is unavailable (engine falls back). */
	static async create(canvas: HTMLCanvasElement, config: AmbientThemeConfig): Promise<WebGPURenderer | null> {
		const gpu = (navigator as NavigatorGpu).gpu;
		if (!gpu || typeof canvas.getContext !== "function") return null;
		const adapter = await gpu.requestAdapter({ powerPreference: "low-power" });
		if (!adapter) return null;
		const device = await adapter.requestDevice();
		// getContext("webgpu") isn't in lib.dom yet — cast the result.
		const context = canvas.getContext("webgpu") as unknown as GPUCanvasContextLike | null;
		if (!context) return null;
		const format = gpu.getPreferredCanvasFormat();
		const module = device.createShaderModule({ code: WGSL_SRC });
		const info = module.getCompilationInfo ? await module.getCompilationInfo() : null;
		if (info && info.messages.some((m) => m.type === "error")) return null;
		const pipeline = device.createRenderPipeline({
			layout: "auto",
			vertex: {
				module,
				entryPoint: "vs",
			},
			fragment: {
				module,
				entryPoint: "fs",
				targets: [{ format }],
			},
			primitive: { topology: "triangle-list" },
		}) as GPUPipelineLike;
		const uniformBuf = device.createBuffer({
			size: WGSL_UNIFORM_FLOATS * 4,
			usage: GPU_BUFFER_USAGE_UNIFORM | GPU_BUFFER_USAGE_COPY_DST,
		});
		const bindGroup = device.createBindGroup({
			layout: pipeline.getBindGroupLayout(0),
			entries: [{ binding: 0, resource: { buffer: uniformBuf } }],
		});
		context.configure({ device, format, alphaMode: "opaque" });
		return new WebGPURenderer(config, device, context, pipeline, uniformBuf, bindGroup);
	}

	render(field: AmbientField) {
		const device = this.device;
		if (this.lost || !device || !this.pipeline || !this.uniformBuf || !this.context) return;
		try {
			packWebgpuUniforms(field, this.config, this.pack);
			device.queue.writeBuffer(this.uniformBuf, 0, this.pack);
			const encoder = (device as unknown as {
				createCommandEncoder(): {
					beginRenderPass(opts: unknown): {
						setPipeline(p: GPUPipelineLike): void;
						setBindGroup(i: number, bg: unknown): void;
						draw(n: number): void;
						end(): void;
					};
					finish(): unknown;
				};
			}).createCommandEncoder();
			const pass = encoder.beginRenderPass({
				colorAttachments: [
					{
						view: this.context.getCurrentTexture().createView(),
						clearValue: { r: 0, g: 0, b: 0, a: 1 },
						loadOp: "clear",
						storeOp: "store",
					},
				],
			});
			pass.setPipeline(this.pipeline);
			pass.setBindGroup(0, this.bindGroup);
			pass.draw(3);
			pass.end();
			device.queue.submit([encoder.finish()]);
		} catch {
			this.lost = true; // surface is gone; the engine's field keeps time
		}
	}

	destroy() {
		try {
			this.uniformBuf?.destroy();
		} catch {
			// device already gone
		}
		this.device = null;
		this.pipeline = null;
		this.context = null;
		this.bindGroup = null;
	}
}
