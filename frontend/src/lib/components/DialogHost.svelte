<!--
	DialogHost.svelte — single mount point for the promise-based dialog
	service (dialogs.svelte.ts). Rendered ONCE in the root layout; every
	confirmDialog / alertDialog / promptDialog call renders here, FIFO.

	Built on Dialog.svelte (native <dialog> showModal → top layer), so a
	question opened above any other modal still stacks on top, Esc and
	backdrop clicks cancel natively, and theming matches every other dialog.
-->
<script lang="ts">
	import { dialogState, settleDialog } from "$lib/services/dialogs.svelte";
	import Dialog from "./Dialog.svelte";

	const active = $derived(dialogState.queue[0] ?? null);

	let inputValue = $state("");
	let inputEl = $state<HTMLInputElement | null>(null);
	let confirmBtn = $state<HTMLButtonElement | null>(null);

	const TONE_ICON: Record<string, string> = {
		error: "ph-warning-octagon",
		warning: "ph-warning",
		info: "ph-info",
	};

	const icon = $derived.by(() => {
		const req = active;
		if (!req || req.variant === "prompt") return null;
		// confirm shows a red warning glyph only when destructive;
		// alert always shows its tone glyph
		if (req.variant === "confirm") {
			return req.danger ? { cls: "ph-warning", color: "error" } : null;
		}
		return { cls: TONE_ICON[req.tone as string] ?? "ph-info", color: req.tone as string };
	});

	const width = $derived(active?.variant === "confirm" ? "md" : "sm");

	// Prompt buffers + focus follow the front-of-queue request. Focus runs in
	// a timeout because Dialog.svelte calls showModal() in its own $effect —
	// focusing inside a not-yet-shown dialog is a silent no-op.
	$effect(() => {
		const req = active;
		if (!req) return;
		if (req.variant === "prompt") inputValue = req.initialValue;
		const timer = setTimeout(() => {
			if (req.variant === "prompt") {
				if (!inputEl) return;
				inputEl.focus();
				if (req.initialValue) inputEl.select();
			} else {
				confirmBtn?.focus();
			}
		}, 0);
		return () => clearTimeout(timer);
	});

	function cancel(req: NonNullable<typeof active>) {
		settleDialog(
			req.id,
			req.variant === "confirm" ? false : req.variant === "prompt" ? null : undefined,
		);
	}

	function confirm(req: NonNullable<typeof active>) {
		if (req.variant === "prompt") {
			if (req.required && !inputValue.trim()) return;
			settleDialog(req.id, inputValue);
			return;
		}
		settleDialog(req.id, true);
	}
</script>

{#if active}
	<Dialog
		open
		title={active.title}
		onClose={() => {
			// the request may already have been settled by Confirm/OK —
			// the dialog element fires close once more while unmounting
			if (active) cancel(active);
		}}
		{width}
		showMaximizeButton={false}
		showCloseButton={active.variant !== "alert"}
	>
		{#if active.message || icon}
			<div class="dlg-message">
				{#if icon}
					<i class="ph {icon.cls} tone-icon {icon.color}"></i>
				{/if}
				{#if active.message}
					<p>{active.message}</p>
				{/if}
			</div>
		{/if}

		{#if active.variant === "prompt"}
			<input
				bind:this={inputEl}
				bind:value={inputValue}
				class="dlg-input"
				type={active.inputType}
				placeholder={active.placeholder || undefined}
				maxlength={active.maxLength ?? undefined}
				onkeydown={(e) => {
					if (e.key === "Enter") {
						e.preventDefault();
						confirm(active);
					}
				}}
			/>
		{/if}

		{#snippet footer()}
			{#if active.variant !== "alert"}
				<button class="btn btn-secondary" onclick={() => cancel(active)}>
					{active.cancelText}
				</button>
			{/if}
			<button
				bind:this={confirmBtn}
				class="btn {active.danger ? 'btn-danger' : 'btn-primary'}"
				disabled={active.variant === "prompt" && active.required && !inputValue.trim()}
				onclick={() => confirm(active)}
			>
				{active.confirmText}
			</button>
		{/snippet}
	</Dialog>
{/if}

<style>
	.dlg-message {
		display: flex;
		align-items: flex-start;
		gap: 10px;
	}

	.dlg-message p {
		margin: 0;
		font-size: 13px;
		line-height: 1.55;
		color: var(--text-secondary);
	}

	.tone-icon {
		font-size: 18px;
		line-height: 1.3;
		flex-shrink: 0;
	}

	.tone-icon.error {
		color: var(--status-blocked);
	}

	.tone-icon.warning {
		color: var(--status-new);
	}

	.tone-icon.info {
		color: var(--accent);
	}

	.dlg-input {
		width: 100%;
		box-sizing: border-box;
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 8px;
		color: var(--text-primary);
		font-size: 13px;
		padding: 9px 12px;
		outline: none;
	}

	.dlg-input:focus {
		border-color: var(--accent);
	}

	/* (button metrics/variants come from Dialog's shared footer rules +
	   app.css .btn-danger — no local copies needed) */
</style>
