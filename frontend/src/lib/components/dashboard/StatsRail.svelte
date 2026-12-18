<!--
	Stats strip — at-a-glance counters under the greeting.

	Horizontal row of compact tiles (icon + value + label). Every tile is
	derived from data the page already fetched; tiles emit focus events so
	clicking one scrolls to the matching widget. Colors follow the shared
	STATUS_META / PRIORITY_META palette (#F87171 danger, #FB923C warn,
	#34D399 success).
-->
<script lang="ts">
	interface Props {
		open?: number;
		overdue?: number;
		dueSoon?: number;
		blocked?: number;
		liveCalls?: number;
		onFocus?: (bucket: "overdue" | "today" | "week" | "blocked") => void;
	}

	let {
		open = 0,
		overdue = 0,
		dueSoon = 0,
		blocked = 0,
		liveCalls = 0,
		onFocus,
	}: Props = $props();
</script>

<section class="stats-rail" class:all-clear={overdue + dueSoon + blocked + open === 0} aria-label="Your stats">
	<button class="tile" class:hot={overdue > 0} class:zero={overdue === 0}>
		<i class="ph ph-alarm icon"></i>
		<span class="text">
			<span class="value">{overdue}</span>
			<span class="label">Overdue</span>
		</span>
	</button>
	<button class="tile" class:warm={dueSoon > 0} class:zero={dueSoon === 0}>
		<i class="ph ph-calendar-check icon"></i>
		<span class="text">
			<span class="value">{dueSoon}</span>
			<span class="label">Due this week</span>
		</span>
	</button>
	<button class="tile" class:hot={blocked > 0} class:zero={blocked === 0}>
		<i class="ph ph-prohibit icon"></i>
		<span class="text">
			<span class="value">{blocked}</span>
			<span class="label">Blocked</span>
		</span>
	</button>
	<button class="tile" class:zero={open === 0}>
		<i class="ph ph-list-checks icon accent"></i>
		<span class="text">
			<span class="value">{open}</span>
			<span class="label">Open — mine</span>
		</span>
	</button>
	<div class="tile static" class:live={liveCalls > 0} class:zero={liveCalls === 0} title="Live calls in your streams">
		<i class="ph ph-phone-call icon"></i>
		<span class="text">
			<span class="value">{liveCalls}</span>
			<span class="label">Live calls</span>
		</span>
	</div>
</section>

<style>
	.stats-rail {
		display: grid;
		grid-template-columns: repeat(5, minmax(0, 1fr));
		gap: 8px;
	}

	/* CONTAINER-KEYED (2026-12-18): the dashboard is the query container —
	   queries measure its CONTENT-BOX. 5 tiles need ≈830px; 3 need ≈470px. */
	@container dashhome (max-width: 880px) {
		.stats-rail {
			grid-template-columns: repeat(3, minmax(0, 1fr));
		}
	}

	@container dashhome (max-width: 500px) {
		.stats-rail {
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
	}

	.tile {
		display: flex;
		align-items: center;
		gap: 10px;
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		padding: 10px 14px;
		cursor: pointer;
		text-align: left;
		font: inherit;
		color: var(--text-primary);
		min-width: 0;
		transition: border-color 0.15s, background 0.15s;
	}

	.tile:hover:not(.static) {
		border-color: var(--border-default);
		background: var(--bg-elevated);
	}

	.tile.static {
		cursor: default;
	}

	.icon {
		font-size: 16px;
		color: var(--text-tertiary);
		flex-shrink: 0;
	}

	.tile .text {
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}

	.value {
		font-size: 15px;
		font-weight: var(--font-semibold, 500);
		font-variant-numeric: tabular-nums;
		color: var(--text-primary);
		line-height: 1.1;
	}

	.label {
		font-size: 10px;
		color: var(--text-tertiary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.tile.hot .icon,
	.tile.hot .value {
		color: #f87171;
	}

	.tile.warm .icon,
	.tile.warm .value {
		color: #fb923c;
	}

	.tile .icon.accent {
		color: var(--accent);
	}

	.tile.live .icon,
	.tile.live .value {
		color: #34d399;
	}

	/* ── T2 (2026-10): zero tiles recede — a full row of "0" spends the
	   best pixel band saying nothing. hot/warm/live states imply >0 so
	   they always keep full emphasis over the dim. ── */
	.tile.zero {
		opacity: 0.55;
	}

	.tile.zero .value,
	.tile.zero .icon {
		color: var(--text-tertiary);
	}

	.tile.zero:hover:not(.static) {
		opacity: 0.85;
	}

	/* Everything caught up: the whole rail quiets down to a glance. */
	.stats-rail.all-clear .tile {
		opacity: 0.4;
	}

	.stats-rail.all-clear .tile.live {
		opacity: 1;
	}
</style>
