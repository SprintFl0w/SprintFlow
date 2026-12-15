<script lang="ts">
	/**
	 * TopicStatusBadge — ONE compact glyph that carries status + progress +
	 * priority for a topic row (sidebar design review, 2026-10).
	 *
	 * Reading of the badge (mirrors the concept references):
	 *   • center emoji = STATUS  (the house emojis ☀️ 🛠️ 🔳 ✅ 🚫 ❌)
	 *   • dashed border = PROGRESS completion — FOUR dashes, each worth 25%
	 *     (empty 0 · started 1 · progressing 2 · mostly_done 3 · complete 4)
	 *   • dash color = PRIORITY (PRIORITY_META colors; unlit dashes keep the
	 *     same color at low alpha so priority reads even at 0%)
	 *
	 * Built with pure CSS (no SVG):
	 *   "circle" — conic-gradient ring (one 74° dash + 16° gap per quarter,
	 *     starting at 12 o'clock) carved to a ring by a radial-gradient mask
	 *   "square" — four rounded side-bars; each SIDE is one 25% dash,
	 *     completing top → right → bottom → left (the same clockwise sweep)
	 *
	 * The cell is 20px (grew from the old 16px glyph per design review) so
	 * the emoji keeps visible padding inside the dashed border.
	 */
	import {
		getStatusEmoji,
		normalizePriority,
		normalizeProgress,
		normalizeStatus,
		PRIORITY_META,
		PROGRESS_META,
		STATUS_META,
	} from "$lib/utils/emoji-utils";
	import type { BadgeShape } from "./topic-badge-shape.svelte";

	interface Props {
		priority?: string | null;
		progress?: string | null;
		status?: string | null;
		shape?: BadgeShape;
		/** COMPLETED-group rows dim their content (never the row). */
		dimmed?: boolean;
	}

	let { priority, progress, status, shape = "circle", dimmed = false }: Props = $props();

	/** Categorical progress → how many 25% dashes are lit (0..4). */
	const DASH_COUNT: Record<string, number> = {
		empty: 0,
		started: 1,
		progressing: 2,
		mostly_done: 3,
		complete: 4,
	};

	/** Angular gap between circle dashes (a 90° quarter = dash + gap). */
	const GAP_DEG = 16;

	const statusKey = $derived(normalizeStatus(status));
	const progressKey = $derived(normalizeProgress(progress));
	const priorityKey = $derived(normalizePriority(priority));

	const emoji = $derived(STATUS_META[statusKey]?.emoji ?? getStatusEmoji(status ?? undefined));
	const statusLabel = $derived(STATUS_META[statusKey]?.label ?? statusKey);
	const progressLabel = $derived((PROGRESS_META[progressKey] ?? PROGRESS_META.empty).label);
	const priorityMeta = $derived(PRIORITY_META[priorityKey] ?? PRIORITY_META.normal);
	const color = $derived(priorityMeta.color);
	const dashes = $derived(DASH_COUNT[progressKey] ?? 0);

	/** Unlit dash: the SAME priority color, low alpha — the frame still says
	 *  "this is an urgent task" before any work started. */
	const trackColor = $derived(`color-mix(in srgb, ${color} 32%, transparent)`);

	/** Circle ring: 4 × (dash, gap) segments from 12 o'clock, clockwise. */
	const ringBg = $derived.by(() => {
		const segs: string[] = [];
		for (let i = 0; i < 4; i++) {
			const s = i * 90;
			const d = s + (90 - GAP_DEG);
			segs.push(`${i < dashes ? color : trackColor} ${s}deg ${d}deg`);
			segs.push(`transparent ${d}deg ${s + 90}deg`);
		}
		return `conic-gradient(from -90deg, ${segs.join(", ")})`;
	});

	function side(n: number): string {
		return n <= dashes ? color : trackColor;
	}

	const label = $derived(
		`Status: ${statusLabel} · Progress: ${progressLabel} · Priority: ${priorityMeta.label}`,
	);
</script>

<span class="tbadge" class:dimmed role="img" aria-label={label} title={label} data-shape={shape}>
	{#if shape === "square"}
		<!-- four sides = four 25% dashes; sweep top → right → bottom → left.
		     `lit` is asserted by the E2E — the unlit bars compute as
		     color(srgb …/0.32), which string-alpha checks can't parse -->
		<span class="side top" class:lit={dashes >= 1} style:background={side(1)}></span>
		<span class="side right" class:lit={dashes >= 2} style:background={side(2)}></span>
		<span class="side bottom" class:lit={dashes >= 3} style:background={side(3)}></span>
		<span class="side left" class:lit={dashes >= 4} style:background={side(4)}></span>
	{:else}
		<span class="ring" style:background={ringBg}></span>
	{/if}
	<span class="glyph" aria-hidden="true">{emoji}</span>
</span>

<style>
	/* Fixed glyph cell — grew 16→20px for the dashed frame so the status
	   emoji keeps clear padding inside the border (design review). Rows
	   still render one line; the sidebar column stays aligned. */
	.tbadge {
		position: relative;
		width: 20px;
		height: 20px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
		--th: 2px; /* dash thickness (2026-10: 3 → 2px, user trial) */
	}

	.tbadge.dimmed {
		opacity: 0.62;
	}

	/* ── circle: conic-gradient ring carved by a radial mask ─────────────
	   Each of the 4 quarters carries one dash (74°) + a 16° gap, so one
	   dash = exactly 25% progress. The mask keeps only the outer --th
	   ring; the gaps let the row background through. */
	.ring {
		position: absolute;
		inset: 0;
		border-radius: 50%;
		-webkit-mask: radial-gradient(
			farthest-side,
			transparent calc(100% - var(--th)),
			#000 calc(100% - var(--th))
		);
		mask: radial-gradient(
			farthest-side,
			transparent calc(100% - var(--th)),
			#000 calc(100% - var(--th))
		);
	}

	/* ── square: each SIDE is one dash (25%) ──────────────────────────────
	   Corner padding comes from the 18% inset on the shared axis, which
	   also keeps the sweep direction readable clockwise. */
	.side {
		position: absolute;
		border-radius: 999px;
	}

	.side.top {
		top: 0;
		left: 18%;
		right: 18%;
		height: var(--th);
	}

	.side.bottom {
		bottom: 0;
		left: 18%;
		right: 18%;
		height: var(--th);
	}

	.side.left {
		left: 0;
		top: 18%;
		bottom: 18%;
		width: var(--th);
	}

	.side.right {
		right: 0;
		top: 18%;
		bottom: 18%;
		width: var(--th);
	}

	.glyph {
		position: relative;
		font-size: 10px;
		line-height: 1;
	}

	/* square keeps a size smaller glyph — the flat top/bottom bars sit closer
	   to the emoji than the ring's inner circle, and the wide house emojis
	   (🛠️) would kiss the bars otherwise */
	.tbadge[data-shape="square"] .glyph {
		font-size: 9px;
	}
</style>
