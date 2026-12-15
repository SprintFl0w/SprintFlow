/**
 * WebGL2 scene renderer — fullscreen quad + fragment-shader metaball
 * field (GLSL, y-up framebuffer space; positions uploaded pre-flipped).
 */
import { sceneParams, SIZE_AMPLITUDE, type AmbientField } from "./_field";
import { hexToRgb } from "./_math";
import type { AmbientRenderer } from "./_renderer";
import { FRAG_SRC, MAX_BLOBS, VERT_SRC } from "./_shaders";
import type { AmbientRendererKind, AmbientThemeConfig } from "./_themes";
// ── WebGL2 scene renderer ──────────────────────────────────────────
export class WebGL2Renderer implements AmbientRenderer {
	readonly kind: AmbientRendererKind = "webgl2";
	private gl: WebGL2RenderingContext;
	private program: WebGLProgram | null = null;
	private loc: Record<string, WebGLUniformLocation | null> = {};
	private lost = false;
	private onLost = (e: Event) => {
		this.lost = true;
		e.preventDefault();
	};
	private onRestored = () => {
		this.lost = false;
		this.initProgram();
	};

	constructor(
		private canvas: HTMLCanvasElement,
		private config: AmbientThemeConfig,
	) {
		this.gl = canvas.getContext("webgl2", {
			alpha: false,
			antialias: false,
			depth: false,
			stencil: false,
			powerPreference: "low-power",
			preserveDrawingBuffer: true,
		}) as WebGL2RenderingContext;
		canvas.addEventListener("webglcontextlost", this.onLost);
		canvas.addEventListener("webglcontextrestored", this.onRestored);
		this.initProgram();
	}

	private initProgram() {
		const gl = this.gl;
		if (!gl) return;
		const compile = (type: number, src: string) => {
			const sh = gl.createShader(type)!;
			gl.shaderSource(sh, src);
			gl.compileShader(sh);
			if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
				throw new Error(gl.getShaderInfoLog(sh) || "shader compile failed");
			}
			return sh;
		};
		try {
			const prog = gl.createProgram()!;
			gl.attachShader(prog, compile(gl.VERTEX_SHADER, VERT_SRC));
			gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FRAG_SRC));
			gl.linkProgram(prog);
			if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
				throw new Error(gl.getProgramInfoLog(prog) || "link failed");
			}
			this.program = prog;
			gl.useProgram(prog);
			const vao = gl.createVertexArray();
			gl.bindVertexArray(vao);
			const buf = gl.createBuffer();
			gl.bindBuffer(gl.ARRAY_BUFFER, buf);
			gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
			const aPos = gl.getAttribLocation(prog, "aPos");
			gl.enableVertexAttribArray(aPos);
			gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);
			for (const name of [
				"uRes", "uCount", "uPos", "uRad", "uColor", "uAlpha",
				"uTop", "uMid", "uBottom", "uVignette", "uSoftness",
				"uTime", "uScene", "uSceneA", "uSceneB", "uSceneC", "uSceneD", "uSceneE", "uSceneF",
			]) {
				this.loc[name] = gl.getUniformLocation(prog, name);
			}
			this.lost = false;
		} catch {
			this.program = null; // engine falls back to canvas2d
		}
	}

	get usable(): boolean {
		return !this.lost && !!this.program;
	}

	render(field: AmbientField) {
		const gl = this.gl;
		if (this.lost || !this.program) return;
		gl.useProgram(this.program);
		const { width: w, height: h } = field;
		gl.viewport(0, 0, w, h);

		const pos = new Float32Array(MAX_BLOBS * 2);
		const rad = new Float32Array(MAX_BLOBS);
		const col = new Float32Array(MAX_BLOBS * 3);
		const alp = new Float32Array(MAX_BLOBS);
		const unit = Math.min(w, h);
		field.blobs.forEach((b, i) => {
			if (i >= MAX_BLOBS) return;
			pos[i * 2] = b.x;
			pos[i * 2 + 1] = h - b.y; // GL y-up
			rad[i] = unit * b.baseR * (1 + SIZE_AMPLITUDE * Math.sin(b.sizePhase));
			col[i * 3] = b.color[0];
			col[i * 3 + 1] = b.color[1];
			col[i * 3 + 2] = b.color[2];
			alp[i] = b.alpha;
		});

		const sp = sceneParams(this.config, w, h, field.t);
		const [top, mid, bottom] = [
			hexToRgb(this.config.background.top),
			hexToRgb(this.config.background.mid),
			hexToRgb(this.config.background.bottom),
		];

		gl.uniform2f(this.loc.uRes!, w, h);
		gl.uniform1i(this.loc.uCount!, Math.min(field.blobs.length, MAX_BLOBS));
		gl.uniform2fv(this.loc.uPos!, pos);
		gl.uniform1fv(this.loc.uRad!, rad);
		gl.uniform3fv(this.loc.uColor!, col);
		gl.uniform1fv(this.loc.uAlpha!, alp);
		gl.uniform3f(this.loc.uTop!, top[0] / 255, top[1] / 255, top[2] / 255);
		gl.uniform3f(this.loc.uMid!, mid[0] / 255, mid[1] / 255, mid[2] / 255);
		gl.uniform3f(this.loc.uBottom!, bottom[0] / 255, bottom[1] / 255, bottom[2] / 255);
		gl.uniform1f(this.loc.uVignette!, this.config.vignette);
		gl.uniform1f(this.loc.uSoftness!, this.config.softness ?? 2.2);
		gl.uniform1f(this.loc.uTime!, field.t);
		gl.uniform1i(this.loc.uScene!, sp.scene);
		gl.uniform4f(this.loc.uSceneA!, sp.a[0], sp.a[1], sp.a[2], sp.a[3]);
		gl.uniform4f(this.loc.uSceneB!, sp.b[0], sp.b[1], sp.b[2], sp.b[3]);
		gl.uniform4f(this.loc.uSceneC!, sp.c[0], sp.c[1], sp.c[2], sp.c[3]);
		gl.uniform4f(this.loc.uSceneD!, sp.d[0], sp.d[1], sp.d[2], sp.d[3]);
		gl.uniform4f(this.loc.uSceneE!, sp.e[0], sp.e[1], sp.e[2], sp.e[3]);
		gl.uniform4f(this.loc.uSceneF!, sp.f[0], sp.f[1], sp.f[2], sp.f[3]);

		gl.drawArrays(gl.TRIANGLES, 0, 3);
	}

	destroy() {
		this.canvas.removeEventListener("webglcontextlost", this.onLost);
		this.canvas.removeEventListener("webglcontextrestored", this.onRestored);
		if (this.program) this.gl?.deleteProgram(this.program);
		this.program = null;
	}
}
