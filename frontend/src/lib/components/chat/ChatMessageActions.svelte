<!--
	ChatMessageActions — the hover/selected action strip of a message row:
	ReactionActions (picker + save + pin), Copy source (raw markdown) plus
	Reply/Edit/Delete for own human messages; bot messages carry the
	reaction group + Copy source.

	The strip is absolutely positioned against the row's content wrapper
	(.message-content-wrapper stays in ChatBox); the row decides selection
	by passing `selected`. Keyboard `R` reaches the emoji picker through the
	shared `refs` record (same object identity across all rows).
-->
<script lang="ts">
	import type { Message } from "$lib/types";
	import ReactionActions from "$lib/components/ReactionActions.svelte";
	import CopySourceButton from "$lib/components/CopySourceButton.svelte";
	import ModerateUserMenu from "$lib/components/ModerateUserMenu.svelte";
	import { isBotMessage, isOwnMessage } from "./chat-message-pipeline";

	interface Props {
		message: Message;
		currentUserId: string;
		selected: boolean;
		/** An inline edit is open for this message — hide the strip. */
		editing: boolean;
		/** Reactions-powered poll topic's first message votes via options. */
		isPollFirst: boolean;
		pinned: boolean;
		saved: boolean;
		/** Caller is a superuser — unlocks Move for foreign messages. */
		isSuperuser?: boolean;
		/** Caller may moderate this stream — unlocks the Moderate menu. */
		canModerate?: boolean;
		/** Caller may ban in this stream (owner/SU) — Moderate shows ban. */
		canBan?: boolean;
		/** The stream these actions act in (moderation scope). */
		streamId?: string | null;
		/** Open the move-to-topic dialog (absent = surface has no mover). */
		onmove?: () => void;
		refs: Record<string, { openPicker(): void } | null>;
		ontoggle: (emoji: string) => void;
		onpin: () => void;
		onsave: () => void;
		onreply: () => void;
		onedit: () => void;
		ondelete: () => void;
	}

	let {
		message,
		currentUserId,
		selected,
		editing,
		isPollFirst,
		pinned,
		saved,
		isSuperuser = false,
		canModerate = false,
		canBan = false,
		streamId = null,
		onmove = undefined,
		refs,
		ontoggle,
		onpin,
		onsave,
		onreply,
		onedit,
		ondelete,
	}: Props = $props();
	let pickerOpen = $state(false);

	/** Move message UI (2026-10-30): own messages + superusers, NEVER first
	 *  messages (task/topic descriptions are content, not chat). */
	const canMove = $derived(
		!!onmove && !message.is_first_message && (isOwnMessage(message, currentUserId) || isSuperuser),
	);

	/** Moderation (2026-12): the Moderate menu rides foreign, non-bot
	 *  messages when the caller moderates this stream (D1 tiers). */
	const canModerateRow = $derived(
		Boolean(canModerate && streamId && !isBotMessage(message) && !isOwnMessage(message, currentUserId)),
	);
</script>

{#if !isBotMessage(message)}
	<div class="msg-actions" class:show={selected} class:picker-open={pickerOpen}>
		{#if !editing}
			{#if !isPollFirst}
				<!-- Poll first messages vote via their options instead -->
				<ReactionActions
					bind:this={refs[message.id]}
					onPickerOpenChange={(open) => (pickerOpen = open)}
					{message}
					{currentUserId}
					{ontoggle}
					{pinned}
					{saved}
					{onpin}
					{onsave}
				/>
			{/if}
			<button
				class="msg-action"
				title="Reply (r)"
				onclick={onreply}
			>
				<i class="ph ph-arrow-bend-up-left"></i>
			</button>
			<!-- Copy source: the RAW markdown (message.content) to the clipboard -->
			<CopySourceButton source={message.content} />
			{#if canMove}
				<button class="msg-action" title="Move message…" onclick={onmove}>
					<i class="ph ph-export"></i>
				</button>
			{/if}
			{#if canModerateRow}
				<!-- Moderation (2026-12): warn/mute/remove for stream moderators;
				     ban appears for owner/SU. Private notices only (D4). -->
				<ModerateUserMenu
					userId={message.sender?.id ?? ""}
					userName={message.sender?.name || message.sender?.email || "this member"}
					streamId={streamId ?? ""}
					{canBan}
				/>
			{/if}
			{#if isOwnMessage(message, currentUserId)}
				<button
					class="msg-action"
					title="Edit message (e)"
					onclick={onedit}
				>
					<i class="ph ph-pencil-simple"></i>
				</button>
				<button
					class="msg-action danger"
					title="Delete message (d)"
					onclick={ondelete}
				>
					<i class="ph ph-trash"></i>
				</button>
			{/if}
		{/if}
	</div>
{:else if !isPollFirst}
	<!-- Bot messages: reaction group + Copy source (no reply/edit/delete) -->
	<div class="msg-actions" class:show={selected} class:picker-open={pickerOpen}>
		<ReactionActions
			bind:this={refs[message.id]}
			onPickerOpenChange={(open) => (pickerOpen = open)}
			{message}
			{currentUserId}
			{ontoggle}
			{pinned}
			{saved}
			{onpin}
			{onsave}
		/>
		<!-- Copy source: the RAW markdown (message.content) to the clipboard -->
		<CopySourceButton source={message.content} />
	</div>
{/if}
{#if false}
	<div class="msg-actions">
		{#if !editing}
			<button
				class="msg-action"
				title="Edit message"
				onclick={onedit}
			>
				<i class="ph ph-pencil-simple"></i>
			</button>
			<button
				class="msg-action danger"
				title="Delete message"
				onclick={ondelete}
			>
				<i class="ph ph-trash"></i>
			</button>
		{/if}
	</div>
{/if}

<style>
	/* Hover actions for own messages: edit + delete.
	   Anchored INSIDE the row (never above its top edge): a strip poking
	   out of the row faded out the moment the pointer crossed the row
	   boundary — the reply button literally vanished mid-click. */
	.msg-actions {
		position: absolute;
		top: 2px;
		right: 0;
		display: flex;
		gap: 2px;
		opacity: 0;
		pointer-events: none;
		transition: opacity 0.15s;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		padding: 2px;
		box-shadow: var(--shadow-sm);
	}

	/* the strip shows on row hover / keyboard selection / focus */
	:global(.message:hover) .msg-actions,
	.msg-actions:focus-within {
		opacity: 1;
		pointer-events: auto;
	}

	:global(.message.selected) .msg-actions {
		opacity: 1;
		pointer-events: auto;
	}

	.msg-action {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		width: 22px;
		height: 22px;
		display: grid;
		place-items: center;
		cursor: pointer;
		font-size: 12px;
		border-radius: 4px;
		transition: background 0.15s, color 0.15s;
	}

	.msg-action:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.msg-action.danger:hover {
		background: rgba(244, 63, 94, 0.15);
		color: #f43f5e;
	}

	@media (max-width: 767px) {
		/* A tap reveals the same actions as hover. Keep them in the message
		   flow so the larger touch targets never cover the sender or body. */
		.msg-actions {
			position: static;
			display: none;
			flex-wrap: wrap;
			max-width: 100%;
			width: fit-content;
			margin-bottom: 6px;
			opacity: 1;
			pointer-events: auto;
		}
		:global(.message:hover) .msg-actions,
		:global(.message.selected) .msg-actions,
		.msg-actions.picker-open,
		.msg-actions:focus-within { display: flex; }
		.msg-action,
		.msg-actions :global(.reaction-actions .msg-action),
		.msg-actions :global(.copy-source) { width: 40px; height: 40px; font-size: 15px; }
	}
</style>
