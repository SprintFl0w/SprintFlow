<!--
	StagedAttachments — the composer's pre-send attachment tray, shared by
	the chat composer (ChatComposer) and every description composer
	(DescriptionComposer). Renders the "Uploading…" chip while uploads are
	in flight and one preview chip per staged attachment: image thumbnail /
	kind icon, filename, size and a remove button.

	The visual language (chip metrics, thumb, icon) is the chat composer's,
	moved here verbatim so both surfaces stay identical.

	2026-10: gif/webp and video chips also carry a convert action — both run
	entirely in the browser: "→ WebP" uses the animated-WebP encoder
	(convertGifToWebp), "→ WebM" runs WASM ffmpeg (convertVideoToWebm).
	Both swap the tray row.
-->
<script lang="ts">
	import { attachmentImage } from "$lib/utils/attachment-image";
	import { attachmentIcon, formatSize } from "$lib/utils/chat-format";
	import type { Attachment } from "$lib/types";

	interface Props {
		attachments: Attachment[];
		uploading?: boolean;
		onremove: (id: string) => void;
		/** Label for the in-flight chip (chat: "Uploading…"). */
		uploadingLabel?: string;
		/** Convert handler (staging store method) — absent = no buttons. */
		onconvert?: (att: Attachment) => void;
		/** Annotate handler (opens the DoodleModal on the staged image) —
		 * absent = no button. Images only. */
		onannotate?: (att: Attachment) => void;
		/** Attachment ids with a conversion in flight. */
		convertingIds?: string[];
		/** Conversion progress per attachment id (0–100). */
		convertingProgress?: Record<string, number>;
		/** Last conversion error message (rendered inline when present). */
		conversionError?: string | null;
	}

	let { attachments, uploading = false, onremove, uploadingLabel = "Uploading…", onconvert, onannotate, convertingIds = [], convertingProgress = {}, conversionError = null }: Props = $props();

	/** Which conversion a staged attachment offers, if any. */
	function convertTarget(att: Attachment): "webp" | "webm" | null {
		if (att.preview_kind === "video") return "webm";
		if (att.preview_kind === "image") {
			const animated =
				att.animated === true ||
				att.mime_type === "image/gif" ||
				/\.(gif|webp)$/i.test(att.filename) ||
				/\.(gif|webp)(?:[?#]|$)/i.test(att.raw_url);
			if (animated) return "webp";
		}
		return null;
	}

	function isConverting(att: Attachment): boolean {
		return convertingIds.includes(att.id);
	}
</script>

<div class="pending-attachments">
	{#if uploading}
		<span class="pending-chip uploading">{uploadingLabel}</span>
	{/if}
	{#each attachments as att (att.id)}
		<div class="staged-chip" title={att.filename}>
			{#if att.preview_kind === "image"}
				<img class="staged-thumb" use:attachmentImage={att.raw_url} alt={att.filename} />
			{:else}
				<span class="staged-icon">{attachmentIcon(att.preview_kind)}</span>
			{/if}
			<span class="staged-name">{att.filename}</span>
			<span class="staged-size">{formatSize(att.size_bytes)}</span>
			{#if onannotate && att.preview_kind === "image"}
				<button
					class="staged-annotate"
					title="Annotate this image — draw over it before sending"
					aria-label="Annotate image"
					onclick={() => onannotate?.(att)}
				>
					<span class="ph ph-pencil-line"></span>
				</button>
			{/if}
			{#if onconvert && convertTarget(att)}
				{@const target = convertTarget(att)}
				<button
					class="staged-convert"
					title={target === "webp"
						? "Convert this GIF to an animated WebP right in your browser (usually much smaller)"
						: "Convert this video to WebM right in your browser (WASM ffmpeg, VP8 ≤720p)"}
					disabled={isConverting(att)}
					onclick={() => onconvert?.(att)}
				>
					{#if isConverting(att)}
						{#if (convertingProgress[att.id] ?? 0) > 0}
							{convertingProgress[att.id]}%
						{:else}
							<span class="ph ph-spinner-gap spin" aria-hidden="true"></span>
						{/if}
					{:else}
						→ {target === "webp" ? "WebP" : "WebM"}
					{/if}
				</button>
			{/if}
			<button
				class="staged-remove"
				title="Remove attachment"
				onclick={() => onremove(att.id)}
			>✕</button>
		</div>
	{/each}
	{#if conversionError}
		<span class="convert-error" role="alert">{conversionError}</span>
	{/if}
</div>

<style>
	.pending-attachments {
		display: flex;
		flex-wrap: wrap;
		gap: 4px;
		padding: 0 4px 6px;
	}

	.pending-chip {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 9.5px;
		color: var(--text-primary);
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 2px 9px;
		max-width: 260px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.pending-chip.uploading {
		color: var(--text-tertiary);
		font-style: italic;
	}

	.staged-chip {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 9.5px;
		color: var(--text-primary);
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 3px 8px;
		max-width: 300px;
	}

	.staged-thumb {
		width: 26px;
		height: 26px;
		object-fit: cover;
		border-radius: 5px;
		border: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.staged-icon {
		font-size: 14px;
		flex-shrink: 0;
	}

	.staged-name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		max-width: 160px;
	}

	.staged-size {
		color: var(--text-tertiary);
		font-size: 8.5px;
		flex-shrink: 0;
	}

	/* ── convert action (gif → webp in-browser · video → webm server-side) ── */
	.staged-annotate {
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 5px;
		color: var(--text-tertiary);
		font-size: 10px;
		padding: 1px 4px;
		cursor: pointer;
		flex-shrink: 0;
		line-height: 1;
		transition: border-color 0.15s, color 0.15s;
	}
	.staged-annotate:hover {
		border-color: var(--accent);
		color: var(--accent);
	}
	.staged-convert {
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 5px;
		color: var(--text-tertiary);
		font-family: inherit;
		font-size: 8.5px;
		padding: 1px 5px;
		cursor: pointer;
		flex-shrink: 0;
		white-space: nowrap;
		transition: border-color 0.15s, color 0.15s;
	}

	.staged-convert:hover:not(:disabled) {
		border-color: var(--accent);
		color: var(--accent);
	}

	.staged-convert:disabled {
		opacity: 0.6;
		cursor: default;
	}

	.staged-convert .spin {
		animation: staged-spin 0.9s linear infinite;
	}

	@keyframes staged-spin {
		to {
			transform: rotate(360deg);
		}
	}

	.convert-error {
		flex-basis: 100%;
		font-size: 9.5px;
		color: var(--status-blocked, #ef4444);
	}

	.staged-remove {
		background: none;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 10px;
		padding: 0 2px;
		flex-shrink: 0;
	}

	.staged-remove:hover {
		color: var(--status-blocked);
	}
	@media (max-width: 767px) {
		.staged-chip {
			display: grid;
			grid-template-columns: 26px minmax(0, 1fr) auto auto auto;
			max-width: 100%;
			min-width: 0;
			box-sizing: border-box;
		}
		.staged-thumb, .staged-icon { grid-column: 1; grid-row: 1 / 3; }
		.staged-name {
			grid-column: 2 / 6;
			grid-row: 1;
			max-width: none;
			min-width: 0;
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}
		.staged-size { grid-column: 2; grid-row: 2; }
		.staged-annotate { grid-column: 3; grid-row: 2; }
		.staged-convert { grid-column: 4; grid-row: 2; }
		.staged-remove { grid-column: 5; grid-row: 2; }
		.staged-annotate, .staged-convert, .staged-remove { min-width: 28px; min-height: 28px; font-size: 11px; }
		.convert-error { min-width: 0; overflow-wrap: anywhere; }
	}
</style>
