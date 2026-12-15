/**
 * The CPU-side scene state: the `AmbientField` simulation (blob/hexagon/
 * neural/starfield/flow motion model) and the scene-parameter packing
 * (`sceneParams`) shared by both GPU renderers.
 */
import type { AmbientScene, AmbientThemeConfig } from "./_themes";
import { hexToRgb } from "./_math";
// ── Shared motion model ────────────────────────────────────────────
export const MAX_DT = 0.05; // clamp frame delta (tab-switch jumps)
export const SIZE_AMPLITUDE = 0.06; // volume breathes ±6% — subtle, motion-independent
const BUOYANCY = 0.028; // peak convection speed, fraction of base unit / s

export interface AmbientBlob {
	x: number;
	y: number;
	vx: number;
	vy: number;
	baseR: number;
	heat: number; // rise/sink cycle phase (motion only)
	heatRate: number;
	sizePhase: number; // independent, very slow volume breathing
	sizeRate: number;
	wanderPhase: number;
	wanderSpeed: number;
	color: [number, number, number];
	alpha: number;
	/** Alpha the twinkle modulation returns to (starfield). */
	baseAlpha: number;
	// Hexagon mode only
	rot?: number;
	rotSpeed?: number;
	// Ion mode only — the mote's lane on its streamline (the sine the
	// shader draws the stream band along; see stepIon / ionScene).
	// laneBase is a FRACTION of the buffer height so a window resize
	// re-anchors the lanes (the shader bands recompute from uRes).
	laneBase?: number;
	laneAmp?: number;
	laneFreq?: number;
	lanePhase?: number;
	laneDrift?: number;
	// Duality mode only — the photon↔wave cycle (phase in cycles,
	// per-mote rate jitter)
	dualityPhase?: number;
	dualRate?: number;
}

export class AmbientField {
	readonly blobs: AmbientBlob[] = [];
	/** Accumulated seconds — drives signals, orbiters and shader time. */
	t = 0;
	/** Active synapse firing events (neural mode). */
	fires: { node: number; start: number }[] = [];
	private nextFireAt = 2.5;
	private w = 0;
	private h = 0;

	constructor(
		private config: AmbientThemeConfig,
		w: number,
		h: number,
	) {
		this.resize(w, h);
	}

	get width(): number {
		return this.w;
	}
	get height(): number {
		return this.h;
	}

	resize(w: number, h: number) {
		this.w = Math.max(64, Math.round(w));
		this.h = Math.max(64, Math.round(h));
		if (this.blobs.length === 0) this.seed();
	}

	private seed() {
		const [minB, maxB] = this.config.blobs;
		const count = Math.max(minB, Math.min(maxB, Math.round((this.w * this.h) / 34000)));
		const [rMin, rMax] = this.config.radius;
		const [aMin, aMax] = this.config.alpha;
		for (let i = 0; i < count; i++) {
			const alpha = aMin + Math.random() * (aMax - aMin);
			this.blobs.push({
				x: Math.random() * this.w,
				y: Math.random() * this.h,
				vx: 0,
				vy: 0,
				baseR: rMin + Math.random() * (rMax - rMin),
				heat: Math.random(),
				heatRate: 0.018 + Math.random() * 0.02, // full cycle ≈ 25–55s
				sizePhase: Math.random() * Math.PI * 2,
				sizeRate: 0.1 + Math.random() * 0.1, // breathing period ≈ 31–63s
				wanderPhase: Math.random() * Math.PI * 2,
				wanderSpeed: 0.12 + Math.random() * 0.12,
				color: this.config.colors[i % this.config.colors.length],
				alpha,
				baseAlpha: alpha,
				// Hexagon mode: slow independent spin
				rot: Math.random() * Math.PI * 2,
				rotSpeed: (Math.random() - 0.5) * 0.2, // ±0.1 rad/s
			});
			if (this.shape === "ion") this.seedIonLane(this.blobs[i], i);
			if (this.shape === "duality") {
				// dithered cycle phases so the field never pulses in lockstep
				this.blobs[i].dualityPhase = Math.random();
				this.blobs[i].dualRate = 0.75 + Math.random() * 0.5;
			}
		}
	}

	/** Ion mode: place a mote on one of the three streamlines. The lane
	 *  parameters track the shader's band formula (ION_LANE_BASE et al.)
	 *  with small per-mote jitter so the streams braid instead of marching
	 *  in lockstep; the phase offset keeps each mote hugging its band. */
	private seedIonLane(b: AmbientBlob, i: number) {
		const unit = Math.min(this.w, this.h);
		const io = this.config.ion;
		const lane = i % 3;
		b.laneBase = ION_LANE_BASE[lane] + (Math.random() - 0.5) * 0.04;
		b.laneAmp = unit * (io?.waveAmp ?? 0.05) * (1 + 0.25 * lane) * (0.9 + Math.random() * 0.2);
		b.laneFreq = (io?.waveFreq ?? 0.011) * (1 - 0.1 * lane) * (0.96 + Math.random() * 0.08);
		b.lanePhase = lane * 2.4 + Math.random() * 0.7;
		b.laneDrift = io?.waveDrift ?? 0.3;
	}

	get shape(): AmbientScene {
		return this.config.shape ?? "blob";
	}

	/** Hexagon mode: radius in buffer px (baseR is a fraction of min axis). */
	hexRadius(b: AmbientBlob): number {
		return Math.min(this.w, this.h) * b.baseR;
	}

	private radius(b: AmbientBlob): number {
		return Math.min(this.w, this.h) * b.baseR * (1 + SIZE_AMPLITUDE * Math.sin(b.sizePhase));
	}

	step(dt: number) {
		this.t += dt;
		switch (this.shape) {
			case "hexagon":
				this.stepHexagons(dt);
				break;
			case "neural":
				this.stepHexagons(dt);
				if (this.config.synapse) {
					if (this.t >= this.nextFireAt && this.blobs.length > 0) {
						this.fires.push({ node: Math.floor(Math.random() * this.blobs.length), start: this.t });
						const base = this.config.fireInterval ?? 2.5;
						this.nextFireAt = this.t + base * (0.75 + Math.random() * 0.5);
					}
					this.fires = this.fires.filter((f) => this.t - f.start < 2.5);
				}
				break;
			case "starfield":
				this.stepStars(dt);
				break;
			case "spice":
				this.stepDust(dt);
				break;
			case "warp":
				// The storm's motes wander + twinkle; the vortex is drawn
				// in the shader from these motes.
				this.stepHexagons(dt);
				break;
			case "beacon":
				// Incense dust: the old convection cycle rises and sinks.
				this.stepBlobs(dt);
				break;
			case "flow":
			case "kaleido":
				// Fully time-driven shader scenes — no particle physics.
				break;
			case "ion":
				this.stepIon(dt);
				break;
			case "cherenkov":
				// Pond mist: the starfield drift model (slow parallax
				// wander + twinkle + edge wrap) reads as mist over water.
				this.stepStars(dt);
				break;
			case "duality":
				this.stepDuality(dt);
				break;
			case "dusk":
				// Clouds drift on a steady wind; the sky cycle itself is a
				// pure function of t inside the shaders.
				this.stepDusk(dt);
				break;
			case "caustics":
				// Particulate in the water column — the caustic nets are a
				// pure function of t inside the shaders.
				this.stepCaustics(dt);
				break;
			case "firefly":
				// Fireflies wander and blink; the blink lives in alpha.
				this.stepFireflies(dt);
				break;
			case "biolume":
				// Spores drift and pulse softly; the trunks/mist/fauna
				// pulses are pure functions of t inside the shaders.
				this.stepBiolume(dt);
				break;
			case "rainfall":
				// Fully time-driven shader scene — drops hang/fall/pause
				// on a hashed column grid computed from t. No particle
				// physics.
				break;
			default:
				this.stepBlobs(dt);
		}
	}

	private stepBlobs(dt: number) {
		const unit = Math.min(this.w, this.h);
		for (const b of this.blobs) {
			// Two independent seamless phases: motion and volume.
			b.heat = (b.heat + dt * b.heatRate) % 1;
			b.sizePhase += dt * b.sizeRate;
			// Rise half the cycle, sink the other half — sine is continuous
			// at the wrap, so the flow never flips instantly.
			const buoyancy = -Math.sin(b.heat * Math.PI * 2) * unit * BUOYANCY;
			b.wanderPhase += dt * b.wanderSpeed;
			const wander = Math.sin(b.wanderPhase) * unit * 0.014;
			b.vx += (wander - b.vx) * Math.min(1, dt * 0.9);
			b.vy += (buoyancy - b.vy) * Math.min(1, dt * 0.9);
			b.x += b.vx * dt;
			b.y += b.vy * dt;

			// Soft containment: steer back in instead of bouncing hard.
			const m = this.radius(b) * 0.6;
			if (b.x < m) b.vx += (m - b.x) * dt * 1.6;
			if (b.x > this.w - m) b.vx -= (b.x - (this.w - m)) * dt * 1.6;
			if (b.y < m) b.vy += (m - b.y) * dt * 1.6;
			if (b.y > this.h - m) b.vy -= (b.y - (this.h - m)) * dt * 1.6;
		}

		// Gentle mutual repulsion → blobs ooze around each other.
		for (let i = 0; i < this.blobs.length; i++) {
			for (let j = i + 1; j < this.blobs.length; j++) {
				const a = this.blobs[i];
				const c = this.blobs[j];
				const dx = c.x - a.x;
				const dy = c.y - a.y;
				const dist = Math.hypot(dx, dy) || 0.001;
				const minD = (this.radius(a) + this.radius(c)) * 0.62;
				if (dist < minD) {
					const push = ((minD - dist) / minD) * unit * 0.05 * dt;
					const nx = dx / dist;
					const ny = dy / dist;
					a.vx -= nx * push;
					a.vy -= ny * push;
					c.vx += nx * push;
					c.vy += ny * push;
				}
			}
		}
	}

	/** Hexagon drift: slow wander, soft bounds, gentle spin. No heat. */
	private stepHexagons(dt: number) {
		const unit = Math.min(this.w, this.h);
		for (const b of this.blobs) {
			b.wanderPhase += dt * b.wanderSpeed;
			const targetVx = Math.cos(b.wanderPhase) * unit * 0.016;
			const targetVy = Math.sin(b.wanderPhase * 0.8) * unit * 0.013;
			b.vx += (targetVx - b.vx) * Math.min(1, dt * 0.6);
			b.vy += (targetVy - b.vy) * Math.min(1, dt * 0.6);
			b.x += b.vx * dt;
			b.y += b.vy * dt;
			if (b.rot !== undefined) b.rot += (b.rotSpeed ?? 0) * dt;

			const m = this.hexRadius(b) * 0.8;
			if (b.x < m) b.vx += (m - b.x) * dt * 1.2;
			if (b.x > this.w - m) b.vx -= (b.x - (this.w - m)) * dt * 1.2;
			if (b.y < m) b.vy += (m - b.y) * dt * 1.2;
			if (b.y > this.h - m) b.vy -= (b.y - (this.h - m)) * dt * 1.2;
		}
	}

	/** Starfield drift: slow parallax wander with edge wrap (stars never
	 *  bounce) plus per-star twinkle on the alpha channel. */
	private stepStars(dt: number) {
		const unit = Math.min(this.w, this.h);
		for (const b of this.blobs) this.stepStarOne(b, dt, unit);
	}

	/** One star-drift step (wander + twinkle + wrap) — shared by the
	 *  starfield scene and Cadia's background stars. */
	private stepStarOne(b: AmbientBlob, dt: number, unit: number) {
		b.wanderPhase += dt * b.wanderSpeed;
		const tvx = Math.cos(b.wanderPhase) * unit * 0.008;
		const tvy = Math.sin(b.wanderPhase * 0.7 + 1.3) * unit * 0.006;
		b.vx += (tvx - b.vx) * Math.min(1, dt * 0.4);
		b.vy += (tvy - b.vy) * Math.min(1, dt * 0.4);
		b.x += b.vx * dt;
		b.y += b.vy * dt;
		const m = unit * b.baseR * 6 + 8;
		if (b.x < -m) b.x = this.w + m;
		else if (b.x > this.w + m) b.x = -m;
		if (b.y < -m) b.y = this.h + m;
		else if (b.y > this.h + m) b.y = -m;
		// Twinkle: faster than blob breathing, gentler than flicker.
		b.sizePhase += dt * (b.sizeRate * 5);
		b.alpha = b.baseAlpha * (0.72 + 0.28 * Math.sin(b.sizePhase));
	}

	/** Spice dust: wind-blown drift (constant direction, per-mote
	 *  speed jitter via wanderPhase) with gentle vertical bobbing,
	 *  edge wrap, and a slow twinkle. */
	private stepDust(dt: number) {
		const unit = Math.min(this.w, this.h);
		const wind = (this.config.spice?.wind ?? 0.012) * unit;
		for (const b of this.blobs) {
			// per-mote speed jitter: 0.6–1.4× the base wind
			const gust = wind * (0.6 + 0.8 * (0.5 + 0.5 * Math.sin(b.wanderPhase * 0.35)));
			b.wanderPhase += dt * b.wanderSpeed;
			const tvx = gust + Math.cos(b.wanderPhase) * unit * 0.003;
			const tvy = Math.sin(b.wanderPhase * 0.7 + 1.3) * unit * 0.005;
			b.vx += (tvx - b.vx) * Math.min(1, dt * 0.5);
			b.vy += (tvy - b.vy) * Math.min(1, dt * 0.4);
			b.x += b.vx * dt;
			b.y += b.vy * dt;
			const m = unit * b.baseR * 6 + 8;
			if (b.x < -m) b.x = this.w + m;
			else if (b.x > this.w + m) b.x = -m;
			if (b.y < -m) b.y = this.h + m;
			else if (b.y > this.h + m) b.y = -m;
			// Twinkle — dust catches the light unevenly.
			b.sizePhase += dt * (b.sizeRate * 5);
			b.alpha = b.baseAlpha * (0.72 + 0.28 * Math.sin(b.sizePhase));
		}
	}

	/** Ion Stream drift: every mote streams along its lane's sine
	 *  streamline (y is COMPUTED from x, never integrated — the lane is
	 *  the curve), with per-mote speed jitter so the streams braid. The
	 *  wrap happens off-screen (margin), so the sine-phase jump at the
	 *  edge is never seen. Twinkle: ions flare as they pass. */
	private stepIon(dt: number) {
		const unit = Math.min(this.w, this.h);
		const speed = (this.config.ion?.speed ?? 0.05) * unit;
		for (const b of this.blobs) {
			// per-mote speed jitter: 0.7–1.3× the base stream speed
			const jitter = 0.7 + 0.6 * (0.5 + 0.5 * Math.sin(b.wanderPhase * 0.35));
			b.wanderPhase += dt * b.wanderSpeed;
			b.x += speed * jitter * dt;
			// ride the lane: y follows the streamline's sine at the mote's x
			b.lanePhase = (b.lanePhase ?? 0) + dt * (b.laneDrift ?? 0.3);
			b.y =
				this.h * (b.laneBase ?? 0.5) +
				(b.laneAmp ?? 0) * Math.sin(b.x * (b.laneFreq ?? 0.011) + (b.lanePhase ?? 0));
			// Twinkle — ions flare as they stream.
			b.sizePhase += dt * (b.sizeRate * 5);
			b.alpha = b.baseAlpha * (0.7 + 0.3 * Math.sin(b.sizePhase));
			// Edge wrap with an off-screen margin (the phase jump there is
			// never visible — the canvas overscans the viewport).
			const m = unit * b.baseR * 8 + 16;
			if (b.x > this.w + m) b.x = -m;
			else if (b.x < -m) b.x = this.w + m;
		}
	}

	/** Photon Duality drift: photons cross the dark on slow wander with
	 *  edge wrap; each rides its own duality cycle — the morph writes
	 *  baseR (localized point ↔ spread packet) and alpha (bright ↔ dim)
	 *  so every renderer inherits the wave-particle state from the mote. */
	private stepDuality(dt: number) {
		const unit = Math.min(this.w, this.h);
		const du = this.config.duality;
		const rate = du?.cycleRate ?? 0.055;
		const [rMinF, rMaxF] = this.config.radius;
		for (const b of this.blobs) {
			// slow parallax drift, wrap at the edges
			b.wanderPhase += dt * b.wanderSpeed;
			const tvx = Math.cos(b.wanderPhase) * unit * 0.005;
			const tvy = Math.sin(b.wanderPhase * 0.8 + 1.1) * unit * 0.004;
			b.vx += (tvx - b.vx) * Math.min(1, dt * 0.4);
			b.vy += (tvy - b.vy) * Math.min(1, dt * 0.4);
			b.x += b.vx * dt;
			b.y += b.vy * dt;
			const m = unit * 0.06 + 12;
			if (b.x < -m) b.x = this.w + m;
			else if (b.x > this.w + m) b.x = -m;
			if (b.y < -m) b.y = this.h + m;
			else if (b.y > this.h + m) b.y = -m;

			// the duality cycle: u = 0 collapsed photon, 1 spread wave
			b.dualityPhase = (b.dualityPhase ?? 0) + dt * rate * (b.dualRate ?? 1);
			const u = 0.5 + 0.5 * Math.sin(b.dualityPhase * Math.PI * 2);
			const smooth = u * u * (3 - 2 * u); // smoothstep ease on the morph
			b.baseR = rMinF + (rMaxF - rMinF) * smooth;
			b.alpha = b.baseAlpha * (1 - 0.45 * smooth) * (0.9 + 0.1 * Math.sin(b.sizePhase));
			b.sizePhase += dt * (b.sizeRate * 2);
		}
	}

	/** Dusk clouds: a steady wind drift (config.dusk.cloudDrift) with
	 *  per-puff speed jitter and a slow twinkle — clouds catch the sun
	 *  unevenly. Edge wrap with a wide off-screen margin (clouds are
	 *  several radius wide, so wrap far out to keep the fade unseen). */
	private stepDusk(dt: number) {
		const unit = Math.min(this.w, this.h);
		const wind = (this.config.dusk?.cloudDrift ?? 0.006) * unit;
		for (const b of this.blobs) {
			const jitter = 0.65 + 0.7 * (0.5 + 0.5 * Math.sin(b.wanderPhase * 0.3));
			b.wanderPhase += dt * b.wanderSpeed;
			b.x += wind * jitter * dt;
			b.y += Math.sin(b.wanderPhase * 0.55 + 1.1) * unit * 0.0016 * dt;
			const m = unit * b.baseR * 6 + 24;
			if (b.x > this.w + m) b.x = -m;
			else if (b.x < -m) b.x = this.w + m;
			// uneven sun catch — same twinkle shape as the dust model
			b.sizePhase += dt * (b.sizeRate * 3);
			b.alpha = b.baseAlpha * (0.78 + 0.22 * Math.sin(b.sizePhase));
		}
	}

	/** Caustics particulate: a very slow drift with per-mote jitter
	 *  (suspended sediment), gentle vertical bob, edge wrap and a soft
	 *  twinkle — the water column catching the light unevenly. */
	private stepCaustics(dt: number) {
		const unit = Math.min(this.w, this.h);
		const drift = (this.config.caustics?.drift ?? 0.05) * unit * 0.4;
		for (const b of this.blobs) {
			const jitter = 0.6 + 0.8 * (0.5 + 0.5 * Math.sin(b.wanderPhase * 0.4));
			b.wanderPhase += dt * b.wanderSpeed;
			b.x += drift * jitter * dt;
			b.y += Math.sin(b.wanderPhase * 0.6 + 2.0) * unit * 0.002 * dt;
			const m = unit * b.baseR * 8 + 16;
			if (b.x > this.w + m) b.x = -m;
			else if (b.x < -m) b.x = this.w + m;
			if (b.y > this.h + m) b.y = -m;
			else if (b.y < -m) b.y = this.h + m;
			b.sizePhase += dt * (b.sizeRate * 4);
			b.alpha = b.baseAlpha * (0.75 + 0.25 * Math.sin(b.sizePhase));
		}
	}

	/** Fireflies: slow wander with edge wrap (never bouncing) and the
	 *  signature BLINK — each firefly pulses on its own cycle with a
	 *  sharp on/off flash (sin^8) and a faint always-on ember, written
	 *  straight into alpha so every renderer inherits the state. */
	private stepFireflies(dt: number) {
		const unit = Math.min(this.w, this.h);
		const ff = this.config.fireflies;
		const rate = ff?.blinkRate ?? 0.18;
		const drift = (ff?.drift ?? 0.01) * unit;
		for (const b of this.blobs) {
			b.wanderPhase += dt * b.wanderSpeed;
			const tvx = Math.cos(b.wanderPhase) * drift;
			const tvy = Math.sin(b.wanderPhase * 0.7 + 1.3) * drift * 0.7;
			b.vx += (tvx - b.vx) * Math.min(1, dt * 0.5);
			b.vy += (tvy - b.vy) * Math.min(1, dt * 0.5);
			b.x += b.vx * dt;
			b.y += b.vy * dt;
			const m = unit * b.baseR * 6 + 8;
			if (b.x < -m) b.x = this.w + m;
			else if (b.x > this.w + m) b.x = -m;
			if (b.y < -m) b.y = this.h + m;
			else if (b.y > this.h + m) b.y = -m;
			// blink cycle — per-firefly rate jitter via its wanderSpeed,
			// sharp flash (sin^8) over a faint ember
			b.sizePhase += dt * rate * Math.PI * 2 * (0.6 + b.wanderSpeed * 2);
			const flash = Math.pow(0.5 + 0.5 * Math.sin(b.sizePhase), 8);
			b.alpha = b.baseAlpha * (0.08 + 0.92 * flash);
		}
	}

	/** Bio Grove spores: a slow upward drift (spores float) with
	 *  edge wrap and a SOFT pulse — unlike the firefly's hard blink,
	 *  bioluminescence breathes (a plain sine, no exponent shaping). */
	private stepBiolume(dt: number) {
		const unit = Math.min(this.w, this.h);
		const rate = this.config.biolume?.pulseRate ?? 0.09;
		for (const b of this.blobs) {
			b.wanderPhase += dt * b.wanderSpeed;
			const tvx = Math.cos(b.wanderPhase) * unit * 0.005;
			const tvy = -unit * 0.004 + Math.sin(b.wanderPhase * 0.6) * unit * 0.003;
			b.vx += (tvx - b.vx) * Math.min(1, dt * 0.4);
			b.vy += (tvy - b.vy) * Math.min(1, dt * 0.4);
			b.x += b.vx * dt;
			b.y += b.vy * dt;
			const m = unit * b.baseR * 6 + 8;
			if (b.x < -m) b.x = this.w + m;
			else if (b.x > this.w + m) b.x = -m;
			if (b.y < -m) b.y = this.h + m;
			else if (b.y > this.h + m) b.y = -m;
			// soft breath — per-spore rate jitter via wanderSpeed
			b.sizePhase += dt * rate * Math.PI * 2 * (0.6 + b.wanderSpeed * 2);
			b.alpha = b.baseAlpha * (0.55 + 0.45 * Math.sin(b.sizePhase));
		}
	}

	/** Spread blobs on a loose grid for a composed still frame. */
	layoutStatic() {
		// Ion motes are seeded ON their streamlines — re-gridding them
		// would scatter the streams. The seeded random spread already
		// composes a balanced still frame.
		if (this.shape === "ion") return;
		if (this.blobs.length === 0) return;
		const cols = Math.ceil(Math.sqrt(this.blobs.length));
		const rows = Math.ceil(this.blobs.length / cols);
		this.blobs.forEach((b, i) => {
			b.x = ((i % cols) + 0.5) * (this.w / cols) + (Math.random() - 0.5) * this.w * 0.06;
			b.y = (Math.floor(i / cols) + 0.5) * (this.h / rows);
		});
	}
}

// ── Scene parameter packing (shared by both GPU renderers) ─────────
export const SCENE_BLOB = 0;
export const SCENE_STARFIELD = 1;
export const SCENE_FLOW = 2;
export const SCENE_SPICE = 3;
export const SCENE_WARP = 5;
export const SCENE_BEACON = 6;
export const SCENE_ION = 12;
export const SCENE_CHERENKOV = 13;
export const SCENE_DUALITY = 14;
export const SCENE_DUSK = 15;
export const SCENE_CAUSTICS = 16;
export const SCENE_FIREFLY = 17;
export const SCENE_KALEIDO = 18;
export const SCENE_MESH = 19;
export const SCENE_RAIN = 20;
export const SCENE_BIOLUME = 21;

/** Ion Stream lane geometry — shared by the CPU motion model (stepIon),
 *  the scene-parameter packer and (as literals) both GPU shaders and the
 *  Canvas2D fallback. KEEP IN SYNC: the shaders hardcode these numbers.
 *  Lane baselines are fractions of the buffer height (y down); the wave
 *  amplitude/frequency multipliers per lane mirror the shader's
 *  (1 + 0.25·k) / (1 − 0.10·k) tuning. */
export const ION_LANE_BASE = [0.28, 0.5, 0.72];
export const ION_GLOW_FRAC = 0.034; // stream glow width, fraction of unit
export const ION_CORE_FRAC = 0.0075; // stream core width, fraction of unit

export interface SceneParams {
	scene: number;
	a: [number, number, number, number];
	b: [number, number, number, number];
	c: [number, number, number, number];
	d: [number, number, number, number];
	e: [number, number, number, number];
	f: [number, number, number, number];
}

/** The squared brand S the flow scene traces — the SprintFlow mark's
 *  path (top bar ←, left stem ↓, middle bar →, right stem ↓, bottom
 *  bar ←), in field coords (y down). Compact: 40% of the viewport
 *  sweep (60% smaller than the original full-width version), centered,
 *  rotated by `angle` — the theme's fixed slant plus the slow
 *  continuous spin. */
const FLOW_SLANT = (10 * Math.PI) / 180;

export function flowPathPoints(
	w: number,
	h: number,
	angle: number = FLOW_SLANT,
): [number, number][] {
	const cx = w * 0.5;
	const cy = h * 0.5;
	const spanX = w * 0.208; // 40% of the original 0.52w
	const spanY = h * 0.24; // 40% of the original 0.60h
	const x0 = cx - spanX / 2;
	const x1 = cx + spanX / 2;
	const y0 = cy - spanY / 2;
	const y1 = cy;
	const y2 = cy + spanY / 2;
	const cos = Math.cos(angle);
	const sin = Math.sin(angle);
	const lean = (px: number, py: number): [number, number] => {
		const dx = px - cx;
		const dy = py - cy;
		return [cx + dx * cos - dy * sin, cy + dx * sin + dy * cos];
	};
	return [
		lean(x1, y0),
		lean(x0, y0),
		lean(x0, y1),
		lean(x1, y1),
		lean(x1, y2),
		lean(x0, y2),
	];
}

export function sceneParams(
	config: AmbientThemeConfig,
	w: number,
	h: number,
	t = 0,
): SceneParams {
	const unit = Math.min(w, h);
	const zero: [number, number, number, number] = [0, 0, 0, 0];
	const shape = config.shape ?? "blob";
	if (shape === "starfield" && config.blackhole) {
		const bh = config.blackhole;
		return {
			scene: SCENE_STARFIELD,
			// horizon px, disk px, swirl, intensity
			a: [
				bh.radius * unit,
				(bh.disk ?? bh.radius * 4) * unit,
				bh.swirl ?? 0.5,
				bh.intensity ?? 1,
			],
			b: zero,
			c: zero,
			d: [...hexToRgb(bh.inner), 0],
			e: [...hexToRgb(bh.outer), 0],
			f: zero,
		};
	}
	if (shape === "flow" && config.flow) {
		const f = config.flow;
		// fixed slant + slow continuous spin (config.flow.rotate rad/s)
		const pts = flowPathPoints(w, h, FLOW_SLANT + t * (f.rotate ?? 0));
		return {
			scene: SCENE_FLOW,
			// speed, core px, trench px, glow px
			a: [
				f.speed ?? 0.09,
				(f.core ?? 0.02) * unit,
				(f.trench ?? 0.055) * unit,
				(f.glow ?? 0.08) * unit,
			],
			b: [pts[0][0], pts[0][1], pts[1][0], pts[1][1]],
			c: [pts[2][0], pts[2][1], pts[3][0], pts[3][1]],
			d: [pts[4][0], pts[4][1], pts[5][0], pts[5][1]],
			e: [...hexToRgb(f.colorA), 0],
			f: [...hexToRgb(f.colorB), 0],
		};
	}
	if (shape === "spice" && config.spice) {
		const s = config.spice;
		return {
			scene: SCENE_SPICE,
			// horizon px, intensity, (unused), (unused)
			a: [(s.radius ?? 0.09) * unit, s.intensity ?? 1, 0, 0],
			b: zero,
			c: zero,
			d: [...hexToRgb(s.ring ?? "#ffb347"), 0],
			e: [...hexToRgb(s.corona ?? "#ff7a1a"), 0],
			f: zero,
		};
	}
	if (shape === "warp" && config.warp) {
		const w = config.warp;
		return {
			scene: SCENE_WARP,
			// swirl phase/s, storm falloff px, intensity, (unused)
			a: [w.swirl ?? 0.35, (w.scale ?? 0.55) * unit, w.intensity ?? 1, 0],
			b: zero,
			c: zero,
			d: [...hexToRgb(w.core ?? "#ff3ec8"), 0],
			e: [...hexToRgb(w.outer ?? "#5b2df5"), 0],
			f: zero,
		};
	}
	if (shape === "beacon" && config.beacon) {
		const b = config.beacon;
		return {
			scene: SCENE_BEACON,
			// column half-width px, ripple speed, intensity, (unused)
			a: [(b.width ?? 0.09) * unit, b.ripple ?? 0.045, b.intensity ?? 1, 0],
			b: zero,
			c: zero,
			d: [...hexToRgb(b.beam ?? "#ffd77a"), 0],
			e: [...hexToRgb(b.halo ?? "#c98f2e"), 0],
			f: zero,
		};
	}
	if (shape === "ion" && config.ion) {
		const io = config.ion;
		return {
			scene: SCENE_ION,
			// wave amplitude px, wave frequency rad/px, wave drift rad/s,
			// intensity
			a: [
				(io.waveAmp ?? 0.05) * unit,
				io.waveFreq ?? 0.011,
				io.waveDrift ?? 0.3,
				io.intensity ?? 1,
			],
			// pulse speed (screen widths/s), glow px, core px, pulses per
			// stream — the lane baselines (ION_LANE_BASE) and the per-lane
			// amp/freq tuning are hardcoded in the shaders, keep in sync
			b: [io.pulseSpeed ?? 0.12, ION_GLOW_FRAC * unit, ION_CORE_FRAC * unit, 3],
			c: zero,
			d: [...hexToRgb(io.colorA ?? "#22d3ee"), 0],
			e: [...hexToRgb(io.colorB ?? "#818cf8"), 0],
			f: [...hexToRgb(io.colorC ?? "#c084fc"), 0],
		};
	}
	if (shape === "cherenkov" && config.cherenkov) {
		const ch = config.cherenkov;
		return {
			scene: SCENE_CHERENKOV,
			// pool radius px, ripple speed, ring width px, intensity
			a: [
				(ch.pool ?? 0.16) * unit,
				ch.speed ?? 0.045,
				unit * 0.01,
				ch.intensity ?? 1,
			],
			// max ripple radius px, sheen amount, wave warp px, crest amount
			b: [unit * 0.62, 0.06, unit * 0.01, 0.1],
			// emitter 1 (the fixed drop) as buffer fractions
			c: [0.24, 0.3, 0, 0],
			d: [...hexToRgb(ch.colorCore ?? "#bfe3ff"), 0],
			e: [...hexToRgb(ch.colorRing ?? "#0090ff"), 0],
			f: zero,
		};
	}
	if (shape === "duality" && config.duality) {
		const du = config.duality;
		const [rMinF, rMaxF] = config.radius;
		return {
			scene: SCENE_DUALITY,
			// collapsed radius px, spread radius px, fringe frequency
			// rad/px (wavelength ≈ unit · 0.022), (unused)
			a: [rMinF * unit, rMaxF * unit, 6.2831853 / (unit * 0.022), 0],
			// crest travel rad/s, fringe strength, (unused), (unused)
			b: [du.rippleSpeed ?? 1.1, du.fringe ?? 0.7, 0, 0],
			c: zero,
			d: zero,
			e: zero,
			f: zero,
		};
	}
	if (shape === "dusk" && config.dusk) {
		const du = config.dusk;
		// cycle phase/s, intensity, cloud wind (fraction of unit), unused
		// (the shaders derive everything else from uTime · phase)
		return {
			scene: SCENE_DUSK,
			a: [du.cycleRate ?? 0.004, du.intensity ?? 1, du.cloudDrift ?? 0.006, 0],
			// day-cycle anchor time (t0 = 0 ⇒ dawn), star density, star
			// size, sun/moon arc radius as a fraction of min axis
			b: [0, 0.5, 0.0016, 0.62],
			// duskHorizon — the fourth sky color; nightZenith is derived
			// in-shader as ~1.9× darker so the palette rides one less slot
			c: [...hexToRgb(du.duskHorizon), 0],
			// dayZenith, dayHorizon
			d: [...hexToRgb(du.dayZenith), 0],
			e: [...hexToRgb(du.dayHorizon), 0],
			// duskZenith
			f: [...hexToRgb(du.duskZenith), 0],
		};
	}
	if (shape === "caustics" && config.caustics) {
		const ca = config.caustics;
		return {
			scene: SCENE_CAUSTICS,
			// intensity, caustic scale (wave periods across min axis),
			// surface drift, (unused)
			a: [ca.intensity ?? 1, ca.scale ?? 3.2, ca.drift ?? 0.05, 0],
			b: zero,
			// light column anchor — drifts with time in-shader; c unused
			// until a second emitter is wanted
			c: zero,
			// caustic tint, shallow floor, deep floor
			d: [...hexToRgb(ca.tint ?? "#b8f3ff"), 0],
			e: [...hexToRgb(ca.shallow ?? "#1b6f7d"), 0],
			f: [...hexToRgb(ca.deep ?? "#07222e"), 0],
		};
	}
	if (shape === "firefly" && config.fireflies) {
		const ff = config.fireflies;
		return {
			scene: SCENE_FIREFLY,
			// intensity, blink rate (CPU-side), drift (CPU-side), unused
			a: [ff.intensity ?? 1, ff.blinkRate ?? 0.18, ff.drift ?? 0.01, 0],
			b: zero,
			c: zero,
			// glow tint
			d: [...hexToRgb(ff.glow ?? "#d8ff9e"), 0],
			e: zero,
			f: zero,
		};
	}
	if (shape === "kaleido" && config.kaleido) {
		const k = config.kaleido;
		return {
			scene: SCENE_KALEIDO,
			// intensity, sectors, rotation rad/s, drift multiplier
			a: [k.intensity ?? 1, k.sectors ?? 8, k.rotate ?? 0.03, k.drift ?? 1],
			b: zero,
			c: zero,
			// petalA, petalB, petalC
			d: [...hexToRgb(k.petalA), 0],
			e: [...hexToRgb(k.petalB), 0],
			f: [...hexToRgb(k.petalC), 0],
		};
	}
	if (shape === "mesh" && config.mesh) {
		const me = config.mesh;
		return {
			scene: SCENE_MESH,
			// blend strength, IDW falloff epsilon, (unused), (unused)
			a: [me.intensity ?? 0.75, me.falloff ?? 1, 0, 0],
			b: zero,
			c: zero,
			d: zero,
			e: zero,
			f: zero,
		};
	}
	if (shape === "biolume" && config.biolume) {
		const bl = config.biolume;
		return {
			scene: SCENE_BIOLUME,
			// intensity, pulse rate (CPU-side), mist depth fraction,
			// (unused)
			a: [bl.intensity ?? 1, bl.pulseRate ?? 0.09, bl.mist ?? 0.3, 0],
			// fauna pulse positions live in-shader (hashed lanes) — no
			// per-theme packing needed
			b: zero,
			c: zero,
			// spore glow tint, trunk tint
			d: [...hexToRgb(bl.glow ?? "#7dffc4"), 0],
			e: [...hexToRgb(bl.trunk ?? "#050d09"), 0],
			f: zero,
		};
	}
	if (shape === "rainfall" && config.rainfall) {
		const rf = config.rainfall;
		return {
			scene: SCENE_RAIN,
			// intensity, slot occupancy (density), speed multiplier,
			// drop radius multiplier — the grid constants (S/Y_TOP/
			// RANGE) are hardcoded in the shaders
			a: [rf.intensity ?? 1, rf.density ?? 0.2, rf.speed ?? 1, rf.dropScale ?? 1],
			b: zero,
			c: zero,
			d: zero,
			e: zero,
			f: zero,
		};
	}
	return { scene: SCENE_BLOB, a: zero, b: zero, c: zero, d: zero, e: zero, f: zero };
}
