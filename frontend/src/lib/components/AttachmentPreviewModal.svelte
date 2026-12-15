<!--
	AttachmentPreviewModal.svelte — THE attachment preview popup, extracted
	verbatim from ChatMessageBody so EVERY surface (chat messages, the task
	file list, …) shows the SAME preview: full-bleed image or embedded PDF
	inside an opaque dialog, with "Open original" and Esc/backdrop close.

	Part 4 (ATT-013/014) widened it from image/pdf-only to every kind the
	server labels (`image | pdf | video | audio | text | other`), added a
	Download action on the server's `?download=1` route (so the file lands
	under its real name instead of whatever the browser derived from the URL),
	and a byte-capped in-dialog text preview. Callers pass a plain
	`AttachmentPreview` object, so any surface can open a preview without
	owning an Attachment row.
-->
<script lang="ts">
	import Modal from "./Modal.svelte";
	import { attachmentImage } from "$lib/utils/attachment-image";
	import { fetchWithAuth } from "$lib/services/api";
	import {
		previewTextFromBlob,
		type PreviewKind,
	} from "$lib/utils/attachment-file";

	export interface AttachmentPreview {
		kind: PreviewKind;
		/** Inline (raw) URL — the server's own path, already API-rooted. */
		url: string;
		filename: string;
		/** Saves under the real filename; omitted = no Download action. */
		downloadUrl?: string;
	}

	let {
		popup,
		onclose,
	}: {
		popup: AttachmentPreview | null;
		onclose: () => void;
	} = $props();

	const KIND_ICON: Record<PreviewKind, string> = {
		image: "🖼",
		pdf: "📕",
		video: "🎬",
		audio: "🔊",
		text: "📄",
		other: "📎",
	};

	/** Text bodies are fetched with the session token (raw_url is authed). */
	let text = $state<string | null>(null);
	let textLoading = $state(false);
	let textError = $state<string | null>(null);

	$effect(() => {
		if (!popup || popup.kind !== "text") return;
		const url = popup.url;
		let cancelled = false;
		text = null;
		textError = null;
		textLoading = true;
		void (async () => {
			try {
				const response = await fetchWithAuth(url);
				if (!response.ok) throw new Error(`HTTP ${response.status}`);
				const body = await previewTextFromBlob(await response.blob());
				if (!cancelled) text = body;
			} catch (error) {
				if (!cancelled) textError = error instanceof Error ? error.message : "Preview failed";
			} finally {
				if (!cancelled) textLoading = false;
			}
		})();
		return () => {
			cancelled = true;
		};
	});
</script>

{#if popup}
	<Modal {onclose}>
		<div class="attachment-popup" aria-label="Preview of {popup.filename}">
			<div class="attachment-popup-header">
				<span class="attachment-popup-icon">{KIND_ICON[popup.kind] ?? KIND_ICON.other}</span>
				<span class="attachment-popup-title" title={popup.filename}>
					{popup.filename}
				</span>
				{#if popup.downloadUrl}
					<a
						class="attachment-popup-open"
						href={popup.downloadUrl}
						download={popup.filename}
						rel="noreferrer"
					>Download</a>
				{/if}
				<a
					class="attachment-popup-open"
					href={popup.url}
					target="_blank"
					rel="noreferrer"
				>Open original</a>
				<button
					class="attachment-popup-close"
					aria-label="Close preview"
					title="Close (Esc)"
					onclick={onclose}
				>
					<span class="ph ph-x"></span>
				</button>
			</div>
			<div class="attachment-popup-body">
				{#if popup.kind === "image"}
					<img use:attachmentImage={popup.url} alt={popup.filename} />
				{:else if popup.kind === "video"}
					<!-- controls ride the browser's own player; nothing here
					     executes file content (ATT-014) -->
					<video src={popup.url} controls playsinline></video>
				{:else if popup.kind === "audio"}
					<div class="attachment-popup-audio">
						<span>{popup.filename}</span>
						<audio src={popup.url} controls></audio>
					</div>
				{:else if popup.kind === "text"}
					{#if textLoading}<div class="attachment-popup-note">Reading…</div>{/if}
					{#if textError}
						<div class="attachment-popup-note">Preview failed: {textError}</div>
					{/if}
					{#if text !== null}
						<pre class="attachment-popup-text">{text}</pre>
					{/if}
				{:else if popup.kind === "pdf"}
					<object
						type="application/pdf"
						data={popup.url}
						title={popup.filename}
					>
						<iframe src={popup.url} title={popup.filename}></iframe>
					</object>
				{:else}
					<!-- No in-browser renderer for this type: say so, offer the
					     download, never try to display it inline. -->
					<div class="attachment-popup-unknown">
						<i class="ph ph-file-dots"></i>
						<span>No in-app preview for {popup.filename}</span>
						{#if popup.downloadUrl}
							<a href={popup.downloadUrl} download={popup.filename} rel="noreferrer">
								Download the file
							</a>
						{:else}
							<a href={popup.url} target="_blank" rel="noreferrer">Open original</a>
						{/if}
					</div>
				{/if}
			</div>
		</div>
	</Modal>
{/if}

<style>
	.attachment-popup {
		/* OPAQUE popup rule (2026-10) — alpha-1 popover tint per theme */
		background: var(--popover-tint, var(--bg-surface));
		border: 1px solid var(--border-default);
		border-radius: 12px;
		width: min(900px, 90vw);
		max-height: 88vh;
		display: flex;
		flex-direction: column;
		overflow: hidden;
		box-shadow: var(--shadow-lg);
	}

	.attachment-popup-header {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 10px 14px;
		border-bottom: 1px solid var(--border-subtle);
	}

	.attachment-popup-icon {
		font-size: 15px;
	}

	.attachment-popup-title {
		font-size: 12px;
		font-weight: 600;
		color: var(--text-primary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		flex: 1;
	}

	.attachment-popup-open {
		font-size: 10.5px;
		color: var(--accent);
		text-decoration: none;
	}

	.attachment-popup-open:hover {
		text-decoration: underline;
	}

	.attachment-popup-close {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		width: 24px;
		height: 24px;
		display: grid;
		place-items: center;
		border-radius: 6px;
	}

	.attachment-popup-close:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.attachment-popup-body {
		overflow: auto;
		display: flex;
		align-items: center;
		justify-content: center;
		padding: 12px;
	}

	.attachment-popup-body img {
		max-width: 100%;
		max-height: 70vh;
		border-radius: 8px;
	}

	.attachment-popup-body object,
	.attachment-popup-body iframe {
		width: min(860px, 86vw);
		height: 72vh;
		border: none;
		border-radius: 8px;
		background: white;
	}

	.attachment-popup-body video {
		max-width: 100%;
		max-height: 70vh;
		border-radius: 8px;
		background: var(--bg-deepest);
	}

	.attachment-popup-audio {
		display: flex;
		align-items: center;
		gap: 10px;
		width: 100%;
	}

	.attachment-popup-audio audio {
		flex: 1;
		height: 36px;
	}

	.attachment-popup-audio > span {
		font-size: 12px;
		color: var(--text-secondary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.attachment-popup-note {
		font-size: 12px;
		color: var(--text-tertiary);
	}

	/* Plain-text body: monospace, wraps, scrolls inside the capped dialog. */
	.attachment-popup-text {
		align-self: stretch;
		max-width: 100%;
		max-height: 70vh;
		overflow: auto;
		margin: 0;
		padding: 12px;
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		background: var(--bg-elevated);
		color: var(--text-primary);
		font-family: var(--font-mono, monospace);
		font-size: 12px;
		line-height: 1.5;
		white-space: pre-wrap;
		word-break: break-word;
	}

	.attachment-popup-unknown {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 8px;
		padding: 24px 12px;
		font-size: 12px;
		color: var(--text-secondary);
	}

	.attachment-popup-unknown .ph {
		font-size: 28px;
		color: var(--text-tertiary);
	}

	.attachment-popup-unknown a {
		color: var(--accent);
	}
	@media (max-width: 767px) {
		.attachment-popup-header { flex-wrap: wrap; }
		.attachment-popup-icon { order: 0; }
		.attachment-popup-title {
			order: 1;
			flex: 1 1 calc(100% - 64px);
			min-width: 0;
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}
		.attachment-popup-close { order: 2; flex-shrink: 0; }
		.attachment-popup-open { order: 3; }
		.attachment-popup-audio { flex-direction: column; align-items: stretch; min-width: 0; }
		.attachment-popup-audio > span { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.attachment-popup-audio audio { flex: none; width: 100%; min-width: 0; }
		.attachment-popup-unknown { min-width: 0; overflow-wrap: anywhere; }
	}
</style>
