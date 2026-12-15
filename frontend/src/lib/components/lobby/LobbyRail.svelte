<script lang="ts">
	/**
	 * LobbyRail — the "All-Seeing Eye" mini dashboard aside, extracted from
	 * StreamLobby.svelte (phase-3 modularization).
	 *
	 * Subscription explainer + omni channel echo, the stream pulse stats,
	 * busiest-topic bars (click narrows) and the "Who's here" presence rows.
	 * Its data derivations (pulse / busiest / live topics) moved here with
	 * the markup — the parent passes the raw inputs only.
	 */
	import type { Topic, TopicParticipantsInfo } from "$lib/types";
	import {
		busiestTopicsOf,
		computePulse,
		liveTopicsOf,
		personInitials,
		type FeedTopic,
	} from "./lobby-helpers";
	import type { LobbyState } from "./lobby-state.svelte";

	interface Props {
		streamId: string;
		lobby: LobbyState;
		topics: Topic[];
		/** Parent rollup of topic statuses (pulse falls back to topics). */
		stats?: { total: number; inProgress: number; done: number };
		participantsInfo?: Record<string, TopicParticipantsInfo>;
		feedTopics: FeedTopic[];
	}

	let {
		streamId,
		lobby,
		topics,
		stats = undefined,
		participantsInfo = {},
		feedTopics,
	}: Props = $props();

	function subjectFor(topicId: string): string {
		return (
			topics.find((t) => t.id === topicId)?.subject ??
			feedTopics.find((t) => t.id === topicId)?.subject ??
			topicId.slice(0, 8)
		);
	}

	const pulse = $derived(computePulse(stats, topics));

	/** Busiest topics by message count across the loaded feed. */
	const busiestTopics = $derived(busiestTopicsOf(lobby.items));

	/** Topics with known participants (presence-ish), busiest first. */
	const liveTopics = $derived(liveTopicsOf(participantsInfo, subjectFor));
</script>

<!-- All-Seeing Eye rail — the stream's mini dashboard -->
<aside class="rail">
	<h3><i class="ph ph-eye"></i> ALL-SEEING EYE</h3>

	<div class="card">
		<div class="sub-line"><span class="dot"></span>Subscribed by default</div>
		<div class="sub-note">
			You receive every message, status flip and sprint event from
			<b>all</b> child topics — no joining required.
		</div>
		<div class="sub-chan">ws/omni/stream/{streamId.slice(0, 8)}…</div>
	</div>

	<div class="card">
		<div class="sub-line" style="margin-bottom:8px">
			<i class="ph ph-activity" style="font-size:11px"></i> Stream pulse
		</div>
		<div class="pulse-grid">
			<div class="stat">
				<span class="stat-n">{pulse.total}</span>
				<span class="stat-l">topics</span>
			</div>
			<div class="stat">
				<span class="stat-n" style="color:var(--status-in-progress)">{pulse.inProgress}</span>
				<span class="stat-l">in progress</span>
			</div>
			<div class="stat">
				<span class="stat-n" style="color:var(--status-completed)">{pulse.done}</span>
				<span class="stat-l">done</span>
			</div>
		</div>
		<div class="sub-note" style="margin-top:8px">
			{lobby.items.length} recent items loaded · {lobby.total} total
			{#if lobby.narrowTopicId}
				· narrowed to one topic
			{/if}
		</div>
	</div>

	{#if busiestTopics.length > 0}
		<div class="card">
			<div class="sub-line" style="margin-bottom:6px">
				<i class="ph ph-chart-bar" style="font-size:11px"></i> Busiest topics
			</div>
			{#each busiestTopics as bt (bt.id)}
				<div class="bar-row">
					<div class="bar-top">
						<button
							type="button"
							class="t"
							onclick={() => lobby.narrow(bt.id)}
							title={subjectFor(bt.id)}
						>
							{subjectFor(bt.id)}
						</button>
						<span>{bt.count}</span>
					</div>
					<div class="bar"><i style="width:{bt.pct}%"></i></div>
				</div>
			{/each}
		</div>
	{/if}

	{#if liveTopics.length > 0}
		<div class="card">
			<div class="sub-line" style="margin-bottom:4px">
				<i class="ph ph-users-three" style="font-size:11px"></i> Who's here
			</div>
			{#each liveTopics as lt (lt.id)}
				<div class="live-row">
					<button type="button" class="t" onclick={() => lobby.narrow(lt.id)} title={lt.subject}>
						{lt.subject}
					</button>
					<span class="avs">
						{#each lt.people.slice(0, 3) as person, pi (person.id)}
							<span class="a" class:ring={pi === 0} title={person.name ?? person.email ?? ""}>
								{personInitials(person.name, person.email)}
							</span>
						{/each}
						{#if lt.people.length > 3}
							<span class="a more">+{lt.people.length - 3}</span>
						{/if}
					</span>
				</div>
			{/each}
		</div>
	{/if}
</aside>

<style>
	.rail {
		width: 250px;
		min-width: 250px;
		border-left: 1px solid var(--border-subtle);
		padding: 14px;
		overflow-y: auto;
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	/* Compact mode: focused reading — the rail steps aside so the centered
	   880px column matches chat's compact layout exactly. (.lobby.compact is
	   the parent's root class, hence the partial :global.) */
	:global(.lobby.compact) .rail {
		display: none;
	}
	.rail h3 {
		font-size: 9px;
		letter-spacing: 0.12em;
		color: var(--text-tertiary);
		font-weight: 700;
		display: flex;
		align-items: center;
		gap: 7px;
	}
	.rail h3 i {
		font-size: 12px;
		color: var(--tag-text-accent);
	}
	.card {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 9px;
		padding: 11px 12px;
	}
	.sub-line {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 10.5px;
		color: var(--text-primary);
		font-weight: 700;
	}
	.sub-line .dot {
		width: 8px;
		height: 8px;
		border-radius: 50%;
		background: var(--status-completed);
		box-shadow: 0 0 8px var(--status-completed);
		flex-shrink: 0;
	}
	.sub-note {
		margin-top: 7px;
		font-size: 9.5px;
		color: var(--text-tertiary);
		line-height: 1.55;
	}
	.sub-chan {
		margin-top: 8px;
		font-size: 9.5px;
		color: var(--tag-text-accent);
		background: var(--accent-dim);
		border: 1px solid rgba(110, 86, 207, 0.3);
		border-radius: 6px;
		padding: 3px 8px;
		display: inline-block;
		word-break: break-all;
	}

	/* Stream pulse */
	.pulse-grid {
		display: flex;
		gap: 8px;
	}
	.stat {
		flex: 1;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 7px;
		padding: 7px 6px;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 2px;
	}
	.stat-n {
		font-size: 15px;
		font-weight: 700;
		color: var(--text-primary);
		line-height: 1;
	}
	.stat-l {
		font-size: 8.5px;
		color: var(--text-tertiary);
		white-space: nowrap;
	}

	/* Busiest bars */
	.bar-row {
		padding: 5px 0;
	}
	.bar-top {
		display: flex;
		justify-content: space-between;
		gap: 8px;
		font-size: 10px;
		margin-bottom: 4px;
	}
	.bar-top .t {
		color: var(--text-secondary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		max-width: 160px;
		cursor: pointer;
		background: none;
		border: none;
		padding: 0;
		font: inherit;
		text-align: left;
	}
	.bar-top .t:hover {
		color: var(--tag-text-accent);
	}
	.bar {
		height: 5px;
		border-radius: 3px;
		background: var(--bg-highlight);
		overflow: hidden;
	}
	.bar i {
		display: block;
		height: 100%;
		border-radius: 3px;
		background: var(--accent);
	}

	/* Who's here */
	.live-row {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 6px 0;
		border-bottom: 1px solid var(--border-subtle);
		font-size: 10.5px;
	}
	.live-row:last-child {
		border-bottom: none;
	}
	.live-row .t {
		flex: 1;
		min-width: 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		color: var(--text-secondary);
		cursor: pointer;
		background: none;
		border: none;
		padding: 0;
		font: inherit;
		text-align: left;
	}
	.live-row .t:hover {
		color: var(--tag-text-accent);
	}
	.avs {
		display: flex;
		flex-shrink: 0;
	}
	.avs .a {
		width: 20px;
		height: 20px;
		border-radius: 6px;
		background: var(--accent);
		color: var(--text-inverse);
		font-size: 8px;
		font-weight: 700;
		display: flex;
		align-items: center;
		justify-content: center;
		border: 2px solid var(--bg-surface);
		margin-left: -7px;
	}
	.avs .a:first-child {
		margin-left: 0;
	}
	.avs .a.ring {
		box-shadow: 0 0 0 1.5px var(--status-completed);
	}
	.avs .a.more {
		background: var(--bg-highlight);
		color: var(--text-secondary);
	}

	@media (max-width: 1100px) {
		.rail {
			display: none;
		}
	}
</style>
