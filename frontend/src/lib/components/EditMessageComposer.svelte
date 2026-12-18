<script lang="ts">
	/**
	 * EditMessageComposer — inplace edit surface for one's own message.
	 *
	 * Reuses the compose features: mention autocomplete bound to the CM
	 * input, live markdown preview, Enter to save / Shift+Enter for a
	 * newline / Esc to cancel.
	 */

	import ComposerCodeMirror from "$lib/components/ComposerCodeMirror.svelte";
	import { renderMarkdown } from "$lib/utils/markdown";
	import type { ComposerTextInput } from "$lib/utils/composer-input";
	import { untrack } from "svelte";

	let { initial = "", onsave, oncancel, replyMessages, replyMaps }: {
		initial?: string;
		onsave: (content: string) => void;
		oncancel: () => void;
		/** Feed context for the `>>` reply-mention picker (chat/lobby pass
		 *  their loaded messages + short-id maps). */
		replyMessages?: () => Array<{
			id: string;
			content: string | null;
			sender?: { name?: string | null; email?: string | null } | null;
			sender_type?: string | null;
			created_at: string;
		}>;
		replyMaps?: () => import("$lib/utils/chat-refs").ShortIdMaps | null | undefined;
	} = $props();

	let value = $state(initial);
	let textareaEl = $state<ComposerTextInput | null>(null);
	let showPreview = $state(false);

	// Mount-only: focus + caret at the end + size to content when the editor
	// opens. `value` must be untracked — tracking it would re-run this effect
	// on EVERY keystroke and yank the caret to the end of the text (visible
	// as "cursor jumps to the bottom" on multi-line messages).
	$effect(() => {
		if (textareaEl) {
			const end = untrack(() => value.length);
			textareaEl.focus();
			textareaEl.setSelectionRange(end, end);
		}
	});

	const trimmed = $derived(value.trim());

	function save() {
		if (!trimmed) return;
		onsave(trimmed);
	}

	/** Escape cancels; Enter-save rides the composer's onEnter hook. */
	function handleKeydown(e: KeyboardEvent) {
		if (e.key === "Escape") {
			e.preventDefault();
			oncancel();
		}
	}
</script>

<div class="edit-composer" role="group" aria-label="Edit message">
	<div class="edit-row">
		<ComposerCodeMirror
			bind:value
			bind:input={textareaEl}
			placeholder="Edit the message…"
			ariaLabel="Edit message content"
			onEnter={save}
			onKeyDown={handleKeydown}
			{replyMessages}
			{replyMaps}
		/>
	</div>

	<!-- Buttons ride UNDER the textarea (2026-12 user spec) — they used to
	     park in a column beside it, stealing input width. Hints left,
	     buttons right, one compact row. -->
	<div class="edit-foot">
		<div class="edit-hints">
			<span><kbd>Enter</kbd> to save</span>
			<span><kbd>Shift+Enter</kbd> for a new line</span>
			<span><kbd>Esc</kbd> to cancel</span>
			<span><kbd>@</kbd> user · <kbd>#</kbd> stream/topic{#if replyMessages} · <kbd>>></kbd> msg{/if}</span>
		</div>
		<div class="edit-actions">
			<button
				class="edit-btn preview-toggle"
				class:on={showPreview}
				onclick={() => (showPreview = !showPreview)}
				title={showPreview ? "Hide preview" : "Preview markdown"}
			>
				<i class="ph ph-eye"></i>
			</button>
			<button class="edit-btn cancel" onclick={oncancel} title="Cancel (Esc)">
				<i class="ph ph-x"></i>
			</button>
			<button
				class="edit-btn save"
				disabled={!trimmed || trimmed === initial.trim()}
				onclick={save}
				title="Save (Enter)"
			>
				<i class="ph ph-check"></i>
			</button>
		</div>
	</div>

	{#if showPreview && trimmed}
		<div class="edit-preview">
			<div class="preview-label">Preview</div>
			<div class="preview-body md-gfm">{@html renderMarkdown(value)}</div>
		</div>
	{/if}
</div>

<style>
	.edit-composer {
		position: relative;
		background: var(--bg-elevated);
		border: 1px solid var(--accent);
		border-radius: 10px;
		padding: 8px 10px;
		margin-top: 2px;
	}

	.edit-row {
		display: flex;
		align-items: flex-end;
		gap: 8px;
	}

	/* Buttons UNDER the input (2026-12 user spec): hints left, actions
	   right — the textarea keeps the full width. */
	.edit-foot {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
		margin-top: 4px;
		flex-wrap: wrap;
	}

	.edit-input {
		flex: 1;
		background: transparent;
		border: none;
		outline: none;
		resize: none;
		color: var(--text-primary);
		font-family: inherit;
		font-size: 12.5px;
		line-height: 1.5;
		min-height: 36px;
	}

	.edit-actions {
		display: flex;
		gap: 4px;
	}

	.edit-btn {
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		color: var(--text-secondary);
		width: 26px;
		height: 26px;
		display: grid;
		place-items: center;
		cursor: pointer;
		font-size: 13px;
		transition: background 0.15s, color 0.15s;
	}

	.edit-btn:hover {
		background: var(--bg-hover);
		color: var(--text-primary);
	}

	.edit-btn.save {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--text-inverse);
	}

	.edit-btn.save:hover:not(:disabled) {
		background: var(--accent-hover);
	}

	.edit-btn.save:disabled {
		opacity: 0.45;
		cursor: not-allowed;
	}

	.edit-btn.preview-toggle.on {
		color: var(--accent);
		border-color: var(--accent);
	}

	.edit-hints {
		display: flex;
		flex-wrap: wrap;
		gap: 10px;
		font-size: 10px;
		color: var(--text-tertiary);
		min-width: 0;
	}

	.edit-hints kbd {
		background: var(--bg-highlight);
		border-radius: 3px;
		padding: 0 4px;
		font-size: 9px;
	}

	.edit-preview {
		margin-top: 8px;
		padding: 8px 10px;
		background: var(--bg-surface);
		border: 1px dashed var(--border-default);
		border-radius: 8px;
	}

	.preview-label {
		font-size: 9px;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--text-tertiary);
		margin-bottom: 4px;
	}

	.preview-body {
		font-size: 12.5px;
		color: var(--text-primary);
		overflow-wrap: anywhere;
	}
</style>
