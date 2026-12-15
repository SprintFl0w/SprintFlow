<script lang="ts">
	/** SCRATCH design-review route — not committed. Renders the five progress
	 *  levels of the composite topic badge in both shapes, fixed status
	 *  (🛠️ In Progress) and fixed priority (urgent/red) so ONLY progress varies. */
	import TopicStatusBadge from "$lib/components/sidebar/TopicStatusBadge.svelte";
	import type { BadgeShape } from "$lib/components/sidebar/topic-badge-shape.svelte";

	const SHAPES: BadgeShape[] = ["circle", "square"];
	const PRIORITIES = ["urgent", "high", "normal", "low", "trivial"];

	const LEVELS = [
		{ progress: "empty", pct: 0 },
		{ progress: "started", pct: 25 },
		{ progress: "progressing", pct: 50 },
		{ progress: "mostly_done", pct: 75 },
		{ progress: "complete", pct: 100 },
	];
</script>

<div class="wrap">
	{#each SHAPES as shape}
		<div class="card">
			<h2>{shape === "circle" ? "Design 1 — circle (quarter-dashes)" : "Design 2 — square (side-dashes)"}</h2>
			{#each LEVELS as lv}
				<div class="row">
					<TopicStatusBadge status="in_progress" progress={lv.progress} priority="urgent" {shape} />
					<span class="lbl">{lv.progress}</span>
					<span class="pct">{lv.pct}%</span>
				</div>
			{/each}
			<h2 class="sub">— same dashes, every priority color (at progressing) —</h2>
			<div class="row">
				{#each PRIORITIES as p}
					<div class="chip">
						<TopicStatusBadge status="in_progress" progress="progressing" priority={p} {shape} />
					</div>
				{/each}
				<span class="pct">urgent · high · normal · low · trivial</span>
			</div>
		</div>
	{/each}
</div>

<style>
	.wrap {
		display: flex;
		gap: 28px;
		padding: 28px;
	}
	.card {
		background: var(--bg-surface);
		border: 1px solid var(--border);
		border-radius: 10px;
		padding: 16px 20px;
	}
	h2 {
		font-size: 13px;
		color: var(--text-primary);
		margin: 0 0 12px;
	}
	.row {
		display: flex;
		align-items: center;
		gap: 10px;
		padding: 6px 0;
	}
	.lbl {
		font-size: 12.5px;
		color: var(--text-primary);
		min-width: 92px;
	}
	.pct {
		font-size: 11px;
		color: var(--text-tertiary);
	}
	.sub {
		margin-top: 14px;
		color: var(--text-tertiary);
		font-weight: 400;
	}
	.chip {
		display: inline-flex;
		padding-right: 8px;
	}
</style>
