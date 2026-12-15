<!--
	AttachmentSourceMenu.svelte — the mobile half of the attach control
	(ATT-008). ONE component, mounted beside each surface's existing paperclip
	/ "Add" button (topic chat, DM, stream lobby, the task file list).

	DESKTOP: renders nothing, creates no inputs, adds no listeners. The
	surface's `activate()` call falls straight through to `onOpenFiles`, which is
	what its button already did (`fileInputRef?.click()`), so the desktop flow,
	DOM and quick-key (`x`) contract are untouched.

	PHONE / TABLET: `activate()` opens a native-<dialog> menu (Popover, modal →
	top layer, so no stacking trap can bury it) listing the sources the device
	actually has: camera capture, the photo library, and the document picker the
	plain input already opens. Camera/gallery inputs are created while this
	component is mounted and destroyed with it — nothing leaks into
	`document.body` across page switches.

	Why explicit sources instead of trusting the OS sheet: the sheet a plain
	`<input type="file">` produces is browser/chrome policy, not app code — it
	lists camera + library on Android Chrome and iOS Safari, but a WebView shell
	or a Firefox build may only offer files. Camera capture is also the single
	action mobile users look for. The sheet stays reachable as "Choose files".
-->
<script lang="ts">
	import { tick } from "svelte";
	import Popover from "$lib/components/Popover.svelte";
	import {
		ATTACHMENT_SOURCES,
		availableSources,
		createFilePicker,
		type AttachmentSource,
		type FilePickerHandle,
	} from "$lib/utils/file-picker";
	import { isTouchLike } from "$lib/utils/mobile";

	interface Props {
		/** Camera / gallery picks — the SAME entry point pick & drop use. */
		onFiles: (files: File[]) => void;
		/** The surface's own document-picker input (desktop parity, `x` key). */
		onOpenFiles?: () => void;
	}

	let { onFiles, onOpenFiles }: Props = $props();

	/** Devices do not change class mid-session, so the probes are read once. */
	const touchFirst = isTouchLike();
	const sources = availableSources();

	/** Trigger + panel state. MUST be `$state` — a plain `let` anchor was the
	 *  classic Popover bug (untracked ref → the panel opens unanchored). */
	let triggerEl = $state<HTMLElement | null>(null);
	let open = $state(false);

	const pickers = new Map<AttachmentSource, FilePickerHandle>();

	/** Stable entry: created inside the effect, called later from a row tap, so
	 *  the reactive `onFiles` prop is read at CALL time, not captured. */
	function handOff(files: File[]): void {
		onFiles(files);
	}

	$effect(() => {
		if (!touchFirst) return; // desktop never grows an input here
		for (const source of sources) {
			if (source === "files") continue; // the surface owns that input
			pickers.set(source, createFilePicker(source, handOff));
		}
		return () => {
			for (const handle of [...pickers.values()]) handle.destroy();
			pickers.clear();
		};
	});

	/**
	 * What a surface's attach button calls, with itself as the anchor. Desktop
	 * opens the document picker (as before); touch-first opens the menu.
	 */
	export function activate(trigger: HTMLElement | null = null): void {
		if (!touchFirst) {
			onOpenFiles?.();
			return;
		}
		if (trigger) triggerEl = trigger;
		open = !open;
	}

	/**
	 * A menu row: retire the menu, then hand the tap to the matching input.
	 *
	 * The order is NOT cosmetic. While a modal `<dialog>` is open the rest of
	 * the document is an INERT subtree, and the HTML spec's inert rules drop
	 * events dispatched on inert content "whether by the user or
	 * programmatically" — a `input.click()` on an input that lives outside the
	 * dialog is therefore ignorable behaviour, engine by engine. So the dialog
	 * leaves the DOM first (`tick()` flushes it) and only then does the picker
	 * open. Nothing is lost by waiting: transient activation lasts seconds, not
	 * microtasks, so the tap still unlocks the OS sheet.
	 */
	async function choose(source: AttachmentSource): Promise<void> {
		open = false;
		await tick();
		if (source === "files") onOpenFiles?.();
		else pickers.get(source)?.open();
	}
</script>

{#if touchFirst && open}
	<Popover bind:open trigger={triggerEl} align="left" width={216} maxHeight={280}>
		<div class="source-menu" role="menu" aria-label="Attach a file">
			{#each sources as source (source)}
				<button
					type="button"
					class="source-row"
					role="menuitem"
					onclick={() => choose(source)}
				>
					<i class="ph {ATTACHMENT_SOURCES[source].icon}" aria-hidden="true"></i>
					<span>{ATTACHMENT_SOURCES[source].label}</span>
				</button>
			{/each}
		</div>
	</Popover>
{/if}

<style>
	.source-menu {
		display: flex;
		flex-direction: column;
		padding: 4px;
		gap: 2px;
	}

	/* Touch rows: the 44px rule that makes a phone menu usable with a thumb.
	   They are only ever rendered on touch-first devices. */
	.source-row {
		display: flex;
		align-items: center;
		gap: 10px;
		min-height: 44px;
		padding: 0 10px;
		border: none;
		border-radius: 7px;
		background: transparent;
		color: var(--text-primary);
		font-size: 13px;
		font-weight: 500;
		text-align: left;
		cursor: pointer;
		width: 100%;
	}

	.source-row:hover,
	.source-row:focus-visible {
		background: var(--bg-highlight);
		color: var(--accent);
	}

	.source-row .ph {
		font-size: 17px;
		color: var(--text-secondary);
		flex-shrink: 0;
	}

	.source-row:hover .ph,
	.source-row:focus-visible .ph {
		color: var(--accent);
	}
</style>

