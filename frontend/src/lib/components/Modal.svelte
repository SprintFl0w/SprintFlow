<!--
	Modal.svelte — centered modal on a native <dialog> element.

	showModal() lifts it into the browser's TOP LAYER: the ::backdrop dims
	the page natively, Esc closes via oncancel, backdrop clicks close via
	the target check, and no ancestor stacking context (isolation,
	transform, frost backdrop-filter carriers) can bury or trap it.

	The dialog is a transparent full-viewport flex host — the wrapped
	content keeps its own panel styles (background, width, radius).

	Usage:
		{#if isOpen}
			<Modal onclose={close}>
				<div class="modal"> …existing panel markup… </div>
			</Modal>
		{/if}
-->
<script lang="ts">
	import { browser } from "$app/environment";

	interface Props {
		/** True while mounted (mount inside an {#if open} block). */
		open?: boolean;
		/** Fires on Esc / backdrop click / programmatic close. */
		onclose?: () => void;
		children?: import("svelte").Snippet;
	}

	let { open = true, onclose, children }: Props = $props();

	let dlg = $state<HTMLDialogElement | null>(null);

	$effect(() => {
		if (!browser || !dlg || !open) return;
		if (!dlg.open) dlg.showModal();
	});

	function handleCancel(event: Event): void {
		event.preventDefault();
		open = false;
		onclose?.();
	}

	function handleClick(event: MouseEvent): void {
		// only direct clicks on the dialog (the dimmed area around content)
		if (event.target === dlg) {
			open = false;
			onclose?.();
		}
	}

	function handleCloseEvent(): void {
		if (open) {
			open = false;
			onclose?.();
		}
	}
</script>

{#if open}
	<dialog
		bind:this={dlg}
		class="modal-dialog"
		oncancel={handleCancel}
		onclick={handleClick}
		onclose={handleCloseEvent}
	>
		{@render children?.()}
	</dialog>
{/if}

<style>
	dialog.modal-dialog {
		position: fixed;
		inset: 0;
		margin: 0;
		padding: 0;
		border: none;
		background: transparent;
		width: 100vw;
		height: 100vh;
		max-width: none;
		max-height: none;
		display: flex;
		align-items: center;
		justify-content: center;
		overflow: visible;
	}

	dialog.modal-dialog::backdrop {
		background: rgba(0, 0, 0, 0.7); /* dim only — no whole-page blur */
	}

  /* ── Mobile (≤767px): FULL-SCREEN SHEET ──────────────────────────────
     The wrapped panel becomes the sheet: fixed inset 0, no centered card,
     no padding — the panel fills the viewport and scrolls its own column.
     Safe-area bands keep content clear of the notch / home indicator
     (0px on devices without insets). Desktop stays a centered modal. */
  @media (max-width: 767px) {
    dialog.modal-dialog {
      position: fixed;
      inset: 0;
      height: 100dvh;
      padding: var(--safe-top, 0px) 0 var(--safe-bottom, 0px);
      align-items: stretch;
    }

    dialog.modal-dialog > :global(*) {
      min-width: 0;
      width: 100%;
      max-width: 100%;
      height: 100%;
      max-height: 100%;
      overflow-y: auto;
      border-radius: 0;
      box-shadow: none;
    }
  }
</style>
