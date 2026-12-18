<!--
	TopicAttachments.svelte — the task's OWN file list (detail panel), one
	component for every details surface (TaskFullView, TopicDetailsPanel,
	DetailPanel). Files bind to topic_id on the backend — they belong to
	the TASK, independent of any message in its thread.

	Same upload tools as the ChatBox composer, always:
	• the pipeline itself is the shared AttachmentManager (pick → size gate →
	  crop → upload → hold) from `$lib/services/attachments.svelte`;
	• files also arrive by desktop drag-and-drop (the whole panel is a drop
	  zone, `fileDropZone`, highlighted while a file drag hovers it) and by
	  Ctrl+V / Cmd+V of a screenshot while the panel holds focus;
	• a single picked image opens the SAME ImageCropModal first ("Crop &
	  attach" / "Attach original", 2048px cap) before it ever hits the wire;
	• multi-file batches upload directly;
	• the same topicsApi.uploadAttachment (dimension probe included);
	• the same previews: image thumbnails and PDFs open the SAME
	  AttachmentPreviewModal chat messages use; other files are chips that
	  open the raw file. Remove is uploader/superuser (server-enforced).
	• VIDEO attachments (Phase 5) mount the TranscriptPlayer inline — the
	  recording plays beside its transcript; `[mm:ss]`-stamped lines seek.
	  The transcript lines ride ONE coalesced classroom read; a 403/404
	  (edition off, no transcript) leaves plain video playback.
-->
<script lang="ts">
	import { attachmentImage } from "$lib/utils/attachment-image";
	import { IS_MOBILE, getApiUrl } from "$lib/api/config";
	import { topicsApi } from "$lib/services/api";
	import { attachmentIcon, formatSize } from "$lib/utils/chat-format";
	import {
		attachmentDownloadUrl,
		previewKindOf,
		type PreviewKind,
	} from "$lib/utils/attachment-file";
	import { jobPercent } from "$lib/utils/upload-jobs";
	import { AttachmentManager, canManageAttachment } from "$lib/services/attachments.svelte";
	import { fileDropZone } from "$lib/utils/file-drop";
	import { filesFromPaste } from "$lib/utils/clipboard";
	import AttachmentSourceMenu from "$lib/components/attachment/AttachmentSourceMenu.svelte";
	import { isTouchLike } from "$lib/utils/mobile";
	import type { Attachment } from "$lib/types";
	import ImageCropModal from "$lib/components/ImageCropModal.svelte";
	import AttachmentPreviewModal from "$lib/components/AttachmentPreviewModal.svelte";
	import TranscriptPlayer from "$lib/components/TranscriptPlayer.svelte";
	import { classroomApi, type ReplayPayload } from "$lib/services/api/_classroom";

	let { topicId }: { topicId: string } = $props();

	// The shared pick → size gate → crop → upload pipeline. The uploader reads
	// topicId at CALL time, so a panel that switches topics never strands a
	// stale id; deletesOnRemove matches this surface's persistent file list.
	const files = new AttachmentManager({
		upload: (file, context) =>
			topicsApi.uploadAttachmentDetailed(file, {
				topicId,
				onProgress: context.onProgress,
				signal: context.signal,
			}),
		deletesOnRemove: true,
	});

	let inputRef = $state<HTMLInputElement | null>(null);
	// Mobile source menu (ATT-008): desktop "Add" clicks the input above, a
	// phone gets camera / photo library / files instead.
	const touchFirst = isTouchLike();
	let sourceMenu = $state<{ activate: (trigger: HTMLElement | null) => void } | null>(null);
	/** Thumbnails whose raw_url 404s degrade to an icon chip (chat parity). */
	let brokenThumbs = $state<Record<string, boolean>>({});
	let previewPopup: {
		kind: PreviewKind;
		url: string;
		filename: string;
		downloadUrl?: string;
	} | null = $state(null);

	// Phase 5: transcript lines for the replay player — ONE coalesced
	// classroom read per topic, fetched only while a video attachment is
	// on the topic. Any failure (edition off, no transcript doc) → null:
	// the video still plays, just without the seekable list.
	let replay = $state<ReplayPayload | null>(null);
	const firstVideoId = $derived(
		files.items.find((a) => a.preview_kind === "video")?.id ?? null,
	);

	/** Inline media URL — mobile builds must hit the configured origin. */
	function mediaUrl(att: Attachment): string {
		return IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url;
	}

	// re-run when the panel switches topics
	$effect(() => {
		void refresh(topicId);
	});

	$effect(() => {
		// tracks the topic id + whether a video attachment exists — the
		// promise writes `replay`, which the effect never reads back.
		const hasVideo = files.items.some((a) => a.preview_kind === "video");
		if (!hasVideo) {
			replay = null;
			return;
		}
		let cancelled = false;
		classroomApi
			.lessonReplay(topicId)
			.then((payload) => {
				if (!cancelled) replay = payload;
			})
			.catch(() => {
				if (!cancelled) replay = null;
			});
		return () => {
			cancelled = true;
		};
	});

	async function refresh(id: string): Promise<void> {
		files.error = null;
		files.items = await topicsApi.listTopicAttachments(id);
	}

	function handleSelected(e: Event): void {
		void files.stageFromInput(e);
	}

	/** Shared intake: desktop drop, camera / photo-library picks and the
	    document picker all arrive as plain File[] → the SAME manager call. */
	function stageFiles(incoming: File[]): void {
		void files.stageFiles(incoming);
	}

	/** Cmd+V / Ctrl+V of a screenshot while this panel holds focus uploads it
	    to the task. A paste aimed elsewhere (a composer, a text field) never
	    reaches this element, so nothing is ever uploaded twice. */
	function handlePaste(event: ClipboardEvent): void {
		const pasted = filesFromPaste(event);
		if (pasted.length === 0) return; // plain text → let the browser paste it
		event.preventDefault();
		void files.stageFiles(pasted);
	}

	function openPreview(kind: PreviewKind, att: Attachment): void {
		previewPopup = {
			kind,
			url: IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url,
			filename: att.filename,
			downloadUrl: attachmentDownloadUrl(att),
		};
	}
</script>

<div
	class="att-section"
	use:fileDropZone={{ onFiles: stageFiles }}
	onpaste={handlePaste}
>
	<div class="att-head">
		<h3 class="att-title">Attachments{files.items.length ? ` (${files.items.length})` : ""}</h3>
		<button
			class="att-add"
			onclick={(e) => sourceMenu?.activate(e.currentTarget)}
			disabled={files.uploading}
			title={files.uploading ? "Uploading…" : touchFirst ? "Attach to this task" : "Attach a file to this task"}
			aria-label="Attach a file to this task"
		>
			<i class="ph ph-paperclip-right"></i>
			{files.uploading ? "Uploading…" : "Add"}
		</button>
		<input
			type="file"
			multiple
			bind:this={inputRef}
			onchange={handleSelected}
			style="display: none"
			aria-hidden="true"
		/>
		<AttachmentSourceMenu
			bind:this={sourceMenu}
			onFiles={stageFiles}
			onOpenFiles={() => inputRef?.click()}
		/>
	</div>

	{#if files.error}<div class="att-error">{files.error}</div>{/if}

	{#if files.items.length === 0 && files.jobs.length === 0}
		<div class="att-empty">No files attached</div>
	{:else}
		<div class="att-list">
			{#each files.jobs as job (job.id)}
				<!-- ATT-010/011: the upload itself is a row — real bytes moved,
					     a Cancel while it runs, Retry when a failure could help. -->
				<div class="att-row pending" data-state={job.state}>
					<i class="ph {job.state === "error" ? "ph-warning" : "ph-circle-notch"} att-icon"
					class:spinning={job.state === "uploading" || job.state === "queued"}></i>
					<span class="att-name" title={job.error ?? job.name}>{job.name}</span>
					<span class="att-size" data-state={job.state}>
						{job.state === "error"
						? "failed"
						: job.state === "cancelled"
						? "cancelled"
						: `${jobPercent(job)}%`}
					</span>
					{#if job.state === "error" && job.retryable}
						<button
							class="att-job-btn"
							title="Retry upload"
							aria-label="Retry {job.name}"
							onclick={() => files.retryJob(job.id)}
						><i class="ph ph-arrows-clockwise"></i></button>
					{/if}
					{#if job.state === "uploading" || job.state === "queued"}
						<button
							class="att-job-btn"
							title="Cancel upload"
							aria-label="Cancel {job.name}"
							onclick={() => files.cancelJob(job.id)}
						><i class="ph ph-x"></i></button>
					{/if}
					{#if job.state === "cancelled" || (job.state === "error" && !job.retryable)}
						<button
							class="att-job-btn"
							title="Dismiss"
							aria-label="Dismiss {job.name}"
							onclick={() => files.dismissJob(job.id)}
						><i class="ph ph-x-circle"></i></button>
					{/if}
				</div>
			{/each}
			{#each files.items as att (att.id)}
				{#if att.preview_kind === "image" && !brokenThumbs[att.raw_url]}
					<!-- chat's image tile: real thumbnail, same preview popup -->
					<div class="att-row att-image-row">
						<button
							class="att-thumb-btn"
							title="Preview {att.filename}"
							onclick={() => openPreview("image", att)}
						>
							<img
								class="att-thumb"
								use:attachmentImage={att.raw_url}
								alt={att.filename}
								loading="lazy"
								decoding="async"
								onerror={() => (brokenThumbs = { ...brokenThumbs, [att.raw_url]: true })}
							/>
						</button>
						<div class="att-fileinfo">
							<span class="att-name" title={att.filename}>{att.filename}</span>
							<span class="att-size">{formatSize(att.size_bytes)}</span>
						</div>
						<a
							class="att-job-btn"
							href={attachmentDownloadUrl(att)}
							download={att.filename}
							rel="noreferrer"
							title="Download {att.filename}"
							aria-label="Download {att.filename}"
						><i class="ph ph-download-simple"></i></a>
						{#if canManageAttachment(att)}
							<button
								class="att-remove"
								onclick={() => files.removeItem(att.id)}
								disabled={files.uploading}
								title="Remove attachment"
								aria-label="Remove {att.filename}"
							><i class="ph ph-x"></i></button>
						{/if}
					</div>
				{:else if att.preview_kind === "pdf"}
					<div class="att-row">
						<button
							class="att-chip-btn"
							title="Preview {att.filename}"
							onclick={() => openPreview("pdf", att)}
						>
							<i class="ph {attachmentIcon(att.preview_kind)} att-icon"></i>
						</button>
						<div class="att-fileinfo">
							<span class="att-name" title={att.filename}>{att.filename}</span>
							<span class="att-size">{formatSize(att.size_bytes)}</span>
						</div>
						<a
							class="att-job-btn"
							href={attachmentDownloadUrl(att)}
							download={att.filename}
							rel="noreferrer"
							title="Download {att.filename}"
							aria-label="Download {att.filename}"
						><i class="ph ph-download-simple"></i></a>
						{#if canManageAttachment(att)}
							<button
								class="att-remove"
								onclick={() => files.removeItem(att.id)}
								disabled={files.uploading}
								title="Remove attachment"
								aria-label="Remove {att.filename}"
							><i class="ph ph-x"></i></button>
						{/if}
					</div>
				{:else if att.preview_kind === "video"}
					<!-- Phase 5: video chips play INLINE with the transcript beside
					     them (one player per topic — the first video row owns it) -->
					<div class="att-row" data-video-row>
						<button class="att-chip-btn" title="Preview {att.filename}" onclick={() => openPreview("video", att)}>
							<i class="ph {attachmentIcon(att.preview_kind)} att-icon"></i>
						</button>
						<div class="att-fileinfo">
							<span class="att-name" title={att.filename}>{att.filename}</span>
							<span class="att-size">{formatSize(att.size_bytes)}</span>
						</div>
						<a
							class="att-job-btn"
							href={attachmentDownloadUrl(att)}
							download={att.filename}
							rel="noreferrer"
							title="Download {att.filename}"
							aria-label="Download {att.filename}"
						><i class="ph ph-download-simple"></i></a>
						{#if canManageAttachment(att)}
							<button
								class="att-remove"
								onclick={() => files.removeItem(att.id)}
								disabled={files.uploading}
								title="Remove attachment"
								aria-label="Remove {att.filename}"
							><i class="ph ph-x"></i></button>
						{/if}
					</div>
					{#if att.id === firstVideoId}
						<div class="att-replay" data-replay-mount>
							<TranscriptPlayer
								recordingUrl={mediaUrl(att)}
								lines={replay?.lines ?? []}
								filename={att.filename}
							/>
						</div>
					{/if}
				{:else}
					<!-- generic file chip — opens the same preview modal; text
					     renders inside it, anything else explains itself -->
					<div class="att-row">
						<button class="att-chip-btn" title="Preview {att.filename}" onclick={() => openPreview(previewKindOf(att), att)}>
							<i class="ph {attachmentIcon(att.preview_kind)} att-icon"></i>
						</button>
						<div class="att-fileinfo">
							<span class="att-name" title={att.filename}>{att.filename}</span>
							<span class="att-size">{formatSize(att.size_bytes)}</span>
						</div>
						<a
							class="att-job-btn"
							href={attachmentDownloadUrl(att)}
							download={att.filename}
							rel="noreferrer"
							title="Download {att.filename}"
							aria-label="Download {att.filename}"
						><i class="ph ph-download-simple"></i></a>
						{#if canManageAttachment(att)}
							<button
								class="att-remove"
								onclick={() => files.removeItem(att.id)}
								disabled={files.uploading}
								title="Remove attachment"
								aria-label="Remove {att.filename}"
							><i class="ph ph-x"></i></button>
						{/if}
					</div>
				{/if}
			{/each}
		</div>
	{/if}

	<!-- Drop feedback: fileDropZone marks the panel with [data-file-drop]
	     while a file drag hovers it. -->
	<div class="att-drop-hint" aria-hidden="true">
		<i class="ph ph-download-simple"></i>
		<span>Drop files to attach</span>
	</div>
</div>

{#if files.pendingCrop}
	<!-- THE chat crop tool — identical editor, same 2048px cap -->
	<ImageCropModal
		file={files.pendingCrop}
		title="Edit image before attaching"
		shape="rect"
		maxSize={2048}
		confirmLabel="Crop & attach"
		secondaryLabel="Attach original"
		busy={files.uploading}
		onconfirm={(cropped) => files.acceptCrop(cropped)}
		onuseoriginal={(original) => files.useOriginal(original)}
		oncancel={() => files.cancelCrop()}
	/>
{/if}

{#if previewPopup}
	<!-- THE chat preview popup (images full-bleed, PDFs embedded) -->
	<AttachmentPreviewModal popup={previewPopup} onclose={() => (previewPopup = null)} />
{/if}

<style>
	.att-section {
		margin-top: 18px;
		padding-top: 12px;
		border-top: 1px solid var(--border-subtle);
		position: relative;
	}

	/* ── Desktop drag-and-drop feedback (ATT-005) ─────────────────────── */
	/* fileDropZone marks the panel with [data-file-drop] while a file drag
	   hovers it. The card is opaque (rgb(from … / 1)) so it stays legible on
	   the frost/glass themes, and never blurs the text under it. */
	.att-drop-hint {
		position: absolute;
		inset: 2px -5px;
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 6px;
		min-height: 44px;
		border: 1.5px dashed var(--accent);
		border-radius: 8px;
		color: var(--text-primary);
		font-size: 11px;
		font-weight: 600;
		white-space: nowrap;
		overflow: hidden;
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
	.att-section:global([data-file-drop="true"]) .att-drop-hint {
		opacity: 1;
		visibility: visible;
	}
	.att-drop-hint .ph {
		font-size: 14px;
		color: var(--accent);
	}

	.att-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
		margin-bottom: 8px;
	}

	.att-title {
		font-size: 11px;
		font-weight: 600;
		color: var(--text-tertiary);
		text-transform: uppercase;
		letter-spacing: 0.06em;
		margin: 0;
	}

	.att-add {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-secondary);
		font-size: 10px;
		font-weight: 600;
		padding: 2px 7px;
		border-radius: 5px;
		cursor: pointer;
		transition: all 0.15s;
	}

	.att-add:hover:not(:disabled) {
		color: var(--accent);
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 10%, transparent);
	}

	.att-add:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	.att-error {
		font-size: 11px;
		color: var(--status-blocked);
		margin-bottom: 6px;
	}

	.att-empty {
		font-size: 11.5px;
		color: var(--text-tertiary);
		font-style: italic;
	}

	.att-list {
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	.att-row {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 4px 5px;
		margin: 0 -5px;
		border-radius: 6px;
		font-size: 12px;
		min-width: 0;
	}

	.att-row:hover {
		background: var(--bg-elevated);
	}

	.att-row.pending {
		opacity: 0.7;
	}

	/* ATT-011: a failed row stays fully visible until dismissed, and says so */
	.att-row.pending[data-state="error"] {
		opacity: 1;
	}

	.att-size[data-state="error"] {
		color: var(--status-blocked);
	}

	/* Cancel / Retry / Dismiss on the in-flight row — same affordance as Remove */
	.att-job-btn {
		flex-shrink: 0;
		width: 18px;
		height: 18px;
		display: flex;
		align-items: center;
		justify-content: center;
		padding: 0;
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 11px;
		border-radius: 4px;
		transition: all 0.15s;
	}

	.att-job-btn:hover {
		color: var(--accent);
	}

	.att-icon {
		flex-shrink: 0;
		font-size: 14px;
		color: var(--text-tertiary);
	}

	.spinning {
		animation: att-spin 0.9s linear infinite;
	}

	@keyframes att-spin {
		to {
			transform: rotate(360deg);
		}
	}

	.att-thumb-btn {
		flex-shrink: 0;
		padding: 0;
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		background: transparent;
		cursor: zoom-in;
		overflow: hidden;
		display: flex;
	}

	.att-thumb {
		display: block;
		width: 72px;
		height: 48px;
		object-fit: cover;
	}

	.att-chip-btn {
		flex-shrink: 0;
		width: 28px;
		height: 28px;
		display: flex;
		align-items: center;
		justify-content: center;
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		background: transparent;
		color: var(--text-secondary);
		text-decoration: none;
	}

	.att-chip-btn:hover {
		border-color: var(--accent);
		color: var(--accent);
	}

	/* Phase 5: the inline replay player under a video chip row */
	.att-replay {
		margin: 4px 0 6px;
		padding: 0 0 0 2px;
		min-width: 0;
	}

	.att-fileinfo {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 0;
	}

	.att-name {
		min-width: 0;
		color: var(--text-primary);
		text-decoration: none;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		font-size: 12px;
	}

	a.att-name:hover,
	.att-fileinfo .att-name:hover {
		color: var(--accent);
		text-decoration: underline;
	}

	.att-size {
		flex-shrink: 0;
		font-size: 10px;
		color: var(--text-tertiary);
	}

	.att-remove {
		flex-shrink: 0;
		width: 18px;
		height: 18px;
		display: flex;
		align-items: center;
		justify-content: center;
		padding: 0;
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 11px;
		border-radius: 4px;
		transition: all 0.15s;
	}

	.att-remove:hover:not(:disabled) {
		color: var(--status-blocked, #f87171);
		background: rgba(248, 113, 113, 0.08);
	}
	@media (max-width: 767px) {
		.att-row:not(.pending) {
			display: grid;
			grid-template-columns: 28px minmax(0, 1fr) 34px 34px;
			gap: 4px 8px;
		}
		.att-row.att-image-row { grid-template-columns: 72px minmax(0, 1fr) 34px 34px; }
		.att-thumb-btn, .att-chip-btn { grid-column: 1; grid-row: 1 / 3; }
		.att-fileinfo { grid-column: 2 / 5; grid-row: 1; }
		.att-row:not(.pending) .att-job-btn { grid-column: 3; grid-row: 2; }
		.att-row:not(.pending) .att-remove { grid-column: 4; grid-row: 2; }
		.att-row:not(.pending) .att-job-btn, .att-row:not(.pending) .att-remove { width: 34px; height: 34px; }
		.att-name { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.att-row.pending { flex-wrap: wrap; }
		.att-row.pending .att-name { flex: 1 1 100%; }
	}

	/* ── Touch (ATT-009) ──────────────────────────────────────────────────
	   The panel is the one attachment surface whose controls are thumb-sized
	   by accident on a phone (an 18px ✕, a 10px chip). Inert on desktop — the
	   query cannot match a mouse-first device. */
	@media (hover: none) and (pointer: coarse) {
		.att-add {
			min-height: 34px;
			padding: 6px 11px;
			font-size: 11px;
		}

		.att-remove {
			width: 34px;
			height: 34px;
			font-size: 14px;
		}

		.att-thumb-btn,
		.att-chip-btn {
			-webkit-tap-highlight-color: transparent;
		}
	}
</style>
