<!--
	Popover.svelte — anchored popup on a native <dialog> element.

	Why: div-based dropdowns (position:absolute + z-index) get trapped by
	ancestors that create stacking contexts or containing blocks for
	fixed elements (isolation, transforms — e.g. the frost cards' hover
	lift — and backdrop-filter carriers), and they can end up BENEATH
	transparent click-away backdrops, so menu items can't be selected at
	all. With modal=true (the default) the dialog opens with showModal():
	it renders in the browser's TOP LAYER — always above every page layer,
	immune to every stacking/containing-block trap — with a native dimmed
	backdrop, native Esc-to-close and click-outside-to-close.

	Usage:
		<button bind:this={trigger} onclick={() => (open = !open)}>…</button>
		<Popover bind:open {trigger} onclose={() => …}>
			<div class="menu"> …items… </div>
		</Popover>

	- open is two-way; Esc / outside click set it false (and fire onclose).
	- Clicks on the anchor itself are ignored here so the trigger can toggle.
	- The <dialog> only exists while open, so closed popovers cost nothing.
	- modal=false keeps the page fully interactive with focus untouched —
	  ONLY for typing-anchored popovers (omni suggestions, mention
	  autocomplete) whose ancestor chain is transform-free; they stay
	  out of the top layer because showModal would steal the caret.
-->
<script lang="ts">
	import { browser } from "$app/environment";
	import { viewport } from "$lib/utils/viewport.svelte";

	interface Props {
		open?: boolean;
		/** Element the popup anchors to. */
		trigger?: HTMLElement | null;
		/** Fires whenever the popup closes (Esc / outside click). */
		onclose?: () => void;
		/** Align the popup's left/right edge with the trigger's. */
		align?: "left" | "right";
		/** Panel max-height in px before it scrolls internally. */
		maxHeight?: number;
		/** Fixed panel width in px (default: content-driven). */
		width?: number | null;
		/** Size the panel to the trigger's width (omni-bar style dropdowns). */
		matchWidth?: boolean;
		/** showModal() (top layer, default) vs modeless show(). */
		modal?: boolean;
		children?: import("svelte").Snippet;
	}

	let {
		open = $bindable(false),
		trigger = null,
		onclose,
		align = "left",
		maxHeight = 340,
		width = null,
		matchWidth = false,
		modal = true,
		children,
	}: Props = $props();

	let dlg = $state<HTMLDialogElement | null>(null);

	/** Place the panel at the trigger; flip up when cramped. */
	function position(): void {
		if (!dlg || !trigger) return;
		const r = trigger.getBoundingClientRect();
		// A detached/hidden trigger (0×0 — the anchor element was swapped
		// out while open, e.g. a header re-render) must never slam the
		// panel into the top-left corner: keep the last anchored spot.
		if (r.width === 0 && r.height === 0) return;
		if (matchWidth) dlg.style.width = `${trigger.offsetWidth}px`;
		// Positioning safety: the panel may never exceed the viewport —
		// an oversized `width` prop (or a wide matchWidth trigger) is
		// capped to the 8px-inset screen so the clamp math below stays
		// inside [8, innerWidth - w - 8] on every display.
		const w = Math.min(dlg.offsetWidth || width || 170, Math.max(0, window.innerWidth - 16));
		const h = dlg.offsetHeight || 140;
		let top = r.bottom + 4;
		if (top + h > window.innerHeight - 8) {
			top = Math.max(8, r.top - h - 4);
		}
		let left = align === "right" ? r.right - w : r.left;
		left = Math.min(Math.max(8, left), Math.max(8, window.innerWidth - w - 8));
		dlg.style.top = `${top}px`;
		dlg.style.left = `${left}px`;
	}

	$effect(() => {
		if (!browser || !dlg || !open) return;
		if (width) dlg.style.width = `${width}px`;
		if (modal) {
			dlg.showModal(); // top layer — traps cannot reach it here
		} else {
			// show() runs the dialog focusing steps and hijacks the caret —
			// typing popovers must keep focus in the composer
			const prev = document.activeElement as HTMLElement | null;
			dlg.show();
			if (prev && prev !== dlg && document.contains(prev)) {
				prev.focus({ preventScroll: true });
			}
		}
		position();
	});

	/* Re-anchor when the trigger changes while open — a shared popover can
	   move between sibling buttons (e.g. TopBar's @ / bell / phone) and
	   must jump to the button that was actually clicked. */
	$effect(() => {
		if (!browser || !open || !dlg) return;
		if (!trigger) return;
		position();
	});

	/* Rotation safety (mobile only): re-clamp while open so an orientation
	   change can never leave the panel off-screen. Desktop behavior is
	   untouched — modal popovers there keep their open-time anchoring. */
	$effect(() => {
		if (!browser || !open || !viewport.isMobile) return;
		const onResize = () => position();
		window.addEventListener("resize", onResize);
		return () => window.removeEventListener("resize", onResize);
	});

	/* Modeless only: outside click closes (modal closes via its native
	   backdrop — the page behind a showModal() dialog is inert anyway).
	   Scroll/resize tracking keeps the panel anchored while open. */
	$effect(() => {
		if (!browser || !open || modal) return;
		const onDown = (event: PointerEvent) => {
			if (!dlg) return;
			const target = event.target as Node;
			if (dlg.contains(target)) return;
			if (trigger?.contains(target)) return; // trigger toggles itself
			open = false;
			onclose?.();
		};
		const onReflow = () => position();
		document.addEventListener("pointerdown", onDown, true);
		document.addEventListener("scroll", onReflow, true);
		window.addEventListener("resize", onReflow);
		return () => {
			document.removeEventListener("pointerdown", onDown, true);
			document.removeEventListener("scroll", onReflow, true);
			window.removeEventListener("resize", onReflow);
		};
	});

	/** Esc: dialog fires cancel → we own the state. */
	function handleCancel(event: Event): void {
		event.preventDefault();
		open = false;
		onclose?.();
	}

	/** Backdrop click (modal) / dlg.close() from anywhere → sync state. */
	function handleClick(event: MouseEvent): void {
		if (modal && event.target === dlg) {
			open = false;
			onclose?.();
		}
	}

	function handleCloseEvent(): void {
		if (open) {
			open = false;
			// teardown can race the state write — defer side effects
			queueMicrotask(() => onclose?.());
		}
	}
</script>

{#if open}
	<dialog
		bind:this={dlg}
		class="popover-panel"
		oncancel={handleCancel}
		onclick={handleClick}
		onclose={handleCloseEvent}
	>
		<div class="popover-inner" style={maxHeight ? `max-height:${maxHeight}px` : ""}>
			{@render children?.()}
		</div>
	</dialog>
{/if}

<style>
	/* Strip the UA modal styling; the dialog becomes a free-floating
	   panel positioned at the trigger. OPAQUE by default — frost themes
	   override with their popover recipe (same tint every other popup
	   uses). In the top layer z-index is meaningless: nothing can bury
	   it, and transformed ancestors cannot re-anchor it. */
	dialog.popover-panel {
		position: fixed;
		inset: auto;
		margin: 0;
		padding: 0;
		border: 1px solid var(--border-default);
		border-radius: 8px;
		background: var(--popover-tint, var(--bg-surface));
		color: var(--text-primary);
		box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
		overflow: visible;
		/* Positioning safety (any viewport): a panel can never be wider than
		   the screen minus the 8px clamp insets — an oversized `width` prop
		   renders clamped instead of overflowing. */
		max-width: calc(100vw - 16px);
		/* Never inherit pointer-events from hover-gated ancestors (e.g. the
		   message actions strip is pointer-events:none until hovered) — a
		   top-layer popover must always be interactive or its content is
		   unclickable even while open. */
		pointer-events: auto;
	}

	dialog.popover-panel::backdrop {
		background: transparent; /* anchored menus: no dim — the panel is the affordance */
	}

	.popover-inner {
		overflow-y: auto;
		overscroll-behavior: contain;
		border-radius: inherit;
	}

  @media (max-width: 767px) {
    dialog.popover-panel { max-width: calc(100vw - 16px); }
    .popover-inner { max-width: 100%; max-height: calc(100dvh - 16px); overflow-x: auto; }
  }
</style>
