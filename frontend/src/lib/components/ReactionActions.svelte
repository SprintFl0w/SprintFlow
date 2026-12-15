<!--
	ReactionActions.svelte — per-message reaction BUTTON group for the
	message actions strip (placed left of Reply): add-reaction (emoji
	picker popover), save, pin.

	The aggregated reaction CHIPS under a message render separately via
	ReactionBar; this component only carries the action buttons so they can
	sit inside ChatBox / StreamLobby `.msg-actions` strips.
-->
<script lang="ts">
	import type { MessageReaction } from "$lib/types";
	import Popover from "$lib/components/Popover.svelte";

	interface Props {
		/** Only id + reactions are needed (lobby passes a projection). */
		message: { id: string; reactions?: MessageReaction[] | null };
		currentUserId: string;
		ontoggle: (emoji: string) => void;
		pinned?: boolean;
		saved?: boolean;
		onpin?: () => void;
		onsave?: () => void;
		/** Keep the parent action strip visible while its picker is open. */
		onPickerOpenChange?: (open: boolean) => void;
	}

	let { message, currentUserId, ontoggle, pinned = false, saved = false, onpin, onsave, onPickerOpenChange }: Props = $props();

	// Quick picker set: common chat reactions first, then poll keycaps so
	// poll options stay reachable from any message too.
	const QUICK_EMOJIS = [
		"👍", "👎", "❤️", "🎉", "😂", "😮", "😢", "🔥",
		"🚀", "👀", "✅", "❌", "💡", "🙏", "1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣",
	];

	let pickerOpen = $state(false);
	let pickerTrigger = $state<HTMLElement | null>(null);
	function setPickerOpen(open: boolean) {
		pickerOpen = open;
		onPickerOpenChange?.(open);
	}

	function mine(emoji: string): boolean {
		return !!currentUserId && (message.reactions ?? []).some(
			(r) => r.emoji === emoji && r.user_id === currentUserId,
		);
	}

	function pick(emoji: string) {
		setPickerOpen(false);
		ontoggle(emoji);
	}

	/** Open the emoji picker programmatically — keyboard `R` on a selected
	    message reaches this through a bind:this ref. */
	export function openPicker() {
		setPickerOpen(true);
	}
</script>

<span class="reaction-actions">
	<button
		class="msg-action reaction-add"
		bind:this={pickerTrigger}
		onclick={() => setPickerOpen(!pickerOpen)}
		title="Add reaction"
		aria-label="Add reaction"
		data-testid="reaction-add"
	>
		<i class="ph ph-smiley"></i>
		<span class="add-plus">+</span>
	</button>
	{#if onsave}
		<button
			class="msg-action"
			class:active={saved}
			onclick={onsave}
			title={saved ? "Remove from saved items" : "Save for later"}
			aria-label={saved ? "Unsave message" : "Save message"}
			data-testid="msg-save"
		>
			<i class={saved ? "ph ph-bookmark-simple-fill" : "ph ph-bookmark-simple"}></i>
		</button>
	{/if}
	{#if onpin}
		<button
			class="msg-action"
			class:active={pinned}
			onclick={onpin}
			title={pinned ? "Unpin from topic" : "Pin to topic"}
			aria-label={pinned ? "Unpin message" : "Pin message"}
			data-testid="msg-pin"
		>
			<i class={pinned ? "ph ph-push-pin-fill" : "ph ph-push-pin"}></i>
		</button>
	{/if}
	<Popover
		bind:open={pickerOpen}
		trigger={pickerTrigger}
		align="right"
		width={232}
		onclose={() => onPickerOpenChange?.(false)}
	>
		<div class="emoji-grid">
			{#each QUICK_EMOJIS as emoji (emoji)}
				<button
					class="emoji-cell"
					class:mine={mine(emoji)}
					onclick={() => pick(emoji)}
					title={emoji}
				>
					{emoji}
				</button>
			{/each}
		</div>
	</Popover>
</span>

<style>
	/* Button styling mirrors the host strips' .msg-action (scoped to the
	   parent, so it can't reach into this component) — 22x22 icon buttons. */
	.reaction-actions {
		display: inline-flex;
		align-items: center;
		gap: 2px;
	}
	.msg-action {
		position: relative;
		display: grid;
		place-items: center;
		width: 22px;
		height: 22px;
		padding: 0;
		border: none;
		background: transparent;
		border-radius: 4px;
		cursor: pointer;
		font-size: 12px;
		line-height: 1;
		color: var(--text-tertiary);
		transition: background 0.15s, color 0.15s;
	}
	.msg-action:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}
	.msg-action.active {
		color: var(--accent);
	}
	.reaction-add i {
		font-size: 13px;
	}
	.add-plus {
		position: absolute;
		top: 1px;
		right: 2px;
		font-size: 8px;
		font-weight: 700;
		line-height: 1;
		color: var(--accent);
	}
	.emoji-grid {
		display: grid;
		grid-template-columns: repeat(6, 1fr);
		gap: 2px;
		padding: 6px;
	}
	.emoji-cell {
		font-size: 16px;
		line-height: 1;
		padding: 6px 4px;
		border-radius: 6px;
		background: transparent;
		border: none;
		cursor: pointer;
		transition: background 100ms ease, transform 100ms ease;
	}
	.emoji-cell:hover {
		background: var(--bg-highlight, rgba(255, 255, 255, 0.08));
		transform: scale(1.15);
	}
	.emoji-cell.mine {
		background: color-mix(in srgb, var(--accent, #6e56cf) 22%, transparent);
	}
</style>
