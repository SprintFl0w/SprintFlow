<!--
	ReadingViewer.svelte — the ReadingRoom's right pane: title/meta bar,
	review strip (files + links) and the body that renders the selected item
	(markdown doc, meeting transcript, embeddable blob, text, link card or
	saved message).

	Presentational: all data arrives as props, mutations are delegated to the
	parent via onunsave / onsetreview / onremove callbacks.
-->
<script lang="ts">
	import MarkdownRenderer from "$lib/components/MarkdownRenderer.svelte";
	import { viewport } from "$lib/utils/viewport.svelte";
	import type { SavedItem, SharedFileRow } from "$lib/services/api";
	import type { Attachment, StreamLibraryItem, Topic } from "$lib/types";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import {
		canManageLibraryItem,
		currentShelfItem,
		currentUserId,
		fmtBytes,
		fmtDate,
		reviewMeta,
		type Selection,
		type TranscriptLine,
	} from "$lib/components/reading/reading-helpers";

	interface Props {
		streamId: string;
		selected: Selection | null;
		viewerLoading?: boolean;
		viewerError?: string;
		viewerDoc?: Topic | null;
		viewerBlobUrl?: string | null;
		viewerText?: string | null;
		viewerIsMarkdown?: boolean;
		viewerAttachment?: Attachment | null;
		viewerSave?: SavedItem | null;
		viewerLink?: StreamLibraryItem | null;
		/** Shared-file row backing a "shared" selection. */
		viewerShared?: SharedFileRow | null;
		/** Transcript doc + chronological lines for a "transcript" selection. */
		viewerTranscript?: { doc: Topic | null; lines: TranscriptLine[] } | null;
		/** Shelf rows, for the review strip's file/link lookup. */
		files?: StreamLibraryItem[];
		links?: StreamLibraryItem[];
		/** Mobile master-detail: returns to the shelf (only rendered ≤767px). */
		onback?: () => void;
		onunsave: (save: SavedItem) => void;
		onsetreview: (item: StreamLibraryItem, status: string) => void;
		onremove: (item: StreamLibraryItem) => void;
	}

	let {
		streamId,
		selected,
		viewerLoading = false,
		viewerError = "",
		viewerDoc = null,
		viewerBlobUrl = null,
		viewerText = null,
		viewerIsMarkdown = false,
		viewerAttachment = null,
		viewerSave = null,
		viewerLink = null,
		viewerShared = null,
		viewerTranscript = null,
		files = [],
		links = [],
		onback,
		onunsave,
		onsetreview,
		onremove,
	}: Props = $props();

	const meId = currentUserId();

	const viewerTitle = $derived.by(() => {
		if (!selected) return "";
		if (selected.type === "doc") return viewerDoc?.subject ?? "Document";
		if (selected.type === "transcript") return viewerTranscript?.doc?.subject ?? "Meeting transcript";
		if (selected.type === "file") return viewerAttachment?.filename ?? "File";
		if (selected.type === "shared") return viewerShared?.filename ?? viewerAttachment?.filename ?? "File";
		if (selected.type === "link") return viewerLink?.title ?? viewerLink?.url ?? "Link";
		return "Saved message";
	});

	/** Where a shared file was posted — meta + "Open in chat" target. */
	const sharedSource = $derived.by(() => {
		if (selected?.type !== "shared" || !viewerShared) return null;
		if (viewerShared.topic_id && viewerShared.topic_subject) {
			return { id: viewerShared.topic_id, label: viewerShared.topic_subject };
		}
		return null; // stream-description file
	});

	/** Viewer pane renders an embeddable frame for these kinds. */
	const viewerEmbeds = $derived(
		viewerAttachment?.preview_kind === "image" ||
			viewerAttachment?.preview_kind === "pdf" ||
			viewerAttachment?.preview_kind === "video" ||
			viewerAttachment?.preview_kind === "audio",
	);
</script>

<section class="rr-viewer">
	{#if !selected}
		<div class="rr-viewer-empty">
			<i class="ph ph-book-open"></i>
			<p>Pick something from the shelf — documents, transcripts, files and saved messages all open here.</p>
		</div>
	{:else}
		<div class="rr-viewer-head">
			<!-- Mobile master-detail: back to the shelf (never rendered on
			     desktop — viewport-gated). -->
			{#if viewport.isMobile && onback}
				<button class="rr-back" onclick={onback} aria-label="Back to shelf">
					<i class="ph ph-arrow-left"></i>
				</button>
			{/if}
			<div class="rr-viewer-meta">
				<span class="rr-viewer-title" title={viewerTitle}>{viewerTitle}</span>
				<!-- Hover = full ISO datetime when the sub carries a date (date-chip contract) -->
				<span
					class="rr-viewer-sub"
					title={selected.type === "doc"
						? isoChipTitle(viewerDoc?.updated_at)
						: selected.type === "transcript"
							? isoChipTitle(viewerTranscript?.doc?.updated_at)
							: selected.type === "shared"
								? isoChipTitle(viewerShared?.created_at)
								: selected.type === "saved" && viewerSave
									? isoChipTitle(viewerSave.saved_at)
									: ""}
				>
					{#if selected.type === "doc"}
						Document · updated {fmtDate(viewerDoc?.updated_at)}
					{:else if selected.type === "transcript"}
						Meeting transcript · updated {fmtDate(viewerTranscript?.doc?.updated_at)}
					{:else if selected.type === "file"}
						{viewerAttachment?.mime_type} {fmtBytes(viewerAttachment?.size_bytes)}
					{:else if selected.type === "shared"}
						{viewerAttachment?.mime_type} {fmtBytes(viewerAttachment?.size_bytes)}{#if sharedSource}
							· shared in {sharedSource.label}{/if}
					{:else if selected.type === "link"}
						External link
					{:else if viewerSave}
						Saved {fmtDate(viewerSave.saved_at)} · from {viewerSave.topic_subject}
					{/if}
				</span>
			</div>
			<div class="rr-viewer-actions">
				{#if selected.type === "doc"}
					<a class="rr-action" href="/streams/{streamId}/topics/{selected.id}">Open in chat</a>
				{:else if selected.type === "transcript"}
					<a class="rr-action" href="/streams/{streamId}/topics/{selected.id}">Open in chat</a>
				{:else if selected.type === "link" && viewerLink?.url}
					<a class="rr-action" href={viewerLink.url} target="_blank" rel="noopener noreferrer">Open link ↗</a>
				{:else if selected.type === "file" && viewerBlobUrl && viewerAttachment}
					<a class="rr-action" href={viewerBlobUrl} download={viewerAttachment.filename}>Download</a>
				{:else if selected.type === "shared" && viewerAttachment}
					{#if viewerBlobUrl}
						<a class="rr-action" href={viewerBlobUrl} download={viewerAttachment.filename}>Download</a>
					{/if}
					{#if sharedSource}
						<a class="rr-action" href="/streams/{streamId}/topics/{sharedSource.id}">Open in chat</a>
					{/if}
				{:else if selected.type === "saved" && viewerSave}
					<a class="rr-action" href="/streams/{streamId}/topics/{viewerSave.topic_id}">Open in chat</a>
					<button class="rr-action" onclick={() => viewerSave && onunsave(viewerSave)}>Remove save</button>
				{/if}
			</div>
		</div>

		<!-- review strip (files + links) -->
		{#if selected.type === "file" || selected.type === "link"}
			{@const shelfItem = currentShelfItem(selected.type, selected.id, files, links)}
			{#if shelfItem}
				<div class="rr-review-strip">
					<span class="rr-review-pill {reviewMeta(shelfItem.review_status).cls}">
						{reviewMeta(shelfItem.review_status).label}
					</span>
					{#if shelfItem.reviewed_by_name}
						<span class="rr-review-by">by {shelfItem.reviewed_by_name}</span>
					{/if}
					<span class="rr-review-btns">
						<button
							class="rr-review-btn approved"
							class:on={shelfItem.review_status === "approved"}
							onclick={() => onsetreview(shelfItem, "approved")}
						>Approve</button>
						<button
							class="rr-review-btn changes"
							class:on={shelfItem.review_status === "changes_requested"}
							onclick={() => onsetreview(shelfItem, "changes_requested")}
						>Request changes</button>
						<button
							class="rr-review-btn pending"
							class:on={shelfItem.review_status === "pending"}
							onclick={() => onsetreview(shelfItem, "pending")}
						>Pending</button>
						{#if canManageLibraryItem(shelfItem, meId)}
							<button class="rr-review-btn danger" onclick={() => onremove(shelfItem)}>Delete</button>
						{/if}
					</span>
				</div>
				{#if shelfItem.description}
					<div class="rr-item-desc">{shelfItem.description}</div>
				{/if}
			{/if}
		{/if}

		<div class="rr-viewer-body">
			{#if viewerLoading}
				<div class="rr-viewer-empty"><i class="ph ph-circle-notch ph-spin"></i> Opening…</div>
			{:else if viewerError}
				<div class="rr-viewer-empty"><i class="ph ph-warning"></i> {viewerError}</div>
			{:else if selected?.type === "doc" && viewerDoc}
				<div class="rr-markdown">
					<MarkdownRenderer content={viewerDoc.description || "_This document has no content yet._"} />
				</div>
			{:else if selected?.type === "transcript" && viewerTranscript}
				{#if viewerTranscript.doc?.description}
					<div class="rr-markdown rr-transcript-summary">
						<MarkdownRenderer content={viewerTranscript.doc.description} />
					</div>
				{/if}
				{#if viewerTranscript.lines.length === 0}
					<div class="rr-viewer-empty">
						<i class="ph ph-subtitles"></i>
						<p>No transcript lines yet.</p>
					</div>
				{:else}
					<div class="rr-transcript">
						{#each viewerTranscript.lines as line, i (i)}
							<div class="rr-line">
								<span class="rr-line-meta">{line.name || "Speaker"} · {fmtDate(line.created_at)}</span>
								<div class="rr-line-text">{line.content}</div>
							</div>
						{/each}
					</div>
				{/if}
			{:else if selected?.type === "saved" && viewerSave}
				<div class="rr-saved-meta" title={isoChipTitle(viewerSave.created_at)}>
					{viewerSave.sender_name || "Someone"} · {fmtDate(viewerSave.created_at)}
				</div>
				<div class="rr-markdown">
					<MarkdownRenderer content={viewerSave.content || "_Empty message._"} />
				</div>
			{:else if selected?.type === "link" && viewerLink}
				<div class="rr-link-card">
					<i class="ph ph-link"></i>
					<div>
						<div class="rr-link-url">{viewerLink.url}</div>
						{#if viewerLink.description}
							<div class="rr-link-desc">{viewerLink.description}</div>
						{/if}
						<div class="rr-link-hint">Links open in a new tab (external pages can't be framed).</div>
					</div>
				</div>
			{:else if viewerBlobUrl && viewerAttachment}
				{#if viewerEmbeds}
					{#if viewerAttachment.preview_kind === "image"}
						<img class="rr-image" src={viewerBlobUrl} alt={viewerAttachment.filename} />
					{:else if viewerAttachment.preview_kind === "pdf"}
						<iframe class="rr-frame" title={viewerAttachment.filename} src={viewerBlobUrl}></iframe>
					{:else if viewerAttachment.preview_kind === "video"}
						<video class="rr-media" src={viewerBlobUrl} controls>
							<track kind="captions" />
						</video>
					{:else}
						<audio class="rr-audio" src={viewerBlobUrl} controls></audio>
					{/if}
				{:else}
					<div class="rr-link-card">
						<i class="ph ph-file"></i>
						<div>
							<div class="rr-link-url">{viewerAttachment.filename}</div>
							<div class="rr-link-hint">Preview isn't available for this type — use Download.</div>
						</div>
					</div>
				{/if}
			{:else if viewerText !== null && viewerAttachment}
				{#if viewerIsMarkdown}
					<div class="rr-markdown"><MarkdownRenderer content={viewerText} /></div>
				{:else}
					<pre class="rr-text">{viewerText}</pre>
				{/if}
			{/if}
		</div>
	{/if}
</section>

<style>
	/* ── viewer ── */
	.rr-viewer {
		display: flex;
		flex-direction: column;
		min-width: 0;
		min-height: 0;
		border: 1px solid var(--border-subtle);
		border-radius: 12px;
		background: var(--bg-surface);
		overflow: hidden;
	}

	.rr-viewer-empty {
		flex: 1;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 10px;
		color: var(--text-tertiary);
		font-size: 13px;
		padding: 30px;
		text-align: center;
	}

	.rr-viewer-empty i { font-size: 30px; }

	.rr-viewer-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 10px;
		padding: 10px 14px;
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.rr-viewer-meta { min-width: 0; }

	.rr-viewer-title {
		display: block;
		font-size: 14px;
		font-weight: 700;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.rr-viewer-sub {
		display: block;
		font-size: 11px;
		color: var(--text-tertiary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.rr-viewer-actions {
		display: inline-flex;
		gap: 6px;
		flex-shrink: 0;
	}

	.rr-action {
		border: 1px solid var(--border-default);
		border-radius: 8px;
		background: var(--bg-elevated);
		color: var(--text-primary);
		font-size: 11.5px;
		padding: 5px 10px;
		cursor: pointer;
		text-decoration: none;
		white-space: nowrap;
	}

	.rr-action:hover { border-color: var(--accent); }

	.rr-review-strip {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
		padding: 8px 14px;
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.rr-review-pill {
		font-size: 10.5px;
		font-weight: 700;
		padding: 2px 8px;
		border-radius: 999px;
	}

	.rr-review-pill.pending {
		background: var(--bg-elevated);
		color: var(--text-tertiary);
	}

	.rr-review-pill.approved {
		background: color-mix(in srgb, var(--status-completed, #2e9e6b) 18%, transparent);
		color: var(--status-completed, #2e9e6b);
	}

	.rr-review-pill.changes {
		background: color-mix(in srgb, #d97706 18%, transparent);
		color: #d97706;
	}

	.rr-review-by { font-size: 11px; color: var(--text-tertiary); }

	.rr-review-btns {
		display: inline-flex;
		gap: 4px;
		margin-left: auto;
	}

	.rr-review-btn {
		border: 1px solid var(--border-default);
		border-radius: 999px;
		background: transparent;
		color: var(--text-secondary);
		font-size: 10.5px;
		padding: 3px 9px;
		cursor: pointer;
	}

	.rr-review-btn:hover { border-color: var(--accent); }

	.rr-review-btn.on { background: var(--bg-highlight); color: var(--text-primary); border-color: var(--accent); }
	.rr-review-btn.danger:hover { border-color: #dc2626; color: #dc2626; }

	.rr-item-desc {
		padding: 8px 14px 0;
		font-size: 12px;
		color: var(--text-secondary);
	}

	.rr-viewer-body {
		flex: 1;
		min-height: 0;
		overflow: auto;
		padding: 14px;
	}

	.rr-image {
		max-width: 100%;
		max-height: 100%;
		display: block;
		margin: 0 auto;
		border-radius: 8px;
	}

	.rr-frame {
		width: 100%;
		height: 100%;
		border: none;
		border-radius: 8px;
		background: white;
	}

	.rr-media {
		max-width: 100%;
		width: 100%;
		border-radius: 8px;
	}

	.rr-audio { width: 100%; margin-top: 20px; }

	.rr-text {
		font-family: var(--font-mono, monospace);
		font-size: 12.5px;
		line-height: 1.55;
		color: var(--text-primary);
		white-space: pre-wrap;
		word-break: break-word;
		margin: 0;
	}

	.rr-markdown {
		max-width: 860px;
		margin: 0 auto;
		font-size: 13.5px;
		line-height: 1.6;
		color: var(--text-primary);
	}

	/* ── meeting transcript ── */
	.rr-transcript-summary {
		padding-bottom: 10px;
		margin-bottom: 10px;
		border-bottom: 1px solid var(--border-subtle);
	}

	.rr-transcript {
		max-width: 860px;
		margin: 0 auto;
		display: flex;
		flex-direction: column;
		gap: 12px;
	}

	.rr-line {
		display: flex;
		flex-direction: column;
		gap: 2px;
		padding: 8px 10px;
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		background: var(--bg-elevated);
	}

	.rr-line-meta {
		font-size: 10.5px;
		font-weight: 700;
		color: var(--text-tertiary);
	}

	.rr-line-text {
		font-size: 12.5px;
		line-height: 1.55;
		color: var(--text-primary);
		white-space: pre-wrap;
		word-break: break-word;
	}

	.rr-saved-meta {
		font-size: 11.5px;
		color: var(--text-tertiary);
		margin-bottom: 8px;
	}

	.rr-link-card {
		display: flex;
		gap: 12px;
		align-items: flex-start;
		max-width: 620px;
		margin: 24px auto;
		padding: 16px 18px;
		border: 1px solid var(--border-default);
		border-radius: 12px;
		background: var(--bg-elevated);
	}

	.rr-link-card i { font-size: 22px; color: var(--accent); }

	.rr-link-url {
		font-size: 13px;
		font-weight: 600;
		color: var(--text-primary);
		word-break: break-all;
	}

	.rr-link-desc {
		font-size: 12px;
		color: var(--text-secondary);
		margin-top: 4px;
	}

	.rr-link-hint {
		font-size: 11px;
		color: var(--text-tertiary);
		margin-top: 6px;
	}

	.ph-spin { animation: rr-spin 1s linear infinite; }
	@keyframes rr-spin { to { transform: rotate(360deg); } }

	/* ── Mobile (≤767px) ────────────────────────────────────────────────
	   Master-detail reader: full width, 16px side padding, ~16px article
	   type; the head and review controls wrap within the viewport. Pairs
	   with the shelf swap in ReadingRoom. */
	@media (max-width: 767px) {
		.rr-viewer {
			flex: 1;
			width: 100%;
			min-height: 0;
		}

		.rr-viewer-head {
			display: grid;
			grid-template-columns: auto minmax(0, 1fr);
			gap: 6px;
			padding: 6px 8px 6px 12px;
		}

		.rr-viewer-meta {
			flex: 1;
		}

		.rr-viewer-actions {
			grid-column: 2;
			flex-wrap: wrap;
		}
		.rr-viewer-title, .rr-viewer-sub { white-space: normal; overflow: visible; overflow-wrap: anywhere; }

		.rr-back {
			flex-shrink: 0;
			width: var(--tap-min, 40px);
			height: var(--tap-min, 40px);
			display: grid;
			place-items: center;
			border: 1px solid var(--border-default);
			border-radius: 8px;
			background: var(--bg-elevated);
			color: var(--text-primary);
			font-size: 16px;
			cursor: pointer;
		}

		.rr-back:active {
			border-color: var(--accent);
		}

		.rr-action {
			min-height: var(--tap-min, 40px);
			padding: 8px 10px;
			font-size: 12px;
		}

		.rr-review-strip {
			flex-wrap: wrap;
			padding: 6px 12px;
		}
		.rr-review-btns { width: 100%; margin-left: 0; flex-wrap: wrap; }

		.rr-review-pill,
		.rr-review-by {
			flex-shrink: 0;
		}

		.rr-review-btn {
			flex: 1 1 auto;
			min-height: var(--tap-min, 40px);
			padding: 0 12px;
			font-size: 11.5px;
		}

		.rr-viewer-body {
			padding: 16px;
		}

		/* Article text reads at phone size (was 12.5–13.5px). */
		.rr-markdown {
			font-size: 16px;
			line-height: 1.65;
		}

		.rr-line-text {
			font-size: 16px;
			line-height: 1.6;
		}

		.rr-text {
			font-size: 16px;
			line-height: 1.6;
		}

		.rr-viewer-empty {
			font-size: 14px;
		}

		.rr-link-url {
			overflow-wrap: anywhere;
		}

		.rr-audio {
			max-width: 100%;
		}
	}

	@media (min-width: 768px) {
		/* The back button only mounts on mobile (viewport-gated markup). */
		.rr-back {
			display: none !important;
		}
	}
</style>
