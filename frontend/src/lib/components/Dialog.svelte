<script lang="ts">
	import { browser } from "$app/environment";
	import { viewport } from "$lib/utils/viewport.svelte";

	interface Props {
		open?: boolean;
		title: string;
		description?: string;
		onClose?: () => void;
		width?: "sm" | "md" | "lg" | "xl" | "default";
		/** One-off width override in px (wins over the `width` preset). */
		maxWidth?: number;
		showCloseButton?: boolean;
		showMaximizeButton?: boolean;
		/** Body content (slot children map here automatically in Svelte 5). */
		children?: import("svelte").Snippet;
		/** Footer actions (named `footer` slot maps here automatically). */
		footer?: import("svelte").Snippet;
	}

	let {
		open = $bindable(false),
		title,
		description,
		onClose,
		width = "default",
		maxWidth,
		showCloseButton = true,
		showMaximizeButton = true,
		children,
		footer,
	}: Props = $props();

	let dialog: HTMLDialogElement | null = $state(null);
	let isMaximized = $state(false);
	/** Set while a close WE initiated is in flight — the DOM `close` event
	    must not call onClose a second time (it fired exactly once in
	    requestClose, or the parent flipped `open` itself). */
	let closing = false;

	// Sync dialog state with open prop
	$effect(() => {
		if (!browser || !dialog) return;

		if (open && !dialog.open) {
			closing = false;
			dialog.showModal();
		} else if (!open && dialog.open) {
			closing = true; // we initiated this close — swallow the close event
			dialog.close();
		}
	});

	/** The ONE close path: fires onClose exactly once. */
	function requestClose(): void {
		if (closing) return;
		closing = true;
		open = false; // the effect above performs dialog.close()
		onClose?.();
	}

	// Escape key (dialog cancel) — we own the state transition
	function handleCancel(event: Event): void {
		event.preventDefault();
		requestClose();
	}

	// Backdrop click (clicks land on the <dialog> itself — the flex host)
	function handleClick(event: MouseEvent): void {
		if (event.target === dialog) {
			requestClose();
		}
	}

	// dlg.close() from anywhere else (fallback path) — still single-fire
	function handleCloseEvent(): void {
		if (closing) return;
		closing = true;
		open = false;
		onClose?.();
	}

	function handleMaximizeClick(): void {
		isMaximized = !isMaximized;
	}

	// ── Mobile description clamp (≤767px only) ───────────────────────────
	// Long descriptions ate the phone sheet before the body even started.
	// On mobile the description clamps to 3 lines with a more/less toggle;
	// desktop never clamps (the toggle can't render there: descClampable
	// only turns true while viewport.isMobile).
	let descEl: HTMLParagraphElement | null = $state(null);
	let descClampable = $state(false);
	let descExpanded = $state(false);

	// Reset per open/description change so a reopened dialog starts clamped.
	$effect(() => {
		void open;
		void description;
		descExpanded = false;
	});

	// Measure with the clamp applied (while collapsed) — scrollHeight grows
	// past clientHeight exactly when 3 lines are not enough.
	$effect(() => {
		if (!open || !descEl || !browser || !viewport.isMobile || !description) return;
		if (descExpanded) return; // keep the last verdict while expanded
		descClampable = descEl.scrollHeight > descEl.clientHeight + 1;
	});

	const widthClasses = {
		sm: "max-w-sm",
		md: "max-w-md",
		lg: "max-w-lg",
		xl: "max-w-xl",
		default: "dialog-default",
	};
</script>

<dialog
	bind:this={dialog}
	class="dialog {widthClasses[width]}"
	oncancel={handleCancel}
	onclick={handleClick}
	onclose={handleCloseEvent}
>
	<div
		class="dialog-content {isMaximized ? 'maximized dialog-container-maximized' : ''}"
		style={maxWidth && !viewport.isMobile ? `max-width:${maxWidth}px` : ""}
	>
		<div class="dialog-header">
			<h2 class="dialog-title">{title}</h2>
			<div class="dialog-actions">
				{#if showMaximizeButton}
					<button
						class="dialog-maximize {isMaximized ? 'active' : ''}"
						onclick={handleMaximizeClick}
						aria-label={isMaximized ? "Restore" : "Maximize"}
						title={isMaximized ? "Restore" : "Maximize"}
					>
						<span class="maximize-icon">
							{#if isMaximized}
								<span class="ph ph-arrows-in-line-horizontal"></span>
							{:else}
								<span class="ph ph-arrows-out-line-horizontal"></span>
							{/if}
						</span>
					</button>
				{/if}
				{#if showCloseButton}
					<button class="dialog-close" onclick={requestClose} aria-label="Close">
						<span class="ph ph-x"></span>
					</button>
				{/if}
			</div>
		</div>

		{#if description}
			<p class="dialog-description" class:clamped={!descExpanded} bind:this={descEl}>{description}</p>
			{#if descClampable || descExpanded}
				<button
					class="dialog-desc-toggle"
					onclick={() => (descExpanded = !descExpanded)}
					aria-expanded={descExpanded}
				>{descExpanded ? "Show less" : "Show more"}</button>
			{/if}
		{/if}

		<div class="dialog-body">
			{@render children?.()}
		</div>

		{#if footer}
			<div class="dialog-footer">
				{@render footer?.()}
			</div>
		{/if}
	</div>
</dialog>

<style>
	/* Dialog styling using CSS custom properties for theme compatibility */
	dialog {
		background: transparent;
		border: none;
		padding: 0;
		margin: auto;
		max-height: 90vh;
		overflow: visible;
	}

	/* Custom backdrop styling — dim only, page stays sharp */
	dialog::backdrop {
		background: rgba(0, 0, 0, 0.75);
		animation: fadeIn 0.2s ease;
	}

	@keyframes fadeIn {
		from {
			opacity: 0;
		}
		to {
			opacity: 1;
		}
	}

	.dialog {
		display: flex;
		align-items: center;
		justify-content: center;
		min-width: 0;
	}

	/* A closed <dialog> must NEVER paint: the UA stylesheet hides dialogs
	   with display:none, but the .dialog { display: flex } above (author
	   rules beat UA rules) made every always-mounted closed dialog render
	   inline in the page flow — the "keyboard help dialog appearing out of
	   nowhere" on short pages like the profile. */
	.dialog:not([open]) {
		display: none;
	}

	.dialog-content {
		/* OPAQUE popup rule (2026-10): dialogs never show the page through.
		   Themes define --popover-tint with an alpha-1 base; classic themes
		   fall through to the already-opaque --bg-surface. */
		background: var(--popover-tint, var(--bg-surface));
		border: 1px solid var(--border-default);
		border-radius: var(--rounded-xl, 12px);
		box-shadow: 0 20px 60px rgba(0, 0, 0, 0.5);
		width: 100%;
		max-width: 100%;
		min-width: 320px;
		max-height: 90vh;
		overflow-y: auto;
		animation: zoomIn 0.2s cubic-bezier(0.16, 1, 0.3, 1);
		transition:
			width 0.3s cubic-bezier(0.16, 1, 0.3, 1),
			height 0.3s cubic-bezier(0.16, 1, 0.3, 1),
			max-width 0.3s cubic-bezier(0.16, 1, 0.3, 1),
			max-height 0.3s cubic-bezier(0.16, 1, 0.3, 1),
			border-radius 0.3s ease;
		display: flex;
		flex-direction: column;
	}

	.dialog-content.maximized {
		position: fixed;
		top: 50%;
		left: 50%;
		transform: translate(-50%, -50%);
		width: 92vw;
		height: 92vh;
		max-width: 92vw;
		max-height: 92vh;
		border-radius: 0;
		z-index: 2147483647;
		animation: none;
	}

	@keyframes zoomIn {
		from {
			opacity: 0;
			transform: scale(0.95);
		}
		to {
			opacity: 1;
			transform: scale(1);
		}
	}

	.dialog-header {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 16px 20px;
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.dialog-title {
		font-size: 17px;
		font-weight: var(--font-semibold);
		color: var(--text-primary);
		margin: 0;
		flex: 1;
	}

	.dialog-actions {
		display: flex;
		align-items: center;
		gap: 4px;
	}

	.dialog-maximize {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		font-size: 15px;
		cursor: pointer;
		padding: 4px 6px;
		border-radius: 4px;
		transition: all 0.15s;
		line-height: 1;
		display: flex;
		align-items: center;
		justify-content: center;
	}

	.dialog-maximize:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.dialog-maximize.active {
		color: var(--accent);
	}

	.maximize-icon {
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 15px;
	}

	.dialog-close {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		font-size: 15px;
		cursor: pointer;
		padding: 4px 8px;
		border-radius: 6px;
		transition: all 0.15s;
		line-height: 1;
		display: flex;
		align-items: center;
		justify-content: center;
	}

	.dialog-close:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.dialog-description {
		padding: 0 20px 16px;
		color: var(--text-secondary);
		font-size: 13px;
		margin: 0;
	}

	.dialog-body {
		flex: 1;
		padding: 20px;
		overflow-y: auto;
		display: flex;
		flex-direction: column;
		gap: 12px;
		min-height: 0;
	}

	.dialog-footer {
		display: flex;
		justify-content: flex-end;
		gap: 12px;
		padding: 16px 20px;
		border-top: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	/* ── Modal action buttons (shared family) ─────────────────────────
	   Every footer button inside a Dialog gets the modal metrics that 11
	   components used to copy-paste (padding 10px 20px, radius 8, 13px,
	   no border) plus the filled secondary variant. app.css still owns
	   the .btn base; this context only rescales it. */
	.dialog-footer :global(.btn) {
		padding: 10px 20px;
		border-radius: 8px;
		font-size: 13px;
		border: none;
	}

	.dialog-footer :global(.btn-secondary) {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.dialog-footer :global(.btn-secondary:hover:not(:disabled)) {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	/* Width modifiers */
	.dialog.max-w-sm {
		width: 320px;
	}

	.dialog.max-w-md {
		width: 480px;
	}

	.dialog.max-w-lg {
		width: 640px;
	}

	.dialog.max-w-xl {
		width: min(800px, 92vw);
	}

	.dialog.dialog-default {
		width: min(800px, 70vw);
		/* (the old min-width: 800px defeated the min() above and forced
		   horizontal overflow on narrow viewports) */
		min-width: 0;
	}

	/* ── Mobile (≤767px): FULL-SCREEN SHEET ──────────────────────────────
	   No centered card: the dialog fills the viewport, the body column
	   scrolls, the header (title + ✕) pins to the top under the notch and
	   the footer actions pin to the bottom above the home indicator.
	   (Supersedes the old ≤640px stretch rules — same intent, dvh-correct.)
	   Desktop (>767px) never sees any of this. */
	@media (max-width: 767px) {
		.dialog.dialog {
			margin: 0;
			width: 100vw;
			max-width: none;
			height: 100dvh;
			max-height: 100dvh;
			align-items: stretch;
			justify-content: stretch;
			border-radius: 0;
		}

		.dialog-content {
			min-width: 0;
			max-width: 100vw;
			width: 100%;
			height: 100dvh;
			max-height: 100dvh;
			border-radius: 0;
			border: none;
			box-shadow: none;
			overflow: hidden; /* the .dialog-body column scrolls, not the sheet */
			animation: sheetUp 0.25s cubic-bezier(0.16, 1, 0.3, 1);
		}

		@keyframes sheetUp {
			from {
				opacity: 0;
				transform: translateY(24px);
			}
			to {
				opacity: 1;
				transform: none;
			}
		}

		.dialog-header {
			padding: calc(var(--safe-top, 0px) + 10px) 8px 10px 16px;
		}

		.dialog-title {
			font-size: 16px;
			min-width: 0;
			overflow-wrap: anywhere;
		}

		/* Header buttons: 40px touch targets. Maximize is meaningless on a
		   full-screen sheet — hidden (the feature stays on desktop). */
		.dialog-close,
		.dialog-maximize {
			min-width: var(--tap-min, 40px);
			min-height: var(--tap-min, 40px);
			font-size: 17px;
		}

		.dialog-maximize {
			display: none;
		}

		.dialog-description {
			padding: 0 16px 8px;
			font-size: 13px;
			overflow-wrap: anywhere;
		}

		.dialog-description.clamped {
			display: -webkit-box;
			-webkit-box-orient: vertical;
			-webkit-line-clamp: 3;
			line-clamp: 3;
			overflow: hidden;
		}

		.dialog-description:not(.clamped) {
			max-height: 30dvh;
			overflow-y: auto;
			overscroll-behavior: contain;
			flex-shrink: 0;
		}

		.dialog-desc-toggle {
			align-self: flex-start;
			margin: -4px 0 4px 16px;
			background: transparent;
			border: none;
			color: var(--accent);
			font-size: 12px;
			font-weight: 600;
			cursor: pointer;
			padding: 8px 0;
			min-height: var(--tap-min, 40px);
			line-height: 1;
		}

		.dialog-body {
			padding: 12px 16px;
		}

		.dialog-footer {
			padding: 10px 16px max(12px, var(--safe-bottom, 0px));
		}

		.dialog-footer :global(.btn) {
			min-height: var(--tap-min, 40px);
		}
	}
</style>
