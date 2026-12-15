<!--
	ReadingRoom.svelte — a stream's reading room (stream overhaul).

	One shelf for everything readable in the stream:
	  • Documents      — doc-type topics of the stream (rendered as markdown)
	  • Transcripts    — meeting transcripts (topic_type='transcript'), own
	                     category; the viewer renders the transcript lines
	  • Files          — uploads shelved via the stream library (PDF / images /
	                     text / video / audio, with auth-scoped blob viewing)
	  • Shared files   — EVERY file shared in the stream (chat uploads across
	                     its topics, task file lists, description files)
	  • Links          — external URLs (repo, design, spec, …)
	  • Saved          — the CURRENT USER's stream-scoped saved messages

	Left = the shelf, right = the viewer. Files stream through authenticated
	blob URLs (element loads cannot carry an Authorization header). Review
	status (pending / approved / changes_requested) is a light-weight loop on
	every library shelf item.

	ATT-017: the shelf uploads through the universal AttachmentManager — the
	picker, the desktop drop zone, the screenshot paste and the per-file job
	board (progress / cancel / retry) are the SAME pipeline chat and the task
	file list use; only the upload endpoint is the shelf's own.

	Split: pure meta formatting + selection/manage helpers live in
	`reading/reading-helpers.ts`; the right pane is `reading/ReadingViewer.svelte`.
	This file keeps the shelf, the data loading and the mutations.
-->
<script lang="ts">
	import { onDestroy } from "svelte";
	import ReadingViewer from "$lib/components/reading/ReadingViewer.svelte";
	import { viewport } from "$lib/utils/viewport.svelte";
	import {
		fileIcon,
		reviewGlyph,
		reviewMeta,
		selectionExists,
		type Selection,
		type TranscriptLine,
	} from "$lib/components/reading/reading-helpers";
	import {
		fetchAttachmentBlob,
		libraryApi,
		messagesApi,
		savedApi,
		topicsApi,
		type SavedItem,
		type SharedFileRow,
	} from "$lib/services/api";
	import type { Attachment, StreamLibraryItem, Topic } from "$lib/types";
	import { AttachmentManager } from "$lib/services/attachments.svelte";
	import { fileDropZone } from "$lib/utils/file-drop";
	import { filesFromPaste } from "$lib/utils/clipboard";
	import { fileDedupeKey } from "$lib/utils/upload-jobs";
	import { validateUploadFile } from "$lib/utils/upload-limits";
	import UploadJobRow from "$lib/components/UploadJobRow.svelte";
	import AttachmentSourceMenu from "$lib/components/attachment/AttachmentSourceMenu.svelte";
	import ImageCropModal from "$lib/components/ImageCropModal.svelte";
	import { isTouchLike } from "$lib/utils/mobile";

	interface Props {
		streamId: string;
	}

	let { streamId }: Props = $props();

	// ── shelf data ────────────────────────────────────────────────────────
	let docs = $state<Topic[]>([]);
	let transcripts = $state<Topic[]>([]);
	let items = $state<StreamLibraryItem[]>([]);
	let sharedFiles = $state<SharedFileRow[]>([]);
	let saves = $state<SavedItem[]>([]);
	let loading = $state(true);
	let loadError = $state("");

	let selected = $state<Selection | null>(null);

	// ── Mobile master-detail (≤767px) ─────────────────────────────────────
	// Phones show EITHER the shelf OR the viewer, full width: picking an
	// item swaps the shelf out for the reader (the isMobile class gates in
	// the markup below), the reader's back button returns to the shelf.
	// Desktop keeps the side-by-side grid — none of this applies >767px.

	/** Reader's back button (mobile): drop the selection, keep the viewer
	 *  state honest (blob revoked) and reveal the shelf again. */
	function backToShelf(): void {
		clearViewer();
		selected = null;
	}

	const files = $derived(items.filter((i) => i.kind === "file"));
	const links = $derived(items.filter((i) => i.kind === "link"));

	// ── universal intake (ATT-017) ──────────────────────────────────────────
	// The shelf uploads through the SAME AttachmentManager chat and the task
	// file list use: pick, desktop drop, screenshot paste, the server-backed
	// size gate, duplicate refusal and the per-file job board. Only the
	// uploader differs — the shelf's own POST /streams/{id}/library/files
	// endpoint, whose item carries the attachment row the manager holds.
	const shelf = new AttachmentManager({
		upload: async (file, context) => {
			const outcome = await libraryApi.uploadFileDetailed(streamId, file, undefined, {
				onProgress: context.onProgress,
				signal: context.signal,
			});
			// Upload completion lands HERE, not in a websocket: the shelf's file
			// list is the server's `items`, and the old picker inserted the new
			// row itself. The realtime `stream.library_changed` nudge only
			// reaches tabs whose omni socket covers this stream, so without this
			// a successful upload would show its progress row, vanish, and
			// leave the file invisible until a manual refresh.
			const item = outcome.item;
			if (outcome.ok && item && !items.some((i) => i.id === item.id)) {
				items = [item, ...items];
			}
			// The manager's contract is the attachment row; the shelf's answer
			// is the library item that wraps it.
			return { ...outcome, attachment: item?.attachment ?? null };
		},
		validate: (file) => validateUploadFile(file),
	});
	/** Touch: the upload button opens camera / library / files; desktop keeps
	 *  clicking the input, exactly like every other surface (ATT-008). */
	const touchFirst = isTouchLike();
	let sourceMenu = $state<{ activate: (trigger: HTMLElement | null) => void } | null>(null);

	/** Desktop drop / camera / library / paste all arrive as plain File[]. */
	function stageFiles(incoming: File[]): void {
		void shelf.stageFiles(incoming);
	}

	/** Cmd+V / Ctrl+V of a screenshot while the shelf holds focus shelves it.
	 *  A paste aimed elsewhere (the link inputs, the viewer) never reaches here. */
	function handleShelfPaste(event: ClipboardEvent): void {
		const pasted = filesFromPaste(event);
		if (pasted.length === 0) return; // plain text → let the browser paste it
		event.preventDefault();
		stageFiles(pasted);
	}

	/** <input> change → the manager (resets the input itself, ATT parity). */
	function handleFilesSelected(event: Event): void {
		void shelf.stageFromInput(event);
	}

	/** Tear the shelf down with uploads still running: abort in flight so a
	 *  navigation cannot leave a half-written row behind. Held rows are real
	 *  shelf items (not drafts), so they stay — removing one is Remove. */
	$effect(() => {
		loading; // track: re-runs when a stream switch starts a reload
		if (loading) shelf.cancelAllJobs();
	});

	// ── viewer state ──────────────────────────────────────────────────────
	let viewerLoading = $state(false);
	let viewerError = $state("");
	let viewerDoc = $state<Topic | null>(null);
	let viewerBlobUrl = $state<string | null>(null);
	let viewerText = $state<string | null>(null);
	let viewerIsMarkdown = $state(false);
	/** Attachment preview resolved for the selected file (for meta actions). */
	let viewerAttachment = $state<Attachment | null>(null);
	let viewerSave = $state<SavedItem | null>(null);
	let viewerLink = $state<StreamLibraryItem | null>(null);
	/** Shared-file row backing a "shared" selection (meta/actions). */
	let viewerShared = $state<SharedFileRow | null>(null);
	/** Transcript doc + its rendered lines (chronological). */
	let viewerTranscript = $state<{ doc: Topic | null; lines: TranscriptLine[] } | null>(null);

	// ── composer state ────────────────────────────────────────────────────
	let fileInput: HTMLInputElement | null = $state(null);
	let showLinkForm = $state(false);
	let linkUrl = $state("");
	let linkTitle = $state("");
	let linkError = $state("");

	// ── loading ───────────────────────────────────────────────────────────
	export async function reload(): Promise<void> {
		loadError = "";
		const results = await Promise.allSettled([
			topicsApi.listDocs(streamId, true),
			libraryApi.list(streamId),
			libraryApi.listSharedFiles(streamId),
			savedApi.listForStream(streamId),
		]);
		// one docs+transcripts fetch, split into their shelf categories
		const allDocs = results[0].status === "fulfilled" ? results[0].value : [];
		docs = allDocs.filter((t) => t.topic_type !== "transcript");
		transcripts = allDocs.filter((t) => t.topic_type === "transcript");
		items = results[1].status === "fulfilled" ? results[1].value : [];
		sharedFiles = results[2].status === "fulfilled" ? results[2].value : [];
		saves = results[3].status === "fulfilled" ? results[3].value.items : [];
		// The manager holds the SHELF's file attachments — that is its dedupe
		// window, so a file already on the shelf is refused instead of uploaded
		// twice. An upload still in flight is not in the server list yet; its
		// job already carries the name/size pair, so the row is skipped here.
		const liveKeys = new Set(
			shelf.jobs
				.filter((j) => j.state === "queued" || j.state === "uploading")
				.map((j) => fileDedupeKey({ name: j.name, size: j.size })),
		);
		const held = items
			.map((i) => i.attachment)
			.filter((a): a is NonNullable<typeof a> => a != null)
			.filter((a) => !liveKeys.has(fileDedupeKey({ name: a.filename, size: a.size_bytes })));
		shelf.items = held;
		if (results.every((r) => r.status === "rejected")) {
			loadError = "Could not load the reading room.";
		}
		loading = false;
		// keep the viewer honest if the selected item vanished
		if (selected && !selectionExists(selected, { docs, transcripts, files, sharedFiles, links, saves })) {
			clearViewer();
			selected = null;
		}
	}

	$effect(() => {
		streamId;
		loading = true;
		selected = null;
		void reload();
	});

	// Realtime: shelf mutations refresh the list; my own saves arrive on the
	// personal channel (message.saved / message.unsaved). Transcript lines
	// (transcript.appended) and new docs (doc.created) land on the stream
	// channel — all debounced into one reload.
	let saveRefreshTimer: ReturnType<typeof setTimeout> | null = null;
	$effect(() => {
		let cleanupLib: (() => void) | undefined;
		let cleanupSave: (() => void) | undefined;
		void (async () => {
			const { wsService } = await import("$lib/services/websocket");
			const onLib = (data: any) => {
				if (data?.stream_id === streamId) void reload();
			};
			const onSave = () => {
				if (saveRefreshTimer) clearTimeout(saveRefreshTimer);
				saveRefreshTimer = setTimeout(() => void reload(), 500);
			};
			const onStreamRefresh = (data: any) => {
				if (data?.stream_id === streamId) onSave();
			};
			wsService.on("stream.library_changed", onLib);
			wsService.on("message.saved", onSave);
			wsService.on("message.unsaved", onSave);
			wsService.on("transcript.appended", onStreamRefresh);
			wsService.on("doc.created", onStreamRefresh);
			cleanupLib = () => {
				wsService.off("stream.library_changed", onLib);
				wsService.off("message.saved", onSave);
				wsService.off("message.unsaved", onSave);
				wsService.off("transcript.appended", onStreamRefresh);
				wsService.off("doc.created", onStreamRefresh);
			};
		})();
		return () => {
			cleanupLib?.();
			if (saveRefreshTimer) clearTimeout(saveRefreshTimer);
		};
	});

	// ── selection → viewer ────────────────────────────────────────────────
	async function select(sel: Selection): Promise<void> {
		selected = sel;
		await openViewer(sel);
	}

	function revokeBlob(): void {
		if (viewerBlobUrl) {
			URL.revokeObjectURL(viewerBlobUrl);
			viewerBlobUrl = null;
		}
	}

	function clearViewer(): void {
		revokeBlob();
		viewerDoc = null;
		viewerText = null;
		viewerIsMarkdown = false;
		viewerAttachment = null;
		viewerSave = null;
		viewerLink = null;
		viewerShared = null;
		viewerTranscript = null;
		viewerError = "";
	}

	/** Resolve an attachment into the viewer's preview (blob / text). */
	async function loadAttachmentPreview(att: Attachment): Promise<boolean> {
		viewerAttachment = att;
		const blob = await fetchAttachmentBlob(att.id);
		if (!blob) return false;
		const kind = att.preview_kind;
		if (kind === "image" || kind === "pdf" || kind === "video" || kind === "audio") {
			revokeBlob();
			viewerBlobUrl = URL.createObjectURL(blob);
		} else if (kind === "text") {
			const text = await blob.text();
			viewerText = text;
			viewerIsMarkdown = /\.md$/i.test(att.filename) || (att.mime_type ?? "").includes("markdown");
		} else {
			// unknown binary — offer a download instead of a broken frame
			revokeBlob();
			viewerBlobUrl = URL.createObjectURL(blob);
		}
		return true;
	}

	async function openViewer(sel: Selection): Promise<void> {
		clearViewer();
		viewerLoading = true;
		try {
			if (sel.type === "doc") {
				viewerDoc = await topicsApi.getById(sel.id);
			} else if (sel.type === "transcript") {
				// the doc meta + its thread AS the transcript body — transcript
				// lines are plain messages on the transcript topic
				const doc = await topicsApi.getById(sel.id).catch(() => null);
				const page = await messagesApi.getByTopic(sel.id, 200).catch(() => null);
				viewerTranscript = {
					doc,
					lines: (page?.items ?? [])
						.filter((msg) => !msg.is_deleted)
						.slice()
						.reverse()
						.map((msg) => ({
							name: msg.sender?.name ?? null,
							content: msg.content,
							created_at: msg.created_at,
						})),
				};
				if (doc) viewerDoc = doc;
			} else if (sel.type === "file") {
				const item = items.find((i) => i.id === sel.id);
				const att = item?.attachment ?? null;
				if (!att) {
					viewerError = "File is missing.";
					return;
				}
				const ok = await loadAttachmentPreview(att);
				if (!ok) viewerError = "Could not load this file.";
			} else if (sel.type === "shared") {
				// attachment-shaped row → same auth'd blob preview as files
				const row = sharedFiles.find((f) => f.id === sel.id);
				if (!row) {
					viewerError = "File is missing.";
					return;
				}
				viewerShared = row;
				const ok = await loadAttachmentPreview(row as Attachment);
				if (!ok) viewerError = "Could not load this file.";
			} else if (sel.type === "link") {
				viewerLink = items.find((i) => i.id === sel.id) ?? null;
			} else {
				viewerSave = saves.find((s) => s.id === sel.id) ?? null;
			}
		} catch (e: any) {
			viewerError = e?.message || "Could not open this item.";
		} finally {
			viewerLoading = false;
		}
	}

	// ── shelf mutations ───────────────────────────────────────────────────

	async function addLink(): Promise<void> {
		linkError = "";
		const url = linkUrl.trim();
		if (!/^https?:\/\//i.test(url)) {
			linkError = "Enter a full http(s) link.";
			return;
		}
		const item = await libraryApi.addLink(streamId, {
			url,
			title: linkTitle.trim() || undefined,
		});
		if (!item) {
			linkError = "Could not attach this link.";
			return;
		}
		linkUrl = "";
		linkTitle = "";
		showLinkForm = false;
		items = [item, ...items];
		await select({ type: "link", id: item.id });
	}

	async function setReview(item: StreamLibraryItem, status: string): Promise<void> {
		const updated = await libraryApi.updateItem(streamId, item.id, { review_status: status });
		if (updated) {
			items = items.map((i) => (i.id === updated.id ? updated : i));
		}
	}

	async function removeItem(item: StreamLibraryItem): Promise<void> {
		const ok = await libraryApi.removeItem(streamId, item.id);
		if (ok) {
			items = items.filter((i) => i.id !== item.id);
			// The manager holds the shelf's attachments for its dedupe window.
			// The attachment row CASCADEs away server-side with the shelf row,
			// so dropping it here keeps a removed file from counting as held.
			if (item.attachment) {
				const gone = item.attachment.id;
				shelf.items = shelf.items.filter((att) => att.id !== gone);
			}
			if (selected && (selected.id === item.id)) {
				clearViewer();
				selected = null;
			}
		}
	}

	async function unsave(save: SavedItem): Promise<void> {
		await savedApi.remove(save.message_id);
		saves = saves.filter((s) => s.id !== save.id);
		if (selected && selected.id === save.id) {
			clearViewer();
			selected = null;
		}
	}

	onDestroy(() => {
		// Teardown mid-upload: abort in flight so the navigation cannot leave
		// a half-written shelf row behind (same contract as the loading guard).
		shelf.cancelAllJobs();
		revokeBlob();
	});
</script>

<div class="reading-room">
	<!-- ── The shelf ─────────────────────────────────────────────────── -->
	<!-- Mobile master-detail: with a selection open the shelf steps out
	     (the reader takes the screen; its back button restores it). -->
	<aside
		class="rr-shelf"
		class:hide-mobile={viewport.isMobile && selected !== null}
		use:fileDropZone={{ onFiles: stageFiles }}
		onpaste={handleShelfPaste}
	>
		<div class="rr-shelf-head">
			<span class="rr-shelf-title"><i class="ph ph-books"></i> Reading room</span>
			<span class="rr-shelf-tools">
				<button
					class="rr-tool"
					onclick={(e) => sourceMenu?.activate(e.currentTarget)}
					disabled={shelf.uploading}
					title={shelf.uploading
						? "Uploading…"
						: touchFirst
							? "Add a document, photo or file to this stream"
							: "Add a document or file to this stream"}
					aria-label="Add a file to the reading room"
				>
					<i class="ph {shelf.uploading ? 'ph-circle-notch ph-spin' : 'ph-upload-simple'}"></i>
				</button>
				<button
					class="rr-tool"
					class:on={showLinkForm}
					onclick={() => (showLinkForm = !showLinkForm)}
					title="Attach a link (repo, doc, …)"
				>
					<i class="ph ph-link"></i>
				</button>
			</span>
		</div>
		<input
			type="file"
			multiple
			bind:this={fileInput}
			style="display:none"
			onchange={handleFilesSelected}
			aria-label="Upload a file to the reading room"
		/>
		<AttachmentSourceMenu
			bind:this={sourceMenu}
			onFiles={stageFiles}
			onOpenFiles={() => fileInput?.click()}
		/>
		{#if shelf.jobs.length > 0}
			<!-- ATT-010/011 rows on the shelf: real bytes, Cancel while it runs,
			     Retry when a failure could still be rescued. -->
			<div class="rr-jobs" role="status">
				{#each shelf.jobs as job (job.id)}
					<UploadJobRow
						{job}
						oncancel={() => shelf.cancelJob(job.id)}
						onretry={() => shelf.retryJob(job.id)}
						ondismiss={() => shelf.dismissJob(job.id)}
					/>
				{/each}
			</div>
		{/if}
		{#if shelf.error}<div class="rr-error">{shelf.error}</div>{/if}
		{#if showLinkForm}
			<div class="rr-link-form">
				<input
					class="rr-link-input"
					type="url"
					placeholder="https://…  (repo, design, spec)"
					bind:value={linkUrl}
					onkeydown={(e) => e.key === "Enter" && addLink()}
				/>
				<input class="rr-link-input" type="text" placeholder="Label (optional)" bind:value={linkTitle} />
				<button class="rr-link-add" onclick={addLink}>Attach link</button>
				{#if linkError}<div class="rr-error">{linkError}</div>{/if}
			</div>
		{/if}

		{#if loading}
			<div class="rr-empty"><i class="ph ph-circle-notch ph-spin"></i> Loading…</div>
		{:else if loadError}
			<div class="rr-error">{loadError}</div>
		{:else}
			{#if docs.length > 0}
				<div class="rr-section-label">Documents</div>
				{#each docs as doc (doc.id)}
					<button
						class="rr-row"
						class:selected={selected?.type === "doc" && selected.id === doc.id}
						onclick={() => select({ type: "doc", id: doc.id })}
					>
						<i class="ph ph-file-text"></i>
						<span class="rr-row-title">{doc.subject}</span>
					</button>
				{/each}
			{/if}
			{#if transcripts.length > 0}
				<div class="rr-section-label">Meeting transcripts</div>
				{#each transcripts as transcript (transcript.id)}
					<button
						class="rr-row"
						class:selected={selected?.type === "transcript" && selected.id === transcript.id}
						onclick={() => select({ type: "transcript", id: transcript.id })}
					>
						<i class="ph ph-subtitles"></i>
						<span class="rr-row-title">{transcript.subject}</span>
					</button>
				{/each}
			{/if}
			{#if files.length > 0}
				<div class="rr-section-label">Files</div>
				{#each files as item (item.id)}
					<button
						class="rr-row"
						class:selected={selected?.type === "file" && selected.id === item.id}
						onclick={() => select({ type: "file", id: item.id })}
					>
						<i class="ph {fileIcon(item.attachment)}"></i>
						<span class="rr-row-title">{item.title}</span>
						<span class="rr-review {reviewMeta(item.review_status).cls}" title="Review status">
							{reviewGlyph(item.review_status)}
						</span>
					</button>
				{/each}
			{/if}
			{#if sharedFiles.length > 0}
				<div class="rr-section-label">Shared files</div>
				{#each sharedFiles as row (row.id)}
					<button
						class="rr-row"
						class:selected={selected?.type === "shared" && selected.id === row.id}
						onclick={() => select({ type: "shared", id: row.id })}
						title={row.topic_subject ? `Shared in ${row.topic_subject}` : "Stream file"}
					>
						<i class="ph {fileIcon(row)}"></i>
						<span class="rr-row-title">{row.filename}</span>
						<span class="rr-row-hint">{row.topic_subject ?? "description"}</span>
					</button>
				{/each}
			{/if}
			{#if links.length > 0}
				<div class="rr-section-label">Links</div>
				{#each links as item (item.id)}
					<button
						class="rr-row"
						class:selected={selected?.type === "link" && selected.id === item.id}
						onclick={() => select({ type: "link", id: item.id })}
					>
						<i class="ph ph-link"></i>
						<span class="rr-row-title">{item.title}</span>
						<span class="rr-review {reviewMeta(item.review_status).cls}" title="Review status">
							{reviewGlyph(item.review_status)}
						</span>
					</button>
				{/each}
			{/if}
			{#if saves.length > 0}
				<div class="rr-section-label">Saved messages</div>
				{#each saves as save (save.id)}
					<button
						class="rr-row"
						class:selected={selected?.type === "saved" && selected.id === save.id}
						onclick={() => select({ type: "saved", id: save.id })}
					>
						<i class="ph ph-bookmark-simple"></i>
						<span class="rr-row-title">{save.sender_name || "Message"} · {save.topic_subject}</span>
					</button>
				{/each}
			{/if}
			{#if docs.length === 0 && transcripts.length === 0 && items.length === 0 && sharedFiles.length === 0 && saves.length === 0}
				<div class="rr-empty">
					<i class="ph ph-books"></i>
					<span>Nothing here yet — add documents, files or links with the buttons above. Files shared in this stream's chats and meeting transcripts land here too.</span>
				</div>
			{/if}
		{/if}
	</aside>

	<!-- ── The viewer ──────────────────────────────────────────────────
	     The display:contents wrapper is layout-invisible on desktop (the
	     section stays a direct grid item); on mobile it becomes the flex
	     column that hides while the shelf is browsed. -->
	<div
		class="rr-viewer-slot"
		class:hide-mobile={viewport.isMobile && selected === null}
	>
		<ReadingViewer
			{streamId}
			{selected}
			{viewerLoading}
			{viewerError}
			{viewerDoc}
			{viewerBlobUrl}
			{viewerText}
			{viewerIsMarkdown}
			{viewerAttachment}
			{viewerSave}
			{viewerLink}
			{viewerShared}
			{viewerTranscript}
			{files}
			{links}
			onback={backToShelf}
			onunsave={unsave}
			onsetreview={setReview}
			onremove={removeItem}
		/>
	</div>
</div>

<!-- ── The crop editor (ATT-017) ─────────────────────────────────────────
     ONE editor for the whole shelf. A single picked / pasted / dropped image
     goes through `stageFiles`, and the manager parks it in `pendingCrop`
     waiting for this block — without it the image is never uploaded (chat,
     the lobby and the task file list all render the same editor). Rendered
     OUTSIDE `.reading-room` so no frost carrier / grid on the shelf can
     become the containing block of the crop dialog's fixed host. -->
{#if shelf.pendingCrop}
	<ImageCropModal
		file={shelf.pendingCrop}
		title="Edit image before shelving"
		shape="rect"
		maxSize={2048}
		confirmLabel="Crop & shelve"
		secondaryLabel="Shelve original"
		busy={shelf.uploading}
		onconfirm={(cropped) => shelf.acceptCrop(cropped)}
		onuseoriginal={(original) => shelf.useOriginal(original)}
		oncancel={() => shelf.cancelCrop()}
	/>
{/if}

<style>
	.reading-room {
		display: grid;
		grid-template-columns: 280px minmax(0, 1fr);
		gap: 12px;
		height: 100%;
		min-height: 0;
		padding: 12px;
		overflow: hidden;
	}

	/* Layout-invisible wrapper (mobile master-detail support): on desktop
	   the viewer section remains the direct grid item — pixel-identical. */
	.rr-viewer-slot {
		display: contents;
	}

	/* ── shelf ── */
	.rr-shelf {
		border: 1px solid var(--border-subtle);
		border-radius: 12px;
		background: var(--bg-surface);
		overflow-y: auto;
		min-height: 0;
		padding: 8px;
	}

	/* fileDropZone marks the shelf with [data-file-drop] while a FILE drag
	   hovers it — same feedback language as the composer pill (ATT-017). */
	.rr-shelf:global([data-file-drop="true"]) {
		border-color: var(--accent);
	}

	/* The upload job board (UploadJobRow carries its own row styles). */
	.rr-jobs {
		display: flex;
		flex-direction: column;
		gap: 4px;
		padding: 2px 2px 8px;
	}

	.rr-shelf-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 4px 6px 10px;
		position: sticky;
		top: -8px;
		z-index: 2;
	}

	.rr-shelf-title {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 12px;
		font-weight: 700;
		color: var(--text-primary);
		letter-spacing: 0.02em;
	}

	.rr-shelf-tools {
		display: inline-flex;
		gap: 4px;
	}

	.rr-tool {
		width: 26px;
		height: 26px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border: 1px solid var(--border-default);
		border-radius: 8px;
		background: var(--bg-elevated);
		color: var(--text-secondary);
		font-size: 13px;
		cursor: pointer;
	}

	.rr-tool:hover,
	.rr-tool.on {
		color: var(--text-primary);
		border-color: var(--accent);
	}

	.rr-section-label {
		font-size: 10px;
		font-weight: 700;
		text-transform: uppercase;
		letter-spacing: 0.08em;
		color: var(--text-tertiary);
		padding: 10px 8px 4px;
	}

	.rr-row {
		display: flex;
		align-items: center;
		gap: 8px;
		width: 100%;
		text-align: left;
		border: none;
		background: transparent;
		color: var(--text-secondary);
		font-size: 12.5px;
		padding: 7px 8px;
		border-radius: 8px;
		cursor: pointer;
	}

	.rr-row i {
		flex-shrink: 0;
		font-size: 14px;
		color: var(--text-tertiary);
	}

	.rr-row:hover {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	.rr-row.selected {
		background: var(--bg-highlight);
		color: var(--text-primary);
		outline: 1px solid var(--accent);
	}

	.rr-row-title {
		flex: 1;
		min-width: 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	/* secondary context on a shelf row (where a shared file lives) */
	.rr-row-hint {
		flex-shrink: 0;
		max-width: 40%;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		font-size: 10px;
		color: var(--text-tertiary);
	}

	.rr-review {
		flex-shrink: 0;
		width: 14px;
		height: 14px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		font-size: 10px;
		font-weight: 700;
		border-radius: 999px;
	}

	.rr-review.pending { color: var(--text-tertiary); }
	.rr-review.approved { color: var(--status-completed, #2e9e6b); }
	.rr-review.changes { color: #d97706; }

	.rr-empty,
	.rr-error {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 8px;
		padding: 18px 10px;
		font-size: 12px;
		color: var(--text-tertiary);
		text-align: center;
	}

	.rr-error { color: #dc2626; }

	.rr-link-form {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 8px 6px;
		border-bottom: 1px solid var(--border-subtle);
	}

	.rr-link-input {
		width: 100%;
		border: 1px solid var(--border-default);
		border-radius: 8px;
		background: var(--bg-elevated);
		color: var(--text-primary);
		font-size: 12px;
		padding: 7px 9px;
	}

	.rr-link-add {
		border: 1px solid var(--accent);
		border-radius: 8px;
		background: var(--accent);
		color: white;
		font-size: 12px;
		font-weight: 600;
		padding: 6px 10px;
		cursor: pointer;
	}

	.ph-spin { animation: rr-spin 1s linear infinite; }
	@keyframes rr-spin { to { transform: rotate(360deg); } }

	/* ── Mobile (≤767px): MASTER-DETAIL ──────────────────────────────────
	   Either the shelf or the reader owns the screen (toggled by the
	   selection — see the isMobile class gates in markup). The reader is
	   full-width; body text gets 16px side padding and ~16px article type
	   (in ReadingViewer). Rows and tools hit 40px. */
	@media (max-width: 767px) {
		.reading-room {
			grid-template-columns: minmax(0, 1fr);
			grid-template-rows: minmax(0, 1fr);
			padding: 8px;
			gap: 8px;
		}

		.rr-viewer-slot {
			display: flex;
			flex-direction: column;
			min-width: 0;
			min-height: 0;
		}

		.rr-shelf {
			min-width: 0;
			padding: 6px;
		}

		.rr-shelf-head {
			padding: 2px 4px 8px;
		}

		.rr-shelf-title {
			font-size: 13px;
		}

		.rr-tool {
			width: var(--tap-min, 40px);
			height: var(--tap-min, 40px);
			font-size: 15px;
		}

		.rr-row {
			display: grid;
			grid-template-columns: 14px minmax(0, 1fr) auto;
			gap: 2px 8px;
			min-height: var(--tap-min, 40px);
			font-size: 13px;
			padding: 6px 10px;
		}
		.rr-row i { grid-column: 1; grid-row: 1 / 3; }
		.rr-row-title { grid-column: 2; grid-row: 1; }
		.rr-row-hint { grid-column: 2; grid-row: 2; max-width: none; }
		.rr-review { grid-column: 3; grid-row: 1 / 3; }
		.rr-row-title, .rr-row-hint {
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}

		.rr-section-label {
			padding: 10px 8px 4px;
		}

		.rr-link-input {
			font-size: 16px; /* no iOS focus-zoom */
			padding: 10px 12px;
		}

		.rr-link-add {
			min-height: var(--tap-min, 40px);
			font-size: 13px;
		}

		.rr-empty,
		.rr-error {
			font-size: 13px;
		}
	}
</style>
