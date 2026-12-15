/**
 * PixiJS travel scenes — a second ambient engine beside the field
 * engine (WebGPU → WebGL2 → Canvas2D), for "flying through" scenes
 * built on PixiJS v8, modeled on the pixijs.com "Nebulon" header
 * (deep-space backdrop + SCREEN-blended cloud sprites flying through
 * a perspective camera + additive glows), slowed to background pace.
 *
 * Loaded lazily (dynamic import in AmbientBackground.svelte) so pixi.js
 * never enters the main bundle for non-pixi themes. The public surface
 * mirrors AmbientEngine (create/resize/start/stop/renderStatic/destroy)
 * so the component treats both engines identically:
 *  - "universe-travel" — the pixijs.com hero, full-blown: a slowly
 *    rotating deep-space backdrop, three star layers flying THROUGH
 *    the camera with perspective scaling, tinted nebula clouds
 *    (SCREEN blend) receding into the field, big additive sun glows
 *    and a gentle camera sway. Everything deliberately slow.
 *  - "alien-clouds" — the same flight mechanic in a dark alien
 *    nebula: dark occluding cloud masses, bioluminescent rim-lit
 *    wisps (SCREEN), a far horizon glow and glowing spore motes.
 *
 * All textures are generated procedurally (offscreen canvas, cached
 * module-level) — no assets, no network. Scenes are seeded (mulberry32)
 * so the reduced-motion static frame is a stable pose. Frame pacing
 * matches the field engine: app.ticker.maxFPS = 30.
 *
 * The engine owns a fresh canvas element per scene (the component keys
 * the canvas remount on `pixi:<scene>`), so a context poisoned by a
 * previous renderer kind can never leak into a PixiJS init.
 */
import {
	Application,
	CanvasSource,
	Container,
	Particle,
	ParticleContainer,
	Rectangle,
	Sprite,
	Texture,
} from "pixi.js";
import type { AmbientThemeConfig, PixiSceneConfig } from "./_themes";

/** The scene a pixi theme renders. */
export type PixiSceneId = "universe-travel" | "alien-clouds";

/** A scene view that lives on the PixiJS stage. */
interface PixiScene {
	readonly view: Container;
	/** Adopt new CSS-pixel dimensions (canvas is BLEED-overscanned). */
	resize(w: number, h: number): void;
	/** Advance the scene. `dt` is seconds × speed; `elapsed` raw seconds. */
	tick(dt: number, elapsed: number): void;
	destroy(): void;
}

// ── small math helpers ────────────────────────────────────────────────

/** Deterministic PRNG (mulberry32) — stable layouts across reloads. */
function rng(seed: number): () => number {
	let a = seed >>> 0;
	return () => {
		a |= 0;
		a = (a + 0x6d2b79f5) | 0;
		let t = Math.imul(a ^ (a >>> 15), 1 | a);
		t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
		return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
	};
}

function smoothstep(edge0: number, edge1: number, x: number): number {
	const t = Math.min(1, Math.max(0, (x - edge0) / (edge1 - edge0 || 1)));
	return t * t * (3 - 2 * t);
}

// ── procedural textures (cached per tab) ──────────────────────────────

const textureCache = new Map<string, Texture>();

function cachedTexture(key: string, build: () => Texture): Texture {
	let t = textureCache.get(key);
	if (!t || t.destroyed) {
		t = build();
		textureCache.set(key, t);
	}
	return t;
}

/** Wrap an offscreen canvas as a PixiJS texture. */
function canvasTexture(canvas: HTMLCanvasElement): Texture {
	return new Texture({ source: new CanvasSource({ resource: canvas }) });
}

/** Soft radial glow — white, eased falloff. Tint per sprite. */
function radialGlowTexture(key: string, size: number, stops: [number, number][]): Texture {
	return cachedTexture(key, () => {
		const canvas = document.createElement("canvas");
		canvas.width = canvas.height = size;
		const ctx = canvas.getContext("2d")!;
		const grad = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
		for (const [at, alpha] of stops) {
			grad.addColorStop(at, `rgba(255, 255, 255, ${alpha})`);
		}
		ctx.fillStyle = grad;
		ctx.fillRect(0, 0, size, size);
		return canvasTexture(canvas);
	});
}

/** Soft dot (tinted per particle) — spore motes. */
function starTexture(): Texture {
	return radialGlowTexture("star", 32, [
		[0, 1],
		[0.22, 0.65],
		[0.5, 0.1],
		[1, 0],
	]);
}

/** Sharp star point — a 2-3px hot core with only a whisper of halo,
 *  so flight stars read as bright points, never blurry blobs. */
function sharpStarTexture(): Texture {
	return radialGlowTexture("sharp-star", 32, [
		[0, 1],
		[0.1, 0.95],
		[0.28, 0.3],
		[0.6, 0.05],
		[1, 0],
	]);
}

/** Big soft glow for suns / horizon light (tinted per sprite). */
function glowTexture(): Texture {
	return radialGlowTexture("glow", 256, [
		[0, 0.9],
		[0.3, 0.5],
		[0.65, 0.12],
		[1, 0],
	]);
}

/** Four-point glint for hero stars (cross spikes + soft core). */
function glintTexture(): Texture {
	return cachedTexture("glint", () => {
		const size = 64;
		const canvas = document.createElement("canvas");
		canvas.width = canvas.height = size;
		const ctx = canvas.getContext("2d")!;
		const c = size / 2;
		const core = ctx.createRadialGradient(c, c, 0, c, c, c);
		core.addColorStop(0, "rgba(255,255,255,1)");
		core.addColorStop(0.2, "rgba(255,255,255,0.55)");
		core.addColorStop(0.5, "rgba(255,255,255,0.12)");
		core.addColorStop(1, "rgba(255,255,255,0)");
		ctx.fillStyle = core;
		ctx.fillRect(0, 0, size, size);
		// Two thin crossing spikes (horizontal + vertical).
		for (const vertical of [false, true]) {
			const grad = vertical
				? ctx.createLinearGradient(0, 0, 0, size)
				: ctx.createLinearGradient(0, 0, size, 0);
			grad.addColorStop(0, "rgba(255,255,255,0)");
			grad.addColorStop(0.5, "rgba(255,255,255,0.8)");
			grad.addColorStop(1, "rgba(255,255,255,0)");
			ctx.fillStyle = grad;
			if (vertical) ctx.fillRect(c - 1, 0, 2, size);
			else ctx.fillRect(0, c - 1, size, 2);
		}
		return canvasTexture(canvas);
	});
}

/**
 * A full-blown nebula cloud: a horizontal cluster of broad base masses,
 * puffy detail blobs and elongated filament wisps along a soft spine,
 * a few carved-out holes for structure. White base — tint via the sprite. `variant` changes the
 * silhouette; the palette lives on the sprites so variants stay
 * reusable.
 *
 * A final destination-in radial envelope forces alpha → 0 well before
 * the canvas edge — without it, any blob whose gradient circle crosses
 * the frame boundary is CLIPPED there, baking a hard straight chord
 * into the texture that the perspective upscale renders as a long
 * hard-edged line across the sky.
 */
function cloudTexture(variant: number): Texture {
	return cachedTexture(`nebula-cloud-${variant}`, () => {
		const size = CLOUD_TEXTURE_SIZE;
		const canvas = document.createElement("canvas");
		canvas.width = canvas.height = size;
		const ctx = canvas.getContext("2d")!;
		const rand = rng(0xc100d + variant * 7919);

		const blob = (x: number, y: number, r: number, alpha: number) => {
			const grad = ctx.createRadialGradient(x, y, 0, x, y, r);
			// Tight body, firm falloff — half the previous blur spread:
			// ~full alpha to mid-radius, then a decisive drop to 0.
			grad.addColorStop(0, `rgba(255, 255, 255, ${alpha})`);
			grad.addColorStop(0.45, `rgba(255, 255, 255, ${alpha * 0.88})`);
			grad.addColorStop(0.72, `rgba(255, 255, 255, ${alpha * 0.4})`);
			grad.addColorStop(0.9, `rgba(255, 255, 255, ${alpha * 0.08})`);
			grad.addColorStop(1, "rgba(255, 255, 255, 0)");
			ctx.fillStyle = grad;
			ctx.beginPath();
			ctx.arc(x, y, r, 0, Math.PI * 2);
			ctx.fill();
		};

		// The spine: a gentle sine band across the middle third.
		const spine = (t: number) => size / 2 + Math.sin(t * Math.PI * 2 + variant) * size * 0.1;

		// 1) Broad base masses.
		for (let i = 0; i < 9; i++) {
			const t = i / 8;
			blob(
				size * 0.12 + t * size * 0.76 + (rand() - 0.5) * size * 0.08,
				spine(t) + (rand() - 0.5) * size * 0.16,
				size * (0.16 + rand() * 0.13),
				0.16 + rand() * 0.1,
			);
		}
		// 2) Puffy detail blobs hugging the spine.
		for (let i = 0; i < 16; i++) {
			const t = rand();
			blob(
				size * 0.08 + t * size * 0.84,
				spine(t) + (rand() - 0.5) * size * 0.2,
				size * (0.05 + rand() * 0.09),
				0.2 + rand() * 0.16,
			);
		}
		// 3) Filaments — elongated soft wisps along the spine's flow
		//    (radial gradients squashed under a rotated transform).
		for (let i = 0; i < 7; i++) {
			const t = rand();
			const x = size * 0.18 + t * size * 0.64;
			const y = spine(t) + (rand() - 0.5) * size * 0.14;
			const len = size * (0.12 + rand() * 0.2);
			ctx.save();
			ctx.translate(x, y);
			ctx.rotate((rand() - 0.5) * 0.9);
			ctx.scale(1, 0.24 + rand() * 0.2);
			const grad = ctx.createRadialGradient(0, 0, 0, 0, 0, len);
			grad.addColorStop(0, `rgba(255, 255, 255, ${0.22 + rand() * 0.14})`);
			grad.addColorStop(0.5, "rgba(255, 255, 255, 0.12)");
			grad.addColorStop(0.8, "rgba(255, 255, 255, 0.03)");
			grad.addColorStop(1, "rgba(255, 255, 255, 0)");
			ctx.fillStyle = grad;
			ctx.beginPath();
			ctx.arc(0, 0, len, 0, Math.PI * 2);
			ctx.fill();
			ctx.restore();
		}
		// 4) Carve a few holes for structure ( wisps of darkness ).
		ctx.globalCompositeOperation = "destination-out";
		for (let i = 0; i < 4; i++) {
			const t = rand();
			const x = size * 0.14 + t * size * 0.72;
			const y = spine(t) + (rand() - 0.5) * size * 0.14;
			const r = size * (0.04 + rand() * 0.07);
			const grad = ctx.createRadialGradient(x, y, 0, x, y, r);
			grad.addColorStop(0, "rgba(0, 0, 0, 0.55)");
			grad.addColorStop(1, "rgba(0, 0, 0, 0)");
			ctx.fillStyle = grad;
			ctx.beginPath();
			ctx.arc(x, y, r, 0, Math.PI * 2);
			ctx.fill();
		}
		ctx.globalCompositeOperation = "source-over";
		// 5) NO baked specks: any texture detail magnifies with the
		//    sprite (up to ~10× near the lens) and reads as a blurry
		//    bokeh blob. All point-light comes from the star layers +
		//    hero glints, whose screen scale is capped in world space.
		// 6) The anti-clip envelope: erase smoothly toward the frame edge
		//    so no blob chord can ever survive as a hard line. Stops ease
		//    out (1 → 0 across the outer ~40%) to avoid a visible ring.
		ctx.globalCompositeOperation = "destination-in";
		const env = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
		env.addColorStop(0, "rgba(0, 0, 0, 1)");
		env.addColorStop(0.6, "rgba(0, 0, 0, 1)");
		env.addColorStop(0.72, "rgba(0, 0, 0, 0.78)");
		env.addColorStop(0.86, "rgba(0, 0, 0, 0.34)");
		env.addColorStop(1, "rgba(0, 0, 0, 0)");
		ctx.fillStyle = env;
		ctx.fillRect(0, 0, size, size);
		ctx.globalCompositeOperation = "source-over";
		return canvasTexture(canvas);
	});
}

/**
 * Deep-space backdrop (opaque), the spaceBG.jpg stand-in: a dark
 * vertical wash with huge soft color blotches and a dust of faint
 * stars baked in. Drawn ~1.5× the viewport so slow rotation never
 * shows an edge. `palette` drives the blotch hues.
 */
function backgroundTexture(key: string, palette: string[], seed: number): Texture {
	return cachedTexture(key, () => {
		const w = 1024;
		const h = 1024;
		const canvas = document.createElement("canvas");
		canvas.width = w;
		canvas.height = h;
		const ctx = canvas.getContext("2d")!;
		const rand = rng(seed);

		// Vertical deep-space wash.
		const base = ctx.createLinearGradient(0, 0, w * 0.3, h);
		base.addColorStop(0, palette[0]);
		base.addColorStop(0.5, palette[1]);
		base.addColorStop(1, palette[2]);
		ctx.fillStyle = base;
		ctx.fillRect(0, 0, w, h);

		// Enormous soft color blotches — the nebula murk.
		for (let i = 0; i < 12; i++) {
			const x = rand() * w;
			const y = rand() * h;
			const r = w * (0.12 + rand() * 0.26);
			const color = palette[3 + Math.floor(rand() * (palette.length - 3))];
			const grad = ctx.createRadialGradient(x, y, 0, x, y, r);
			grad.addColorStop(0, color);
			grad.addColorStop(1, "rgba(0, 0, 0, 0)");
			ctx.globalAlpha = 0.5;
			ctx.fillStyle = grad;
			ctx.beginPath();
			ctx.arc(x, y, r, 0, Math.PI * 2);
			ctx.fill();
		}
		ctx.globalAlpha = 1;

		// Faint baked star dust (the crisp flight stars render above).
		for (let i = 0; i < 240; i++) {
			const x = rand() * w;
			const y = rand() * h;
			const r = 0.4 + rand() * 1.1;
			ctx.globalAlpha = 0.08 + rand() * 0.3;
			ctx.fillStyle = "#cfd8ff";
			ctx.beginPath();
			ctx.arc(x, y, r, 0, Math.PI * 2);
			ctx.fill();
		}
		ctx.globalAlpha = 1;
		return canvasTexture(canvas);
	});
}

// ── perspective camera (the Mini3d stand-in) ──────────────────────────

/** Focal length (px). Screen scale of a point at distance z = F/z. */
const FOCAL = 430;
/** Cloud texture frame size — the sprite divisor must match it or the
 *  world footprint silently inflates with every resolution bump. */
const CLOUD_TEXTURE_SIZE = 896;
/** Scale caps near the camera lens. Without them a sprite's projected
 *  scale grows unboundedly (≈7× at Z_NEAR), rendering as a screen-wide
 *  soft wash — the "too blurry" look. The flight fade hides the cap. */
const MAX_CLOUD_SCALE = 2.4;
const MAX_STAR_SCALE = 1.2;
const MAX_MOTE_SCALE = 1.4;
const MAX_GLINT_SCALE = 2;
/** Clouds/star respawns happen beyond this distance… */
const Z_FAR = 2600;
/** …and vanish once closer than this (they've flown past the camera). */
const Z_NEAR = 60;

/** Project a world point (x, y at distance z) to screen space. */
function projectX(x: number, z: number, cx: number): number {
	return cx + (x * FOCAL) / Math.max(z, Z_NEAR);
}

function projectY(y: number, z: number, cy: number): number {
	return cy + (y * FOCAL) / Math.max(z, Z_NEAR);
}

function projectScale(z: number): number {
	return FOCAL / Math.max(z, Z_NEAR);
}

/** Nebulon's alpha rules: ease in after a far spawn, fade out when
 *  about to pass the camera. */
function flightAlpha(z: number, base: number): number {
	const spawnFade = 1 - smoothstep(Z_FAR * 0.82, Z_FAR, z);
	const nearFade = smoothstep(Z_NEAR, Z_NEAR * 4.5, z);
	return base * spawnFade * nearFade;
}

// ── Scene 1: Universe Travel (the pixijs.com hero, slowed) ────────────

const UNIVERSE_CLOUD_TINTS = [
	0x7c4dff, // electric violet
	0x4f8df7, // sprint blue
	0xe040fb, // magenta
	0x22d3ee, // photon cyan
	0x2a6bff, // cobalt
	0xc06bff, // soft violet
];
const UNIVERSE_STAR_TINTS = [
	0xffffff, // white dwarf
	0xdfe8ff, // blue-white
	0xa7c4ff, // blue giant
	0xffe9c4, // warm giant
	0xcdb9ff, // violet
	0x8affe0, // teal spark
];

/** Star flight layers: far/mid/near — slow perspective travel. Small
 *  scales + the sharp texture keep them POINTS at every depth. */
const STAR_LAYERS = [
	{ count: 90, scale: [0.1, 0.18], alpha: [0.5, 0.9] },
	{ count: 60, scale: [0.16, 0.28], alpha: [0.65, 1] },
	{ count: 34, scale: [0.25, 0.45], alpha: [0.8, 1] },
] as const;

/** Travel speed, world units per second (Nebulon: ~300/s — this is a
 *  background, so roughly a seventh of that). */
const UNIVERSE_TRAVEL_SPEED = 42;

class UniverseTravelScene implements PixiScene {
	readonly view = new Container();
	private w: number;
	private h: number;
	/** The whole flight rig sways as one (Nebulon's mini3d.view). */
	private rig = new Container();
	private bg: Sprite;
	private suns: { sprite: Sprite; base: number; rate: number; phase: number; size: number }[] = [];
	private clouds: {
		sprite: Sprite;
		x: number;
		y: number;
		z: number;
		baseAlpha: number;
		baseSize: number;
		tumble: number;
		rotation: number;
	}[] = [];
	private layers: {
		container: ParticleContainer;
		particles: Particle[];
		spec: (typeof STAR_LAYERS)[number];
		x: number[];
		y: number[];
		z: number[];
		baseAlpha: number[];
		baseScale: number[];
		twinkle: number[];
		phase: number[];
	}[] = [];
	private glints: Sprite[] = [];

	constructor(w: number, h: number) {
		this.w = w;
		this.h = h;
		const rand = rng(0x0dd1a5);
		this.view.addChild(this.rig);

		// Opaque deep-space backdrop, oversized for slow rotation.
		this.bg = new Sprite(
			backgroundTexture("universe-bg", [
				"#04061a",
				"#070b26",
				"#030514",
				"rgba(94, 62, 200, 0.2)", // violet murk
				"rgba(30, 58, 138, 0.14)", // cobalt murk
				"rgba(150, 40, 140, 0.09)", // magenta murk
				"rgba(20, 90, 110, 0.08)", // teal murk
			], 0x5ace500),
		);
		this.bg.anchor.set(0.5);
		this.rig.addChild(this.bg);

		// Nebula clouds flying through the camera (SCREEN, like Nebulon).
		const cloudTex = [0, 1, 2, 3, 4].map((v) => cloudTexture(v));
		for (let i = 0; i < 22; i++) {
			const sprite = new Sprite(cloudTex[i % cloudTex.length]);
			sprite.anchor.set(0.5);
			sprite.blendMode = "screen";
			this.rig.addChild(sprite);
			const z = Z_FAR - ((Z_FAR - Z_NEAR) / 22) * i - rand() * 90;
			this.clouds.push({
				sprite,
				x: (rand() - 0.5) * 2 * 4800,
				y: (rand() - 0.5) * 2 * 3200,
				z,
				baseAlpha: 0.2 + rand() * 0.11,
				baseSize: 1800 + rand() * 2100, // world-unit footprint (the texture's envelope eats ~30%)
				tumble: (rand() - 0.5) * 0.05,
				rotation: rand() * Math.PI * 2,
			});
			if (rand() < 0.5) sprite.scale.x *= -1; // 50% mirrored, like Nebulon
		}

		// Star layers — particles flying THROUGH the camera. Sharp point
		// texture + additive blend: bright points, never blurry blobs.
		const tex = sharpStarTexture();
		for (const spec of STAR_LAYERS) {
			const container = new ParticleContainer({
				texture: tex,
				boundsArea: new Rectangle(0, 0, w, h),
				dynamicProperties: { position: true, color: true },
			});
			container.blendMode = "add";
			this.rig.addChild(container);
			const particles: Particle[] = [];
			const x: number[] = [];
			const y: number[] = [];
			const z: number[] = [];
			const baseAlpha: number[] = [];
			const baseScale: number[] = [];
			const twinkle: number[] = [];
			const phase: number[] = [];
			for (let i = 0; i < spec.count; i++) {
				const p = new Particle({
					texture: tex,
					anchorX: 0.5,
					anchorY: 0.5,
					tint: UNIVERSE_STAR_TINTS[Math.floor(rand() * UNIVERSE_STAR_TINTS.length)],
				});
				container.addParticle(p);
				particles.push(p);
				x.push((rand() - 0.5) * 2 * 2400);
				y.push((rand() - 0.5) * 2 * 1600);
				z.push(Z_NEAR + rand() * (Z_FAR - Z_NEAR));
				baseAlpha.push(spec.alpha[0] + rand() * (spec.alpha[1] - spec.alpha[0]));
				baseScale.push(spec.scale[0] + rand() * (spec.scale[1] - spec.scale[0]));
				twinkle.push(0.4 + rand() * 1.4);
				phase.push(rand() * Math.PI * 2);
			}
			this.layers.push({ container, particles, spec, x, y, z, baseAlpha, baseScale, twinkle, phase });
		}

		// A few hero glints riding the mid layer.
		for (let i = 0; i < 6; i++) {
			const g = new Sprite(glintTexture());
			g.anchor.set(0.5);
			g.tint = UNIVERSE_STAR_TINTS[i % UNIVERSE_STAR_TINTS.length];
			g.blendMode = "add";
			g.alpha = 0;
			this.rig.addChild(g);
			this.glints.push(g);
		}
		this.glintState = this.glints.map(() => ({
			x: (rand() - 0.5) * 2 * 1600,
			y: (rand() - 0.5) * 2 * 1100,
			z: 300 + rand() * (Z_FAR - 400),
			phase: rand() * Math.PI * 2,
			rate: 0.25 + rand() * 0.35,
		}));

		// The sun glows — static on screen (far away), slow breathing.
		const glow = glowTexture();
		const sunSpecs: { fx: number; fy: number; size: number; tint: number; base: number }[] = [
			{ fx: 0.72, fy: 0.36, size: 900, tint: 0xb9a5ff, base: 0.2 },
			{ fx: 0.22, fy: 0.66, size: 640, tint: 0x67d8f5, base: 0.13 },
		];
		for (const s of sunSpecs) {
			const sprite = new Sprite(glow);
			sprite.anchor.set(0.5);
			sprite.tint = s.tint;
			sprite.blendMode = "add";
			sprite.position.set(s.fx * w, s.fy * h);
			sprite.scale.set((s.size / 256) * this.sizeK());
			this.view.addChild(sprite); // screen-space, outside the rig
			this.suns.push({ sprite, base: s.base, rate: 0.06 + this.suns.length * 0.02, phase: rand() * Math.PI * 2, size: s.size });
		}

		this.layout();
		this.tick(0, 0); // pose the initial frame (also the static frame)
	}

	private glintState: { x: number; y: number; z: number; phase: number; rate: number }[] = [];

	private sizeK(): number {
		return Math.max(0.55, Math.min(this.w, this.h) / 760);
	}

	private layout() {
		this.bg.position.set(this.w / 2, this.h / 2);
		const cover = Math.max(this.w, this.h) * 1.5 / 1024;
		this.bg.scale.set(cover);
		for (const s of this.suns) {
			s.sprite.scale.set((s.size / 256) * this.sizeK());
		}
	}

	resize(w: number, h: number) {
		this.w = w;
		this.h = h;
		for (const layer of this.layers) layer.container.boundsArea = new Rectangle(0, 0, w, h);
		this.layout();
	}

	tick(dt: number, elapsed: number) {
		const { w, h } = this;
		const cx = w / 2;
		const cy = h / 2;

		// Slow backdrop rotation (Nebulon: +2e-4 per frame @60fps).
		this.bg.rotation += 0.012 * dt;

		// Camera sway — slowed from Nebulon's 0.08/0.03 rad·s⁻¹.
		this.rig.rotation = 0.05 * Math.cos(0.013 * elapsed);
		this.rig.position.set(0, 22 * Math.sin(0.02 * elapsed) - 6);

		// Nebula clouds: fly toward the camera, grow by perspective,
		// fade near the lens, respawn far away in a fresh pose.
		for (const c of this.clouds) {
			c.z -= UNIVERSE_TRAVEL_SPEED * dt;
			c.rotation += c.tumble * dt;
			if (c.z < Z_NEAR) {
				c.z += Z_FAR - Z_NEAR;
				c.x = (Math.random() - 0.5) * 2 * 4800;
				c.y = (Math.random() - 0.5) * 2 * 3200;
				c.tumble = (Math.random() - 0.5) * 0.05;
				if (Math.random() < 0.5) c.sprite.scale.x *= -1;
			}
			const s = Math.min(projectScale(c.z), MAX_CLOUD_SCALE);
			c.sprite.position.set(projectX(c.x, c.z, cx), projectY(c.y, c.z, cy));
			const flip = c.sprite.scale.x < 0 ? -1 : 1;
			const mag = (c.baseSize / CLOUD_TEXTURE_SIZE) * s;
			c.sprite.scale.set(flip * mag, mag);
			c.sprite.rotation = c.rotation;
			// A cloud covering half the screen at full alpha washes the
			// whole area into a featureless gray (SCREEN stacks toward
			// white) — fade it toward gossamer as its magnification grows.
			c.sprite.alpha = flightAlpha(c.z, c.baseAlpha) * Math.min(1, 1.2 / mag);
		}

		// Stars: same flight, crisp points, twinkling.
		for (const layer of this.layers) {
			const { particles, spec, x, y, z, baseAlpha, baseScale, twinkle, phase } = layer;
			for (let i = 0; i < particles.length; i++) {
				let zz = z[i] - UNIVERSE_TRAVEL_SPEED * (0.8 + 0.4 * spec.scale[0]) * dt;
				if (zz < Z_NEAR) {
					zz += Z_FAR - Z_NEAR;
					x[i] = (Math.random() - 0.5) * 2 * 2400;
					y[i] = (Math.random() - 0.5) * 2 * 1600;
				}
				z[i] = zz;
				const p = particles[i];
				p.x = projectX(x[i], zz, cx);
				p.y = projectY(y[i], zz, cy);
				const s = baseScale[i] * Math.min(projectScale(zz), MAX_STAR_SCALE);
				p.scaleX = s;
				p.scaleY = s;
				p.alpha = flightAlpha(zz, baseAlpha[i]) * (0.72 + 0.28 * Math.sin(elapsed * twinkle[i] + phase[i]));
			}
		}

		// Hero glints: same flight, additive cross-sparkle.
		for (let i = 0; i < this.glints.length; i++) {
			const g = this.glints[i];
			const st = this.glintState[i];
			st.z -= UNIVERSE_TRAVEL_SPEED * 0.9 * dt;
			if (st.z < Z_NEAR) {
				st.z += Z_FAR - Z_NEAR;
				st.x = (Math.random() - 0.5) * 2 * 1600;
				st.y = (Math.random() - 0.5) * 2 * 1100;
			}
			g.position.set(projectX(st.x, st.z, cx), projectY(st.y, st.z, cy));
			const s = 0.5 * Math.min(projectScale(st.z), MAX_GLINT_SCALE) * this.sizeK();
			g.scale.set(s);
			g.alpha = flightAlpha(st.z, 0.85) * (0.55 + 0.45 * Math.sin(elapsed * st.rate + st.phase));
		}

		// Sun glows breathe, very slowly.
		for (const s of this.suns) {
			s.sprite.alpha = s.base * (0.86 + 0.14 * Math.sin(elapsed * s.rate + s.phase));
		}
	}

	destroy() {
		this.view.destroy({ children: true });
	}
}

// ── Scene 2: Dark Alien Cloud Travel ──────────────────────────────────

const ALIEN_DARK_TINTS = [0x0d2b22, 0x123a33, 0x152244, 0x0f2f1f, 0x1d1b3a, 0x0a241d];
const ALIEN_WISP_TINTS = [0x34d399, 0x22d3ee, 0xa78bfa, 0x5eead4, 0x7dffb8];
const ALIEN_MOTE_TINTS = [0x7dffb8, 0x8affe0, 0x67e8f9, 0xb5ffd9];

/** The steady travel vector (normalized): rightward, slightly down. */
const ALIEN_DRIFT = { x: 0.94, y: 0.34 };
/** Alien travel speed, world units per second — even slower. */
const ALIEN_TRAVEL_SPEED = 30;

class AlienCloudsScene implements PixiScene {
	readonly view = new Container();
	private w: number;
	private h: number;
	private rig = new Container();
	private bg: Sprite;
	private horizon: Sprite;
	private clouds: {
		sprite: Sprite;
		x: number;
		y: number;
		z: number;
		baseAlpha: number;
		baseSize: number;
		tumble: number;
		rotation: number;
		additive: boolean;
		baseTint: number;
		breathe: number;
		phase: number;
	}[] = [];
	private motes!: ParticleContainer;
	private moteParticles: Particle[] = [];
	private moteX: number[] = [];
	private moteY: number[] = [];
	private moteZ: number[] = [];
	private moteSpeed: number[] = [];
	private moteWobble: { amp: number; period: number; phase: number }[] = [];
	private moteTwinkle: number[] = [];
	private motePhase: number[] = [];
	private moteAlpha: number[] = [];
	private moteScale: number[] = [];

	constructor(w: number, h: number) {
		this.w = w;
		this.h = h;
		const rand = rng(0x0a11e4);
		this.view.addChild(this.rig);

		// Abyssal backdrop, oversized for slow rotation.
		this.bg = new Sprite(
			backgroundTexture("alien-bg", [
				"#020a07",
				"#03110c",
				"#020705",
				"rgba(16, 70, 54, 0.28)", // deep alien green
				"rgba(20, 60, 80, 0.2)", // abyssal teal
				"rgba(40, 30, 90, 0.12)", // spore violet
				"rgba(30, 110, 70, 0.13)", // bioluminescence
			], 0x4a13e5),
		);
		this.bg.anchor.set(0.5);
		this.rig.addChild(this.bg);

		// The far horizon glow — where the nebula emerges from.
		this.horizon = new Sprite(glowTexture());
		this.horizon.anchor.set(0.5);
		this.horizon.tint = 0x2ea87e;
		this.horizon.blendMode = "add";
		this.horizon.alpha = 0.18;
		this.rig.addChild(this.horizon);

		// The flight: dark occluding masses + luminous rim-lit wisps.
		const cloudTex = [0, 1, 2, 3, 4].map((v) => cloudTexture(v));
		const addCloud = (opts: {
			additive: boolean;
			tints: number[];
			alpha: [number, number];
			size: [number, number];
		}) => {
			const sprite = new Sprite(cloudTex[Math.floor(rand() * cloudTex.length)]);
			sprite.anchor.set(0.5);
			sprite.blendMode = opts.additive ? "screen" : "normal";
			this.rig.addChild(sprite);
			this.clouds.push({
				sprite,
				x: (rand() - 0.5) * 2 * 4800,
				y: (rand() - 0.5) * 2 * 3000,
				z: Z_FAR - rand() * (Z_FAR - Z_NEAR),
				baseAlpha: opts.alpha[0] + rand() * (opts.alpha[1] - opts.alpha[0]),
				baseSize: opts.size[0] + rand() * (opts.size[1] - opts.size[0]),
				tumble: (rand() - 0.5) * 0.04,
				rotation: rand() * Math.PI * 2,
				additive: opts.additive,
				baseTint: opts.tints[Math.floor(rand() * opts.tints.length)],
				breathe: 0.04 + rand() * 0.05,
				phase: rand() * Math.PI * 2,
			});
			if (rand() < 0.5) sprite.scale.x *= -1;
		};

		// 14 dark far/near masses (the occluding nebula body).
		for (let i = 0; i < 14; i++) {
			addCloud({ additive: false, tints: ALIEN_DARK_TINTS, alpha: [0.3, 0.5], size: [2100, 4400] });
		}
		// 10 luminous rim-lit wisps (SCREEN — light caught in the gas).
		for (let i = 0; i < 10; i++) {
			addCloud({ additive: true, tints: ALIEN_WISP_TINTS, alpha: [0.13, 0.22], size: [1250, 2700] });
		}

		// Spore motes — glowing particles flying through with a wobble.
		const tex = starTexture();
		this.motes = new ParticleContainer({
			texture: tex,
			boundsArea: new Rectangle(0, 0, w, h),
			dynamicProperties: { position: true, color: true },
		});
		this.motes.blendMode = "add";
		this.rig.addChild(this.motes);
		for (let i = 0; i < 110; i++) {
			const p = new Particle({
				texture: tex,
				anchorX: 0.5,
				anchorY: 0.5,
				tint: ALIEN_MOTE_TINTS[Math.floor(rand() * ALIEN_MOTE_TINTS.length)],
			});
			this.motes.addParticle(p);
			this.moteParticles.push(p);
			this.moteX.push((rand() - 0.5) * 2 * 2200);
			this.moteY.push((rand() - 0.5) * 2 * 1500);
			this.moteZ.push(Z_NEAR + rand() * (Z_FAR - Z_NEAR));
			this.moteSpeed.push(0.8 + rand() * 0.6); // × travel speed
			this.moteWobble.push({ amp: 30 + rand() * 70, period: 6 + rand() * 8, phase: rand() * Math.PI * 2 });
			this.moteTwinkle.push(0.5 + rand() * 1.2);
			this.motePhase.push(rand() * Math.PI * 2);
			this.moteAlpha.push(0.4 + rand() * 0.5);
			this.moteScale.push(0.16 + rand() * 0.34);
		}

		this.layout();
		this.tick(0, 0); // pose the initial frame (also the static frame)
	}

	private sizeK(): number {
		return Math.max(0.55, Math.min(this.w, this.h) / 760);
	}

	private layout() {
		this.bg.position.set(this.w / 2, this.h / 2);
		const cover = (Math.max(this.w, this.h) * 1.5) / 1024;
		this.bg.scale.set(cover);
		this.horizon.position.set(this.w / 2, this.h * 0.56);
		this.horizon.scale.set((Math.max(this.w, this.h) * 1.6 / 256) * this.sizeK());
	}

	resize(w: number, h: number) {
		this.w = w;
		this.h = h;
		this.motes.boundsArea = new Rectangle(0, 0, w, h);
		this.layout();
	}

	tick(dt: number, elapsed: number) {
		const { w, h } = this;
		const cx = w / 2;
		const cy = h / 2;

		// Slow backdrop drift-rotation + camera sway (calmer than universe).
		this.bg.rotation += 0.006 * dt;
		this.rig.rotation = 0.03 * Math.cos(0.01 * elapsed);
		this.rig.position.set(0, 14 * Math.sin(0.016 * elapsed));

		// Clouds: perspective flight on the shared drift vector.
		for (const c of this.clouds) {
			c.z -= ALIEN_TRAVEL_SPEED * dt;
			c.rotation += c.tumble * dt;
			if (c.z < Z_NEAR) {
				c.z += Z_FAR - Z_NEAR;
				c.x = (Math.random() - 0.5) * 2 * 4800;
				c.y = (Math.random() - 0.5) * 2 * 3000;
				c.tumble = (Math.random() - 0.5) * 0.04;
				if (Math.random() < 0.5) c.sprite.scale.x *= -1;
			}
			const s = Math.min(projectScale(c.z), MAX_CLOUD_SCALE);
			c.sprite.position.set(projectX(c.x, c.z, cx), projectY(c.y, c.z, cy));
			const flip = c.sprite.scale.x < 0 ? -1 : 1;
			const mag = (c.baseSize / CLOUD_TEXTURE_SIZE) * s;
			c.sprite.scale.set(flip * mag, mag);
			c.sprite.rotation = c.rotation;
			// Same magnification fade as the universe scene: huge near
			// clouds turn to gossamer instead of a screen-wide wash.
			const fade =
				flightAlpha(c.z, c.baseAlpha) * Math.min(1, 1.2 / mag);
			c.sprite.alpha = c.additive
				? fade * (1 - c.breathe + c.breathe * Math.sin(elapsed * 0.4 + c.phase))
				: fade;
		}

		// Horizon glow breathes (the far light source).
		this.horizon.alpha = 0.15 + 0.05 * Math.sin(elapsed * 0.1);

		// Spore motes: perspective flight + perpendicular wobble + twinkle.
		for (let i = 0; i < this.moteParticles.length; i++) {
			let zz = this.moteZ[i] - ALIEN_TRAVEL_SPEED * this.moteSpeed[i] * dt;
			if (zz < Z_NEAR) {
				zz += Z_FAR - Z_NEAR;
				this.moteX[i] = (Math.random() - 0.5) * 2 * 2200;
				this.moteY[i] = (Math.random() - 0.5) * 2 * 1500;
			}
			this.moteZ[i] = zz;
			const wobble = this.moteWobble[i];
			const wobblePhase = (elapsed * Math.PI * 2) / wobble.period + wobble.phase;
			const wobX = -ALIEN_DRIFT.y * Math.sin(wobblePhase) * wobble.amp;
			const wobY = ALIEN_DRIFT.x * Math.sin(wobblePhase) * wobble.amp;
			const p = this.moteParticles[i];
			p.x = projectX(this.moteX[i] + wobX, zz, cx);
			p.y = projectY(this.moteY[i] + wobY, zz, cy);
			const s = this.moteScale[i] * Math.min(projectScale(zz), MAX_MOTE_SCALE);
			p.scaleX = s;
			p.scaleY = s;
			p.alpha = flightAlpha(zz, this.moteAlpha[i]) * (0.6 + 0.4 * Math.sin(elapsed * this.moteTwinkle[i] + this.motePhase[i]));
		}
	}

	destroy() {
		this.view.destroy({ children: true });
	}
}

// ── engine ────────────────────────────────────────────────────────────

function buildScene(id: PixiSceneId, stage: Container, w: number, h: number): PixiScene {
	let scene: PixiScene;
	if (id === "universe-travel") scene = new UniverseTravelScene(w, h);
	else if (id === "alien-clouds") scene = new AlienCloudsScene(w, h);
	else throw new Error(`Unknown pixi scene: ${id}`);
	stage.addChild(scene.view);
	return scene;
}

/**
 * The PixiJS ambient engine. `rendererKind` is `pixi:<scene>` and the
 * component keys the canvas element on the same string — every pixi
 * theme gets a fresh canvas, so no context-type can leak between
 * engines. `cssSized` tells the component resize() takes CSS px (the
 * field engine takes buffer px).
 */
export class PixiAmbientEngine {
	readonly cssSized = true;
	private app: Application | null = null;
	private scene: PixiScene | null = null;
	private sceneId: PixiSceneId;
	private speed: number;
	private elapsed = 0;
	private renderTimes: number[] = [];
	private running = false;

	private constructor(app: Application, scene: PixiScene, sceneId: PixiSceneId, speed: number) {
		this.app = app;
		this.scene = scene;
		this.sceneId = sceneId;
		this.speed = speed;
	}

	/** Async like AmbientEngine.create — app.init() builds the renderer. */
	static async create(
		canvas: HTMLCanvasElement,
		config: AmbientThemeConfig,
		cssW: number,
		cssH: number,
	): Promise<PixiAmbientEngine> {
		const pixi = config.pixi;
		if (!pixi) throw new Error("PixiAmbientEngine.create requires config.pixi");
		const app = new Application();
		await app.init({
			canvas,
			width: Math.max(2, Math.round(cssW)),
			height: Math.max(2, Math.round(cssH)),
			backgroundAlpha: 1, // opaque: the scene owns the full backdrop
			background: "#04061a",
			antialias: false, // soft gradient sprites don't benefit
			resolution: Math.min(window.devicePixelRatio || 1, 1.5),
			autoDensity: false, // the component's CSS class owns layout size
			preference: "webgl",
			powerPreference: "low-power",
			autoStart: false, // start()/stop() drive the loop
		});
		app.ticker.maxFPS = config.maxFps ?? 30;
		const speed = Math.max(0, pixi.speed ?? 1);
		const scene = buildScene(pixi.scene, app.stage, app.screen.width, app.screen.height);
		const engine = new PixiAmbientEngine(app, scene, pixi.scene, speed);
		app.ticker.add((t) => {
			const dt = t.deltaMS / 1000;
			engine.elapsed += dt;
			engine.scene?.tick(dt * engine.speed, engine.elapsed);
			engine.renderTimes.push(performance.now());
			while (engine.renderTimes.length > 0 && performance.now() - engine.renderTimes[0] > 1000) {
				engine.renderTimes.shift();
			}
		});
		return engine;
	}

	get rendererKind(): string {
		return `pixi:${this.sceneId}`;
	}

	/** Renders over the last ~1 second — the same pacing probe as the
	 *  field engine (≈maxFps when healthy). */
	get renderFps(): number {
		const now = performance.now();
		while (this.renderTimes.length > 0 && now - this.renderTimes[0] > 1000) this.renderTimes.shift();
		return this.renderTimes.length;
	}

	resize(cssW: number, cssH: number) {
		if (!this.app || !this.scene) return;
		this.app.renderer.resize(Math.max(2, Math.round(cssW)), Math.max(2, Math.round(cssH)));
		this.scene.resize(this.app.screen.width, this.app.screen.height);
	}

	start() {
		if (!this.app || this.running) return;
		this.running = true;
		this.app.start();
	}

	stop() {
		if (!this.app || !this.running) return;
		this.running = false;
		this.app.stop();
	}

	/** One calm composed frame — reduced-motion / paused states. */
	renderStatic() {
		this.app?.render();
	}

	destroy() {
		this.stop();
		this.scene?.destroy();
		this.scene = null;
		this.app?.destroy(
			// Keep the canvas element (the component owns it); drain the
			// global pools so a re-init never sees stale GPU state.
			{ removeView: false, releaseGlobalResources: true },
			{ children: true }, // NOT texture — the cache is shared per tab
		);
		this.app = null;
	}
}
