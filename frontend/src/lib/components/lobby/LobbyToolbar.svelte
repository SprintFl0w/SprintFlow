<script lang="ts">
	/**
	 * LobbyToolbar — the lobby's header/toolbar strip, extracted from
	 * StreamLobby.svelte (phase-3 modularization).
	 *
	 * 2026-12 classroom declutter: the filter chips + narrow dropdown
	 * collapse under ONE ⚙ toggle (default CLOSED — the lobby leads with
	 * the live status, not nine buttons). The call button + live pill
	 * stay permanently visible.
	 */
	import Select from "$lib/components/Select.svelte";
	import type { Topic } from "$lib/types";
	import { FILTER_KEYS, FILTER_META, type FeedTopic } from "./lobby-helpers";
	import type { LobbyState } from "./lobby-state.svelte";
	import type { LobbyCalls } from "./lobby-calls.svelte";

	interface Props {
		/** Shared lobby state — filters / narrowing / live toggle. */
		lobby: LobbyState;
		/** Call state machine (liveCount, raid, hold detection). */
		calls: LobbyCalls;
		/** Stream topics for the narrow dropdown. */
		topics: Topic[];
		/** Feed-only topics as narrow-dropdown fallback. */
		feedTopics: FeedTopic[];
	}

	let { lobby, calls, topics, feedTopics }: Props = $props();

	// Collapsed by default — the lobby leads with live status. Filters are
	// power-user controls; one click reveals them.
	let filtersOpen = $state(false);
</script>

<div class="lobby-toolbar">
	<button
		class="chip"
		class:on={filtersOpen}
		onclick={() => (filtersOpen = !filtersOpen)}
		title={filtersOpen ? "Hide filters" : "Filter the activity feed"}
	>
		<i class="ph ph-funnel"></i>
		Filters
	</button>
	{#if filtersOpen}
		<button
			class="chip"
			class:on={lobby.allOn}
			onclick={() => {
				lobby.setFilters({ messages: true, status: true, sprint: true, transcripts: true });
			}}
			title="Show every activity type"
		>
			All activity
		</button>
		{#each FILTER_KEYS as key (key)}
			{@const k = key}
			<button
				class="chip"
				class:on={lobby.filters[k]}
				onclick={() => lobby.setFilters({ ...lobby.filters, [k]: !lobby.filters[k] })}
			>
				<i class="ph {FILTER_META[k].icon}"></i>
				{FILTER_META[k].label}
			</button>
		{/each}
		<Select
			class="narrow-sel"
			searchable
			value={lobby.narrowTopicId ?? ""}
			controlled
			size="sm"
			align="right"
			placeholder="Narrow: all topics"
			emptyText="No topics match"
			ariaLabel="Narrow the lobby to one topic"
			title="Narrow the lobby to one topic"
			options={[
				{ value: "", label: "Narrow: all topics" },
				...topics.map((t) => ({ value: t.id, label: t.subject })),
				...feedTopics
					.filter((ft) => !topics.some((t) => t.id === ft.id))
					.map((ft) => ({ value: ft.id, label: ft.subject })),
			]}
			onchange={(v) => (v ? lobby.narrow(v as string) : lobby.clearNarrow())}
		/>
	{/if}
	<span class="spacer"></span>
	<div class="call-actions" class:live={calls.liveCount > 0 && !calls.own}>
		{#if calls.liveCount > 0}
			<span class="call-live-pill" title="{calls.liveCount} in call">
				{calls.live?.mode === 'meeting' ? 'Ongoing meeting' : 'Ongoing call'} · {calls.liveCount}
			</span>
		{/if}
		{#if calls.raidNotified !== null}
			<span class="raid-rung" title="Raid ring sent">🔊 {calls.raidNotified} rung</span>
		{/if}
		{#if calls.available}
			<button
				class="call-btn"
				class:holding={calls.holdPending === 'meeting'}
				title={calls.own
					? "You're in this meeting"
					: "Click: lobby meeting (mic · camera · screen share) · Hold: RAID — ring everyone"}
				disabled={calls.callStarting || calls.raidStarting || calls.own}
				onpointerdown={() => calls.holdStart('meeting')}
				onpointerup={calls.holdEnd}
				onpointerleave={calls.holdEnd}
				onpointercancel={calls.holdEnd}
				oncontextmenu={(e) => e.preventDefault()}
				onclick={() => calls.callClick('meeting')}
			><span class="ph ph-video-camera"></span></button>
		{:else}
			<button
				class="call-btn raid"
				title="Raid call — ring everyone subscribed to this lobby"
				disabled={calls.raidStarting}
				oncontextmenu={(e) => e.preventDefault()}
				onclick={() => calls.startRaid('meeting')}
			><span class="ph ph-megaphone"></span></button>
		{/if}
		<button class="live-toggle" class:on={lobby.live} onclick={() => lobby.toggleLive()}>
			<span class="dot"></span>
			<span>{lobby.live ? "Live" : "Paused"}</span>
		</button>
	</div>
</div>

<style>
	.lobby-toolbar {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 8px 16px;
		flex-wrap: wrap;
	}
	.chip {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 10.5px;
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
		border-radius: 6px;
		padding: 5px 10px;
		cursor: pointer;
		user-select: none;
		transition: all 0.15s;
	}
	.chip:hover {
		color: var(--text-primary);
		border-color: var(--text-tertiary);
	}
	/* Filter chips: all-on is the DEFAULT state, so "on" must be the calm
	   one — no accent fill, no bold. A chip that is OFF (something excluded)
	   dims instead; the absence reads, not a wall of lit buttons. */
	.chip.on {
		color: var(--text-primary);
	}

	.chip:not(.on) {
		color: var(--text-tertiary);
		opacity: 0.6;
	}

	.chip:not(.on):hover {
		opacity: 1;
	}
	.chip i {
		font-size: 11px;
	}
	.spacer {
		flex: 1;
	}
	/* The reusable (searchable) Select trigger for the narrow filter —
	   scoped styles can't reach child-component markup, hence :global. */
	:global(.sf-select.narrow-sel) {
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-secondary);
		font-size: 10.5px;
		max-width: 230px;
	}
	:global(.sf-select.narrow-sel):focus-visible {
		border-color: var(--border-focus);
	}
	.call-actions {
		display: flex;
		align-items: center;
		gap: 6px;
	}

	/* Call buttons stay QUIET — same visual weight as every other toolbar
	   control. They are not "on" just because calling exists; the ● N pill
	   (rendered only while a call is actually live) is the live signal.
	   Accent appears on hover, when the user is about to call. */
	.call-btn {
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		border-radius: 8px;
		cursor: pointer;
		color: var(--text-secondary);
		font-size: 15px;
		line-height: 1;
		padding: 5px 8px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		transition: border-color 0.15s, background 0.15s, box-shadow 0.15s;
	}

	.call-btn:hover:not(:disabled) {
		color: var(--accent);
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 10%, transparent);
	}

	.call-btn:disabled {
		opacity: 0.5;
		cursor: wait;
	}

	/* CALL-LIVE case (needed): while a call is actually live in this lobby,
	   the button glows — state signal, not idle decoration. Idle stays quiet. */
	.call-actions.live .call-btn {
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 18%, transparent);
		animation: call-btn-glow 2s ease-in-out infinite;
	}

	@keyframes call-btn-glow {
		0%,
		100% {
			box-shadow: 0 0 6px color-mix(in srgb, var(--accent) 25%, transparent);
		}
		50% {
			box-shadow: 0 0 12px color-mix(in srgb, var(--accent) 55%, transparent);
		}
	}

	/* Long-press → raid: fill the button while the hold is pending */
	.call-btn.holding {
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 25%, var(--bg-highlight));
		animation: raid-hold 0.6s linear forwards;
	}
	@keyframes raid-hold {
		from {
			box-shadow: inset 0 0 0 0 var(--accent);
		}
		to {
			box-shadow: inset 0 -100% 0 0 color-mix(in srgb, var(--accent) 45%, transparent);
		}
	}

	.raid-rung {
		font-size: 11px;
		color: var(--text-secondary);
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 2px 8px;
		white-space: nowrap;
	}

	.call-live-pill {
		color: var(--accent);
		font-size: 11px;
		font-weight: 600;
		background: color-mix(in srgb, var(--accent) 14%, transparent);
		border-radius: 999px;
		padding: 2px 8px;
	}

	.live-toggle {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 10.5px;
		border-radius: 6px;
		padding: 5px 10px;
		cursor: pointer;
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
		background: var(--bg-surface);
		user-select: none;
	}
	.live-toggle .dot {
		width: 7px;
		height: 7px;
		border-radius: 50%;
		background: var(--text-tertiary);
	}
	/* Live/paused is the toggle's DEFAULT state — keep the pill quiet (plain
	   border + secondary text). The small dot carries the state: green when
	   live, grey when paused. No green border, no glow. */
	.live-toggle.on {
		color: var(--text-secondary);
		border-color: var(--border-default);
	}
	.live-toggle.on .dot {
		background: var(--status-completed);
	}

	/* Keep all filters and call controls visible without a sideways scroll. */
	@media (max-width: 767px) {
		.lobby-toolbar {
			flex-wrap: wrap;
			padding: 6px 12px;
			gap: 6px;
		}
		.spacer { display: none; }

		.chip {
			flex: 0 0 auto;
			min-height: var(--tap-min, 40px);
			font-size: 12px;
			padding: 0 12px;
		}

		.chip i {
			font-size: 12px;
		}

		:global(.sf-select.narrow-sel) {
			flex: 0 0 auto;
			min-height: var(--tap-min, 40px);
			max-width: 200px;
			font-size: 12px;
		}

		.call-actions {
			flex: 0 0 auto;
		}

		.call-btn {
			min-width: var(--tap-min, 40px);
			min-height: var(--tap-min, 40px);
			font-size: 17px;
		}

		.call-live-pill,
		.raid-rung {
			flex: 0 0 auto;
			font-size: 11px;
			padding: 4px 9px;
		}

		.live-toggle {
			flex: 0 0 auto;
			min-height: var(--tap-min, 40px);
			font-size: 12px;
			padding: 0 12px;
		}
	}
</style>
