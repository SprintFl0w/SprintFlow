<!--
	AnimatedImage.svelte — the settings-aware animated <img> (2026-10).

	One component serves every animated surface behind the "Motion & media"
	preferences (utils/sound.ts):

	  disable_animated_avatars   → avatars render their FIRST FRAME only
	                               (canvas freeze — an <img> of a GIF always
	                               animates; createImageBitmap decodes frame 0)
	  disable_animated_content   → chat images freeze behind a play button;
	                               click toggles play/pause
	  animated_loop_pause (+ _seconds, default 25) → animated avatars AND chat
	                               gifs play ONE loop, then hold the still
	                               frame for N seconds before repeating

	Modes:
	  - "avatar"   identity circles: no overlay, sizes via `size`/style
	  - "content"  chat attachment images: play/pause overlay while frozen

	Timing: the cycle needs the animation's real duration — from the
	server-probed attachment metadata (`durationMs`) or the client-side
	GIF/WebP structure parser (`fetchAnimationInfo`). Without a known
	duration the image just animates continuously (legacy files).

	Non-animated sources render a plain <img> with zero overhead: the
	parse/fetch only runs for gif/webp sources (`likelyAnimated`).
-->
<script lang="ts">
	import { fetchAnimationInfo, firstFrameBitmap, type AnimationInfo } from "$lib/utils/animated-media";
	import { loadAttachmentImage } from "$lib/utils/attachment-image";
	import { settingsStore } from "$lib/utils/sound";

	interface Props {
		src: string;
		protectedAttachment?: boolean;
		alt?: string;
		title?: string;
		/** "avatar" = identity circles · "content" = chat images (play overlay). */
		mode?: "avatar" | "content";
		/** gif/webp source (mime or extension) — false renders a plain <img>. */
		likelyAnimated?: boolean;
		/** Server-probed loop duration (ms) — wins over client parsing. */
		durationMs?: number | null;
		/** Avatar edge length in px (drives the decode bound). */
		size?: number;
		/** Extra inline style (reserved box for content images). */
		style?: string;
		/** Extra class (parent-side hooks). */
		class?: string;
		loading?: "lazy" | "eager";
		onerror?: (e: Event) => void;
		/** Natural dims of the animated <img> once decoded (scroll-anchor hook). */
		ondecode?: (dims: { w: number; h: number }) => void;
	}

	let {
		src,
		protectedAttachment = false,
		alt = "",
		title,
		mode = "avatar",
		likelyAnimated = false,
		durationMs = null,
		size = 32,
		style = "",
		class: cls = "",
		loading = "lazy",
		onerror,
		ondecode,
	}: Props = $props();

	let attachmentSrc = $state<string | null>(null);
	$effect(() => {
		if (!protectedAttachment) return;
		attachmentSrc = null;
		return loadAttachmentImage(src, (url) => { attachmentSrc = url; }, () => onerror?.(new Event("error")));
	});
	const effectiveSrc = $derived(protectedAttachment ? attachmentSrc : src);

	let info = $state<AnimationInfo | null>(null);
	let infoFailed = $state(false);
	let bitmap = $state<ImageBitmap | null>(null);
	let canvasEl = $state<HTMLCanvasElement | null>(null);
	/** Manual play (content mode) — overrides the frozen preference. */
	let playing = $state(false);
	/** Cycle phase: "img" shows the (freshly mounted, restarted) animated
	 *  <img>; "still" shows the frozen first frame. */
	let phase = $state<"img" | "still">("img");

	// server metadata wins; client parse is the fallback (avatars, legacy rows)
	const knownDuration = $derived(durationMs ?? info?.durationMs ?? null);
	const animated = $derived(likelyAnimated && (info === null || info.animated));
	const contentDisabled = $derived(mode === "content" && $settingsStore.disable_animated_content);
	const avatarsDisabled = $derived(mode === "avatar" && $settingsStore.disable_animated_avatars);
	const frozen = $derived(animated && (contentDisabled || avatarsDisabled) && !playing);
	const overlay = $derived(animated && contentDisabled);
	/** Loop-pause cycle: animated, not frozen, not manually playing, duration known. */
	// "Never nonstop" is the product promise: when the animation's real
	// duration can't be parsed (infoFailed — exotic container, truncated
	// probe…), fall back to a NOMINAL loop so the pause still engages
	// instead of playing forever. 6s covers typical avatar loops; a long
	// content loop would rest mid-play — acceptable, the freeze IS the
	// feature.
	const NOMINAL_LOOP_MS = 6000;
	const cycleLoopMs = $derived(knownDuration ?? (infoFailed ? NOMINAL_LOOP_MS : null));
	const cycleActive = $derived(
		animated && !frozen && !playing && $settingsStore.animated_loop_pause && cycleLoopMs !== null && cycleLoopMs > 0,
	);
	const showImg = $derived(animated && !frozen && (!cycleActive || phase === "img"));

	// Decode metadata + first frame for gif/webp sources only (one fetch,
	// shared with the browser's HTTP cache for the <img> itself).
	$effect(() => {
		if (!likelyAnimated || !effectiveSrc) return;
		const imageSrc = effectiveSrc;
		let stale = false;
		const bound = Math.min(mode === "avatar" ? Math.max(64, size * 2) : 480, 480);
		fetchAnimationInfo(imageSrc)
			.then((v) => {
				if (stale) return;
				if (v === null) infoFailed = true;
				else info = v;
			})
			.catch(() => {
				if (!stale) infoFailed = true;
			});
		firstFrameBitmap(imageSrc, bound).then((b) => {
			if (!stale && b) {
				bitmap = b;
				// canvas-first mounts (frozen state) never fire an <img>
				// onload — without this the consumer's pending/shimmer state
				// sticks forever (eternal 200x140 placeholder box behind the
				// frozen frame = the chatbox "small background" report)
				ondecode?.({ w: b.width, h: b.height });
			}
		});
		return () => {
			stale = true;
		};
	});

	// The loop-pause cycle: fresh <img> mount restarts the animation from
	// frame 0; after one loop hold the still frame for the configured pause.
	$effect(() => {
		if (!cycleActive) return;
		const loopMs = cycleLoopMs ?? 0;
		const pauseMs = Math.max(5, $settingsStore.animated_loop_pause_seconds) * 1000;
		phase = "img";
		let cancelled = false;
		const timers: ReturnType<typeof setTimeout>[] = [];
		const later = (fn: () => void, ms: number) => {
			timers.push(setTimeout(fn, ms));
		};
		later(() => {
			if (cancelled) return;
			phase = "still";
			later(() => {
				if (!cancelled) phase = "img";
			}, pauseMs);
		}, loopMs);
		return () => {
			cancelled = true;
			timers.forEach(clearTimeout);
		};
	});

	// Paint the frozen first frame whenever the bitmap lands.
	$effect(() => {
		const b = bitmap;
		const c = canvasEl;
		if (!b || !c || c.width === b.width) return;
		c.width = b.width;
		c.height = b.height;
		c.getContext("2d")?.drawImage(b, 0, 0);
	});

	function handleLoad(e: Event) {
		const img = e.currentTarget as HTMLImageElement | null;
		if (img?.naturalWidth && img?.naturalHeight) {
			ondecode?.({ w: img.naturalWidth, h: img.naturalHeight });
		}
	}

	function togglePlay(e: Event) {
		if (!overlay) return;
		e.preventDefault();
		e.stopPropagation();
		playing = !playing;
	}
</script>

<span
	class="ai-root ai-{mode}"
	class:overlay
	style={mode === "avatar" ? `width: ${size}px; height: ${size}px; ${style ?? ""}` : style}
>
	{#if !effectiveSrc}
		<span class="ai-placeholder {cls}" style={style} aria-label={alt}></span>
	{:else if showImg}
		<img
			class="ai-media {cls}"
			class:avatar-pic={mode === "avatar"}
			src={effectiveSrc}
			{alt}
			{title}
			{loading}
			style={style}
			onload={handleLoad}
			onerror={onerror}
		/>
	{:else if bitmap}
		<canvas
			bind:this={canvasEl}
			class="ai-media {cls}"
			class:avatar-pic={mode === "avatar"}
			style={style}
			{title}
			aria-label={alt}
		></canvas>
	{:else if animated && frozen && !infoFailed}
		<!-- first frame still decoding — hold the reserved box, never flash
		     the full animation for a frozen preference -->
		<span
			class="ai-placeholder {cls}"
			style={mode === "avatar" ? `width: ${size}px; height: ${size}px; ${style ?? ""}` : style}
			aria-label={alt}
		></span>
	{:else}
		<!-- static source, or probing failed (legacy heuristic said animated):
		     a plain <img> is the honest render -->
		<img
			class="ai-media {cls}"
			class:avatar-pic={mode === "avatar"}
			src={effectiveSrc}
			{alt}
			{title}
			{loading}
			style={style}
			onload={handleLoad}
			onerror={onerror}
		/>
	{/if}
	{#if overlay && !showImg}
		<button
			type="button"
			class="ai-play"
			title="Play animation"
			aria-label="Play animation"
			onclick={togglePlay}
		>
			<i class="ph ph-play" aria-hidden="true"></i>
		</button>
	{:else if overlay && showImg}
		<button
			type="button"
			class="ai-play"
			title="Pause animation"
			aria-label="Pause animation"
			onclick={togglePlay}
		>
			<i class="ph ph-pause" aria-hidden="true"></i>
		</button>
	{/if}
</span>

<style>
	.ai-root {
		position: relative;
		display: inline-block;
		line-height: 0;
	}

	/* mode class is "ai-avatar" (NOT the bare "avatar" token): global/theme
	   ".avatar" rules (initials-chip sizing, box-shadow rings) must never
	   style image avatars — they haloed rail/DM chips with accent rings. */
	.ai-root.ai-avatar {
		display: inline-flex;
		/* never shrink inside cramped flex rows — shrinking width-only turned
		   the clip circle into an elongated oval (chatbox report) */
		flex-shrink: 0;
		/* square guard: percentage-sized callers (UserAvatar's 100%/100% of a
		   square wrap) stay circular; unsized callers get the size prop inline
		   on the root, never width:100% of a row (that rendered giant blank
		   squares in the sidebar) */
		aspect-ratio: 1;
		/* zoom-crop clip: the scaled artwork below is cut to the circle here */
		overflow: hidden;
		border-radius: var(--rounded-full, 9999px);
	}

	/* Avatar zoom-crop (2026-10, "orange rings" fix): many user avatar packs
	   ship decorative circular frames baked into the image (flame/red rings
	   at the artwork's edge). Scale the artwork inside the clipped circle so
	   edge frames fall OUTSIDE the crop. Tune with --avatar-zoom (1 = off). */
	.ai-media.avatar-pic {
		transform: scale(var(--avatar-zoom, 1.2));
		transform-origin: center;
	}

	.ai-media {
		display: block;
	}

	/* avatar circles: match UserAvatar's .user-avatar-pic treatment.
	   NO background here — a filled disc behind transparent avatar
	   artwork reads as a "small background" box (the artwork's own
	   transparency must show the page through, like a plain <img>). */
	.ai-media.avatar-pic {
		border-radius: var(--rounded-full, 9999px);
		object-fit: cover;
		flex-shrink: 0;
	}

	.ai-placeholder {
		display: block;
		background: var(--bg-elevated);
	}

	.ai-placeholder.avatar-pic {
		border-radius: var(--rounded-full, 9999px);
	}

	/* play/pause overlay for frozen chat images */
	.ai-play {
		position: absolute;
		top: 6px;
		left: 6px;
		width: 26px;
		height: 26px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border: none;
		border-radius: 50%;
		background: rgba(8, 10, 14, 0.72);
		color: #fff;
		font-size: 14px;
		cursor: pointer;
		padding: 0;
		transition: background 0.15s, transform 0.15s;
	}

	.ai-play:hover {
		background: rgba(8, 10, 14, 0.9);
		transform: scale(1.06);
	}
</style>
