<script lang="ts">
	/**
	 * AmbientBackground — theme-driven abstract background layer.
	 *
	 * Mounts the framework-free ambient-background engine (see
	 * $lib/services/ambient-background) for the active theme when that
	 * theme has an entry in AMBIENT_THEMES, and tears it down when the
	 * theme changes away. Two engines behind one component:
	 *  - field scenes: renderer auto-selected in layers — WebGPU when
	 *    the adapter+device+shader probe passes, WebGL2 metaball shader
	 *    next, Canvas2D additive fallback otherwise.
	 *  - PixiJS travel scenes (config.pixi): the lazily-loaded
	 *    PixiAmbientEngine on a canvas keyed `pixi:<scene>` so each
	 *    pixi theme gets a fresh element.
	 * The chosen backend is exposed as data-renderer for debugging/
	 * tests. The canvas element only mounts once the probe settles (a
	 * canvas keeps its first context type forever, so the element kind
	 * must be known before it exists). Pauses on hidden tabs; renders
	 * one static frame under prefers-reduced-motion.
	 */

	import {
		AMBIENT_THEMES,
		AmbientEngine,
		loadPixiEngine,
		pickRendererKind,
		probeCapabilities,
		type AmbientThemeConfig,
		type GpuCaps,
	} from "$lib/services/ambient-background";
	import {
		ambientRenderer,
		loadAmbientRendererSetting,
	} from "$lib/services/ambient-renderer.svelte";

	/**
	 * Structural engine contract shared by AmbientEngine (field scenes)
	 * and the lazily-loaded PixiAmbientEngine (travel scenes). Type-only
	 * import — pixi.js never enters the main bundle.
	 */
	interface EngineLike {
		readonly rendererKind: string;
		/** true ⇒ resize() takes CSS px; false ⇒ renderScale-scaled buffer px. */
		readonly cssSized: boolean;
		resize(w: number, h: number): void;
		start(): void;
		stop(): void;
		renderStatic(): void;
		destroy(): void;
	}

	const BLEED = 96; // px of overscan so the CSS blur fringe stays off-screen
	const RENDER_SCALE = 0.22; // internal buffer scale vs CSS pixels

	function bufferScale(): number {
		return config?.renderScale ?? RENDER_SCALE;
	}

	let canvas: HTMLCanvasElement | undefined = $state();
	let active = $state(false);
	let config = $state<AmbientThemeConfig | null>(null);
	let rendererKind = $state<string>("");
	// Renderer capability probe — the canvas mount waits for it so the
	// element's context type is decided before it exists.
	let caps = $state<GpuCaps>({ webgpu: false, webgl2: true, settled: false });
	// The user's global renderer preference (auto = layered probe).
	const rendererSetting = $derived(ambientRenderer.setting);
	// The kind the theme WANTS — keys the canvas remount so a canvas
	// poisoned by a previous context type is always replaced, and so a
	// preference change swaps the element. PixiJS scenes use a
	// `pixi:<scene>` kind: every pixi theme gets its own fresh canvas.
	const expectedKind = $derived(
		!config
			? ""
			: config.pixi
				? `pixi:${config.pixi.scene}`
				: caps.settled
					? pickRendererKind(config, caps, rendererSetting)
					: "",
	);
	// Bumped when a created engine's renderer can't live on the current
	// canvas (context-type mismatch after a late WebGPU failure).
	let canvasEpoch = $state(0);
	// The compositor filter for the canvas layer. Self-soft GPU scenes
	// (cssFilter: false — starfield, flow) bind `none`: all their glow is
	// shader math, and the full-viewport blur+saturate pass re-runs on
	// every canvas update — the dominant per-frame compositor cost.
	const ambientFilter = $derived(
		config && (config.cssFilter ?? true)
			? `blur(clamp(${config.blurPx[0]}px, 1.6vw, ${config.blurPx[1]}px)) saturate(${config.saturate})`
			: "none",
	);

	let engine: EngineLike | null = null;
	let themeObserver: MutationObserver | null = null;
	let isAnimating = false;

	function resizeHandler() {
		if (!engine || !active) return;
		if (engine.cssSized) {
			// PixiJS scenes: the renderer owns the resolution — CSS px.
			engine.resize(window.innerWidth + BLEED * 2, window.innerHeight + BLEED * 2);
		} else {
			const w = (window.innerWidth + BLEED * 2) * bufferScale();
			const h = (window.innerHeight + BLEED * 2) * bufferScale();
			engine.resize(w, h);
		}
		if (!isAnimating) engine.renderStatic();
	}

	function visibilityHandler() {
		if (!engine || !active) return;
		if (document.hidden) {
			engine.stop();
			isAnimating = false;
		} else if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
			engine.start();
			isAnimating = true;
		}
	}

	/**
	 * Deduped on the THEME ID: `data-theme` gets re-set to the same
	 * value at boot (themeService.applyTheme after this observer
	 * attaches), and a Svelte 5 `$state` object assignment is NEVER
	 * equal (proxy identity) — reassigning `config` here would re-run
	 * the engine-creation effect and build a SECOND engine on the SAME
	 * canvas; when the first (cancelled) engine is destroyed it kills
	 * the shared GL context mid-shader-compile of the second →
	 * "Could not retrieve shader source. WebGL context may be lost."
	 */
	let activeTheme = "";
	function syncTheme() {
		const theme = document.documentElement.getAttribute("data-theme") ?? "";
		if (theme === activeTheme) return;
		activeTheme = theme;
		config = AMBIENT_THEMES[theme] ?? null;
		active = !!config;
	}

	function beginEngine(eng: EngineLike) {
		engine = eng;
		rendererKind = eng.rendererKind;
		if (eng.rendererKind !== expectedKind) {
			// The element was mounted for a different context type — a
			// late renderer fallback poisoned it. Refresh caps (creation
			// may have marked WebGPU failed), remount and rebuild.
			engine.destroy();
			engine = null;
			canvasEpoch++;
			probeCapabilities().then((probed) => {
				caps = probed;
			});
			return;
		}
		const cfg = config;
		if (cfg?.static || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
			// Static glass variants and reduced-motion users get one
			// composed frame — brand character, zero motion. If an
			// animated theme "never animates", reduced-motion is why.
			if (!cfg?.static) {
				console.info("[ambient] prefers-reduced-motion is on — rendering a static frame");
			}
			eng.renderStatic();
			return;
		}
		if (!document.hidden) {
			eng.start();
			isAnimating = true;
		}
	}

	$effect(() => {
		loadAmbientRendererSetting();
		probeCapabilities().then((probed) => {
			caps = probed;
		});

		syncTheme();
		themeObserver = new MutationObserver(syncTheme);
		themeObserver.observe(document.documentElement, {
			attributes: true,
			attributeFilter: ["data-theme"],
		});
		window.addEventListener("resize", resizeHandler);
		document.addEventListener("visibilitychange", visibilityHandler);

		return () => {
			engine?.destroy();
			engine = null;
			themeObserver?.disconnect();
			themeObserver = null;
			window.removeEventListener("resize", resizeHandler);
			document.removeEventListener("visibilitychange", visibilityHandler);
			isAnimating = false;
		};
	});

	// Mount/unmount the engine when the theme (config) changes. Engine
	// creation is async (WebGPU probe / pixi lazy chunk); the cancelled
	// flag makes a theme switch during creation tear the result down
	// instead of leaking it. PixiJS scenes take CSS px directly and run
	// on their own engine — rendererSetting doesn't apply to them.
	$effect(() => {
		if (!canvas || !config || !caps.settled) return;
		const cfg = config;
		const cv = canvas; // narrowed for the async closures below
		let cancelled = false;
		engine?.destroy();
		engine = null;
		isAnimating = false;
		if (!cfg.pixi) void rendererSetting; // recreate field engines on pref change
		const cssW = window.innerWidth + BLEED * 2;
		const cssH = window.innerHeight + BLEED * 2;
		const build: Promise<EngineLike> = cfg.pixi
			? loadPixiEngine().then(({ PixiAmbientEngine }) =>
					PixiAmbientEngine.create(cv, cfg, cssW, cssH),
				)
			: AmbientEngine.create(
					cv,
					cfg,
					cssW * (cfg.renderScale ?? RENDER_SCALE),
					cssH * (cfg.renderScale ?? RENDER_SCALE),
					rendererSetting,
				);
		build
			.then((eng) => {
				// A canvas that left the DOM (theme raced a remount) must
				// never be adopted: its context may already be lost, and
				// destroying the engine later would tear down GL state
				// shared with the live engine.
				if (cancelled || !cv.isConnected) {
					eng.destroy();
					return;
				}
				beginEngine(eng);
			})
			.catch((e) => {
				console.warn("[ambient] engine creation failed:", e);
			});
		return () => {
			cancelled = true;
			engine?.destroy();
			engine = null;
			isAnimating = false;
		};
	});

	// Pacing probe (all builds) — lets anyone verify the fps cap live in
	// the console: __sfAmbient.engine.renderFps (≈maxFps when healthy).
	$effect(() => {
		(window as unknown as Record<string, unknown>).__sfAmbient = {
			get engine() {
				return engine;
			},
			get rendererKind() {
				return rendererKind;
			},
		};
		return () => {
			delete (window as unknown as Record<string, unknown>).__sfAmbient;
		};
	});
</script>

<!-- A canvas keeps its first context type forever: after a WebGPU/WebGL2
     theme, getContext("2d") on the same element returns null and every
     Canvas2D theme renders black. The element mounts only after the
     capability probe settles and remounts whenever the selected renderer
     kind changes. -->
{#if caps.settled}
	{#key expectedKind + ":" + canvasEpoch}
		<canvas
			bind:this={canvas}
			class="ambient-canvas"
			class:on={active}
			data-renderer={rendererKind}
			aria-hidden="true"
			style:--ambient-filter={ambientFilter}
		></canvas>
	{/key}
{/if}

<style>
	.ambient-canvas {
		position: fixed;
		top: -96px;
		left: -96px;
		width: calc(100vw + 192px);
		height: calc(100vh + 192px);
		z-index: -1;
		pointer-events: none;
		opacity: 0;
		visibility: hidden;
		/* Low-res buffer -> gooey upscale. Overscan keeps the fringe
		   off-screen. Self-soft scenes (cssFilter: false) bind "none" —
		   the full-viewport blur pass is the dominant per-frame
		   compositor cost and shader glow doesn't need it. */
		filter: var(--ambient-filter, blur(24px) saturate(1.15));
		transform: translateZ(0);
		transition:
			opacity 900ms ease,
			visibility 0s linear 900ms;
	}

	.ambient-canvas.on {
		opacity: 1;
		visibility: visible;
		transition:
			opacity 900ms ease,
			visibility 0s;
	}

	@media (prefers-reduced-motion: reduce) {
		.ambient-canvas,
		.ambient-canvas.on {
			transition: opacity 300ms ease;
		}
	}
</style>
