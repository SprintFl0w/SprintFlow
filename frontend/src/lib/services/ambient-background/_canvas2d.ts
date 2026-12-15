/**
 * Canvas2D fallback — additive radial gradients over the base gradient,
 * plus the hexagon/neural geometry scenes and the starfield/flow
 * software approximations.
 */
import {
	flowPathPoints,
	ION_CORE_FRAC,
	ION_GLOW_FRAC,
	ION_LANE_BASE,
	SIZE_AMPLITUDE,
	type AmbientBlob,
	type AmbientField,
} from "./_field";
import { hexToRgb, mixHex } from "./_math";
import type { AmbientRenderer } from "./_renderer";
import type { AmbientRendererKind, AmbientThemeConfig } from "./_themes";

/** Shader-matching hash — fract(sin(n) * 43758.5453) — so canvas2d
 *  phases stay aligned with the GPU scenes. */
function hashish(n: number): number {
	const s = Math.sin(n) * 43758.5453;
	return s - Math.floor(s);
}

/** GLSL-style smoothstep. */
function smoothstep(e0: number, e1: number, x: number): number {
	const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0 || 1e-6)));
	return t * t * (3 - 2 * t);
}

/** Canvas2D fallback — additive radial gradients over the base gradient. */
export class Canvas2DRenderer implements AmbientRenderer {
	readonly kind: AmbientRendererKind = "canvas2d";
	private ctx: CanvasRenderingContext2D | null;
	private bg: [string, string, string];
	private vignette: number;
	private config: AmbientThemeConfig;
	/** Cached flow polyline samples (rebuilt on buffer resize). */
	private flowKey = "";
	private flowPts: { x: number; y: number }[] = [];

	constructor(
		canvas: HTMLCanvasElement,
		config: AmbientThemeConfig,
	) {
		this.ctx = canvas.getContext("2d", { alpha: false });
		this.bg = [config.background.top, config.background.mid, config.background.bottom];
		this.vignette = config.vignette;
		this.config = config;
	}

	render(field: AmbientField) {
		if (field.shape === "hexagon") {
			this.renderHexagons(field);
			return;
		}
		if (field.shape === "neural") {
			this.renderNeural(field);
			return;
		}
		if (field.shape === "starfield") {
			this.renderStarfield(field);
			return;
		}
		if (field.shape === "spice") {
			this.renderSpice(field);
			return;
		}
		if (field.shape === "warp") {
			this.renderWarp(field);
			return;
		}
		if (field.shape === "beacon") {
			this.renderBeacon(field);
			return;
		}
		if (field.shape === "flow") {
			this.renderFlow(field);
			return;
		}
		if (field.shape === "ion") {
			this.renderIon(field);
			return;
		}
		if (field.shape === "cherenkov") {
			this.renderCherenkov(field);
			return;
		}
		if (field.shape === "duality") {
			this.renderDuality(field);
			return;
		}
		if (field.shape === "dusk") {
			this.renderDusk(field);
			return;
		}
		if (field.shape === "caustics") {
			this.renderCaustics(field);
			return;
		}
		if (field.shape === "firefly") {
			this.renderFireflies(field);
			return;
		}
		if (field.shape === "kaleido") {
			this.renderKaleido(field);
			return;
		}
		if (field.shape === "mesh") {
			this.renderMesh(field);
			return;
		}
		if (field.shape === "biolume") {
			this.renderBiolume(field);
			return;
		}
		if (field.shape === "rainfall") {
			this.renderRainfall(field);
			return;
		}
		this.renderBlobs(field);
	}

	/** Data packets traveling along a link: 1-2 glowing dots per link,
	 *  phase deterministic per link pair so nothing flickers. */
	private drawSignals(
		ctx: CanvasRenderingContext2D,
		field: AmbientField,
		hexes: AmbientBlob[],
		linkDist: number,
		color: string,
		core: string,
	) {
		const speed = this.config.signalSpeed ?? 0.12;
		const t = field.t;
		ctx.globalCompositeOperation = "source-over";
		for (let i = 0; i < hexes.length; i++) {
			for (let j = i + 1; j < hexes.length; j++) {
				const a = hexes[i];
				const c = hexes[j];
				const d = Math.hypot(c.x - a.x, c.y - a.y);
				if (d >= linkDist) continue;
				// one calm packet per link, phase offset per link pair
				for (let k = 0; k < 1; k++) {
					const phase = (t * speed + i * 0.37 + j * 0.11) % 1;
					const px = a.x + (c.x - a.x) * phase;
					const py = a.y + (c.y - a.y) * phase;
					const fade = Math.sin(phase * Math.PI); // ease in/out at nodes
					const r = Math.max(1.4, Math.min(field.width, field.height) * 0.007);
					const g = ctx.createRadialGradient(px, py, 0, px, py, r * 2.6);
					g.addColorStop(0, core);
					g.addColorStop(0.4, color.replace("ALPHA", (0.75 * fade).toFixed(3)));
					g.addColorStop(1, "rgba(0,0,0,0)");
					ctx.fillStyle = g;
					ctx.beginPath();
					ctx.arc(px, py, r * 2.6, 0, Math.PI * 2);
					ctx.fill();
				}
			}
		}
	}

	/** Nebula orbital neural links: glow nodes on a dark navy field,
	 *  thin blue links, signal pulses, and satellite dots orbiting each
	 *  node (the logo's orbital dot). */
	private renderNeural(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;

		this.paintBase(ctx, w, h);

		const nodes = field.blobs;
		const linkDist = (this.config.linkDistance ?? 0.5) * Math.hypot(w, h);

		// links
		ctx.lineWidth = Math.max(0.2, Math.min(w, h) * 0.0018);
		for (let i = 0; i < nodes.length; i++) {
			for (let j = i + 1; j < nodes.length; j++) {
				const a = nodes[i];
				const c = nodes[j];
				const d = Math.hypot(c.x - a.x, c.y - a.y);
				if (d >= linkDist) continue;
				const t = 1 - d / linkDist;
				ctx.strokeStyle = `rgba(96, 165, 250, ${(0.12 + t * 0.45).toFixed(3)})`;
				ctx.beginPath();
				ctx.moveTo(a.x, a.y);
				ctx.lineTo(c.x, c.y);
				ctx.stroke();
			}
		}

		// synapse firing: occasional node bloom + pulses that flash the
		// neighbors — calm network, organic bursts
		if (this.config.synapse) {
			const fireSpeed = this.config.fireSpeed ?? 0.5;
			ctx.globalCompositeOperation = "source-over";
			for (const f of field.fires) {
				const n = nodes[f.node];
				if (!n) continue;
				const age = field.t - f.start;
				const bloom = Math.exp(-age / 0.45);
				if (bloom > 0.03) {
					const nr = field.hexRadius(n);
					const g = ctx.createRadialGradient(n.x, n.y, 0, n.x, n.y, nr * 4);
					g.addColorStop(0, `rgba(224, 242, 254, ${(0.8 * bloom).toFixed(3)})`);
					g.addColorStop(0.5, `rgba(56, 189, 248, ${(0.4 * bloom).toFixed(3)})`);
					g.addColorStop(1, "rgba(0,0,0,0)");
					ctx.fillStyle = g;
					ctx.beginPath();
					ctx.arc(n.x, n.y, nr * 4, 0, Math.PI * 2);
					ctx.fill();
				}
				for (let m = 0; m < nodes.length; m++) {
					if (m === f.node) continue;
					const o = nodes[m];
					const d = Math.hypot(o.x - n.x, o.y - n.y);
					if (d >= linkDist) continue;
					const travel = d / linkDist / fireSpeed;
					const p = age / travel;
					const om = field.hexRadius(o);
					if (p < 1) {
						// pulse in flight
						const px = n.x + (o.x - n.x) * p;
						const py = n.y + (o.y - n.y) * p;
						const fade = Math.sin(p * Math.PI);
						const pr = Math.max(1.4, Math.min(w, h) * 0.007);
						const pg = ctx.createRadialGradient(px, py, 0, px, py, pr * 2.4);
						pg.addColorStop(0, `rgba(224, 242, 254, ${(0.95 * fade).toFixed(3)})`);
						pg.addColorStop(0.45, `rgba(56, 189, 248, ${(0.6 * fade).toFixed(3)})`);
						pg.addColorStop(1, "rgba(0,0,0,0)");
						ctx.fillStyle = pg;
						ctx.beginPath();
						ctx.arc(px, py, pr * 2.4, 0, Math.PI * 2);
						ctx.fill();
					} else {
						// arrival flash on the neighbor
						const flash = Math.exp(-(age - travel) / 0.5);
						if (flash > 0.04) {
							const fg = ctx.createRadialGradient(o.x, o.y, 0, o.x, o.y, om * 2.6);
							fg.addColorStop(0, `rgba(147, 197, 253, ${(0.5 * flash).toFixed(3)})`);
							fg.addColorStop(1, "rgba(0,0,0,0)");
							ctx.fillStyle = fg;
							ctx.beginPath();
							ctx.arc(o.x, o.y, om * 2.6, 0, Math.PI * 2);
							ctx.fill();
						}
					}
				}
			}
		} else if (this.config.signals) {
			this.drawSignals(ctx, field, nodes, linkDist, "rgba(56, 189, 248, ALPHA)", "rgba(224, 242, 254, 0.95)");
		}

		// nodes: soft glow + bright core
		for (const b of nodes) {
			const r = field.hexRadius(b);
			const [cr, cg, cb] = b.color;
			const glow = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r * 2.2);
			glow.addColorStop(0, `rgba(${cr},${cg},${cb},${(b.alpha * 0.4).toFixed(3)})`);
			glow.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = glow;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r * 2.2, 0, Math.PI * 2);
			ctx.fill();
			ctx.fillStyle = `rgba(${Math.min(255, cr + 40)},${Math.min(255, cg + 40)},${Math.min(255, cb + 40)},${b.alpha.toFixed(3)})`;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r, 0, Math.PI * 2);
			ctx.fill();
		}

		// orbital satellites: 1+ dots circling each node
		const orbiters = this.config.orbiters ?? 0;
		if (orbiters > 0) {
			const orbitR = Math.min(w, h) * 0.045;
			for (const b of nodes) {
				for (let k = 0; k < orbiters; k++) {
					const ang = field.t * 0.45 + (k * Math.PI * 2) / orbiters + b.wanderPhase;
					const ox = b.x + Math.cos(ang) * orbitR;
					const oy = b.y + Math.sin(ang) * orbitR * 0.6; // slightly elliptical
					ctx.fillStyle = "rgba(147, 197, 253, 0.9)";
					ctx.beginPath();
					ctx.arc(ox, oy, Math.max(1, Math.min(w, h) * 0.004), 0, Math.PI * 2);
					ctx.fill();
				}
			}
		}

		this.paintVignette(ctx, w, h);
	}

	private paintBase(ctx: CanvasRenderingContext2D, w: number, h: number) {
		const base = ctx.createLinearGradient(0, 0, 0, h);
		base.addColorStop(0, this.bg[0]);
		base.addColorStop(0.55, this.bg[1]);
		base.addColorStop(1, this.bg[2]);
		ctx.globalCompositeOperation = "source-over";
		ctx.fillStyle = base;
		ctx.fillRect(0, 0, w, h);
	}

	private paintVignette(ctx: CanvasRenderingContext2D, w: number, h: number) {
		ctx.globalCompositeOperation = "source-over";
		const vg = ctx.createRadialGradient(
			w / 2,
			h / 2,
			Math.min(w, h) * 0.36,
			w / 2,
			h / 2,
			Math.max(w, h) * 0.72,
		);
		vg.addColorStop(0, "rgba(0,0,0,0)");
		vg.addColorStop(1, `rgba(2,4,10,${this.vignette.toFixed(2)})`);
		ctx.fillStyle = vg;
		ctx.fillRect(0, 0, w, h);
	}

	private renderBlobs(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;

		this.paintBase(ctx, w, h);

		ctx.globalCompositeOperation = "lighter";
		for (const b of field.blobs) {
			const r = Math.min(w, h) * b.baseR * (1 + SIZE_AMPLITUDE * Math.sin(b.sizePhase));
			const [cr, cg, cb] = b.color;
			const g = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r);
			g.addColorStop(0, `rgba(${cr},${cg},${cb},${b.alpha.toFixed(3)})`);
			g.addColorStop(0.55, `rgba(${cr},${cg},${cb},${(b.alpha * 0.45).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r, 0, Math.PI * 2);
			ctx.fill();
		}

		// Corner vignette for depth (keeps text areas calm).
		this.paintVignette(ctx, w, h);
	}

	/** Star Field fallback: glowing star points around a black hole
	 *  built from layered arcs (conic-gradient swirl when available). */
	private renderStarfield(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);

		this.paintBase(ctx, w, h);

		// stars: sharp core + faint halo, additive
		ctx.globalCompositeOperation = "lighter";
		for (const b of field.blobs) {
			const r = Math.max(1, unit * b.baseR);
			const [cr, cg, cb] = b.color;
			const g = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r * 3);
			g.addColorStop(0, `rgba(255,255,255,${b.alpha.toFixed(3)})`);
			g.addColorStop(0.3, `rgba(${cr},${cg},${cb},${(b.alpha * 0.7).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r * 3, 0, Math.PI * 2);
			ctx.fill();
		}

		const bh = this.config.blackhole;
		if (bh) {
			const cx = w / 2;
			const cy = h / 2;
			const horizon = bh.radius * unit * (1 + 0.02 * Math.sin(field.t * 0.35));
			const diskOuter = (bh.disk ?? bh.radius * 4) * unit;
			const inten = bh.intensity ?? 1;
			const [ir, ig, ib] = hexToRgb(bh.inner);
			const [orr, og, ob] = hexToRgb(bh.outer);
			const squash = 0.38;
			const wobble = Math.sin(field.t * 0.22) * 0.08;

			// ambient system glow
			const sys = ctx.createRadialGradient(cx, cy, horizon, cx, cy, horizon * 5);
			sys.addColorStop(0, `rgba(${orr},${og},${ob},${(0.2 * inten).toFixed(3)})`);
			sys.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = sys;
			ctx.beginPath();
			ctx.arc(cx, cy, horizon * 5, 0, Math.PI * 2);
			ctx.fill();

			// swirling accretion disk — layered conic-gradient annuli,
			// back half first (occluded by the horizon), front half over it
			const hasConic = typeof ctx.createConicGradient === "function";
			const drawDiskHalf = (front: boolean) => {
				for (let k = 0; k < 3; k++) {
					const rr = horizon * 1.55 + ((diskOuter - horizon * 1.55) * k) / 2;
					const cr8 = Math.round(ir + ((orr - ir) * k) / 2);
					const cg8 = Math.round(ig + ((og - ig) * k) / 2);
					const cb8 = Math.round(ib + ((ob - ib) * k) / 2);
					let stroke: string | CanvasGradient = `rgba(${cr8},${cg8},${cb8},${(0.5 * inten).toFixed(3)})`;
					if (hasConic) {
						const grad = ctx.createConicGradient(field.t * (0.5 - k * 0.12) + k, cx, cy);
						for (let s = 0; s <= 10; s++) {
							const bright = s % 2 === 0 ? 0.62 * inten : 0.2 * inten;
							grad.addColorStop(s / 10, `rgba(${cr8},${cg8},${cb8},${bright.toFixed(3)})`);
						}
						stroke = grad;
					}
					ctx.strokeStyle = stroke;
					ctx.lineWidth = (diskOuter - horizon * 1.4) / 3;
					ctx.beginPath();
					// canvas angles sweep clockwise with y down: 0..PI = the
					// displayed bottom half (front), PI..2PI = the back half
					ctx.ellipse(cx, cy, rr, rr * squash, wobble, front ? 0 : Math.PI, front ? Math.PI : Math.PI * 2);
					ctx.stroke();
				}
			};
			drawDiskHalf(false);

			// event horizon: pure black disc
			ctx.globalCompositeOperation = "source-over";
			ctx.fillStyle = "#000";
			ctx.beginPath();
			ctx.arc(cx, cy, horizon, 0, Math.PI * 2);
			ctx.fill();

			// photon ring — light bending around the horizon
			ctx.globalCompositeOperation = "lighter";
			const ring = ctx.createRadialGradient(cx, cy, horizon * 0.85, cx, cy, horizon * 1.3);
			ring.addColorStop(0, "rgba(0,0,0,0)");
			ring.addColorStop(0.55, `rgba(${Math.round(ir + 51)},${Math.round(ig + 12)},${Math.round(ib + 30)},${(0.85 * inten).toFixed(3)})`);
			ring.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = ring;
			ctx.beginPath();
			ctx.arc(cx, cy, horizon * 1.3, 0, Math.PI * 2);
			ctx.fill();

			drawDiskHalf(true);
		}

		this.paintVignette(ctx, w, h);
	}

	/** Spice Flow fallback: wind-blown amber dust around a black
	 *  eclipse with a hot photon ring and a burnt-orange corona. */
	private renderSpice(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const s = this.config.spice;
		const inten = s?.intensity ?? 1;
		const [ir, ig, ib] = hexToRgb(s?.ring ?? "#ffb347");
		const [orr, og, ob] = hexToRgb(s?.corona ?? "#ff7a1a");

		this.paintBase(ctx, w, h);

		const cx = w / 2;
		const cy = h / 2;
		const horizon = (s?.radius ?? 0.09) * unit * (1 + 0.02 * Math.sin(field.t * 0.35));

		// dust: warm glowing motes, wind-stretched via a horizontal
		// scale transform; brightness lifts near the ring
		ctx.globalCompositeOperation = "lighter";
		for (const b of field.blobs) {
			const r = Math.max(1, unit * b.baseR);
			const [cr, cg, cb] = b.color;
			const distC = Math.hypot(b.x - cx, b.y - cy);
			const boost = 1 + 1.3 * Math.exp(-(((distC - horizon * 1.15) / (horizon * 1.1)) ** 2));
			const g = ctx.createRadialGradient(0, 0, 0, 0, 0, r * 3);
			g.addColorStop(0, `rgba(255,255,255,${Math.min(1, b.alpha * boost).toFixed(3)})`);
			g.addColorStop(0.3, `rgba(${cr},${cg},${cb},${Math.min(1, b.alpha * 0.7 * boost).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.save();
			ctx.translate(b.x, b.y);
			ctx.scale(2.6, 1); // wind stretch along the drift axis
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(0, 0, r * 3, 0, Math.PI * 2);
			ctx.fill();
			ctx.restore();
		}

		// broad desert-night glow behind the eclipse
		const sys = ctx.createRadialGradient(cx, cy, 0, cx, cy, horizon * 6);
		sys.addColorStop(0, `rgba(${orr},${og},${ob},${(0.14 * inten).toFixed(3)})`);
		sys.addColorStop(1, "rgba(0,0,0,0)");
		ctx.fillStyle = sys;
		ctx.beginPath();
		ctx.arc(cx, cy, horizon * 6, 0, Math.PI * 2);
		ctx.fill();

		// slow drifting spice haze — two broad, very faint warm patches
		const haze = (
			fx: number,
			speed: number,
			offset: number,
			fy: number,
			rad: number,
			tint: string,
			alpha: number,
		) => {
			const hx = w * (fx + 0.045 * Math.sin(field.t * speed + offset));
			const hy = h * fy;
			const hg = ctx.createRadialGradient(hx, hy, 0, hx, hy, rad);
			hg.addColorStop(0, tint.replace("A", alpha.toFixed(3)));
			hg.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = hg;
			ctx.beginPath();
			ctx.arc(hx, hy, rad, 0, Math.PI * 2);
			ctx.fill();
		};
		haze(0.22, 0.045, 0, 0.74, unit * 0.42, `rgba(${orr},${og},${ob},A)`, 0.05);
		haze(0.8, 0.032, 2.1, 0.24, unit * 0.5, "rgba(140,77,31,A)", 0.04);

		// soft corona shell
		const shell = ctx.createRadialGradient(cx, cy, horizon * 0.9, cx, cy, horizon * 2.1);
		shell.addColorStop(0, "rgba(0,0,0,0)");
		shell.addColorStop(0.26, `rgba(${orr},${og},${ob},${(0.3 * inten).toFixed(3)})`);
		shell.addColorStop(1, "rgba(0,0,0,0)");
		ctx.fillStyle = shell;
		ctx.beginPath();
		ctx.arc(cx, cy, horizon * 2.1, 0, Math.PI * 2);
		ctx.fill();

		// event horizon: pure black disc
		ctx.globalCompositeOperation = "source-over";
		ctx.fillStyle = "#000";
		ctx.beginPath();
		ctx.arc(cx, cy, horizon, 0, Math.PI * 2);
		ctx.fill();

		// hot photon ring over the edge
		ctx.globalCompositeOperation = "lighter";
		const ring = ctx.createRadialGradient(cx, cy, horizon * 0.82, cx, cy, horizon * 1.32);
		ring.addColorStop(0, "rgba(0,0,0,0)");
		ring.addColorStop(
			0.55,
			`rgba(${Math.min(255, ir + 42)},${Math.min(255, ig + 30)},${Math.min(255, ib + 12)},${(0.95 * inten).toFixed(3)})`,
		);
		ring.addColorStop(1, "rgba(0,0,0,0)");
		ctx.fillStyle = ring;
		ctx.beginPath();
		ctx.arc(cx, cy, horizon * 1.32, 0, Math.PI * 2);
		ctx.fill();

		this.paintVignette(ctx, w, h);
	}

	/** Void Tempest fallback: conic-gradient vortex rings around a dark
	 *  maw, plus drifting entity motes. */
	private renderWarp(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const wp = this.config.warp;
		const inten = wp?.intensity ?? 1;
		const swirl = wp?.swirl ?? 0.35;
		const scale = (wp?.scale ?? 0.55) * unit;
		const [crr, crg, crb] = hexToRgb(wp?.core ?? "#ff3ec8");
		const [orr, og, ob] = hexToRgb(wp?.outer ?? "#5b2df5");
		const cx = w / 2;
		const cy = h / 2;

		this.paintBase(ctx, w, h);

		// vortex: conic-gradient annuli (arms), radius-tinted
		ctx.globalCompositeOperation = "lighter";
		const hasConic = typeof ctx.createConicGradient === "function";
		const rings = 6;
		for (let k = 0; k < rings; k++) {
			const rr = scale * (0.12 + (1.6 * k) / rings);
			const band = Math.min(1, rr / (unit * 0.8));
			const r8 = Math.round(crr + (orr - crr) * band);
			const g8 = Math.round(crg + (og - crg) * band);
			const b8 = Math.round(crb + (ob - crb) * band);
			const falloff = Math.exp(-rr / scale);
			let stroke: string | CanvasGradient = `rgba(${r8},${g8},${b8},${(0.16 * falloff * inten).toFixed(3)})`;
			if (hasConic) {
				const grad = ctx.createConicGradient(field.t * swirl + k * 0.7, cx, cy);
				for (let s = 0; s <= 12; s++) {
					const bright = (s % 2 === 0 ? 0.5 : 0.12) * falloff * inten;
					grad.addColorStop(s / 12, `rgba(${r8},${g8},${b8},${bright.toFixed(3)})`);
				}
				stroke = grad;
			}
			ctx.strokeStyle = stroke;
			ctx.lineWidth = (scale / rings) * 1.6;
			ctx.beginPath();
			ctx.arc(cx, cy, rr, 0, Math.PI * 2);
			ctx.stroke();
		}

		// the Eye: dark maw + hot rim
		ctx.globalCompositeOperation = "source-over";
		const eye = ctx.createRadialGradient(cx, cy, 0, cx, cy, unit * 0.075);
		eye.addColorStop(0, "rgba(2, 0, 6, 0.85)");
		eye.addColorStop(0.8, "rgba(2, 0, 6, 0.55)");
		eye.addColorStop(1, "rgba(2, 0, 6, 0)");
		ctx.fillStyle = eye;
		ctx.beginPath();
		ctx.arc(cx, cy, unit * 0.075, 0, Math.PI * 2);
		ctx.fill();
		ctx.globalCompositeOperation = "lighter";
		const rim = ctx.createRadialGradient(cx, cy, unit * 0.055, cx, cy, unit * 0.095);
		rim.addColorStop(0, "rgba(0,0,0,0)");
		rim.addColorStop(0.5, `rgba(${crr},${crg},${crb},${(0.4 * inten).toFixed(3)})`);
		rim.addColorStop(1, "rgba(0,0,0,0)");
		ctx.fillStyle = rim;
		ctx.beginPath();
		ctx.arc(cx, cy, unit * 0.095, 0, Math.PI * 2);
		ctx.fill();

		// entity motes
		for (const b of field.blobs) {
			const r = Math.max(1, unit * b.baseR);
			const [cr, cg, cb] = b.color;
			const gd = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r * 3);
			gd.addColorStop(0, `rgba(255,255,255,${(b.alpha * 0.7).toFixed(3)})`);
			gd.addColorStop(0.3, `rgba(${cr},${cg},${cb},${(b.alpha * 0.6).toFixed(3)})`);
			gd.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = gd;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r * 3, 0, Math.PI * 2);
			ctx.fill();
		}

		this.paintVignette(ctx, w, h);
	}

	/** Astral Beacon fallback: the light column drawn in
	 *  additive horizontal slices, ripple rings, and drifting dust. */
	private renderBeacon(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const bcn = this.config.beacon;
		const inten = bcn?.intensity ?? 1;
		const ripple = bcn?.ripple ?? 0.045;
		const width = (bcn?.width ?? 0.09) * unit;
		const [br, bg, bb] = hexToRgb(bcn?.beam ?? "#ffd77a");
		const [hr, hg, hb] = hexToRgb(bcn?.halo ?? "#c98f2e");
		const cx = w / 2;

		this.paintBase(ctx, w, h);

		// the column: additive slices rising from the base
		ctx.globalCompositeOperation = "lighter";
		const flicker = 1 + 0.05 * Math.sin(field.t * 1.3) + 0.03 * Math.sin(field.t * 4.7);
		const slices = 28;
		for (let s = 0; s < slices; s++) {
			const yTop = h * (1 - (s + 1) / slices);
			const yBot = h * (1 - s / slices);
			const fromBase = h - (yTop + yBot) / 2;
			const rise = smoothstep(-unit * 0.1, unit * 0.55, fromBase);
			const crown = Math.exp(-((fromBase / (unit * 0.5)) ** 2));
			const a = 0.55 * rise * crown * flicker * inten;
			if (a < 0.004) continue;
			const grad = ctx.createLinearGradient(cx - width, 0, cx + width, 0);
			grad.addColorStop(0, "rgba(0,0,0,0)");
			grad.addColorStop(0.5, `rgba(${br},${bg},${bb},${a.toFixed(3)})`);
			grad.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = grad;
			ctx.fillRect(cx - width, yTop, width * 2, yBot - yTop + 1);
			// hot core
			const cw = width * 0.3;
			const cg2 = ctx.createLinearGradient(cx - cw, 0, cx + cw, 0);
			cg2.addColorStop(0, "rgba(0,0,0,0)");
			cg2.addColorStop(0.5, `rgba(${br},${bg},${bb},${(a * 0.9).toFixed(3)})`);
			cg2.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = cg2;
			ctx.fillRect(cx - cw, yTop, cw * 2, yBot - yTop + 1);
		}

		// psychic ripples expanding from the base
		for (let k = 0; k < 3; k++) {
			const rk = (((field.t * ripple + k / 3) % 1) + 1) % 1;
			const rr2 = rk * unit * 1.1;
			ctx.strokeStyle = `rgba(${hr},${hg},${hb},${(0.3 * (1 - rk) * inten).toFixed(3)})`;
			ctx.lineWidth = Math.max(1, unit * 0.014);
			ctx.beginPath();
			ctx.arc(cx, h, rr2, 0, Math.PI * 2);
			ctx.stroke();
		}

		// halo wash near the base
		const halo = ctx.createRadialGradient(cx, h, 0, cx, h, unit * 0.55);
		halo.addColorStop(0, `rgba(${hr},${hg},${hb},${(0.18 * inten).toFixed(3)})`);
		halo.addColorStop(1, "rgba(0,0,0,0)");
		ctx.fillStyle = halo;
		ctx.fillRect(0, 0, w, h);

		// incense dust, brighter inside the light
		for (const b of field.blobs) {
			const r = Math.max(1, unit * b.baseR);
			const [cr, cg, cb] = b.color;
			const lit = 0.5 + 0.5 * Math.exp(-(((b.x - cx) / (width * 2.2)) ** 2));
			const gd = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r * 3);
			gd.addColorStop(0, `rgba(255,255,255,${(b.alpha * 0.8 * lit).toFixed(3)})`);
			gd.addColorStop(0.3, `rgba(${cr},${cg},${cb},${(b.alpha * 0.7 * (0.45 + 0.75 * lit)).toFixed(3)})`);
			gd.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = gd;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r * 3, 0, Math.PI * 2);
			ctx.fill();
		}

		this.paintVignette(ctx, w, h);
	}

	/** SprintFlow fallback: S trench with dash-animated neon pulses. */
	private renderFlow(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const f = this.config.flow;
		const unit = Math.min(w, h);

		this.paintBase(ctx, w, h);

		// faint tron grid
		ctx.globalCompositeOperation = "source-over";
		const step = unit * 0.14;
		ctx.strokeStyle = "rgba(120, 160, 255, 0.035)";
		ctx.lineWidth = 1;
		ctx.beginPath();
		for (let x = step; x < w; x += step) {
			ctx.moveTo(x, 0);
			ctx.lineTo(x, h);
		}
		for (let y = step; y < h; y += step) {
			ctx.moveTo(0, y);
			ctx.lineTo(w, y);
		}
		ctx.stroke();

		if (f) {
			// base polyline (fixed slant) + slow continuous spin matching
			// the GPU scenes (sceneParams rotates by FLOW_SLANT + t*rate)
			let pts = this.flowSamples(w, h);
			const spin = field.t * (f.rotate ?? 0);
			if (spin !== 0) {
				const cos = Math.cos(spin);
				const sin = Math.sin(spin);
				const cx = w / 2;
				const cy = h / 2;
				pts = pts.map((p) => {
					const dx = p.x - cx;
					const dy = p.y - cy;
					return { x: cx + dx * cos - dy * sin, y: cy + dx * sin + dy * cos };
				});
			}
			let pathLen = 0;
			for (let i = 1; i < pts.length; i++) {
				pathLen += Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
			}
			const core = (f.core ?? 0.008) * unit;
			const trench = (f.trench ?? 0.022) * unit;
			const glow = (f.glow ?? 0.036) * unit;
			// the shader speed is in path lengths per second — match it so
			// the fallback pulses travel at the same visual rate
			const speed = pathLen * (f.speed ?? 0.09);
			const trace = () => {
				ctx.beginPath();
				pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
			};
			ctx.lineCap = "round";
			ctx.lineJoin = "round";

			// trench groove + walls
			trace();
			ctx.lineWidth = trench * 2;
			ctx.strokeStyle = "rgba(0, 0, 0, 0.5)";
			ctx.stroke();
			trace();
			ctx.lineWidth = Math.max(1, unit * 0.0035);
			ctx.strokeStyle = "rgba(110, 150, 255, 0.2)";
			ctx.stroke();

			// liquid: wide glow pass + core, hue along the path
			const grad = ctx.createLinearGradient(pts[0].x, pts[0].y, pts[pts.length - 1].x, pts[pts.length - 1].y);
			grad.addColorStop(0, f.colorA);
			grad.addColorStop(0.5, mixHex(f.colorA, f.colorB, 0.5));
			grad.addColorStop(1, f.colorB);
			ctx.globalCompositeOperation = "lighter";
			trace();
			ctx.lineWidth = glow * 2;
			ctx.globalAlpha = 0.14;
			ctx.strokeStyle = grad;
			ctx.stroke();
			trace();
			ctx.lineWidth = core * 2;
			ctx.globalAlpha = 0.6;
			ctx.strokeStyle = grad;
			ctx.stroke();
			ctx.globalAlpha = 1;

			// traveling pulses: two dash trains, path-proportional so the
			// pulse count stays constant at any S size (3 fast + 1 slow)
			const cycle1 = pathLen / 3;
			ctx.setLineDash([cycle1 * 0.28, cycle1 * 0.72]);
			ctx.lineDashOffset = -((field.t * speed * 0.9) % cycle1);
			trace();
			ctx.lineWidth = core * 1.2;
			ctx.strokeStyle = "rgba(255, 255, 255, 0.55)";
			ctx.stroke();
			ctx.setLineDash([pathLen * 0.274, pathLen * 0.726]);
			ctx.lineDashOffset = -((field.t * speed * 0.45) % pathLen);
			trace();
			ctx.lineWidth = core * 0.9;
			ctx.globalAlpha = 0.32;
			ctx.strokeStyle = grad;
			ctx.stroke();
			ctx.setLineDash([]);
			ctx.globalAlpha = 1;

			// entry/exit nodes
			const orb = (p: { x: number; y: number }, color: string) => {
				const [r, g, b] = hexToRgb(color);
				const og = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, core * 3.2);
				og.addColorStop(0, `rgba(255,255,255,0.7)`);
				og.addColorStop(0.35, `rgba(${r},${g},${b},0.55)`);
				og.addColorStop(1, "rgba(0,0,0,0)");
				ctx.fillStyle = og;
				ctx.beginPath();
				ctx.arc(p.x, p.y, core * 3.2, 0, Math.PI * 2);
				ctx.fill();
			};
			orb(pts[0], f.colorA);
			orb(pts[pts.length - 1], f.colorB);
		}

		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Polyline samples of the flow S path (rounded joins do the fillets). */
	private flowSamples(w: number, h: number): { x: number; y: number }[] {
		const key = `${w}x${h}`;
		if (this.flowKey === key) return this.flowPts;
		const anchors = flowPathPoints(w, h);
		const pts: { x: number; y: number }[] = [];
		const perSegment = 12;
		for (let i = 0; i < anchors.length - 1; i++) {
			const [ax, ay] = anchors[i];
			const [bx, by] = anchors[i + 1];
			// skip each shared anchor after its first inclusion
			for (let s = i === 0 ? 0 : 1; s <= perSegment; s++) {
				const t = s / perSegment;
				pts.push({ x: ax + (bx - ax) * t, y: ay + (by - ay) * t });
			}
		}
		this.flowKey = key;
		this.flowPts = pts;
		return pts;
	}

	/** Ion Stream fallback: three undulating plasma streams (glow halo +
	 *  hot core + traveling ion packets), ionization sparks and streaming
	 *  ion motes stretched along the flow axis. Mirrors the GPU scene
	 *  math — ION_LANE_BASE / ION_GLOW_FRAC / ION_CORE_FRAC are shared
	 *  with _field.ts, and the spark hash matches the shaders'. */
	private renderIon(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const ion = this.config.ion;
		const inten = ion?.intensity ?? 1;
		const waveAmp = (ion?.waveAmp ?? 0.05) * unit;
		const waveFreq = ion?.waveFreq ?? 0.011;
		const waveDrift = ion?.waveDrift ?? 0.3;
		const pulseSpeed = ion?.pulseSpeed ?? 0.12;
		const glowW = ION_GLOW_FRAC * unit;
		const coreW = ION_CORE_FRAC * unit;
		const lanes = [ion?.colorA ?? "#22d3ee", ion?.colorB ?? "#818cf8", ion?.colorC ?? "#c084fc"];
		const laneRgb = lanes.map((c) => hexToRgb(c));

		this.paintBase(ctx, w, h);
		ctx.globalCompositeOperation = "lighter";

		// ionization sparks — sparse twinkling points (hash matches the
		// shaders': fract(sin(n) · 43758.5453) over the same cell grid)
		const cell = unit * 0.055;
		const cols = Math.ceil(w / cell);
		const rows = Math.ceil(h / cell);
		const [ar, ag, ab] = laneRgb[0];
		const [vr, vg, vb] = laneRgb[2];
		for (let gy = 0; gy < rows; gy++) {
			for (let gx = 0; gx < cols; gx++) {
				const sh = hashish(gx * 31.7 + gy * 17.3);
				if (sh < 0.95) continue;
				const tw = 0.5 + 0.5 * Math.sin(field.t * (1.2 + 2.5 * sh) + sh * 40.0);
				const mixT = (sh * 7.31) % 1;
				const x = (gx + 0.5) * cell;
				const y = (gy + 0.5) * cell;
				const sr = Math.round(ar + (vr - ar) * mixT);
				const sg = Math.round(ag + (vg - ag) * mixT);
				const sb = Math.round(ab + (vb - ab) * mixT);
				const g = ctx.createRadialGradient(x, y, 0, x, y, cell * 0.3);
				g.addColorStop(0, `rgba(${sr},${sg},${sb},${(0.5 * tw * inten).toFixed(3)})`);
				g.addColorStop(1, "rgba(0,0,0,0)");
				ctx.fillStyle = g;
				ctx.beginPath();
				ctx.arc(x, y, cell * 0.3, 0, Math.PI * 2);
				ctx.fill();
			}
		}

		// the three streams — sine streamlines with traveling packets
		ctx.lineCap = "round";
		ctx.lineJoin = "round";
		for (let k = 0; k < 3; k++) {
			const baseY = h * ION_LANE_BASE[k];
			const amp = waveAmp * (1 + 0.25 * k);
			const freq = waveFreq * (1 - 0.1 * k);
			const phase = k * 2.4 + waveDrift * field.t;
			const curveY = (x: number) => baseY + amp * Math.sin(x * freq + phase);
			const trace = () => {
				ctx.beginPath();
				const steps = 72;
				for (let s = 0; s <= steps; s++) {
					const x = (s / steps) * w;
					const y = curveY(x);
					if (s === 0) ctx.moveTo(x, y);
					else ctx.lineTo(x, y);
				}
			};
			const [lr, lg, lb] = laneRgb[k];

			// glow halo + hot core
			trace();
			ctx.lineWidth = glowW * 2;
			ctx.globalAlpha = 0.16 * inten;
			ctx.strokeStyle = `rgb(${lr},${lg},${lb})`;
			ctx.stroke();
			trace();
			ctx.lineWidth = Math.max(1, coreW * 2);
			ctx.globalAlpha = 0.55 * inten;
			ctx.stroke();
			ctx.globalAlpha = 1;

			// traveling ion packets — positions match the shader trains:
			// fast bright (3 per screen, fract(3s − tv + k·0.37) peaks at
			// ½) and one slow dim (fract(s − 0.45tv + k·0.61 + 0.5))
			const packet = (sPos: number, r: number, alpha: number) => {
				const x = sPos * w;
				const y = curveY(x);
				const g = ctx.createRadialGradient(x, y, 0, x, y, r * 3);
				g.addColorStop(0, `rgba(255,255,255,${(alpha * inten).toFixed(3)})`);
				g.addColorStop(0.35, `rgba(${lr},${lg},${lb},${(alpha * 0.7 * inten).toFixed(3)})`);
				g.addColorStop(1, "rgba(0,0,0,0)");
				ctx.fillStyle = g;
				ctx.beginPath();
				ctx.arc(x, y, r * 3, 0, Math.PI * 2);
				ctx.fill();
			};
			for (let j = 0; j < 3; j++) {
				const sPos = (((0.5 + field.t * pulseSpeed - k * 0.37 + j) / 3) % 1 + 1) % 1;
				packet(sPos, Math.max(2, coreW * 2.4), 0.7);
			}
			const slowPos = (((field.t * pulseSpeed * 0.45 - k * 0.61) % 1) + 1) % 1;
			packet(slowPos, Math.max(1.5, coreW * 1.6), 0.35);
		}

		// ion motes — short trails stretched along the flow axis
		for (const b of field.blobs) {
			const r = Math.max(1, unit * b.baseR);
			const [cr, cg, cb] = b.color;
			const g = ctx.createRadialGradient(0, 0, 0, 0, 0, r * 3);
			g.addColorStop(0, `rgba(255,255,255,${Math.min(1, b.alpha).toFixed(3)})`);
			g.addColorStop(0.3, `rgba(${cr},${cg},${cb},${Math.min(1, b.alpha * 0.7).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.save();
			ctx.translate(b.x, b.y);
			ctx.scale(3, 1); // flow-axis stretch — matches the shader trails
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(0, 0, r * 3, 0, Math.PI * 2);
			ctx.fill();
			ctx.restore();
		}

		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Cherenkov Pond fallback: the reactor pool's glow pool + hot core,
	 *  concentric ripples from three emitters (pool, fixed drop, drifting
	 *  drop — the same literals as the shaders), a drifting sheen blob
	 *  standing in for the sine interference, and mist motes. */
	private renderCherenkov(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const ch = this.config.cherenkov;
		const inten = ch?.intensity ?? 1;
		const speed = ch?.speed ?? 0.045;
		const poolR = (ch?.pool ?? 0.16) * unit;
		const ringW = unit * 0.01;
		const maxR = unit * 0.62;
		const [cr, cg, cb] = hexToRgb(ch?.colorCore ?? "#bfe3ff");
		const [rr, rg, rb] = hexToRgb(ch?.colorRing ?? "#0090ff");

		this.paintBase(ctx, w, h);
		ctx.globalCompositeOperation = "lighter";

		// emitters (mirror the shader literals: pool 0.5/0.52, fixed drop
		// 0.24/0.3, drifting drop on slow sines)
		const t = field.t;
		const emitters = [
			{ x: w * 0.5, y: h * 0.52, rate: 1.0, off: 0.0, amp: 0.5 },
			{ x: w * 0.24, y: h * 0.3, rate: 0.8, off: 0.15, amp: 0.4 },
			{
				x: w * (0.72 + 0.1 * Math.sin(t * 0.055)),
				y: h * (0.68 + 0.08 * Math.sin(t * 0.045 + 2.1)),
				rate: 1.25,
				off: 0.55,
				amp: 0.35,
			},
		];

		// wind swells — three traveling sine crests crossing the pond: the
		// fallback's stand-in for the shader's warped watery surface
		for (let k = 0; k < 3; k++) {
			const baseY = h * (0.24 + 0.26 * k);
			const amp = unit * 0.018;
			const freq = 0.02 + 0.008 * k;
			const drift = t * (0.45 + 0.15 * k);
			ctx.beginPath();
			const segs = 96;
			for (let s = 0; s <= segs; s++) {
				const x = (s / segs) * w;
				const y =
					baseY +
					amp * Math.sin(x * freq + drift + k * 1.7) +
					amp * 0.5 * Math.sin(x * freq * 2.3 - drift * 1.4 + k);
				if (s === 0) ctx.moveTo(x, y);
				else ctx.lineTo(x, y);
			}
			ctx.lineWidth = unit * 0.035;
			ctx.globalAlpha = 0.045 * inten;
			ctx.strokeStyle = `rgb(${rr},${rg},${rb})`;
			ctx.stroke();
			ctx.lineWidth = Math.max(1, unit * 0.01);
			ctx.globalAlpha = 0.05 * inten;
			ctx.strokeStyle = `rgb(${cr},${cg},${cb})`;
			ctx.stroke();
			ctx.globalAlpha = 1;
		}

		// ripples — three rings per emitter, widening and fading; the rim
		// wobbles on the wave trains so the rings read as water, not glass.
		// The distortion scales WITH the ring — a fixed amplitude stars
		// small rings into flowers.
		ctx.lineCap = "round";
		for (const em of emitters) {
			for (let k = 0; k < 3; k++) {
				const r = (t * speed * em.rate + k / 3 + em.off) % 1;
				const radius = r * maxR;
				if (radius < 1) continue;
				const wob = radius * 0.035 + unit * 0.0012;
				const phase = t * 0.65 + em.off * 6 + k * 2.1;
				ctx.beginPath();
				const segs = 72;
				for (let s = 0; s <= segs; s++) {
					const a = (s / segs) * Math.PI * 2;
					const rim =
						radius +
						wob * Math.sin(a * 3 + phase) +
						wob * 0.5 * Math.sin(a * 5 - phase * 1.3);
					const px = em.x + Math.cos(a) * rim;
					const py = em.y + Math.sin(a) * rim;
					if (s === 0) ctx.moveTo(px, py);
					else ctx.lineTo(px, py);
				}
				ctx.closePath();
				ctx.lineWidth = Math.max(1, ringW * (1 + r * 2.5));
				ctx.strokeStyle = `rgba(${rr},${rg},${rb},${((1 - r) * (1 - r) * em.amp * 1.3 * inten).toFixed(3)})`;
				ctx.stroke();
			}
		}

		// glow pools — wide halo + hot core at the pool, minor pools at the
		// drops
		const pool = (
			x: number,
			y: number,
			radius: number,
			alpha: number,
			hot: boolean,
		) => {
			const g = ctx.createRadialGradient(x, y, 0, x, y, radius);
			if (hot) {
				g.addColorStop(0, `rgba(${cr},${cg},${cb},${(alpha * inten).toFixed(3)})`);
				g.addColorStop(0.45, `rgba(${rr},${rg},${rb},${(alpha * 0.5 * inten).toFixed(3)})`);
			} else {
				g.addColorStop(0, `rgba(${rr},${rg},${rb},${(alpha * inten).toFixed(3)})`);
			}
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(x, y, radius, 0, Math.PI * 2);
			ctx.fill();
		};
		pool(emitters[0].x, emitters[0].y, poolR * 1.6, 0.42, false);
		pool(emitters[0].x, emitters[0].y, poolR * 0.34, 0.7, true);
		pool(emitters[1].x, emitters[1].y, poolR * 0.5, 0.2, false);
		pool(emitters[2].x, emitters[2].y, poolR * 0.42, 0.18, false);

		// surface sheen — one slow drifting soft blob stands in for the
		// shader's sine interference (the fallback's approximation)
		const sx = w * (0.5 + 0.18 * Math.sin(t * 0.035));
		const sy = h * (0.5 + 0.14 * Math.cos(t * 0.025));
		const sg = ctx.createRadialGradient(sx, sy, 0, sx, sy, unit * 0.5);
		sg.addColorStop(0, `rgba(${rr},${rg},${rb},${(0.07 * inten).toFixed(3)})`);
		sg.addColorStop(1, "rgba(0,0,0,0)");
		ctx.fillStyle = sg;
		ctx.beginPath();
		ctx.arc(sx, sy, unit * 0.5, 0, Math.PI * 2);
		ctx.fill();

		// mist motes — faint round glows drifting over the water
		for (const b of field.blobs) {
			const r = Math.max(1, unit * b.baseR);
			const [mcr, mcg, mcb] = b.color;
			const g = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r * 3);
			g.addColorStop(0, `rgba(255,255,255,${(b.alpha * 0.7).toFixed(3)})`);
			g.addColorStop(0.3, `rgba(${mcr},${mcg},${mcb},${(b.alpha * 0.5).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r * 3, 0, Math.PI * 2);
			ctx.fill();
		}

		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Photon Duality fallback: per mote a photon core (radial gradient,
	 *  tighter + hotter collapsed) plus standing-wave fringes on the
	 *  spread half of the cycle — crest circles at the sine peaks, the
	 *  same math as the shaders' fringes. */
	private renderDuality(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const du = this.config.duality;
		const rippleSpeed = du?.rippleSpeed ?? 1.1;
		const fringe = du?.fringe ?? 0.7;
		const rMin = this.config.radius[0] * unit;
		const rMax = this.config.radius[1] * unit;
		const waveFreq = 6.2831853 / (unit * 0.022);
		const period = (Math.PI * 2) / waveFreq;

		this.paintBase(ctx, w, h);
		ctx.globalCompositeOperation = "lighter";

		field.blobs.forEach((b, i) => {
			const r = Math.max(1, unit * b.baseR * (1 + SIZE_AMPLITUDE * Math.sin(b.sizePhase)));
			const spread = Math.min(1, Math.max(0, (r - rMin) / Math.max(rMax - rMin, 1)));
			const [cr, cg, cb] = b.color;
			const ph = hashish(i * 17.31) * 6.2831;

			// standing-wave fringes — crest circles where the sine peaks
			// (mod the crest period so any time t lands in the window)
			if (spread > 0.05 && fringe > 0) {
				const off = ((Math.PI / 2 - ph + field.t * rippleSpeed) / waveFreq) % period;
				for (let crestR = off; crestR < r * 2.2; crestR += period) {
					if (crestR < r * 0.5) continue;
					const fade = 1 - crestR / (r * 2.2);
					ctx.beginPath();
					ctx.arc(b.x, b.y, crestR, 0, Math.PI * 2);
					ctx.lineWidth = Math.max(1, r * 0.3);
					ctx.strokeStyle = `rgba(${cr},${cg},${cb},${(fringe * spread * fade * 0.8 * b.alpha).toFixed(3)})`;
					ctx.stroke();
				}
			}

			// photon core + halo — white-hot collapsed, soft spread
			const coreR = r * (1.6 + 0.9 * spread);
			const hot = 0.55 + 0.35 * (1 - spread);
			const g = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, coreR * 2.2);
			g.addColorStop(0, `rgba(255,255,255,${(b.alpha * hot).toFixed(3)})`);
			g.addColorStop(0.28, `rgba(${cr},${cg},${cb},${(b.alpha * 0.85).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(b.x, b.y, coreR * 2.2, 0, Math.PI * 2);
			ctx.fill();
		});

		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Eventide fallback: the dynamic sky gradient (day/night cycle),
	 *  sun and moon on their arcs, grid-hash twinkling stars, and the
	 *  motes as light-tinted cloud puffs. Mirrors the GPU scenes' math
	 *  (same hash/fract constants); canvas coords are field y-down, so
	 *  the arc math converts via pyUp = h − y. */
	private renderDusk(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const du = this.config.dusk;
		const rate = du?.cycleRate ?? 0.004;
		const inten = du?.intensity ?? 1;

		this.paintBase(ctx, w, h);

		const cyc = (field.t * rate) % 1;
		const sunElev = Math.sin(cyc * Math.PI * 2);
		const dayF = smoothstep(-0.14, 0.22, sunElev);
		const twilight = Math.exp(-((sunElev / 0.28) ** 2));

		const [dzr, dzg, dzb] = hexToRgb(du?.dayZenith ?? "#4a7bc8");
		const [dhr, dhg, dhb] = hexToRgb(du?.dayHorizon ?? "#bcd8f0");
		const [uzr, uzg, uzb] = hexToRgb(du?.duskZenith ?? "#2b2a55");
		const [uhr, uhg, uhb] = hexToRgb(du?.duskHorizon ?? "#ff8c5a");
		// derived dark zenith/horizon (matches the shaders' 0.12 / ×1.9)
		const nzr = Math.round(dzr * 0.12);
		const nzg = Math.round(dzg * 0.12);
		const nzb = Math.round(dzb * 0.12);
		const nhr = Math.round(nzr * 1.9);
		const nhg = Math.round(nzg * 1.9);
		const nhb = Math.round(nzb * 1.9);

		// dynamic sky gradient — horizon color band → zenith
		const mixc = (
			a: [number, number, number],
			b: [number, number, number],
			t: number,
		): [number, number, number] => [
			Math.round(a[0] + (b[0] - a[0]) * t),
			Math.round(a[1] + (b[1] - a[1]) * t),
			Math.round(a[2] + (b[2] - a[2]) * t),
		];
		const nightZen: [number, number, number] = [nzr, nzg, nzb];
		const nightHor: [number, number, number] = [nhr, nhg, nhb];
		const dayZen: [number, number, number] = [dzr, dzg, dzb];
		const dayHor: [number, number, number] = [dhr, dhg, dhb];
		const horC = mixc(nightHor, dayHor, dayF);
		const zenC = mixc(nightZen, dayZen, dayF);
		const grad = ctx.createLinearGradient(0, h, 0, 0); // horizon → zenith
		grad.addColorStop(0, `rgb(${horC[0]},${horC[1]},${horC[2]})`);
		grad.addColorStop(1, `rgb(${zenC[0]},${zenC[1]},${zenC[2]})`);
		ctx.fillStyle = grad;
		ctx.fillRect(0, 0, w, h);

		// warm horizon wash toward the light at twilight
		if (twilight > 0.02) {
			const wash = ctx.createLinearGradient(0, h, 0, 0);
			wash.addColorStop(0, `rgba(${uhr},${uhg},${uhb},${(twilight * 0.28 * inten).toFixed(3)})`);
			wash.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = wash;
			ctx.fillRect(0, 0, w, h);
		}

		ctx.globalCompositeOperation = "lighter";

		// sun on its arc (rises left, sets right; pivot at the bottom)
		const R = 0.62 * unit;
		const cx = w / 2;
		if (cyc < 0.5) {
			const ang = Math.PI * (1 - cyc / 0.5);
			const sx = cx + R * Math.cos(ang);
			const sy = R * Math.sin(ang); // y-up height above the pivot
			const sunGlow = (px: number, py: number, radius: number, alpha: number) => {
				const g = ctx.createRadialGradient(px, py, 0, px, py, radius);
				g.addColorStop(0, `rgba(255,235,184,${alpha.toFixed(3)})`);
				g.addColorStop(0.35, `rgba(255,214,150,${(alpha * 0.5).toFixed(3)})`);
				g.addColorStop(1, "rgba(0,0,0,0)");
				ctx.fillStyle = g;
				ctx.beginPath();
				ctx.arc(px, py, radius, 0, Math.PI * 2);
				ctx.fill();
			};
			// small hot disc + broad glow (canvas y-down: the sun's y-up
			// height mirrors to h − sy)
			sunGlow(sx, h - sy, Math.max(2, R * 0.05), 0.9 * inten);
			sunGlow(sx, h - sy, R * 0.3, 0.35 * inten);
			if (twilight > 0.02) {
				// low sun: warm bloom lifted off the horizon at the sun x
				const bg = ctx.createRadialGradient(sx, h, 0, sx, h, R * 0.55);
				bg.addColorStop(0, `rgba(${uhr},${uhg},${uhb},${(twilight * 0.4 * inten).toFixed(3)})`);
				bg.addColorStop(1, "rgba(0,0,0,0)");
				ctx.fillStyle = bg;
				ctx.beginPath();
				ctx.arc(sx, h, R * 0.55, 0, Math.PI * 2);
				ctx.fill();
			}
		}

		// moon on the opposite arc (crescent via a dark bite disc)
		if (cyc >= 0.5) {
			const moonPs = (((cyc + 0.5) % 1) / 0.5) % 1;
			const ang = Math.PI * (1 - moonPs);
			const mx = cx + R * 0.9 * Math.cos(ang);
			const myUp = R * 0.9 * Math.sin(ang);
			const my = h - myUp;
			const moonA = 1 - dayF;
			if (moonA > 0.02) {
				const g = ctx.createRadialGradient(mx, my, 0, mx, my, R * 0.038);
				g.addColorStop(0, `rgba(227,237,255,${(0.9 * moonA * inten).toFixed(3)})`);
				g.addColorStop(0.6, `rgba(200,215,245,${(0.5 * moonA * inten).toFixed(3)})`);
				g.addColorStop(1, "rgba(0,0,0,0)");
				ctx.fillStyle = g;
				ctx.beginPath();
				ctx.arc(mx, my, R * 0.038, 0, Math.PI * 2);
				ctx.fill();
				// crescent bite — source-over dark disc at the offset
				ctx.globalCompositeOperation = "source-over";
				const bite = ctx.createRadialGradient(
					mx + R * 0.02,
					my - R * 0.012,
					0,
					mx + R * 0.02,
					my - R * 0.012,
					R * 0.03,
				);
				// sample the local sky color: night horizon/zenith mix at my
				const bt = smoothstep(0, 0.75, myUp / unit);
				const bc = mixc(nightHor, nightZen, Math.min(1, bt));
				bite.addColorStop(0, `rgba(${bc[0]},${bc[1]},${bc[2]},${(0.85 * moonA).toFixed(3)})`);
				bite.addColorStop(1, `rgba(${bc[0]},${bc[1]},${bc[2]},0)`);
				ctx.fillStyle = bite;
				ctx.beginPath();
				ctx.arc(mx + R * 0.02, my - R * 0.012, R * 0.03, 0, Math.PI * 2);
				ctx.fill();
				ctx.globalCompositeOperation = "lighter";
			}
		}

		// procedural stars — grid hash, twinkle, daylight fade
		const starA = 1 - dayF;
		if (starA > 0.01) {
			const cell = unit * 0.042;
			const starDensity = 0.5; // matches uSceneB.y
			const cols = Math.ceil(w / cell);
			const rows = Math.ceil(h / cell);
			for (let gy = 0; gy < rows; gy++) {
				for (let gx = 0; gx < cols; gx++) {
					const h1 = hashish(gx * 31.7 + gy * 17.3);
					if (h1 <= 1 - starDensity * 0.35) continue;
					const tw = 0.55 + 0.45 * Math.sin(field.t * (0.6 + 1.8 * h1) + h1 * 40);
					const sr = Math.max(1, 0.0016 * unit * (0.6 + 0.8 * h1) * 3);
					const x = (gx + 0.5) * cell;
					const y = (gy + 0.5) * cell;
					const g = ctx.createRadialGradient(x, y, 0, x, y, sr);
					g.addColorStop(0, `rgba(235,242,255,${(tw * starA * inten).toFixed(3)})`);
					g.addColorStop(1, "rgba(0,0,0,0)");
					ctx.fillStyle = g;
					ctx.beginPath();
					ctx.arc(x, y, sr, 0, Math.PI * 2);
					ctx.fill();
				}
			}
		}

		// clouds — motes as puffs tinted by the time of day (night grey
		// 0.16/0.18/0.26 → day white, warmed by the twilight horizon)
		const tintR = Math.min(255, 255 * dayF + 41 * (1 - dayF) + uhr * twilight * 0.35);
		const tintG = Math.min(255, 255 * dayF + 46 * (1 - dayF) + uhg * twilight * 0.35);
		const tintB = Math.min(255, 255 * dayF + 66 * (1 - dayF) + uhb * twilight * 0.35);
		for (const b of field.blobs) {
			const r = Math.max(1, unit * b.baseR);
			const [cr2, cg2, cb2] = b.color;
			// mote color lightened toward the time-of-day tint
			const lr = Math.round((cr2 + tintR) / 2);
			const lg = Math.round((cg2 + tintG) / 2);
			const lb = Math.round((cb2 + tintB) / 2);
			const g = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r);
			g.addColorStop(0, `rgba(${lr},${lg},${lb},${(b.alpha * inten).toFixed(3)})`);
			g.addColorStop(0.55, `rgba(${lr},${lg},${lb},${(b.alpha * 0.45 * inten).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r, 0, Math.PI * 2);
			ctx.fill();
		}

		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Sunlit Shallows fallback: the caustic nets drawn as additive
	 *  wavy light lines (two octaves of sine curves with drifting
	 *  phase — the CPU stand-in for the shader's wave products), the
	 *  floor gradient with a drifting light column, and particulate
	 *  motes. Mirrors the GPU math constants where they transfer. */
	private renderCaustics(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const ca = this.config.caustics;
		const inten = ca?.intensity ?? 1;
		const scale = ca?.scale ?? 3.2;
		const drift = ca?.drift ?? 0.05;
		const [tr, tg, tb] = hexToRgb(ca?.tint ?? "#b8f3ff");
		const [sr, sg, sb] = hexToRgb(ca?.shallow ?? "#1b6f7d");
		const [dr, dg, db] = hexToRgb(ca?.deep ?? "#07222e");

		this.paintBase(ctx, w, h);

		// floor gradient toward the light — the light column anchor
		// drifts like the shaders' (0.5 + 0.16 sin(0.05·drift·20 t))
		const t = field.t * drift;
		const lx = w * (0.5 + 0.16 * Math.sin(field.t * 0.05 * drift * 20));
		const ly = h * 0.22;
		const lightGrad = ctx.createRadialGradient(lx, ly, 0, lx, ly, unit * 0.9);
		lightGrad.addColorStop(0, `rgba(${sr},${sg},${sb},${(0.5 * inten).toFixed(3)})`);
		lightGrad.addColorStop(1, `rgba(${dr},${dg},${db},${(0.55 * inten).toFixed(3)})`);
		ctx.fillStyle = lightGrad;
		ctx.fillRect(0, 0, w, h);

		// caustic nets — two octaves of wavy lines. Each octave is a
		// family of curves where the wave product crosses zero: sample
		// the net field on a coarse grid and stamp additive glows at the
		// crests (cheap, reads as dappled light).
		ctx.globalCompositeOperation = "lighter";
		const drawNet = (
			freqMul: number,
			speedMul: number,
			pow_: number,
			alpha: number,
			stepPx: number,
		) => {
			for (let y = 0; y < h; y += stepPx) {
				for (let x = 0; x < w; x += stepPx) {
					const qx = (x / unit) * scale * freqMul;
					const qy = (y / unit) * scale * freqMul;
					const w1 = Math.sin(qx * 1.7 + t * 0.9 * speedMul + Math.sin(qy * 1.3 + t * 0.6 * speedMul) * 1.2);
					const w2 = Math.sin(qy * 1.9 - t * 0.7 * speedMul + Math.sin(qx * 1.1 - t * 0.5 * speedMul) * 1.1);
					const net = Math.pow(Math.max(0, Math.min(1, 1 - Math.abs(w1 * w2))), pow_);
					if (net < 0.55) continue;
					const lightF = Math.exp(-Math.hypot(x - lx, y - ly) / (unit * 0.55));
					const a = net * alpha * (0.16 + 0.55 * lightF) * inten;
					if (a < 0.01) continue;
					const g = ctx.createRadialGradient(x, y, 0, x, y, stepPx * 1.4);
					g.addColorStop(0, `rgba(${tr},${tg},${tb},${a.toFixed(3)})`);
					g.addColorStop(1, "rgba(0,0,0,0)");
					ctx.fillStyle = g;
					ctx.fillRect(x - stepPx * 1.4, y - stepPx * 1.4, stepPx * 2.8, stepPx * 2.8);
				}
			}
		};
		drawNet(1, 1, 4, 0.75, Math.max(6, unit * 0.03));
		drawNet(2.3, 1.2, 5, 0.45, Math.max(8, unit * 0.04));

		// the light column glow
		const lg = ctx.createRadialGradient(lx, ly, 0, lx, ly, unit * 0.55);
		lg.addColorStop(0, `rgba(${tr},${tg},${tb},${(0.1 * inten).toFixed(3)})`);
		lg.addColorStop(1, "rgba(0,0,0,0)");
		ctx.fillStyle = lg;
		ctx.beginPath();
		ctx.arc(lx, ly, unit * 0.55, 0, Math.PI * 2);
		ctx.fill();

		// suspended particulate — motes as fine specks, brighter near the light
		for (const b of field.blobs) {
			const r = Math.max(1, unit * b.baseR);
			const [cr, cg, cb] = b.color;
			const lit = 0.4 + 0.6 * Math.exp(-Math.hypot(b.x - lx, b.y - ly) / (unit * 0.55));
			const g = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r * 3);
			g.addColorStop(0, `rgba(255,255,255,${(b.alpha * 0.55 * lit).toFixed(3)})`);
			g.addColorStop(0.3, `rgba(${cr},${cg},${cb},${(b.alpha * 0.4 * lit).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r * 3, 0, Math.PI * 2);
			ctx.fill();
		}

		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Firefly Hollow fallback: sharp warm cores + faint halos — the
	 *  blink already lives in alpha (stepFireflies), so this mirrors
	 *  the GPU firefly scene's profile (never merging like blobs). */
	private renderFireflies(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const inten = this.config.fireflies?.intensity ?? 1;

		this.paintBase(ctx, w, h);
		ctx.globalCompositeOperation = "lighter";

		for (const b of field.blobs) {
			const r = Math.max(1, unit * b.baseR);
			const [cr, cg, cb] = b.color;
			const g = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r * 3);
			g.addColorStop(0, `rgba(255,255,255,${Math.min(1, b.alpha * 1.1 * inten).toFixed(3)})`);
			g.addColorStop(0.25, `rgba(${cr},${cg},${cb},${Math.min(1, b.alpha * inten).toFixed(3)})`);
			g.addColorStop(0.6, `rgba(${cr},${cg},${cb},${(b.alpha * 0.22 * inten).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r * 3, 0, Math.PI * 2);
			ctx.fill();
		}

		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Kaleido Drift fallback: the folded polar space sampled the same
	 *  way as the shaders — petals computed in mirror-folded coords and
	 *  stamped additively on a coarse grid (cheap, reads as the same
	 *  pattern). Mirrors the GPU math constants. */
	private renderKaleido(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const k = this.config.kaleido;
		const inten = k?.intensity ?? 1;
		const sectors = k?.sectors ?? 8;
		const rot = k?.rotate ?? 0.03;
		const drift = k?.drift ?? 1;
		const [ar, ag, ab] = hexToRgb(k?.petalA ?? "#c084fc");
		const [br, bg, bb] = hexToRgb(k?.petalB ?? "#f0abfc");
		const [cr, cg, cb] = hexToRgb(k?.petalC ?? "#67e8f9");

		this.paintBase(ctx, w, h);
		ctx.globalCompositeOperation = "lighter";

		const t = field.t * 0.1 * drift;
		const cx = w / 2;
		const cy = h / 2;
		const pa = { x: 0.32 * Math.cos(t * 0.7) + 0.1, y: 0.32 * Math.sin(t * 0.7) - 0.04 };
		const pb = { x: 0.22 * Math.cos(-t * 0.43 + 2.1), y: 0.22 * Math.sin(-t * 0.43 + 2.1) };
		const pc = { x: 0.42 * Math.cos(t * 0.31 + 4.0), y: 0.42 * Math.sin(t * 0.31 + 4.0) };
		const sector = (Math.PI * 2) / sectors;

		// wide soft stamps on a coarse grid — the wide radius + low alpha
		// makes the grid invisible; the pattern reads as smooth gradients
		const step = Math.max(8, unit * 0.045);
		const stamp = (px: number, py: number, rgb: [number, number, number], a: number) => {
			if (a < 0.012) return;
			const g = ctx.createRadialGradient(px, py, 0, px, py, step * 3.2);
			g.addColorStop(0, `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${Math.min(0.4, a).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = g;
			ctx.fillRect(px - step * 3.2, py - step * 3.2, step * 6.4, step * 6.4);
		};
		for (let y = 0; y < h; y += step) {
			for (let x = 0; x < w; x += step) {
				const dx = x - cx;
				const dy = y - cy;
				const rr = Math.hypot(dx, dy) / unit;
				let ang = Math.atan2(dy, dx) + field.t * rot;
				ang = Math.abs((((ang / sector) % 1) + 1) % 1 * sector - sector * 0.5);
				const uvx = Math.cos(ang) * rr;
				const uvy = Math.sin(ang) * rr;
				const da = (uvx - pa.x) ** 2 + (uvy - pa.y) ** 2;
				const db2 = (uvx - pb.x) ** 2 + (uvy - pb.y) ** 2;
				const dc = (uvx - pc.x) ** 2 + (uvy - pc.y) ** 2;
				const ring = Math.exp(-(((rr - 0.34) / 0.05) ** 2)) * 0.4;
				stamp(x, y, [ar, ag, ab], Math.exp(-da * 26) * 0.9 * inten);
				stamp(x, y, [br, bg, bb], Math.exp(-db2 * 34) * 0.75 * inten);
				stamp(x, y, [cr, cg, cb], Math.exp(-dc * 20) * 0.65 * inten);
				stamp(
					x,
					y,
					[Math.round((ar + cr) / 2), Math.round((ag + cg) / 2), Math.round((ab + cb) / 2)],
					ring * inten,
				);
			}
		}

		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Silk Mesh fallback: the base gradient painted first, then the
	 *  IDW color field stamped source-over on a coarse grid (wide soft
	 *  stamps — matches the shader's source-over blend, NOT additive).
	 *  Distances normalized by the unit axis + reach (the raw pixel-
	 *  space IDW collapses to black — see the shader's comment). */
	private renderMesh(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const me = this.config.mesh;
		const inten = me?.intensity ?? 0.75;
		const reach = (me?.falloff ?? 1) * unit;

		this.paintBase(ctx, w, h);

		const step = Math.max(10, unit * 0.05);
		for (let y = 0; y < h; y += step) {
			for (let x = 0; x < w; x += step) {
				let wsum = 0;
				let tr = 0, tg = 0, tb = 0;
				for (const b of field.blobs) {
					const dx = x - b.x;
					const dy = y - b.y;
					const wgt = b.alpha / ((dx * dx + dy * dy) / (reach * reach) + 1);
					wsum += wgt;
					tr += b.color[0] * wgt;
					tg += b.color[1] * wgt;
					tb += b.color[2] * wgt;
				}
				if (wsum < 0.0001) continue;
				const mr = Math.round(tr / wsum);
				const mg = Math.round(tg / wsum);
				const mb = Math.round(tb / wsum);
				const g = ctx.createRadialGradient(x, y, 0, x, y, step * 2.4);
				g.addColorStop(0, `rgba(${mr},${mg},${mb},${inten.toFixed(3)})`);
				g.addColorStop(1, `rgba(${mr},${mg},${mb},0)`);
				ctx.fillStyle = g;
				ctx.fillRect(x - step * 1.2, y - step * 1.2, step * 2.4, step * 2.4);
			}
		}
		// NOTE: deliberately no "lighter" pass and no additive glow — the
		// mesh scene paints source-over only, like the shaders' mix().
		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Abyssal Glow fallback: depth gradient, god-rays, surface
	 *  shimmer, jellyfish glows, and the breathing plankton motes —
	 *  the same constants as the shaders (field y-down). */
	private renderBiolume(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const unit = Math.min(w, h);
		const bl = this.config.biolume;
		const inten = bl?.intensity ?? 1;
		const [gr, gg, gb] = hexToRgb(bl?.glow ?? "#7dffc4");
		const [dr, dg, db] = hexToRgb(bl?.trunk ?? "#050d09");

		this.paintBase(ctx, w, h);

		// depth gradient — surface teal → abyssal deep
		const depthGrad = ctx.createLinearGradient(0, 0, 0, h);
		depthGrad.addColorStop(0, `rgb(${Math.round(dr + 0.35 * (30 - dr))},${Math.round(dg + 0.35 * (160 - dg))},${Math.round(db + 0.35 * (180 - db))})`);
		depthGrad.addColorStop(1, `rgb(${dr},${dg},${db})`);
		ctx.fillStyle = depthGrad;
		ctx.fillRect(0, 0, w, h);

		ctx.globalCompositeOperation = "lighter";

		// god-rays — slanted beams from the surface
		for (let k = 0; k < 3; k++) {
			const bx = w * (0.22 + 0.28 * k + 0.1 * Math.sin(field.t * 0.05 + k * 2.3));
			const flick = 0.7 + 0.3 * Math.sin(field.t * (0.3 + 0.07 * k) + k * 1.9);
			const beamW = unit * (0.05 + 0.02 * k) * 3;
			const rayGrad = ctx.createLinearGradient(0, 0, 0, h * 0.75);
			rayGrad.addColorStop(0, `rgba(${gr},${gg},${gb},${(0.06 * flick * inten).toFixed(3)})`);
			rayGrad.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = rayGrad;
			// slanted beam: parallelogram from the surface down
			ctx.beginPath();
			const lean = 0.22 * h * 0.75;
			ctx.moveTo(bx - beamW, 0);
			ctx.lineTo(bx + beamW, 0);
			ctx.lineTo(bx + beamW - lean, h * 0.75);
			ctx.lineTo(bx - beamW - lean, h * 0.75);
			ctx.closePath();
			ctx.fill();
		}

		// surface shimmer band
		const shimmerA = 0.12 * inten * (0.5 + 0.5 * Math.sin(field.t * 0.8));
		const shGrad = ctx.createLinearGradient(0, 0, 0, unit * 0.06);
		shGrad.addColorStop(0, `rgba(255,255,255,${shimmerA.toFixed(3)})`);
		shGrad.addColorStop(1, "rgba(255,255,255,0)");
		ctx.fillStyle = shGrad;
		ctx.fillRect(0, 0, w, unit * 0.06);

		// jellyfish glows — three breathing bells
		for (let k = 0; k < 3; k++) {
			const jx = w * (0.24 + 0.26 * k + 0.05 * Math.sin(field.t * 0.04 + k * 2.7));
			const jy = h * (0.3 + 0.22 * k) + unit * 0.03 * Math.sin(field.t * 0.12 + k * 1.4);
			const breathe = 0.5 + 0.5 * Math.sin(field.t * (0.16 + 0.05 * k) + k * 2.1);
			const jr = Math.round(gr + (0.45 * 255 - gr) * ((k * 0.5) % 1));
			const jg2 = Math.round(gg + (0.75 * 255 - gg) * ((k * 0.5) % 1));
			const jb = Math.round(gb + (1.0 * 255 - gb) * ((k * 0.5) % 1));
			const core = ctx.createRadialGradient(jx, jy, 0, jx, jy, unit * 0.085);
			core.addColorStop(0, `rgba(${jr},${jg2},${jb},${(0.55 * breathe * inten).toFixed(3)})`);
			core.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = core;
			ctx.beginPath();
			ctx.arc(jx, jy, unit * 0.085, 0, Math.PI * 2);
			ctx.fill();
			const halo = ctx.createRadialGradient(jx, jy, 0, jx, jy, unit * 0.3);
			halo.addColorStop(0, `rgba(${jr},${jg2},${jb},${(0.1 * breathe * inten).toFixed(3)})`);
			halo.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = halo;
			ctx.beginPath();
			ctx.arc(jx, jy, unit * 0.3, 0, Math.PI * 2);
			ctx.fill();
		}

		// plankton — breathing motes (alpha pre-written by stepBiolume)
		for (const b of field.blobs) {
			const r = Math.max(1, unit * b.baseR);
			const [cr, cg, cb] = b.color;
			const g = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, r * 3);
			g.addColorStop(0, `rgba(255,255,255,${(b.alpha * 0.55 * inten).toFixed(3)})`);
			g.addColorStop(0.3, `rgba(${cr},${cg},${cb},${(b.alpha * inten).toFixed(3)})`);
			g.addColorStop(1, "rgba(0,0,0,0)");
			ctx.fillStyle = g;
			ctx.beginPath();
			ctx.arc(b.x, b.y, r * 3, 0, Math.PI * 2);
			ctx.fill();
		}

		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Rainfall Glass fallback: the reference math ported to JS —
	 *  backdrop + roaming glows, fog, and the hashed column-grid drops
	 *  (hang/fall/hold timing identical to the shaders) drawn as
	 *  gradient-stack lenses: contact shadow, milky body, bright rim,
	 *  highlight. No true refraction (can't re-sample the backdrop),
	 *  but the same read at a glance. */
	private renderRainfall(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;
		const rf = this.config.rainfall;
		const inten = rf?.intensity ?? 1;
		const density = Math.min(0.9, Math.max(0.02, rf?.density ?? 0.2));
		const speed = Math.max(0.05, rf?.speed ?? 1);
		const dropScale = Math.max(0.2, rf?.dropScale ?? 1);
		const S = 9.5, Y_TOP = 4.2, RANGE = 9.6;
		const t = field.t;

		this.paintBase(ctx, w, h);
		ctx.globalCompositeOperation = "lighter";

		// roaming neon glows (the backdrop's light life)
		const asp = w / h;
		const glowAt = (lx: number, ly: number, r1: number, a1: number, r2: number, a2: number) => {
			const px = w / 2 + lx * h;
			const py = h / 2 - ly * h;
			const g1 = ctx.createRadialGradient(px, py, 0, px, py, r1 * h);
			g1.addColorStop(0, `rgba(64, 140, 255, ${a1})`);
			g1.addColorStop(1, "rgba(64, 140, 255, 0)");
			ctx.fillStyle = g1;
			ctx.fillRect(px - r1 * h, py - r1 * h, r1 * h * 2, r1 * h * 2);
			const g2 = ctx.createRadialGradient(px, py, 0, px, py, r2 * h);
			g2.addColorStop(0, `rgba(115, 178, 255, ${a2})`);
			g2.addColorStop(1, "rgba(115, 178, 255, 0)");
			ctx.fillStyle = g2;
			ctx.fillRect(px - r2 * h, py - r2 * h, r2 * h * 2, r2 * h * 2);
		};
		const flick = 0.92 + 0.05 * Math.sin(t * 2.3) + 0.03 * Math.sin(t * 5.1 + 1.7);
		glowAt(0.2 * Math.sin(t * 0.13 + 1.7) * asp, 0.16 * Math.sin(t * 0.09 + 0.6), 0.33, 0.16 * flick * inten, 0.21, 0.1 * flick * inten);
		glowAt(-0.25 * Math.sin(t * 0.07 + 0.4) * asp, -0.22 * Math.sin(t * 0.11 + 2.1), 0.29, 0.06 * inten, 0.2, 0.04 * inten);

		ctx.globalCompositeOperation = "source-over";

		// droplet grid — the shaders' timing, ported
		const unit = h; // reference works in screen-height units
		const cell = unit / S;
		const cols = Math.ceil(w / cell) + 2;
		const col0 = Math.floor(-(cell / 2) / cell) - 1;
		for (let ci = 0; ci < cols; ci++) {
			const cx = col0 + ci;
			for (let k = 0; k < 5; k++) {
				const fk = k;
				const hex = hashish(cx * 1.13 + fk * 7.7 + 3.1);
				if (hex < 1 - density) continue;
				// hash22 -> two uniforms
				const hpIn = cx * 5.1 + fk * 3.7 + 8.3;
				const h1 = hashish(hpIn);
				const h2 = hashish(hpIn * 1.37 + 11.3);
				const x0 = cx + 0.18 + 0.64 * h1;
				const spd = (0.14 + 0.22 * hashish(cx * 2.17 + fk * 1.3 + 5.6)) * speed;
				const off = hashish(cx * 3.71 + fk * 9.9 + 2.4) * RANGE;
				const pr = (((t * spd + off) / RANGE) % 1 + 1) % 1;
				const pForm = 0.16 + 0.10 * hashish(cx * 0.5 + fk * 6.1 + 9.2);
				const q = Math.max(0, (pr - pForm) / (1 - pForm));
				const hH = hashish(cx * 0.9 + fk * 4.2 + 7.7);
				const holdF = 0.16 * (hH >= 0.45 ? 1 : 0) * (0.5 + 0.5 * hashish(cx * 1.7 + fk * 2.6 + 4.9));
				const b1 = 0.30 + 0.35 * hashish(cx * 2.9 + fk * 5.4 + 1.8);
				const wgt = smoothstep(b1, b1 + Math.max(holdF, 0.001) * 1.5, q);
				const f = (q - holdF * wgt) / (1 - holdF);
				const gy = Y_TOP - f * RANGE; // grid y (y-up, height units)
				// the row-band check from the shader: |y - g.y| < 1.6
				// grid y for this pixel row — only draw if the drop's band
				// overlaps the visible canvas at all
				const pyUp = gy * cell; // px from center-ish — convert below
				// convert grid y (units, y-up, centered) to canvas y:
				// suv.y = (pyUpPx - h/2)/h with pyUpPx measured bottom-up
				const pyUpPx = h / 2 + gy * unit;
				const py = h - pyUpPx; // canvas y-down
				if (py < -80 || py > h + 80) continue;
				const env = smoothstep(0, pForm + 0.06, pr) * (1 - smoothstep(0.8, 0.99, pr));
				const big = hashish(cx * 0.61 + fk * 3.3 + 6.8) >= 0.88 ? 1 : 0;
				const rb = (big === 1
					? 0.190 + 0.114 * hashish(cx * 5.9 + fk * 2.8 + 9.4)
					: 0.057 + 0.044 * hashish(cx * 4.7 + fk * 8.1 + 7.2)) * dropScale;
				const r = rb * (0.35 + 0.65 * env) * unit;
				// x in px: suv.x = (px − w/2)/unit → px = w/2 + (x0/S)·unit
				const dropX = w / 2 + (x0 / S) * unit;
				const dropY = py;
				if (dropX < -r || dropX > w + r) continue;
				// contact shadow ring
				ctx.strokeStyle = `rgba(0, 0, 0, ${(0.15 * inten).toFixed(3)})`;
				ctx.lineWidth = Math.max(1, r * 0.3);
				ctx.beginPath();
				ctx.arc(dropX, dropY, r * 1.22, 0, Math.PI * 2);
				ctx.stroke();
				// milky lens body
				const body = ctx.createRadialGradient(dropX, dropY, 0, dropX, dropY, r);
				body.addColorStop(0, `rgba(255,255,255,${(0.05 * inten).toFixed(3)})`);
				body.addColorStop(0.55, `rgba(255,255,255,${(0.07 * inten).toFixed(3)})`);
				body.addColorStop(0.85, `rgba(255,255,255,${(0.18 * inten).toFixed(3)})`);
				body.addColorStop(1, `rgba(255,255,255,0)`);
				ctx.fillStyle = body;
				ctx.beginPath();
				ctx.arc(dropX, dropY, r, 0, Math.PI * 2);
				ctx.fill();
				// hot highlight top-left
				const hl = ctx.createRadialGradient(dropX - r * 0.28, dropY - r * 0.38, 0, dropX - r * 0.28, dropY - r * 0.38, r * 0.3);
				hl.addColorStop(0, `rgba(255,255,255,${(0.9 * inten).toFixed(3)})`);
				hl.addColorStop(1, "rgba(255,255,255,0)");
				ctx.fillStyle = hl;
				ctx.beginPath();
				ctx.arc(dropX - r * 0.28, dropY - r * 0.38, r * 0.3, 0, Math.PI * 2);
				ctx.fill();
			}
		}

		ctx.globalCompositeOperation = "source-over";
		this.paintVignette(ctx, w, h);
	}

	/** Brand hexagons: extruded 3D look + thin links between nearby cells. */
	private renderHexagons(field: AmbientField) {
		const ctx = this.ctx;
		if (!ctx) return;
		const { width: w, height: h } = field;

		// Base: flat near-black with a faint brand-red cast at the edges.
		ctx.globalCompositeOperation = "source-over";
		ctx.fillStyle = this.bg[1];
		ctx.fillRect(0, 0, w, h);

		const hexes = field.blobs;
		const linkDist = (this.config.linkDistance ?? 0.5) * Math.hypot(w, h);
		const [lr, lg, lb] = this.config.linkColor ?? [229, 57, 53];
		const [sr, sg, sb] = this.config.signalColor ?? [30, 136, 229];

		// Connections first (under the hexes): thin links that fade with
		// distance, tinted toward the brand red like the mark.
		ctx.lineWidth = Math.max(0.3, Math.min(w, h) * 0.002);
		for (let i = 0; i < hexes.length; i++) {
			for (let j = i + 1; j < hexes.length; j++) {
				const a = hexes[i];
				const c = hexes[j];
				const d = Math.hypot(c.x - a.x, c.y - a.y);
				if (d >= linkDist) continue;
				const t = 1 - d / linkDist;
				const alpha = 0.05 + t * 0.3;
				ctx.strokeStyle = `rgba(${lr}, ${lg}, ${lb}, ${alpha.toFixed(3)})`;
				ctx.beginPath();
				ctx.moveTo(a.x, a.y);
				ctx.lineTo(c.x, c.y);
				ctx.stroke();
			}
		}

		// data packets flowing along the links (brand blue on red)
		if (this.config.signals) {
			this.drawSignals(ctx, field, hexes, linkDist, `rgba(${sr}, ${sg}, ${sb}, ALPHA)`, "rgba(227, 242, 253, 0.95)");
		}

		// Hexes: darker extruded side face, then the flat top face.
		const depth = (this.config.hexDepth ?? 0.012) * Math.max(w, h);
		for (const b of hexes) {
			const r = field.hexRadius(b);
			const rot = b.rot ?? 0;
			const [cr, cg, cb] = b.color;
			// side face: darker shade, offset down
			ctx.fillStyle = `rgba(${Math.round(cr * 0.62)},${Math.round(cg * 0.55)},${Math.round(cb * 0.6)},${b.alpha.toFixed(3)})`;
			this.traceHexagon(ctx, b.x, b.y + depth, r, rot);
			ctx.fill();
			// top face
			ctx.fillStyle = `rgba(${cr},${cg},${cb},${b.alpha.toFixed(3)})`;
			this.traceHexagon(ctx, b.x, b.y, r, rot);
			ctx.fill();
			// subtle top highlight edge
			ctx.strokeStyle = `rgba(255,255,255,${(b.alpha * 0.18).toFixed(3)})`;
			ctx.lineWidth = Math.max(1, r * 0.04);
			this.traceHexagon(ctx, b.x, b.y, r, rot);
			ctx.stroke();
		}
	}

	private traceHexagon(
		ctx: CanvasRenderingContext2D,
		cx: number,
		cy: number,
		r: number,
		rot: number,
	) {
		ctx.beginPath();
		for (let k = 0; k < 6; k++) {
			const a = rot + (Math.PI / 3) * k;
			const px = cx + r * Math.cos(a);
			const py = cy + r * Math.sin(a);
			if (k === 0) ctx.moveTo(px, py);
			else ctx.lineTo(px, py);
		}
		ctx.closePath();
	}

	destroy() {
		this.ctx = null;
	}
}

