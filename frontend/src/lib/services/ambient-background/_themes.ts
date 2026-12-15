/**
 * Ambient theme vocabulary + registry: the renderer kinds, the scene
 * modes, the per-theme `AmbientThemeConfig` and the `AMBIENT_THEMES`
 * registry the component gates engine mounting on.
 */
export type AmbientRendererKind = "webgpu" | "webgl2" | "canvas2d" | "pixi";
/** User-forced renderer backend for the ambient background: "auto"
 *  keeps the layered WebGPU → WebGL2 → Canvas2D probe; the others pin
 *  one backend (with a graceful step-down when the browser can't). */
export type AmbientRendererSetting = "auto" | "webgpu" | "webgl2" | "canvas2d";

/** PixiJS travel scenes (the second engine): which scene to build and
 *  a global motion multiplier (1 = the designed, deliberately slow
 *  pace — these are backgrounds, not warp drives). */
export interface PixiSceneConfig {
	scene: "universe-travel" | "alien-clouds";
	speed?: number;
}

export type AmbientScene =
	| "blob"
	| "hexagon"
	| "neural"
	| "starfield"
	| "flow"
	| "spice"
	| "warp"
	| "beacon"
	| "ion"
	| "cherenkov"
	| "duality"
	| "dusk"
	| "caustics"
	| "firefly"
	| "kaleido"
	| "mesh"
	| "biolume"
	| "rainfall";

export interface AmbientThemeConfig {
	/** Blob/star count range (picks by buffer area). */
	blobs: [number, number];
	/** Radius range as a fraction of the smaller buffer axis. */
	radius: [number, number];
	/** Neon palette, 0–255 rgb. */
	colors: [number, number, number][];
	/** Per-blob alpha range. */
	alpha: [number, number];
	/** Base vertical gradient behind the scene. */
	background: { top: string; mid: string; bottom: string };
	/** Corner vignette strength (0–1). */
	vignette: number;
	/** CSS blur clamp range (px) on the canvas element. */
	blurPx: [number, number];
	/** CSS saturate multiplier on the canvas element. */
	saturate: number;
	/** Field/glow sharpness for the GPU renderers (higher = softer). */
	softness?: number;
	/** Scene mode: soft metaball blobs (default), floating linked
	 *  hexagons, neural nodes, a starfield around a central black hole,
	 *  or neon liquid in an S trench. */
	shape?: AmbientScene;
	/** Force a renderer (default: WebGPU → WebGL2 → Canvas2D). */
	renderer?: "canvas2d";
	/** Hexagon mode: link distance as a fraction of the buffer diagonal. */
	linkDistance?: number;
	/** Hexagon mode: extrusion depth of the darker side face (buffer px). */
	hexDepth?: number;
	/** Hexagon mode: link tint rgb 0-255 (default 229,57,53 — the
	 *  Obsidian brand red). */
	linkColor?: [number, number, number];
	/** Hexagon mode: data-packet tint rgb 0-255 (default 30,136,229 —
	 *  the Obsidian brand blue). */
	signalColor?: [number, number, number];
	/** Animate data packets traveling along the links (hexagon/neural). */
	signals?: boolean;
	/** Neural mode: synapse firing — every fireInterval a node blooms and
	 *  pulses travel down its links, briefly flashing the neighbors.
	 *  Replaces continuous signals for a calm, organic network. */
	synapse?: boolean;
	/** Seconds between synapse firing events (default 2.5). */
	fireInterval?: number;
	/** Pulse speed in link-lengths per second (default 0.5). */
	fireSpeed?: number;
	/** Signal speed in link-lengths per second. */
	signalSpeed?: number;
	/** Neural mode: orbiting satellite dots per node (the logo's orbital
	 *  dot). 0 disables. */
	orbiters?: number;
	/** Buffer scale override for crisp shape modes (default 0.22 — blobs
	 *  want heavy blur; geometry scenes need resolution). */
	renderScale?: number;
	/** Frame-rate cap for the animation loop (default 30). The single
	 *  biggest GPU saver: the compositor blur of the full-viewport
	 *  canvas layer re-runs per rendered frame, and ambient scenes gain
	 *  nothing above ~30 fps. */
	maxFps?: number;
	/** Starfield scene: the central abstract black hole. */
	blackhole?: {
		/** Event-horizon radius, fraction of the smaller buffer axis. */
		radius: number;
		/** Accretion-disk outer radius, fraction of the smaller axis
		 *  (default radius × 4). */
		disk?: number;
		/** Spiral-arm drift speed (phase per second, default 0.5). */
		swirl?: number;
		/** Disk brightness multiplier (default 1). */
		intensity?: number;
		/** Inner disk color (hot, near the horizon), hex. */
		inner: string;
		/** Outer disk color, hex. */
		outer: string;
	};
	/** Flow scene: neon liquid in the S trench. */
	flow?: {
		/** Pulse travel speed in path lengths per second (default 0.09). */
		speed?: number;
		/** Liquid core width, fraction of the smaller axis (default 0.02). */
		core?: number;
		/** Trench half-width, fraction of the smaller axis (default 0.055). */
		trench?: number;
		/** Outer glow width, fraction of the smaller axis (default 0.08). */
		glow?: number;
		/** Slow continuous rotation of the whole S around the buffer
		 *  center, radians per second (default 0 — fixed slant only). */
		rotate?: number;
		/** Head hue (S start, top right). */
		colorA: string;
		/** Tail hue (S end, bottom left). */
		colorB: string;
	};
	/** Spice scene: the eclipse + wind-blown spice dust. */
	spice?: {
		/** Eclipse (dark disc) radius, fraction of the smaller buffer
		 *  axis (default 0.09). */
		radius?: number;
		/** Ring/corona brightness multiplier (default 1). */
		intensity?: number;
		/** Photon-ring color — the hot inner edge, hex (default
		 *  "#ffb347"). */
		ring?: string;
		/** Outer corona color, hex (default "#ff7a1a"). */
		corona?: string;
		/** Wind speed for the spice dust, fraction of the smaller axis
		 *  per second (default 0.012 — one axis length in ~83s). */
		wind?: number;
	};
	/** Warp scene (Void Tempest): a full-screen turbulent vortex storm
	 *  around the Eye — spiral filaments, a dark maw, and drifting
	 *  warp entities. */
	warp?: {
		/** Vortex swirl speed, phase per second (default 0.35). */
		swirl?: number;
		/** Storm falloff size, fraction of the smaller axis
		 *  (default 0.55). */
		scale?: number;
		/** Brightness multiplier (default 1). */
		intensity?: number;
		/** Hot core color (the Eye's rim), hex (default
		 *  "#ff3ec8"). */
		core?: string;
		/** Outer storm color, hex (default "#5b2df5"). */
		outer?: string;
	};
	/** Beacon scene (Astral Beacon): the lighthouse of the void — a colossal
	 *  column of golden light rising from the base with expanding
	 *  psychic ripples and drifting incense dust. */
	beacon?: {
		/** Column half-width, fraction of the smaller axis
		 *  (default 0.09). */
		width?: number;
		/** Ripple expansion speed, screen fractions per second
		 *  (default 0.045). */
		ripple?: number;
		/** Brightness multiplier (default 1). */
		intensity?: number;
		/** Beam color, hex (default "#ffd77a"). */
		beam?: string;
		/** Halo color, hex (default "#c98f2e"). */
		halo?: string;
	};
	/** Ion scene (Ion Stream): rivers of ionized plasma — three
	 *  undulating streams (cyan → indigo → violet) with traveling ion
	 *  packets, ion motes streaming along the field lines and faint
	 *  ionization sparks. Lanes sit at 28% / 50% / 72% of the height. */
	ion?: {
		/** Mote drift speed, fraction of the smaller buffer axis per
		 *  second (default 0.05). */
		speed?: number;
		/** Brightness multiplier (default 1). */
		intensity?: number;
		/** Streamline wave amplitude, fraction of the smaller axis
		 *  (default 0.05). */
		waveAmp?: number;
		/** Streamline wave frequency, radians per buffer px (default
		 *  0.011 — roughly 1.5 waves across the buffer). */
		waveFreq?: number;
		/** Streamline phase drift, radians per second (default 0.3). */
		waveDrift?: number;
		/** Ion-packet travel speed, screen widths per second
		 *  (default 0.12). */
		pulseSpeed?: number;
		/** Top stream color, hex (default "#22d3ee" ion cyan). */
		colorA?: string;
		/** Middle stream color, hex (default "#818cf8" indigo). */
		colorB?: string;
		/** Bottom stream color, hex (default "#c084fc" violet). */
		colorC?: string;
	};
	/** Cherenkov scene (Cherenkov Pond): the reactor cooling pool at
	 *  night — an electric-blue Cherenkov glow pool under concentric
	 *  ripples that widen and fade as they spread, a warped watery
	 *  surface carrying crossing wave trains (refractive shimmer +
	 *  crest highlights), a drifting drop point, surface sheen and
	 *  faint mist motes over deep water. */
	cherenkov?: {
		/** Ripple expansion speed, pool-lifecycles per second
		 *  (default 0.045 — one ring crosses the pond in ~22s). */
		speed?: number;
		/** Brightness multiplier (default 1). */
		intensity?: number;
		/** Glow-pool radius, fraction of the smaller buffer axis
		 *  (default 0.16). */
		pool?: number;
		/** Hot core color (pool center), hex (default "#bfe3ff"). */
		colorCore?: string;
		/** Ripple + pool color, hex (default "#0090ff" Cherenkov blue). */
		colorRing?: string;
	};
	/** Duality scene (Photon Duality): wave-particle duality — every
	 *  photon cycles between a localized bright point and a spread
	 *  standing-wave packet (yellow and blue photons over a dark
	 *  field). The CPU motion model drives the morph (radius + alpha);
	 *  the renderers draw core + fringes from the mote's spread. */
	duality?: {
		/** Duality cycle rate, cycles per second (default 0.055 — one
		 *  photon↔wave cycle in ~18s, jittered per mote). */
		cycleRate?: number;
		/** Wave-crest travel inside the packet, radians per second
		 *  (default 1.1). */
		rippleSpeed?: number;
		/** Fringe strength 0–1 (default 0.5). */
		fringe?: number;
	};
	/** Dusk scene (Eventide): a full-screen sky in a slow dawn→noon→
	 *  dusk→night cycle — dynamic day/night gradient, a sun and moon on
	 *  their arcs, procedural twinkling stars at night, and the field's
	 *  motes drawn as drifting cloud puffs lit by the time of day. */
	dusk?: {
		/** Day-cycle phase per second (default 0.004 — one full
		 *  dawn→noon→dusk→night cycle in ~250s). */
		cycleRate?: number;
		/** Brightness multiplier (default 1). */
		intensity?: number;
		/** Cloud drift speed, fraction of the smaller axis per second
		 *  (default 0.006). */
		cloudDrift?: number;
		/** Day sky zenith, hex (high noon). */
		dayZenith: string;
		/** Day sky horizon, hex (high noon). */
		dayHorizon: string;
		/** Twilight zenith, hex (mixed in near sunrise/sunset). */
		duskZenith: string;
		/** Twilight horizon glow, hex (mixed in near sunrise/sunset). */
		duskHorizon: string;
		/** Night sky zenith, hex (the horizon derives as ~1.9×). */
		nightZenith: string;
	};
	/** Caustics scene (Sunlit Shallows): sunlight refracted through
	 *  rippling shallow water, painted as two octaves of interfering
	 *  wave nets over a sandy-to-deep floor gradient, a drifting light
	 *  column from the surface and fine particulate motes. */
	caustics?: {
		/** Brightness multiplier (default 1). */
		intensity?: number;
		/** Caustic cell scale — wave periods across the smaller axis
		 *  (default 3.2). */
		scale?: number;
		/** Surface drift speed (default 0.05). */
		drift?: number;
		/** Caustic light tint, hex (default "#b8f3ff"). */
		tint?: string;
		/** Shallow floor color, hex — near the light (default
		 *  "#1b6f7d"). */
		shallow?: string;
		/** Deep floor color, hex — away from the light (default
		 *  "#07222e"). */
		deep?: string;
	};
	/** Firefly scene (Firefly Hollow): dark forest night with drifting
	 *  fireflies — each mote wanders slowly and BLINKS on its own cycle
	 *  (the CPU writes the blink into alpha; the renderers draw a sharp
	 *  warm core + faint halo that never merge into metaballs). */
	fireflies?: {
		/** Brightness multiplier (default 1). */
		intensity?: number;
		/** Blink rate in cycles per second (default 0.18 — a flash
		 *  every ~5.5s, jittered per firefly). */
		blinkRate?: number;
		/** Wander drift, fraction of the smaller axis per second
		 *  (default 0.01). */
		drift?: number;
		/** Glow tint, hex (default "#d8ff9e" chartreuse). */
		glow?: string;
	};
	/** Kaleido scene (Kaleido Drift): a slowly rotating mirror
	 *  kaleidoscope — polar space folded into mirror sectors, soft
	 *  petals drifting through it, pure time-driven (no motes). */
	kaleido?: {
		/** Brightness multiplier (default 1). */
		intensity?: number;
		/** Mirror sector count (default 8). */
		sectors?: number;
		/** Rotation speed, radians per second (default 0.03 — one
		 *  revolution in ~3.5 min). */
		rotate?: number;
		/** Petal drift speed multiplier (default 1). */
		drift?: number;
		/** Petal color A, hex. */
		petalA: string;
		/** Petal color B, hex. */
		petalB: string;
		/** Petal color C, hex. */
		petalC: string;
	};
	/** Mesh scene (Silk Mesh): Stripe/Linear-style soft mesh gradient —
	 *  the field's motes are color ANCHORS drifting slowly; the shader
	 *  blends their colors by inverse-distance weighting (smooth color
	 *  fields, painted source-over — NOT additive glow). */
	mesh?: {
		/** Blend strength 0-1 — how much the mesh owns the base gradient
		 *  (default 0.75). */
		intensity?: number;
		/** Anchor influence reach in unit-lengths of the smaller axis
		 *  (default 1 — higher = wider blending). */
		falloff?: number;
	};
	/** Biolume scene (Bio Grove): a night forest floor — dark tree
	 *  silhouettes on a hashed lane grid, ground mist hugging the
	 *  bottom, drifting spore motes pulsing softly, and slow fauna
	 *  glow-pulses at ground level. The motes ARE the spores. */
	biolume?: {
		/** Brightness multiplier (default 1). */
		intensity?: number;
		/** Spore pulse rate, cycles per second (default 0.09). */
		pulseRate?: number;
		/** Ground-mist depth as a fraction of the smaller axis
		 *  (default 0.3). */
		mist?: number;
		/** Spore glow tint, hex (default "#7dffc4"). */
		glow?: string;
		/** Trunk silhouette tint, hex (default "#050d09"). */
		trunk?: string;
	};
	/** Rainfall scene (Rainfall Glass): a window pane in a neon night —
	 *  spherical-cap lens droplets REFRACT the procedural backdrop
	 *  behind the glass (inverted, magnified, chromatic split), with
	 *  contact shadows, dual specular lighting, caustics, fogged
	 *  glass and column-grid drops that hang, fall and pause. Pure
	 *  time-driven — no motes. */
	rainfall?: {
		/** Brightness multiplier (default 1). */
		intensity?: number;
		/** Droplet occupancy 0-1 — fraction of grid slots carrying a
		 *  drop (default 0.2). */
		density?: number;
		/** Fall speed multiplier (default 1 — one crossing ≈ 25s). */
		speed?: number;
		/** Drop radius multiplier (default 1). */
		dropScale?: number;
	};
	/** Let the compositor blur + saturate the canvas layer (default
	 *  true). Scenes whose glow is baked into the shader math
	 *  (starfield, flow) set false — the full-viewport blur pass is the
	 *  dominant per-frame compositor cost, and they don't need it. */
	cssFilter?: boolean;
	/** Render one composed frame and never animate (static glass
	 *  variants of animated themes). */
	static?: boolean;
	/** PixiJS travel scene (the second engine — see _pixi-engine).
	 *  Present ⇒ the component mounts PixiAmbientEngine instead of the
	 *  field engine, on a canvas keyed `pixi:<scene>`. */
	pixi?: PixiSceneConfig;
}

/**
 * Theme registry. To give a theme a living background, add an entry —
 * the component mounts/destroys the engine automatically as the active
 * `data-theme` changes.
 */
export const AMBIENT_THEMES: Record<string, AmbientThemeConfig> = {
	"aurora-frost": {
		blobs: [7, 10],
		radius: [0.16, 0.3],
		colors: [
			[56, 189, 248], // ice cyan
			[34, 211, 238], // neon cyan
			[45, 212, 191], // aurora teal
			[52, 211, 153], // aurora green
			[139, 92, 246], // electric violet
			[129, 140, 248], // indigo
			[232, 121, 249], // magenta
		],
		alpha: [0.36, 0.52],
		background: { top: "#04070f", mid: "#050b18", bottom: "#060d1d" },
		vignette: 0.55,
		/* The metaball field is analytic — smooth gradients by construction.
		   At 0.45 buffer scale the bilinear upscale is seamless, so the
		   full-viewport blur(18-30px) compositor pass (the old 30% GPU
		   hog) is simply skipped (cssFilter: false). Shader dither keeps
		   the dark falloffs band-free. */
		blurPx: [18, 30],
		saturate: 1.18,
		softness: 2.2,
		cssFilter: false,
		renderScale: 0.45,
	},
	// Obsidian brand hexagons — red lead, two blues — slowly floating and
	// connecting with thin links (see the hexagon mark). Crisp Canvas2D.
	"obsidian-hex": {
		blobs: [9, 11],
		radius: [0.065, 0.105],
		colors: [
			[229, 57, 53], // brand red
			[229, 57, 53],
			[211, 47, 47],
			[229, 57, 53],
			[239, 83, 80],
			[229, 57, 53],
			[30, 136, 229], // brand blue (center cells in the mark)
			[229, 57, 53],
			[21, 101, 192],
			[229, 57, 53],
		],
		alpha: [0.82, 0.95],
		background: { top: "#0c0c11", mid: "#101016", bottom: "#0d0d13" },
		vignette: 0.5,
		/* Hex edges and links are AA'd Canvas2D geometry: at 0.7 buffer
		   scale the 1.4x bilinear upscale stays clean, so the compositor
		   blur pass is skipped entirely (cssFilter: false). The static
		   twin (obsidian-glass) keeps its blur — it renders once, so the
		   pass costs nothing per frame. */
		blurPx: [5, 10],
		saturate: 1,
		cssFilter: false,
		renderScale: 0.7,
		shape: "hexagon",
		renderer: "canvas2d",
		linkDistance: 0.42,
		hexDepth: 0.014,
		signals: true,
		signalSpeed: 0.15,
	},

	// Static glass variants — the same scenes, composed once, no motion.
	"obsidian-glass": {
		blobs: [9, 11],
		radius: [0.065, 0.105],
		colors: [
			[229, 57, 53],
			[229, 57, 53],
			[211, 47, 47],
			[229, 57, 53],
			[239, 83, 80],
			[229, 57, 53],
			[30, 136, 229],
			[229, 57, 53],
			[21, 101, 192],
			[229, 57, 53],
		],
		alpha: [0.82, 0.95],
		background: { top: "#0c0c11", mid: "#101016", bottom: "#0d0d13" },
		vignette: 0.5,
		blurPx: [5, 10],
		saturate: 1,
		/* Static twin of obsidian-hex — composed once, so it can carry more
		   resolution than the animated theme for free (same scene, sharper). */
		renderScale: 0.55,
		shape: "hexagon",
		renderer: "canvas2d",
		linkDistance: 0.42,
		hexDepth: 0.014,
		static: true,
	},
	"nebula-glass": {
		blobs: [12, 16],
		radius: [0.012, 0.022],
		colors: [
			[59, 130, 246],
			[96, 165, 250],
			[56, 189, 248],
			[30, 64, 175],
			[147, 197, 253],
		],
		alpha: [0.8, 1],
		background: { top: "#050810", mid: "#081020", bottom: "#0a1224" },
		vignette: 0.55,
		blurPx: [6, 11],
		saturate: 1.15,
		/* Static twin of nebula — one composed frame, so the thin links
		   and orbiter dots can be drawn nearer device resolution. */
		renderScale: 0.65,
		shape: "neural",
		renderer: "canvas2d",
		linkDistance: 0.5,
		signals: false,
		orbiters: 0,
		static: true,
	},

	// Classic lava lamp — hot wax (orange / coral / pink / wax yellow)
	// merging inside a deep violet liquid. GPU metaball field, tuned
	// gooier so neighboring blobs visibly fuse like real wax.
	"lava-lamp": {
		blobs: [7, 10],
		radius: [0.13, 0.24],
		colors: [
			[255, 107, 53], // hot orange
			[255, 140, 66], // coral
			[255, 46, 99], // hot pink
			[255, 210, 63], // wax yellow
			[255, 94, 58], // ember
		],
		alpha: [0.44, 0.6],
		background: { top: "#16042b", mid: "#2a0845", bottom: "#1d0633" },
		vignette: 0.5,
		/* Same recipe as aurora-frost: analytic smooth field at 0.45 scale
		   skips the full-viewport blur compositor pass; dither handles
		   banding. */
		blurPx: [18, 30],
		saturate: 1.2,
		softness: 1.9,
		cssFilter: false,
		renderScale: 0.45,
	},

	// Nebula — orbital neural links: glowing blue nodes drifting on
	// dark navy, thin links, data pulses flowing between them, and
	// satellite dots orbiting each node (the Nebula mark).
	nebula: {
		blobs: [12, 16],
		radius: [0.012, 0.022],
		colors: [
			[59, 130, 246], // blue-500
			[96, 165, 250], // blue-400
			[56, 189, 248], // sky-400
			[30, 64, 175], // brand blue-800
			[147, 197, 253], // blue-300
		],
		alpha: [0.8, 1],
		background: { top: "#050810", mid: "#081020", bottom: "#0a1224" },
		vignette: 0.55,
		/* Canvas2D strokes are anti-aliased, so at 0.7 buffer scale the
		   hairline links survive the 1.4x bilinear upscale clean — no
		   compositor blur needed (cssFilter: false). */
		blurPx: [6, 11],
		saturate: 1.15,
		cssFilter: false,
		renderScale: 0.7,
		shape: "neural",
		renderer: "canvas2d",
		linkDistance: 0.5,
		synapse: true,
		fireInterval: 3.2,
		fireSpeed: 0.4,
		orbiters: 2,
	},

	// Star Field — procedural drifting, twinkling stars around a central
	// abstract black hole: dark event horizon, bright photon ring, and a
	// smooth swirling accretion disk (spiral arms + slow tilt wobble).
	// GPU shader scene (WebGPU → WebGL2) with a Canvas2D particle
	// fallback for machines without either.
	"star-field": {
		blobs: [22, 26],
		radius: [0.006, 0.016],
		colors: [
			[226, 235, 255], // blue-white
			[255, 255, 255], // white dwarf
			[170, 199, 255], // blue giant
			[255, 214, 170], // warm giant
			[202, 178, 255], // violet
			[255, 244, 214], // yellow-white
		],
		alpha: [0.5, 1],
		background: { top: "#020309", mid: "#040716", bottom: "#030510" },
		vignette: 0.6,
		/* Stars and the disk are fine detail: half-res buffer. All glow is
		   baked into the shader math — skip the compositor blur pass. */
		blurPx: [3, 8],
		saturate: 1.1,
		cssFilter: false,
		renderScale: 0.5,
		shape: "starfield",
		blackhole: {
			radius: 0.085,
			disk: 0.34,
			swirl: 0.45,
			intensity: 1,
			inner: "#bfe3ff",
			outer: "#5b3df5",
		},
	},

	// SprintFlow — neon liquid streaming through an S-shaped tron
	// trench, tracing the brand mark's squared S at 40% of the viewport
	// with a slight slant: blue head (top right) blending to neon red
	// along the middle bar, traveling pulse trains, glowing trench walls
	// and a faint grid. GPU shader scene.
	"sprintflow-flow": {
		blobs: [0, 0],
		radius: [0.01, 0.01],
		colors: [[47, 124, 246]],
		alpha: [1, 1],
		background: { top: "#04060e", mid: "#070b18", bottom: "#04060e" },
		vignette: 0.55,
		/* Trench walls and the liquid core are crisp geometry: moderate
		   buffer scale, low blur — neon, not fog. Widths are scaled to
		   the compact path (0.4x of the original full-width sweep). All
		   glow is shader math — skip the compositor blur pass. */
		blurPx: [2, 5],
		saturate: 1.15,
		cssFilter: false,
		renderScale: 0.5,
		shape: "flow",
		flow: {
			speed: 0.085,
			core: 0.008,
			trench: 0.022,
			glow: 0.036,
			rotate: 0.05, // ~1 revolution per 2 minutes
			colorA: "#4f8df7", // SprintFlow blue
			colorB: "#ff2e4d", // neon red
		},
	},

	// SpiceFlow — "the spice must flow": a black eclipse wearing a hot
	// amber photon ring and a wide burnt-orange corona (the DUNE mark),
	// while melange dust drifts on the wind across the desert night.
	// Dust near the ring catches its light and glows brighter. GPU
	// shader scene (WebGPU → WebGL2) with a Canvas2D fallback.
	"spice-flow": {
		blobs: [20, 26],
		radius: [0.005, 0.014],
		colors: [
			[255, 179, 71], // spice amber
			[232, 163, 61], // melange gold
			[255, 140, 66], // burnt coral
			[201, 111, 46], // rust
			[245, 217, 168], // pale sand
			[255, 122, 26], // deep orange
		],
		alpha: [0.35, 0.9],
		background: { top: "#050203", mid: "#0a0503", bottom: "#060302" },
		vignette: 0.6,
		/* The ring and dust are fine detail: half-res buffer. All glow is
		   baked into the shader math — skip the compositor blur pass. */
		blurPx: [3, 8],
		saturate: 1.12,
		cssFilter: false,
		renderScale: 0.5,
		shape: "spice",
		spice: {
			radius: 0.085,
			intensity: 1.1,
			ring: "#ffb347",
			corona: "#ff7a1a",
			wind: 0.012,
		},
	},

	// Ion Stream — rivers of ionized plasma: three undulating streams
	// (cyan → indigo → violet) crossing the field with traveling ion
	// packets, ion motes streaming along the field lines and faint
	// ionization sparks twinkling between them. GPU shader scene
	// (WebGPU → WebGL2) with a Canvas2D fallback.
	"ion-stream": {
		blobs: [16, 22],
		radius: [0.005, 0.012],
		colors: [
			[34, 211, 238], // ion cyan
			[96, 165, 250], // stream blue
			[129, 140, 248], // indigo
			[167, 139, 250], // violet
			[192, 132, 252], // bright purple
			[224, 242, 254], // white-hot ion
		],
		alpha: [0.45, 0.9],
		background: { top: "#030512", mid: "#060a1c", bottom: "#040614" },
		vignette: 0.6,
		/* Streams and sparks are fine detail: half-res buffer. All glow
		   is baked into the shader math — skip the compositor blur pass. */
		blurPx: [3, 8],
		saturate: 1.15,
		cssFilter: false,
		renderScale: 0.5,
		shape: "ion",
		ion: {
			speed: 0.05,
			intensity: 1,
			waveAmp: 0.05,
			waveFreq: 0.011,
			waveDrift: 0.3,
			pulseSpeed: 0.12,
			colorA: "#22d3ee",
			colorB: "#818cf8",
			colorC: "#c084fc",
		},
	},

	// Cherenkov Pond — the reactor cooling pool at night: an
	// electric-blue Cherenkov glow pool at the center with a hotter
	// core, concentric ripples widening and fading as they spread from
	// three emitters (the pool, a fixed drop, a drifting drop), a warped
	// watery surface (crossing wave trains refract the pool light and
	// ripple radii; sharp crests catch it), a faint moving surface sheen
	// and mist motes over deep water. GPU shader scene (WebGPU → WebGL2)
	// with a Canvas2D fallback.
	"cherenkov-pond": {
		blobs: [10, 14],
		radius: [0.004, 0.01],
		colors: [
			[191, 227, 255], // pale mist
			[127, 180, 217], // mist blue
			[126, 212, 255], // spray cyan
			[90, 150, 200], // deep mist
		],
		alpha: [0.25, 0.6],
		background: { top: "#010409", mid: "#020a16", bottom: "#01050c" },
		vignette: 0.62,
		/* Ripples and the pool are fine detail: half-res buffer. All
		   glow is baked into the shader math — skip the compositor
		   blur pass. */
		blurPx: [3, 8],
		saturate: 1.12,
		cssFilter: false,
		renderScale: 0.5,
		shape: "cherenkov",
		cherenkov: {
			speed: 0.045,
			intensity: 1,
			pool: 0.16,
			colorCore: "#bfe3ff",
			colorRing: "#0090ff",
		},
	},

	// Photon Duality — wave-particle duality: yellow and blue photons
	// drift over a near-black field, each cycling between a collapsed
	// localized point (bright, tight) and a spread standing-wave packet
	// (dim, rippled fringes) — particles become waves, waves become
	// particles. GPU shader scene (WebGPU → WebGL2) with a Canvas2D
	// fallback.
	"photon-duality": {
		blobs: [18, 24],
		radius: [0.007, 0.05],
		colors: [
			[255, 214, 90], // photon yellow
			[255, 232, 140], // pale photon yellow
			[96, 165, 250], // photon blue
			[56, 189, 248], // sky photon blue
			[255, 246, 220], // warm white
			[147, 197, 253], // pale blue
		],
		alpha: [0.5, 0.95],
		background: { top: "#050407", mid: "#09070d", bottom: "#060508" },
		vignette: 0.6,
		/* Photon cores and fringes are fine detail: half-res buffer.
		   All glow is baked into the shader math — skip the compositor
		   blur pass. */
		blurPx: [3, 8],
		saturate: 1.1,
		cssFilter: false,
		renderScale: 0.5,
		shape: "duality",
		duality: { cycleRate: 0.055, rippleSpeed: 1.1, fringe: 0.7 },
	},

	// Obsidian Cherenkov — the brand variant of the pond: the hexagon
	// mark's own duality — red ripple structure radiating from a blue
	// hot core, blue-and-red mist over a brand-neutral dark. Same
	// `cherenkov` scene, brand palette.
	"cherenkov-grid": {
		blobs: [10, 14],
		radius: [0.004, 0.01],
		colors: [
			[30, 136, 229], // brand blue mist
			[239, 83, 80], // brand red mist
			[66, 165, 245], // soft blue mist
			[211, 47, 47], // deep red mist
			[144, 202, 249], // pale blue mist
			[255, 138, 128], // pale red mist
		],
		alpha: [0.25, 0.6],
		background: { top: "#070509", mid: "#0b0710", bottom: "#08060b" },
		vignette: 0.62,
		blurPx: [3, 8],
		saturate: 1.12,
		cssFilter: false,
		renderScale: 0.5,
		shape: "cherenkov",
		cherenkov: {
			speed: 0.045,
			intensity: 1,
			pool: 0.16,
			colorCore: "#42a5f5",
			colorRing: "#e53935",
		},
	},

	// Obsidian Duality — the brand variant of photon duality: the
	// photons wear the mark's red and blue instead of yellow and blue.
	// Same `duality` scene, brand palette.
	"photon-duality-grid": {
		blobs: [18, 24],
		radius: [0.007, 0.05],
		colors: [
			[229, 57, 53], // brand red photon
			[239, 83, 80], // soft red photon
			[255, 138, 128], // pale red photon
			[30, 136, 229], // brand blue photon
			[66, 165, 245], // soft blue photon
			[144, 202, 249], // pale blue photon
		],
		alpha: [0.5, 0.95],
		background: { top: "#07060a", mid: "#0b0910", bottom: "#08070c" },
		vignette: 0.6,
		blurPx: [3, 8],
		saturate: 1.1,
		cssFilter: false,
		renderScale: 0.5,
		shape: "duality",
		duality: { cycleRate: 0.055, rippleSpeed: 1.1, fringe: 0.7 },
	},

	// ── SciFi set ──────────────────────────────────────────────────────

	// Void Tempest — a full-screen turbulent vortex storm around a dark
	// around the maw (hot rim), spiral filaments in raw magenta/violet
	// and drifting entities. GPU shader scene.
	"void-tempest": {
		blobs: [10, 14],
		radius: [0.01, 0.022],
		colors: [
			[255, 62, 200], // warp magenta
			[186, 104, 255], // storm violet
			[0, 229, 255], // reality teal
			[255, 94, 160], // scream pink
			[124, 77, 255], // deep warp
			[255, 145, 230], // pale pink
		],
		alpha: [0.45, 0.85],
		background: { top: "#0a0112", mid: "#170527", bottom: "#0b0218" },
		vignette: 0.62,
		blurPx: [3, 8],
		saturate: 1.25,
		cssFilter: false,
		renderScale: 0.5,
		shape: "warp",
		warp: { swirl: 0.35, scale: 0.55, intensity: 1, core: "#ff3ec8", outer: "#5b2df5" },
	},

	// Astral Beacon — the lighthouse of the void: a colossal column of
	// golden light rising from the base, ripples expanding outward, dust
	// drifting through the beam. GPU shader scene.
	"astral-beacon": {
		blobs: [10, 14],
		radius: [0.005, 0.012],
		colors: [
			[255, 215, 122], // light gold
			[212, 175, 55], // imperial gold
			[255, 240, 192], // hot core
			[201, 143, 46], // deep gold
			[255, 200, 90], // candle amber
			[255, 176, 59], // ember
		],
		alpha: [0.3, 0.6],
		background: { top: "#0a0803", mid: "#131005", bottom: "#0b0904" },
		vignette: 0.65,
		blurPx: [4, 9],
		saturate: 1.1,
		cssFilter: false,
		renderScale: 0.5,
		shape: "beacon",
		beacon: { width: 0.09, ripple: 0.045, intensity: 1, beam: "#ffd77a", halo: "#c98f2e" },
	},

	// ── Sky & atmosphere set ───────────────────────────────────────────

	// Eventide — the sky itself is the scene: a slow dawn→noon→dusk→
	// night cycle (one rotation ≈ 4 min) with a sun and moon crossing
	// on their arcs, procedural twinkling stars fading in at night and
	// broad cloud puffs drifting and catching the light. GPU shader
	// scene; the motes are clouds, the stars are procedural.
	"eventide": {
		blobs: [8, 12],
		radius: [0.07, 0.16],
		colors: [
			[255, 255, 255], // sunlit white
			[255, 228, 196], // warm blush
			[255, 205, 165], // peach
			[214, 226, 250], // cool grey-blue
			[255, 240, 228], // pale rose
		],
		alpha: [0.22, 0.42],
		background: { top: "#0a1024", mid: "#1b2140", bottom: "#332f52" },
		vignette: 0.26,
		blurPx: [4, 9],
		saturate: 1.05,
		cssFilter: false,
		renderScale: 0.5,
		shape: "dusk",
		dusk: {
			cycleRate: 0.004,
			intensity: 1,
			cloudDrift: 0.006,
			dayZenith: "#4a7bc8",
			dayHorizon: "#bcd8f0",
			duskZenith: "#2b2a55",
			duskHorizon: "#ff8c5a",
			nightZenith: "#070b18",
		},
	},

	// ── Water & fluid set ──────────────────────────────────────────────

	// Sunlit Shallows — caustics on a pool floor: two octaves of
	// interfering wave nets refracted onto a sandy-to-deep gradient,
	// a slow-drifting light column from the surface, fine particulate
	// motes. GPU shader scene; the motes are particulate.
	"sunlit-shallows": {
		blobs: [6, 10],
		radius: [0.006, 0.014],
		colors: [
			[214, 246, 255], // foam white
			[184, 243, 255], // caustic tint
			[154, 226, 240], // pale aqua
		],
		alpha: [0.18, 0.4],
		background: { top: "#0d3a47", mid: "#0a2f3c", bottom: "#07222e" },
		vignette: 0.42,
		blurPx: [3, 8],
		saturate: 1.08,
		cssFilter: false,
		renderScale: 0.5,
		shape: "caustics",
		caustics: {
			intensity: 1,
			scale: 3.2,
			drift: 0.05,
			tint: "#b8f3ff",
			shallow: "#1b6f7d",
			deep: "#07222e",
		},
	},

	// ── Particles & motion set ─────────────────────────────────────────

	// Firefly Hollow — a forest night where the only light is the
	// fireflies: each mote wanders slowly and flashes on its own cycle
	// (sharp blink, per-firefly jitter), warm chartreuse over deep
	// green black. GPU shader scene; the motes ARE the fireflies.
	"firefly-hollow": {
		blobs: [14, 20],
		radius: [0.004, 0.009],
		colors: [
			[216, 255, 158], // chartreuse flash
			[255, 224, 130], // warm amber flash
			[184, 240, 140], // soft green
		],
		alpha: [0.55, 0.95],
		background: { top: "#040806", mid: "#07130c", bottom: "#050d08" },
		vignette: 0.5,
		blurPx: [3, 8],
		saturate: 1.06,
		cssFilter: false,
		renderScale: 0.5,
		shape: "firefly",
		fireflies: {
			intensity: 1,
			blinkRate: 0.18,
			drift: 0.01,
			glow: "#d8ff9e",
		},
	},

	// ── Geometry & calm abstraction set ────────────────────────────────

	// Kaleido Drift — a slow mirror kaleidoscope: polar space folded
	// into eight mirror sectors, three soft petals orbiting through
	// them, pure time-driven. Calm, symmetrical, no motes.
	"kaleido-drift": {
		blobs: [0, 0],
		radius: [0.01, 0.01],
		colors: [[124, 77, 255]],
		alpha: [1, 1],
		background: { top: "#0c0812", mid: "#120a1c", bottom: "#0a0710" },
		vignette: 0.5,
		blurPx: [3, 8],
		saturate: 1.1,
		cssFilter: false,
		renderScale: 0.5,
		shape: "kaleido",
		kaleido: {
			intensity: 1,
			sectors: 8,
			rotate: 0.03,
			drift: 1,
			petalA: "#c084fc",
			petalB: "#f0abfc",
			petalC: "#67e8f9",
		},
	},

	// ── Minimal UI ambience set ────────────────────────────────────────

	// Silk Mesh — the Stripe/Linear hero: pastel color anchors drifting
	// on a deep dusk ground, blended by inverse-distance weighting into
	// one smooth silk field. Source-over compositing — no glow, no
	// grain, just color. The motes are anchors (default blob drift).
	"silk-mesh": {
		blobs: [5, 7],
		radius: [0.3, 0.52],
		colors: [
			[129, 106, 245], // soft indigo
			[214, 116, 194], // orchid rose
			[255, 172, 120], // peach amber
			[94, 168, 226], // sky periwinkle
			[150, 120, 220], // muted violet
			[233, 144, 143], // dusty coral
		],
		alpha: [0.85, 1],
		background: { top: "#0b0a14", mid: "#100d1c", bottom: "#0c0a16" },
		vignette: 0.3,
		blurPx: [4, 9],
		saturate: 1.05,
		cssFilter: false,
		renderScale: 0.4,
		shape: "mesh",
		mesh: { intensity: 0.9, falloff: 0.38 },
	},

	// Rainfall Glass — a window pane in a neon night: spherical-cap
	// lens droplets refract the procedural backdrop (inverted,
	// magnified, chromatic-split), contact shadows, dual speculars,
	// caustics, fogged glass, column-grid drops that hang/fall/pause.
	// GPU shader scene — rendered crisp (high buffer scale, no
	// compositor blur: lens edges must stay sharp).
	"rainfall-glass": {
		blobs: [0, 0],
		radius: [0.01, 0.01],
		colors: [[255, 95, 158]],
		alpha: [1, 1],
		background: { top: "#0a0b14", mid: "#11131f", bottom: "#0a0c15" },
		vignette: 0.3,
		blurPx: [0, 0],
		saturate: 1,
		cssFilter: false,
		renderScale: 0.9,
		shape: "rainfall",
		rainfall: {
			intensity: 1,
			density: 0.2,
			speed: 1,
			dropScale: 1,
		},
	},

	// ── Organic / natural set ──────────────────────────────────────────

	// Abyssal Glow — bioluminescence UNDERWATER: a depth gradient from
	// surface teal to abyssal black, god-rays sweeping down from the
	// surface, a shimmer band at the waterline, three breathing
	// jellyfish glows, plankton motes pulsing softly. GPU shader
	// scene; the motes are the plankton.
	"abyssal-glow": {
		blobs: [10, 16],
		radius: [0.008, 0.02],
		colors: [
			[125, 255, 214], // biolume mint
			[94, 234, 212], // teal plankton
			[130, 180, 255], // jelly blue
			[190, 255, 230], // pale foam
		],
		alpha: [0.35, 0.75],
		background: { top: "#04121a", mid: "#04101a", bottom: "#030a12" },
		vignette: 0.55,
		blurPx: [3, 8],
		saturate: 1.1,
		cssFilter: false,
		renderScale: 0.5,
		shape: "biolume",
		biolume: {
			intensity: 1,
			pulseRate: 0.09,
			mist: 0.3,
			glow: "#7dffc4",
			trunk: "#04090f",
		},
	},

	// ── PixiJS travel scenes (the second engine, _pixi-engine.ts) ──────

	// Universe Travel — the pixijs.com-style hero: a slow forward
	// flight through three parallax starfields under soft violet/
	// magenta/cyan nebula glows. Glow is baked into the sprite
	// gradients — no compositor blur pass.
	"universe-travel": {
		blobs: [0, 0],
		radius: [0.01, 0.01],
		colors: [[124, 77, 255]],
		alpha: [1, 1],
		background: { top: "#030414", mid: "#070a20", bottom: "#040514" },
		vignette: 0.6,
		blurPx: [0, 0],
		saturate: 1,
		cssFilter: false,
		maxFps: 30,
		pixi: { scene: "universe-travel", speed: 1 },
	},

	// Alien Clouds — dark alien nebula travel: layered cloud masses on
	// one steady travel vector (far haze → glowing wisps → near dark
	// silhouettes), bioluminescent spore motes. Slow, moody, deep.
	"alien-clouds": {
		blobs: [0, 0],
		radius: [0.01, 0.01],
		colors: [[52, 211, 153]],
		alpha: [1, 1],
		background: { top: "#020806", mid: "#04110c", bottom: "#030905" },
		vignette: 0.65,
		blurPx: [0, 0],
		saturate: 1,
		cssFilter: false,
		maxFps: 30,
		pixi: { scene: "alien-clouds", speed: 1 },
	},
};
