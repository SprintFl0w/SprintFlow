<!--
	DescriptionComposer.svelte — THE shared description editor, used by every
	description surface:

	- CreateTopicModal (task/doc create + edit)
	- topic-page inline description editor
	- TaskCardDescription (board row)
	- CreateStreamModal / EditStreamModal (stream description)
	- CreateTeamModal (team description)

	Uploads reuse the CHAT composer's pipeline verbatim — the same
	AttachmentStagingStore behind the chatbox's 📎 button (crop editor for
	picked/pasted screenshots with "Attach original" escape, staged preview
	chips with thumbnails via StagedAttachments.svelte, clipboard paste) —
	plus drag & drop. Owner binding:

	- topicId / streamId given → the file binds to that owner AT UPLOAD.
	- neither given (create flows — no owner id yet) → the upload is DETACHED
	  and its id lands in the bindable `attachmentIds`; the parent's create/
	  save call claims the row server-side. Unclaimed rows stay
	  uploader-private, exactly like abandoned chat drafts.

	When an upload lands, its markdown reference (`![name](url)` for images,
	`[name](url)` for files) is spliced in at the caret so the attachment is
	visible in every surface that renders the description (detail panels,
	board cards, stream hover card, team card); the claimed/bound row itself
	additionally renders as a chat attachment card under the description's
	first message. Removing a staged chip strips its markdown reference too.
-->
<script lang="ts">
	import { attachmentMarkdownRef, safeAttachmentName } from "$lib/utils/attachment-markdown";
	import { AttachmentStagingStore } from "$lib/utils/attachment-staging.svelte";
	import ImageCropModal from "$lib/components/ImageCropModal.svelte";
	import StagedAttachments from "$lib/components/StagedAttachments.svelte";
	import ComposerCodeMirror from "$lib/components/ComposerCodeMirror.svelte";
	import DoodleModal from "$lib/components/chat/DoodleModal.svelte";
	import type { Attachment } from "$lib/types";
	import type { ComposerTextInput } from "$lib/utils/composer-input";

	interface Props {
		/** Markdown text ($bindable). */
		value?: string;
		placeholder?: string;
		rows?: number;
		disabled?: boolean;
		/** Existing owners bind uploads immediately; create flows omit both
		 * and claim `attachmentIds` on save. */
		topicId?: string | null;
		streamId?: string | null;
		/** Uploads the parent must claim when it saves (detached compose). */
		attachmentIds?: string[];
		ariaLabel?: string;
		inputId?: string;
		/** Recent messages of a surrounding feed — enables the `>>` reply
		 *  picker. Descriptions usually have no feed; the `@` and `#` mention
		 *  triggers work regardless. */
		replyMessages?: () => Array<{
			id: string;
			content: string | null;
			sender?: { name?: string | null; email?: string | null } | null;
			sender_type?: string | null;
			created_at: string;
		}>;
		replyMaps?: () => import("$lib/utils/chat-refs").ShortIdMaps | null | undefined;
	/** ADVANCED MODE — accepted for compatibility; CM is the only editor. */
		advanced?: boolean;
		toggleable?: boolean;
	}

	let {
		value = $bindable(""),
		placeholder = "Describe this… — markdown supported, images and files welcome",
		rows = 4,
		disabled = false,
		topicId = null,
		streamId = null,
		attachmentIds = $bindable([]),
		ariaLabel = "Description",
		inputId = undefined,
		replyMessages,
		replyMaps,
		advanced = false,
		toggleable = false,
	}: Props = $props();

	// the chatbox's upload pipeline: crop editor, staged chips, paste
	const staging = new AttachmentStagingStore();

	let textareaEl = $state<ComposerTextInput | null>(null);
	let fileInput = $state<HTMLInputElement | null>(null);
	let errorMsg = $state("");

	/** Markdown snippet inserted per landed attachment — removal looks it up. */
	const inserted = new Map<string, string>();

	/** Markdown-safe label: brackets/parens would break the link target. */
	const safeName = (name: string) => safeAttachmentName(name);

	/** ONE ref-builder (utils/attachment-markdown) — image embeds inline,
	 *  files link; the render side skips the duplicate card. */
	function markdownFor(att: Attachment, file: File): string {
		return attachmentMarkdownRef({ ...att, filename: file.name || att.filename });
	}

	function insertAtCursor(snippet: string) {
		const el = textareaEl;
		if (!el) {
			value = `${value}${snippet}`;
			return;
		}
		const start = el.selectionStart ?? value.length;
		const end = el.selectionEnd ?? value.length;
		// a space before the snippet when gluing onto non-whitespace keeps
		// `word![img](…)` from eating the link
		const needsSpace = start > 0 && !/\s/.test(value[start - 1] ?? "");
		const text = `${needsSpace ? " " : ""}${snippet}`;
		value = value.slice(0, start) + text + value.slice(end);
		const caret = start + text.length;
		requestAnimationFrame(() => {
			el.focus();
			el.setSelectionRange(caret, caret);
		});
	}

	/** Landed upload → remember its id for the save-claim and splice its
	 *  markdown reference into the description text.
	 *
	 *  ATTACHMENTS RIDE THE BODY (2026-12): the markdown reference IS the
	 *  attachment — no separate chip tray, no separate claim payload where
	 *  an owner exists. Images embed as `![name](url)` (render inline),
	 *  files as `[name](url)` (links, same as before). The staging chip is
	 *  removed the moment the upload lands; only in-flight uploads keep a
	 *  progress chip. */
	function onUploaded(att: Attachment, file: File) {
		if (!topicId && !streamId) attachmentIds = [...attachmentIds, att.id];
		const snippet = markdownFor(att, file);
		inserted.set(att.id, snippet);
		insertAtCursor(snippet);
		// The reference lives in the body now — drop the staging chip.
		staging.removeStagedAttachment(att.id);
		drainErrors();
	}

	// A reference the user deleted from the body is no longer claimed on
	// save — the body is the single source of truth for what rides along.
	$effect(() => {
		const body = value;
		if (attachmentIds.length === 0) return;
		const kept = attachmentIds.filter((id) => {
			const snippet = inserted.get(id);
			return snippet === undefined || body.includes(snippet);
		});
		if (kept.length !== attachmentIds.length) attachmentIds = kept;
	});

	function drainErrors() {
		if (staging.failedUploads.length === 0) return;
		errorMsg = `Upload failed: ${staging.failedUploads[0]}`;
		staging.failedUploads = [];
	}

	function stage(files: File[]) {
		const list = Array.from(files).filter((f) => f.size > 0);
		if (list.length === 0 || disabled) return;
		errorMsg = "";
		void staging.stageFiles(
			list,
			streamId ?? undefined,
			topicId ?? undefined,
			(att) => onUploaded(att, list.find((f) => f.name === att.filename) ?? list[0]),
		);
	}

	function removeStaged(id: string) {
		const snippet = inserted.get(id);
		if (snippet) {
			value = value.replace(snippet, "").replace(/  +/g, " ");
			inserted.delete(id);
		}
		staging.removeStagedAttachment(id);
		attachmentIds = attachmentIds.filter((a) => a !== id);
	}

	// ── staged-media conversion (2026-10) ───────────────────────────────
	// GIF→WebP (browser) lands a NEW attachment: swap the markdown reference
	// (old URL → new) and the claimed id. Video→WebM keeps the id — refresh
	// the label text only.
	async function convertStaged(att: Attachment) {
		const oldSnippet = inserted.get(att.id) ?? null;
		errorMsg = "";
		if (att.preview_kind === "video") {
			const { attachment, error } = await staging.convertStagedVideoToWebm(att.id);
			if (error || !attachment) {
				errorMsg = error || "Video → WebM conversion failed";
				return;
			}
			if (oldSnippet) {
				const newSnippet = `[${safeName(attachment.filename)}](${attachment.raw_url || `/api/attachments/${attachment.id}/raw`})`;
				value = value.replace(oldSnippet, newSnippet);
				inserted.set(attachment.id, newSnippet);
			}
			return;
		}
		const { attachment, error } = await staging.convertStagedGifToWebp(att.id);
		if (error || !attachment) {
			errorMsg = error || "GIF → WebP conversion failed";
			return;
		}
		if (oldSnippet) {
			const newSnippet = `![${safeName(attachment.filename)}](${attachment.raw_url})`;
			value = value.replace(oldSnippet, newSnippet);
			inserted.delete(att.id);
			inserted.set(attachment.id, newSnippet);
		}
		if (!topicId && !streamId) {
			// detached (create-flow) upload: claim the NEW id instead
			attachmentIds = attachmentIds.filter((a) => a !== att.id);
			attachmentIds = [...attachmentIds, attachment.id];
		}
	}

	/** Parents focus the editor when they enter edit mode. */
	export function focus() {
		textareaEl?.focus();
	}
</script>

<div class="desc-composer">
	{#if staging.uploadingFiles || staging.stagedAttachments.length > 0}
		<StagedAttachments
			attachments={staging.stagedAttachments}
			uploading={staging.uploadingFiles}
			uploadingLabel="Uploading…"
			onremove={removeStaged}
			onconvert={(att) => void convertStaged(att)}
			onannotate={(att) => void staging.annotateStaged(att.id)}
			convertingIds={staging.convertingIds}
			convertingProgress={staging.convertingProgress}
			conversionError={errorMsg}
		/>
	{/if}

	<!-- 2026-12: CodeMirror EVERYWHERE — full composer contract (mentions,
	     >> picker, paste/drop staging). -->
	<ComposerCodeMirror
		bind:value
		bind:input={textareaEl}
		{placeholder}
		{rows}
		{disabled}
		{ariaLabel}
		onFiles={(files) => stage(files)}
		{replyMessages}
		{replyMaps}
	/>

	<div class="desc-composer-toolbar">
		<input
			bind:this={fileInput}
			class="composer-file-input"
			type="file"
			multiple
			onchange={(e) => {
				const input = e.currentTarget as HTMLInputElement;
				const files = Array.from(input.files ?? []);
				input.value = "";
				if (files.length === 0) return;
				errorMsg = "";
				void staging.stageFiles(
					files,
					streamId ?? undefined,
					topicId ?? undefined,
					(att) => onUploaded(att, files.find((f) => f.name === att.filename) ?? files[0]),
				);
			}}
		/>
		<!-- the chat composer's 📎 button, same look -->
		<button
			type="button"
			class="attach-button"
			onclick={() => fileInput?.click()}
			disabled={staging.uploadingFiles || disabled}
			aria-label="Attach documents"
			title="Attach images and files"
		>
			<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
				<path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/>
			</svg>
		</button>
		<span class="composer-hint">Markdown · paste or drop images and files · <kbd>@</kbd> user · <kbd>#</kbd> stream/topic{#if replyMessages} · <kbd>>></kbd> msg{/if}</span>
		{#if errorMsg}
			<span class="composer-error" role="alert">{errorMsg}</span>
		{/if}
	</div>

		<!-- Quick mentions: @user / @team / #stream / #Stream>Topic (and the
		     >> reply picker when a feed is wired in via replyMessages) now
		     live INSIDE ComposerCodeMirror (host-capture key routing). -->
	</div>

{#if staging.pendingCrop}
	<ImageCropModal
		file={staging.pendingCrop}
		title="Edit image before attaching"
		shape="rect"
		maxSize={2048}
		confirmLabel="Crop & attach"
		secondaryLabel="Attach original"
		busy={staging.uploadingFiles}
		onconfirm={(cropped) => {
			staging.acceptCrop(cropped, streamId ?? undefined, topicId ?? undefined, (att) => onUploaded(att, cropped));
			drainErrors();
		}}
		onuseoriginal={(original) => {
			staging.useOriginal(original, streamId ?? undefined, topicId ?? undefined, (att) => onUploaded(att, original));
			drainErrors();
		}}
		oncancel={() => staging.cancelCrop()}
	/>
{/if}

{#if staging.pendingAnnotate}
	<!-- ANNOTATE A STAGED IMAGE (2026-10-31): the tray's ✎ opens the
	     whiteboard over the uploaded bytes; the export swaps the row. -->
	<DoodleModal
		title="Annotate image"
		annotateFile={staging.pendingAnnotate}
		onsave={(file) => void staging.acceptAnnotation(file)}
		oncancel={() => staging.cancelAnnotation()}
	/>
{/if}

<style>
	.desc-composer {
		position: relative;
	}
	/* the CM composer input replaces the old textarea styling — the bordered
	   look moves to its host via the composer-input skin below */
	.desc-composer :global(.cm-composer-host) {
		background: var(--bg-deepest, var(--bg));
		border: 1px solid var(--border-default);
		border-radius: 6px;
	}
	.desc-composer :global(.cm-composer-host:focus-within) {
		border-color: var(--accent);
	}
	.desc-composer-toolbar {
		display: flex;
		align-items: center;
		gap: 6px;
		margin-top: 5px;
	}
	/* the chat composer's attach button */
	.attach-button {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		padding: 5px;
		border-radius: 50%;
		display: flex;
		align-items: center;
		justify-content: center;
		transition: all 0.15s;
		flex-shrink: 0;
	}
	.attach-button:hover:not(:disabled) {
		color: var(--accent);
		background: var(--bg-highlight);
	}
	.attach-button:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}
	.composer-hint {
		font-size: 9.5px;
		color: var(--text-tertiary);
		margin-left: 4px;
	}
	.composer-hint kbd {
		background: var(--bg-highlight);
		padding: 0 4px;
		border-radius: 3px;
		font-size: 8.5px;
		border: 1px solid var(--border-default);
	}
	.composer-error {
		font-size: 9.5px;
		color: var(--status-blocked, #e5484d);
		margin-left: auto;
	}
	/* hidden input (opened by the toolbar button) */
	.composer-file-input {
		position: absolute;
		width: 1px;
		height: 1px;
		opacity: 0;
		pointer-events: none;
	}
	@media (max-width: 767px) {
		.attach-button { min-width: var(--tap-min, 40px); min-height: var(--tap-min, 40px); }
		.composer-hint, .composer-error { min-width: 0; overflow-wrap: anywhere; }
		.composer-hint { flex: 1 1 0; }
		.composer-error { flex-basis: 100%; }
		.desc-composer-toolbar { flex-wrap: wrap; }
	}
</style>
