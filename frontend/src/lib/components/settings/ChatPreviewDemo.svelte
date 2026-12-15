<!--
	ChatPreviewDemo — a miniature chat panel that renders a sample
	conversation under a given message-grouping × name-color mode.

	Used in Settings → Chat: EVERY option card carries its own mini demo
	so each choice previews itself, and the section hero renders the
	CURRENT combination live. The name coloring routes through the SAME
	senderNameStyle() helper the real chat uses, so the preview is
	truthful — what you see here is what the feed will do.
-->
<script lang="ts">
	import { senderNameStyle } from "$lib/components/chat/name-colors.svelte";
	import { avatarColor, initialsOf } from "$lib/utils/identity";
	import type { MessageGroupingMode } from "$lib/components/chat/message-grouping.svelte";
	import type { NameColorMode } from "$lib/components/chat/name-colors.svelte";

	interface Props {
		grouping: MessageGroupingMode;
		nameColors: NameColorMode;
		/** card = ultra-compact (fits inside an option card); full = the
		 *  section hero preview. */
		variant?: "card" | "full";
	}

	let { grouping, nameColors, variant = "card" }: Props = $props();

	// Sample cast — "You" first so the own-name treatment is obvious.
	const ME = "demo-self";
	interface Row {
		sender: string;
		name: string;
		text: string;
		time: string;
		runStart: boolean;
		/** Renders "@You" in the mention token (violet) — shows mentions
		 *  never collide with the self-name color in any mode. */
		mention?: boolean;
	}
	const ROWS: Row[] = [
		{ sender: "demo-ada", name: "Ada", text: "Morning — the deploy finished.", time: "09:41", runStart: true },
		{ sender: "demo-ada", name: "Ada", text: "The board looks clean now.", time: "09:41", runStart: false },
		{ sender: ME, name: "You", text: "Nice — checking it now.", time: "09:42", runStart: true },
		{ sender: "demo-ben", name: "Ben", text: "Picking up the follow-ups.", time: "09:44", runStart: true },
		{ sender: "demo-ben", name: "Ben", text: "", time: "09:45", runStart: false, mention: true },
	];

	const nameStyle = (row: Row) =>
		senderNameStyle(row.sender, row.sender === ME, false);

	/** Real merged/inline runs repeat the avatar once per run — the demo
	 *  mirrors that with a dot only on run starts. */
	const showAvatar = (row: Row) => grouping !== "off" && row.runStart;
	const showNameMeta = (row: Row) =>
		grouping === "off" || (grouping === "merged" ? true : row.runStart);
</script>

<div class="cvd cvd-{variant}" data-testid="chat-preview-demo">
	{#each ROWS as row (row.sender + row.time + row.text)}
		<div class="cvd-row" class:cont={grouping !== "off" && !row.runStart}>
			{#if showAvatar(row)}
				<span class="cvd-avatar" style="background: {avatarColor(row.sender)}">{initialsOf(row.name)}</span>
			{:else if grouping !== "off"}
				<span class="cvd-avatar-spacer"></span>
			{/if}
			<div class="cvd-body">
				{#if row.mention}
					<div class="cvd-inline-row">
						<span class="cvd-text"><span class="cvd-mention">@You</span> can you re-check the pinned one?</span>
						<span class="cvd-time">{row.time}</span>
					</div>
				{:else if grouping === "off"}
					<div class="cvd-meta">
						<span class="cvd-name own" class:own={row.sender === ME} style={nameStyle(row)}>{row.name}</span>
						<span class="cvd-time">{row.time}</span>
					</div>
					<div class="cvd-text">{row.text}</div>
				{:else if grouping === "merged"}
					<div class="cvd-meta">
						<span class="cvd-name own" class:own={row.sender === ME} style={nameStyle(row)}>{row.name}</span>
						<span class="cvd-time">{row.time}</span>
					</div>
					<div class="cvd-text">{row.text}</div>
				{:else}
					<!-- inline: the name leads ABOVE the line (once per run),
					     every line carries its own trailing time -->
					{#if row.runStart}
						<div class="cvd-meta cvd-meta-lead">
							<span class="cvd-name own" class:own={row.sender === ME} style={nameStyle(row)}>{row.name}</span>
						</div>
					{/if}
					<div class="cvd-inline-row">
						<span class="cvd-text">{row.text}</span>
						<span class="cvd-time">{row.time}</span>
					</div>
				{/if}
			</div>
		</div>
	{/each}
</div>

<style>
	.cvd {
		display: flex;
		flex-direction: column;
		gap: 5px;
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 8px 10px;
		overflow: hidden;
	}
	.cvd-full {
		padding: 12px 14px;
		gap: 8px;
	}

	.cvd-row {
		display: flex;
		gap: 7px;
		align-items: flex-start;
	}
	.cvd-row.cont {
		margin-top: -2px;
	}

	.cvd-avatar {
		width: 16px;
		height: 16px;
		border-radius: 5px;
		display: grid;
		place-items: center;
		font-size: 7px;
		font-weight: 700;
		color: #fff;
		flex-shrink: 0;
		margin-top: 1px;
	}
	.cvd-full .cvd-avatar {
		width: 20px;
		height: 20px;
		border-radius: 6px;
		font-size: 8.5px;
	}
	.cvd-avatar-spacer {
		width: 16px;
		flex-shrink: 0;
	}
	.cvd-full .cvd-avatar-spacer {
		width: 20px;
	}

	.cvd-body {
		flex: 1;
		min-width: 0;
	}

	.cvd-meta {
		display: flex;
		align-items: baseline;
		gap: 6px;
		line-height: 1.3;
	}
	/* inline runs: the name leads ABOVE the line (once per run) */
	.cvd-meta-lead {
		margin-bottom: 1px;
	}

	.cvd-name {
		font-size: 10px;
		font-weight: 600;
		color: var(--text-primary);
	}
	.cvd-full .cvd-name {
		font-size: 11.5px;
	}
	.cvd-name.own {
		color: var(--accent);
	}

	.cvd-time {
		font-size: 8.5px;
		color: var(--text-tertiary);
		font-family: var(--font-mono, monospace);
	}
	.cvd-full .cvd-time {
		font-size: 9.5px;
	}

	.cvd-text {
		font-size: 10px;
		color: var(--text-primary);
		line-height: 1.45;
	}
	.cvd-full .cvd-text {
		font-size: 12px;
	}

	/* @You mention — the SAME --mention-user token the real chat body
	   uses (violet), distinct from every name color in every mode. */
	.cvd-mention {
		font-weight: 600;
		color: var(--mention-user, #c084fc);
	}

	.cvd-inline-row {
		display: flex;
		align-items: baseline;
		gap: 6px;
	}
	.cvd-inline-row .cvd-time {
		margin-left: auto;
		flex-shrink: 0;
	}
</style>
