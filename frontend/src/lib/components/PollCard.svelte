<!--
	PollCard.svelte — renders a reactions-powered poll topic's first message.

	The backend (/poll command) creates a `topic_type="poll"` topic whose
	first message lists keycap-numbered options; votes are message reactions
	with the option's emoji. Tallies are computed from the message's raw
	reactions, which the backend keeps fresh via reaction.added/removed
	realtime events — no refetch needed.

	Voting = toggling the option's emoji reaction (one vote per emoji).
-->
<script lang="ts">
	import type { Message, MessageReaction } from "$lib/types";

	interface Props {
		/** The poll topic's first message (contains the question + options). */
		message: Message;
		currentUserId: string;
		/** Toggle the given option emoji (add if absent, remove if mine). */
		ontoggle: (emoji: string) => void;
	}

	let { message, currentUserId, ontoggle }: Props = $props();

	// Must mirror backend app/lib/utils/polls.py POLL_OPTION_EMOJIS exactly.
	const OPTION_EMOJIS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣"];

	interface PollOption {
		emoji: string;
		label: string;
		count: number;
		mine: boolean;
	}

	function parsePoll(content: string): { question: string; options: { emoji: string; label: string }[] } {
		let question = "";
		const options: { emoji: string; label: string }[] = [];
		for (const rawLine of (content || "").split("\n")) {
			const line = rawLine.trim();
			if (!question) {
				if (line.startsWith("📊")) {
					question = line.replace(/^📊\s*/, "").replace(/^\*\+/, "").replace(/\*$/, "").trim();
				}
				continue;
			}
			const hit = OPTION_EMOJIS.find((e) => line.startsWith(e));
			if (hit) {
				const label = line.slice(hit.length).trim();
				if (label) options.push({ emoji: hit, label });
				continue;
			}
			if (line.startsWith("_") || line.startsWith("*")) break;
		}
		return { question, options };
	}

	const parsed = $derived(parsePoll(message.content || ""));
	const reactions = $derived<MessageReaction[]>(message.reactions ?? []);

	const tally = $derived.by(() => {
		const counts = new Map<string, { count: number; mine: boolean }>();
		for (const r of reactions) {
			const entry = counts.get(r.emoji) ?? { count: 0, mine: false };
			entry.count += 1;
			if (currentUserId && r.user_id === currentUserId) entry.mine = true;
			counts.set(r.emoji, entry);
		}
		return counts;
	});

	const rows = $derived<PollOption[]>(
		parsed.options.map((o) => {
			const t = tally.get(o.emoji);
			return { ...o, count: t?.count ?? 0, mine: t?.mine ?? false };
		}),
	);

	const totalVotes = $derived(rows.reduce((sum, r) => sum + r.count, 0));
	const maxCount = $derived(Math.max(1, ...rows.map((r) => r.count)));

	function vote(emoji: string) {
		ontoggle(emoji);
	}
</script>

<div class="poll-card" data-testid="poll-card">
	<div class="poll-head">
		<span class="poll-icon">📊</span>
		<span class="poll-question">{parsed.question || "Poll"}</span>
		<span class="poll-total">{totalVotes} vote{totalVotes === 1 ? "" : "s"}</span>
	</div>
	<div class="poll-options">
		{#each rows as row (row.emoji)}
			<button
				class="poll-option"
				class:mine={row.mine}
				onclick={() => vote(row.emoji)}
				title={row.mine ? "Click to take back your vote" : "Vote"}
				data-testid={"poll-option-" + row.emoji}
			>
				<span class="poll-emoji">{row.emoji}</span>
				<span class="poll-label">{row.label}</span>
				<span class="poll-bar-track">
					<span
						class="poll-bar"
						style="width: {Math.round((row.count / maxCount) * 100)}%"
					></span>
				</span>
				<span class="poll-count">{row.count}</span>
			</button>
		{/each}
	</div>
	<div class="poll-foot">Vote by clicking an option — one vote per option.</div>
</div>

<style>
	.poll-card {
		border: 1px solid var(--border, rgba(255, 255, 255, 0.08));
		background: var(--bg-surface, rgba(255, 255, 255, 0.03));
		border-radius: 10px;
		padding: 12px 14px;
		max-width: 460px;
		margin-top: 4px;
	}
	.poll-head {
		display: flex;
		align-items: baseline;
		gap: 8px;
		margin-bottom: 10px;
	}
	.poll-icon {
		font-size: 15px;
	}
	.poll-question {
		font-weight: 600;
		font-size: 13.5px;
		color: var(--text-primary, #f0f0f3);
		flex: 1;
	}
	.poll-total {
		font-size: 11px;
		color: var(--text-tertiary, #5c5f73);
		white-space: nowrap;
	}
	.poll-options {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.poll-option {
		display: flex;
		align-items: center;
		gap: 8px;
		width: 100%;
		border: 1px solid var(--border, rgba(255, 255, 255, 0.08));
		background: var(--bg-elevated, rgba(255, 255, 255, 0.02));
		border-radius: 8px;
		padding: 7px 10px;
		cursor: pointer;
		text-align: left;
		transition: border-color 120ms ease, background 120ms ease;
	}
	.poll-option:hover {
		border-color: var(--accent, #6e56cf);
	}
	.poll-option.mine {
		border-color: var(--accent, #6e56cf);
		background: color-mix(in srgb, var(--accent, #6e56cf) 14%, transparent);
	}
	.poll-emoji {
		font-size: 14px;
		width: 20px;
		text-align: center;
		flex: none;
	}
	.poll-label {
		font-size: 12.5px;
		color: var(--text-primary, #f0f0f3);
		flex: none;
		max-width: 55%;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.poll-bar-track {
		flex: 1;
		height: 6px;
		border-radius: 3px;
		background: var(--bg-highlight, rgba(255, 255, 255, 0.06));
		overflow: hidden;
	}
	.poll-bar {
		display: block;
		height: 100%;
		border-radius: 3px;
		background: var(--accent, #6e56cf);
		transition: width 220ms ease;
	}
	.poll-count {
		font-size: 11.5px;
		font-variant-numeric: tabular-nums;
		color: var(--text-secondary, #8b8fa3);
		width: 16px;
		text-align: right;
		flex: none;
	}
	.poll-foot {
		margin-top: 8px;
		font-size: 10.5px;
		color: var(--text-tertiary, #5c5f73);
	}
	@media (max-width: 767px) {
		.poll-head { display: grid; grid-template-columns: 20px minmax(0, 1fr); gap: 2px 8px; }
		.poll-question { min-width: 0; overflow-wrap: anywhere; }
		.poll-total { grid-column: 2; }
		.poll-option {
			display: grid;
			grid-template-columns: 20px minmax(0, 1fr) auto;
			gap: 4px 8px;
		}
		.poll-emoji { align-self: start; }
		.poll-label {
			grid-column: 2 / 4;
			max-width: none;
			min-width: 0;
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}
		.poll-bar-track { grid-column: 2; }
		.poll-count { grid-column: 3; }
	}
</style>
