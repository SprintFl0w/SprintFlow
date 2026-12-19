<!--
	SharedComposer — the one composer shell used by chat AND the stream lobby.

	Owns: the floating overlay (absolute, transparent container), the rounded
	pill (.input-container), the auto-growing textarea, Enter/Shift+Enter
	handling, the compact/fluid layout mode (+ its persisted store), the
	mode-toggle button, the send button, the error line, and the desktop
	drag-and-drop zone on the pill (files → onFiles, same callback as paste).

	Surfaces customise it through snippets:
	  leading  — toolbar content before the spacer (attach button, topic target)
	  hints    — the floating kbd hint row inside the pill (absolute)
	  above    — rendered above the pill inside the overlay (pending chips,
	             command suggestions)
	  below    — rendered below the pill (mention autocomplete, help modal)
	and through hooks: onSend(text), onKeyDown(e) (runs first; if it marks the
	event defaultPrevented the built-in Enter handling is skipped), onInput.
-->
<script lang="ts">
	import type { Snippet } from "svelte";
	import { composerMode, toggleComposerMode } from "$lib/stores/composer-mode";
	import { fileDropZone } from "$lib/utils/file-drop";
	import { keyboardAware } from "$lib/utils/keyboard-inset";
	import { isTouchLike } from "$lib/utils/mobile";
	import type { ComposerTextInput } from "$lib/utils/composer-input";
	import ComposerCodeMirror from "$lib/components/ComposerCodeMirror.svelte";

	let {
		value = $bindable(""),
		placeholder = "Type a message…",
		onSend,
		onKeyDown,
		onInput,
		sending = false,
		error = "",
		/** Neutral success/notice line (paw-tinted) — "/ask" receipts. */
		notice = "",
		disabled = false,
		/** Staged uploads count as sendable content: a composer with files
		    waiting must send on Enter/click even with an empty draft (the
		    send pipeline awaits the in-flight uploads itself). */
		hasAttachments = false,
		textareaRef = $bindable(null),
		onFiles,
		replyMessages,
		replyMaps,
		onMentionInserted,
		leading,
		hints,
		above,
		below,
		/** Voice capture (2026-11): rendered INSTEAD of the textarea while a
		    recording is live — the pill keeps its shape, the toolbar stays. */
		replaceInput,
		/** Voice capture: while set, the send button (not Enter) routes here
		    instead of onSend(text) — the recorder stages + sends itself. */
		sendOverride = null,
		/** ⤢ EXPANDED (2026-12): the composer grows IN PLACE — the textarea's
		    height cap lifts (60vh, 200px floor) instead of opening a dialog. */
		expanded = false,
	}: {
		value?: string;
		placeholder?: string;
		onSend: (text: string) => void | Promise<void>;
		onKeyDown?: (e: KeyboardEvent) => void;
		onInput?: (e: Event) => void;
		sending?: boolean;
		error?: string;
		/** Neutral success/notice line (paw-tinted) — "/ask" receipts. */
		notice?: string;
		/** Policy/permission lock — writes are refused server-side, so the
		    textarea and the send button are disabled (not removed). */
		disabled?: boolean;
		/** ATT-016: files are staged but the draft is empty. Sending is a
		    message the server accepts (attachments-only), so neither the Enter
		    gate nor the send button may require text while files are held.
		    Enter, Shift+Enter and the button behave exactly as before beyond
		    that (docs/ATTACHMENTS.md §5.11). */
		hasAttachments?: boolean;
		/** The composer's text input — a ComposerTextInput adapter over the
		 *  CodeMirror view (2026-12). Native textarea no more. */
		textareaRef?: ComposerTextInput | null;
		/** Desktop file intake: files pulled off the clipboard (screenshots)
		    or dropped onto the pill go to the surface's staging pipeline. */
		onFiles?: (files: File[]) => void;
		/** Loaded feed messages — powers the `>>` reply-mention picker. */
		replyMessages?: () => Array<{
			id: string;
			content: string | null;
			sender?: { name?: string | null; email?: string | null } | null;
			sender_type?: string | null;
			created_at: string;
		}>;
		/** Short-id maps of the same feed — picked `>>refs` resolve in it. */
		replyMaps?: () => import("$lib/utils/chat-refs").ShortIdMaps | null | undefined;
		onMentionInserted?: (mention: { name: string; type: string; id: string }) => void;
		leading?: Snippet;
		hints?: Snippet;
		above?: Snippet;
		below?: Snippet;
		/** Voice capture (2026-11): rendered instead of the textarea while a
		    recording is live. */
		replaceInput?: Snippet;
		/** While set, the send button routes here instead of onSend(text);
		    Enter-to-send is paused for the duration. */
		sendOverride?: (() => void) | null;
		/** ⤢ EXPANDED (2026-12): the composer grows IN PLACE — the textarea's
		    height cap lifts (60vh, 200px floor) instead of opening a dialog. */
		expanded?: boolean;
	} = $props();

	const COMPOSER_MAX_HEIGHT = 240;

	// ── Keep the composer focused across the send cycle ─────────────────
	// The composer stays ENABLED while a send is in flight (only the send
	// button disables) — disabling the focused input dropped focus to
	// <body>, which flipped the app's keyboard mode back to NORMAL: the
	// next keystroke (a message starting with "I", "R", "D"…) was eaten as
	// a normal-mode command instead of typing into the composer. The send
	// pipeline already guards double-sends, so typing during flight is
	// safe. The refocus below covers the send-BUTTON path (the click moves
	// focus to the button, which then disables) — put the caret back once
	// the send finishes, when nothing else was focused in the meantime.
	let refocusAfterSend = false;

	function captureSendFocus() {
		refocusAfterSend = true;
	}

	$effect(() => {
		if (sending) return; // send in flight — wait for it to finish
		if (!refocusAfterSend) return;
		refocusAfterSend = false;
		const el = textareaRef;
		if (el && document.activeElement === document.body) el.focus();
	});

	/** Virtual keyboards have no Enter-with-Shift, so on a touch-first device
	 *  the return key must keep doing what a textarea return key does — break a
	 *  line — and sending goes through the send button. Desktop keeps
	 *  Enter-to-send / Shift+Enter-for-a-new-line exactly as before. */
	const touchFirst = isTouchLike();

	function handleKeyDown(e: KeyboardEvent) {
		onKeyDown?.(e);
		if (e.defaultPrevented || disabled || touchFirst) return; // handled, or locked
		if (sendOverride) return; // voice capture: the recorder owns sending
		if (e.key === "Enter" && !e.shiftKey) {
			e.preventDefault();
			const text = value.trim();
			// staged attachments send on their own — the text may be empty
			if (text || hasAttachments) {
				captureSendFocus();
				void onSend(text);
			}
		}
	}

	function doSend() {
		if (disabled) return;
		// Voice capture: the pill's send button finishes + sends the note.
		if (sendOverride) {
			sendOverride();
			return;
		}
		const text = value.trim();
		if (text || hasAttachments) {
			captureSendFocus();
			void onSend(text);
		}
	}
</script>

<div
	class="composer-overlay"
	class:compact={$composerMode === "compact"}
	class:fluid={$composerMode === "fluid"}
	use:keyboardAware
>
	<div
		class="input-container"
		class:expanded
		use:fileDropZone={{ enabled: !disabled && !!onFiles, onFiles: (files) => onFiles?.(files) }}
	>
		{#if above}{@render above()}{/if}
		{#if replaceInput}
			<!-- Voice capture owns the pill body — the draft text is untouched
			     underneath and returns when the recording ends. -->
			{@render replaceInput()}
		{:else}
			<!-- 2026-12: CodeMirror EVERYWHERE — GFM editing with the full
			     composer contract (mentions, slash nav, Enter-send). The
			     textareaRef is now a ComposerTextInput adapter.
			     rows=3 (2026-12-18 user ask): the resting pill shows a real
			     writing area — was 1, a leftover of the old textarea's
			     scrollHeight floor; the CM box grows with content anyway. -->
			<ComposerCodeMirror
				bind:value
				bind:input={textareaRef}
				{placeholder}
				{disabled}
				{expanded}
				rows={3}
				onKeyDown={handleKeyDown}
				onFiles={onFiles}
				onInput={() => onInput?.(new Event("input"))}
				{replyMessages}
				{replyMaps}
				{onMentionInserted}
			/>
		{/if}

		<div class="composer-toolbar">
			{#if leading}{@render leading()}{/if}
			<button
				class="mode-toggle"
				onclick={toggleComposerMode}
				title={$composerMode === "compact"
					? "Layout: Compact — click for Fluid"
					: "Layout: Fluid — click for Compact"}
				aria-label="Toggle compact or fluid layout"
			>
				<i class={$composerMode === "compact" ? "ph ph-arrows-in" : "ph ph-arrows-out"}></i>
			</button>

			<!-- kbd hints live in the toolbar row itself: the row always exists,
			     so surfaces showing/hiding hints (empty vs non-empty draft) can
			     never resize the composer pill. -->
			{#if hints}
				<div class="composer-hints">{@render hints()}</div>
			{/if}

			<div class="toolbar-spacer"></div>
			<button
				class="send-button"
				onclick={doSend}
				disabled={sending || disabled || (!sendOverride && !value.trim() && !hasAttachments)}
				aria-label="Send message"
				title={disabled ? "Sending is disabled" : "Send message"}
			>
				<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
					<path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z" />
				</svg>
			</button>
		</div>

		<!-- Drag-and-drop feedback: fileDropZone marks the pill with
		     [data-file-drop] while a file drag hovers it. The card is opaque
		     (rgb(from … / 1)) so no frost theme shows the page through it. -->
		<div class="drop-target" aria-hidden="true">
			<i class="ph ph-download-simple"></i>
			<span>Drop files to attach</span>
		</div>
	</div>

	{#if error}
		<div class="composer-error">{error}</div>
	{:else if notice}
		<div class="composer-notice"><i class="ph ph-paw-fill"></i>{notice}</div>
	{/if}

	{#if below}{@render below()}{/if}
</div>

<style>
	/* Floating overlay — transparent container, anchors to the nearest
	   positioned ancestor (chat column / lobby feed column). */
	.composer-overlay {
		position: absolute;
		left: 0;
		right: 0;
		/* `--sf-keyboard-inset` is written by the keyboardAware action on
		   touch-first devices only (0px elsewhere): the on-screen keyboard
		   covers the bottom of the LAYOUT viewport on Android, so the pill has
		   to be lifted by exactly that height or the draft and the staged
		   attachment chips hide behind it. */
		bottom: var(--sf-keyboard-inset, 0px);
		padding: 0 16px 14px;
		pointer-events: none;
		z-index: 30;
	}
	.composer-overlay > :global(*) {
		pointer-events: auto;
	}

	.input-container {
		position: relative;
		display: flex;
		flex-direction: column;
		gap: 2px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 20px;
		padding: 10px 12px 8px;
		box-shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
		transition: border-color 0.15s, box-shadow 0.15s;
	}
	.input-container:focus-within {
		border-color: var(--border-focus);
		box-shadow:
			0 0 10px rgba(110, 86, 207, 0.4),
			0 0 20px rgba(110, 86, 207, 0.3),
			0 0 35px rgba(110, 86, 207, 0.2);
	}

	/* Compact mode: cozy centered column, DSH-style */
	.composer-overlay.compact .input-container {
		max-width: 880px;
		margin-inline: auto;
		width: 100%;
	}

	.message-input {
		display: block;
		width: 100%;
		box-sizing: border-box;
		background: transparent;
		border: none;
		color: var(--text-primary);
		font-family: inherit;
		font-size: 13px;
		letter-spacing: 0.01em;
		line-height: 1.45;
		max-height: 240px;
		min-height: 22px;
		outline: none;
		overflow-y: auto;
		padding: 2px 4px;
		resize: none;
	}
	/* ⤢ EXPANDED — grow in place: the cap lifts (JS) and the empty editor
	   still shows a tall writing surface. max-height via CSS is inert here
	   (the JS sets inline height); the min-height makes the state visible. */
	.input-container.expanded .message-input {
		min-height: 200px;
		max-height: 60vh;
	}
	.message-input::placeholder {
		color: var(--text-tertiary);
	}
	.message-input:disabled {
		opacity: 0.6;
	}

	.composer-toolbar {
		display: flex;
		align-items: center;
		gap: 8px;
		min-height: 30px;
	}
	.toolbar-spacer {
		flex: 1;
	}

	.mode-toggle {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		padding: 5px;
		border-radius: 50%;
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 15px;
		line-height: 1;
		transition: all 0.15s;
		flex-shrink: 0;
	}
	.mode-toggle:hover {
		color: var(--accent);
	}

	.send-button {
		width: 32px;
		height: 32px;
		background: var(--accent);
		color: white;
		border: none;
		border-radius: 50%;
		display: flex;
		align-items: center;
		justify-content: center;
		cursor: pointer;
		transition: all 0.15s;
		flex-shrink: 0;
	}
	.send-button:hover:not(:disabled) {
		background: var(--accent-hover);
		transform: translateY(-1px);
	}
	.send-button:disabled {
		opacity: 0.4;
		cursor: default;
	}

	/* kbd hints slot — inside the toolbar row (same row as the attach
	   button). The wrapper is styled here so it reliably applies to every
	   surface's snippet content; the row keeps its min-height whether the
	   hints are shown or hidden, so the pill never resizes. */
	.composer-hints {
		display: flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
		flex: 0 1 auto;
		overflow: hidden;
		white-space: nowrap;
		font-size: 9px;
		color: var(--text-tertiary);
		pointer-events: none;
		opacity: 0.9;
	}
	.composer-hints > :global(*) {
		white-space: nowrap;
		flex-shrink: 0;
	}
	@media (max-width: 860px) {
		.composer-hints {
			display: none;
		}
	}

	.composer-error {
		margin-top: 6px;
		text-align: center;
		font-size: 9.5px;
		color: var(--status-blocked);
	}

	/* Neutral receipt line (e.g. "sent to Sprinty") — accent tint, never red */
	.composer-notice {
		margin-top: 6px;
		text-align: center;
		font-size: 9.5px;
		color: var(--accent);
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 5px;
	}

	.composer-notice .ph {
		font-size: 10px;
	}

  @media (max-width: 767px) {
    .composer-overlay { padding: 0 10px 10px; }
    .composer-toolbar { gap: 6px; flex-wrap: wrap; }
    .toolbar-spacer { min-width: 0; }
  }

	/* ── Desktop drag-and-drop feedback (ATT-005) ─────────────────────── */
	/* The pill accepts the drop only while fileDropZone marks it; the accent
	   ring plus the card spells out where a file will land. The attribute is
	   set by the action (not markup), hence the :global() part. */
	.input-container:global([data-file-drop="true"]) {
		border-color: var(--accent);
	}
	.drop-target {
		position: absolute;
		inset: 0;
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 7px;
		border: 1.5px dashed var(--accent);
		border-radius: 20px;
		color: var(--text-primary);
		font-size: 11.5px;
		font-weight: 600;
		letter-spacing: 0.01em;
		/* Opaque card: accent wash over a full-alpha surface (the plain
		   fallback keeps older engines working). */
		background-color: var(--bg-elevated);
		background-color: rgb(from var(--bg-elevated) r g b / 1);
		background-image: linear-gradient(
			in srgb,
			color-mix(in srgb, var(--accent) 18%, transparent),
			color-mix(in srgb, var(--accent) 18%, transparent)
		);
		opacity: 0;
		visibility: hidden;
		pointer-events: none;
		transition:
			opacity 0.12s ease,
			visibility 0.12s linear;
	}
	.input-container:global([data-file-drop="true"]) .drop-target {
		opacity: 1;
		visibility: visible;
	}
	.drop-target .ph {
		font-size: 15px;
		color: var(--accent);
	}

	/* ── Touch (ATT-009) ────────────────────────────────────────────────────
	   Two mobile-only fixes, both inert on desktop (the query cannot match a
	   mouse-first device):
	   • the keyboard-shortcut hint row is dropped entirely — no Ctrl+V to
	     paste a screenshot, no Enter-with-Shift, no `r`/`q`/`e` quick keys.
	     Advertising them on a phone is a lie, and the width-based rule missed
	     tablets. The mobile intake is the source menu instead.
	   • the two controls that stay get thumb-sized hit areas. */
	@media (hover: none) and (pointer: coarse) {
		.composer-hints {
			display: none;
		}

		.mode-toggle,
		.send-button {
			min-width: 40px;
			min-height: 40px;
			-webkit-tap-highlight-color: transparent;
		}

		.input-container {
			padding: 10px 12px 10px;
		}
	}
</style>
