<!--
	BarChart — the enterprise chart primitive (DESIGN.md `chart-bar`).

	CSS-only, fully theme-aware: bars gradient from --accent-dim to --accent,
	track --bg-highlight, labels label-sm tertiary, values tabular. The
	highlighted column (today / selected) renders at full opacity; the rest
	rest at 55% and rise to full on hover. Zero values render a stub so the
	rhythm of empty days stays readable.
-->
<script lang="ts">
	export interface BarChartPoint {
		/** Short axis label (e.g. "Mo", "03"). */
		label: string;
		value: number;
		/** Full-accent column (today / selected day). */
		highlight?: boolean;
		/** Longer text for the hover tooltip (defaults to the formatted value). */
		title?: string;
	}

	interface Props {
		points: BarChartPoint[];
		/** Chart height in px (bars + labels). */
		height?: number;
		/** Value formatter for the hover tooltip. */
		format?: (value: number) => string;
		/** Shown when every value is 0. */
		emptyLabel?: string;
	}

	let { points, height = 72, format = (n) => String(n), emptyLabel = "No data yet" }: Props =
		$props();

	const max = $derived(Math.max(1, ...points.map((p) => p.value)));
	const allEmpty = $derived(points.every((p) => p.value <= 0));
</script>

<div class="bar-chart" style="--chart-h: {height}px" role="img" aria-label="Bar chart">
	{#if allEmpty}
		<div class="bc-empty">{emptyLabel}</div>
	{:else}
		<div class="bc-row">
			{#each points as p, i (i)}
				{@const pct = Math.round((p.value / max) * 100)}
				<div
					class="bc-col"
					class:dim={!p.highlight && p.value > 0}
					title={p.title ?? `${p.label}: ${format(p.value)}`}
				>
					<div class="bc-bar-area">
						<div
							class="bc-bar"
							class:zero={p.value <= 0}
							style="height: {p.value > 0 ? Math.max(pct, 6) : 3}%"
						></div>
					</div>
					<span class="bc-label" class:bc-label-sparse={points.length > 14 && i % Math.ceil((points.length - 1) / 6) !== 0 && i !== points.length - 1}>{p.label}</span>
				</div>
			{/each}
		</div>
	{/if}
</div>

<style>
	.bar-chart {
		width: 100%;
	}

	.bc-row {
		display: flex;
		align-items: flex-end;
		gap: 4px;
		height: calc(var(--chart-h) + 16px);
	}

	.bc-col {
		flex: 1 1 0;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 3px;
		height: 100%;
	}

	.bc-bar-area {
		flex: 1;
		display: flex;
		align-items: flex-end;
		background: linear-gradient(to top, var(--bg-highlight, rgba(127, 127, 127, 0.1)), transparent 70%);
		border-radius: var(--rounded-xs, 3px) var(--rounded-xs, 3px) 0 0;
		min-height: 0;
	}

	.bc-bar {
		width: 100%;
		border-radius: var(--rounded-xs, 3px) var(--rounded-xs, 3px) 0 0;
		background: linear-gradient(to top, var(--accent-dim, rgba(110, 86, 207, 0.3)), var(--accent, #6e56cf));
		transition: height 0.35s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.15s;
	}

	.bc-bar.zero {
		background: var(--bg-highlight, rgba(127, 127, 127, 0.15));
	}

	.bc-col.dim .bc-bar {
		opacity: 0.55;
	}

	.bc-col:hover .bc-bar {
		opacity: 1;
	}

	.bc-label {
		font-size: var(--text-label-sm, 0.625rem);
		color: var(--text-tertiary);
		text-align: center;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		line-height: 1.3;
	}

	.bc-col:has(.bc-bar:not(.zero)) .bc-label {
		color: var(--text-secondary);
	}

	.bc-empty {
		height: calc(var(--chart-h) + 16px);
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: var(--text-body-sm, 0.75rem);
		color: var(--text-tertiary);
		border: 1px dashed var(--border-subtle);
		border-radius: var(--rounded-sm, 4px);
	}

	@media (max-width: 767px) {
		/* Dense daily charts retain every bar and tooltip; fewer axis labels
		   give the remaining dates enough room to stay legible. */
		.bc-label-sparse { visibility: hidden; }
		.bc-label { overflow: visible; }
	}
</style>
