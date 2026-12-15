<script lang="ts">
	/**
	 * Transcription language picker — the dock's language button.
	 *
	 * An OPAQUE dialog (never a translucent popover — see the stacking
	 * hardening in the capture-bar/theme fixes): the meeting place's
	 * transcription language is a deliberate choice over the live call,
	 * and it must survive every theme's backdrop. Persists via
	 * POST /api/transcripts/language; the sf-transcriber worker reads it
	 * on its next state check and the recording upload snapshots it.
	 */
	import Dialog from "$lib/components/Dialog.svelte";
	import { transcriptsApi } from "$lib/services/api";
	import { callStore } from "$lib/services/calls.svelte";
	import { TRANSCRIPTION_LANGUAGES, languageLabel } from "$lib/services/calls/recording";

	interface Props {
		open?: boolean;
		onClose?: () => void;
	}

	let { open = $bindable(false), onClose }: Props = $props();

	let saving = $state(false);
	let error = $state("");

	const current = $derived(callStore.transcriptionLanguage);

	async function pick(code: string): Promise<void> {
		const topicId = callStore.topicId;
		if (!topicId || saving) return;
		if (code === current) {
			open = false;
			onClose?.();
			return;
		}
		saving = true;
		error = "";
		const prev = current;
		callStore.transcriptionLanguage = code; // optimistic — dialog contract
		try {
			await transcriptsApi.setLanguage(topicId, code);
		} catch (e: any) {
			callStore.transcriptionLanguage = prev; // revert
			error = e?.message || "Could not change the language";
			return;
		} finally {
			saving = false;
		}
		open = false;
		onClose?.();
	}
</script>

<Dialog bind:open {onClose} title="Transcription language" width="sm">
	<p class="dialog-note">
		Applies to this meeting place's transcription — live captions (next
		call) and the recording you make here. Burmese uses the local
		BuzzASR fine-tune; every other language runs whisper-large-v3.
	</p>
	<div class="lang-list" role="listbox" aria-label="Transcription language">
		{#each TRANSCRIPTION_LANGUAGES as lang (lang.code || "default")}
			<button
				class="lang-row"
				class:selected={lang.code === current}
				role="option"
				aria-selected={lang.code === current}
				disabled={saving}
				onclick={() => pick(lang.code)}
			>
				<span class="lang-label">{lang.label}</span>
				{#if lang.code === current}
					<span class="ph ph-check lang-check"></span>
				{/if}
			</button>
		{/each}
	</div>
	{#if error}
		<p class="dialog-error">{error}</p>
	{/if}
	{#if saving}
		<p class="dialog-saving">Saving…</p>
	{/if}
</Dialog>

<style>
	.dialog-note {
		margin: 0 0 14px;
		font-size: 12.5px;
		line-height: 1.5;
		color: var(--text-secondary);
	}

	.lang-list {
		display: flex;
		flex-direction: column;
		gap: 2px;
		max-height: 320px;
		overflow-y: auto;
	}

	.lang-row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 10px;
		width: 100%;
		padding: 9px 12px;
		border: 1px solid transparent;
		border-radius: 8px;
		background: transparent;
		color: var(--text-primary);
		font-size: 13.5px;
		cursor: pointer;
		text-align: left;
	}

	.lang-row:hover {
		background: var(--bg-highlight);
		border-color: var(--border-subtle);
	}

	.lang-row.selected {
		background: var(--bg-highlight);
		border-color: var(--accent);
		color: var(--accent);
	}

	.lang-row:disabled {
		opacity: 0.55;
		cursor: default;
	}

	.lang-check {
		color: var(--accent);
		flex-shrink: 0;
	}

	.dialog-error {
		margin: 10px 0 0;
		font-size: 12.5px;
		color: #f43f5e;
	}

	.dialog-saving {
		margin: 10px 0 0;
		font-size: 12.5px;
		color: var(--text-secondary);
	}
</style>
