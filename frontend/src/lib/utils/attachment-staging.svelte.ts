/**
 * Attachment staging — the composer upload pipeline extracted from
 * ChatComposerStore so EVERY composer (chat, lobby, description composers)
 * shares one implementation:
 *
 *   pick / paste / drop → stageFiles()
 *     └─ a single image opens the crop editor first (pendingCrop; "Attach
 *        original" escapes) — ImageCropModal renders it
 *     └─ everything else uploads immediately (stageFilesDirect) and lands
 *        in `stagedAttachments` → rendered as preview chips (StagedAttachments.svelte)
 *   send/save → the caller claims the staged ids (attachment_ids) onto the
 *   message / topic / stream / team.
 *
 * Owner binding: `streamId` and `topicId` are optional and mutually
 * exclusive server-side. Chat/lobby pass the stream (bound while composing,
 * claimed onto the message on send); description composers for an EXISTING
 * topic pass the topic; create flows pass NEITHER — the upload stays
 * DETACHED (uploader-private until claimed by the create/save call).
 *
 * `onUploaded` lets a surface react per landed attachment (chat ignores it;
 * description composers splice the markdown reference into their text).
 */
import { topicsApi } from "$lib/services/api";
import { IS_MOBILE, getApiUrl } from "$lib/api/config";
import type { Attachment } from "$lib/types";
import { convertGifToWebp } from "$lib/utils/animated-media";
import { convertVideoToWebm } from "$lib/utils/video-convert";

export class AttachmentStagingStore {
	stagedAttachments = $state<Attachment[]>([]);
	uploadingFiles = $state(false);
	/** In-flight upload promises — send paths await these so Enter during an
	 *  upload sends WITH the attachment instead of snapshotting a partial
	 *  tray and dropping the rest. */
	pendingUploads: Promise<Attachment | null>[] = $state([]);
	/** Picked/pasted image waiting in the crop editor (Attach original escapes). */
	pendingCrop = $state<File | null>(null);
	/** Filenames whose upload failed — callers surface and drain these. */
	failedUploads = $state<string[]>([]);

	/** Upload files and stage them onto the pending message — shared by the
	 * 📎 picker AND clipboard paste (Ctrl+V of a screenshot lands here). */
	async stageFiles(
		files: File[],
		streamId?: string,
		topicId?: string,
		onUploaded?: (att: Attachment) => void,
	) {
		if (files.length === 0) return;
		// a single image opens the crop editor first (big screenshots can be
		// cropped/downscaled before they ever hit the wire); "Attach original"
		// skips the edit. Multi-file batches stage directly so bulk stays fast.
		if (files.length === 1 && files[0].type.startsWith("image/")) {
			this.pendingCrop = files[0];
			return;
		}
		await this.stageFilesDirect(files, streamId, topicId, onUploaded);
	}

	async stageFilesDirect(
		files: File[],
		streamId?: string,
		topicId?: string,
		onUploaded?: (att: Attachment) => void,
	) {
		console.log("[staging-dbg] stageFilesDirect", files.length, files.map((f) => f.name));
		this.uploadingFiles = true;
		try {
			for (const f of files) {
				console.log("[staging-dbg] uploading", f.name, f.size);
				const p = topicsApi
					.uploadAttachment(f, streamId ?? undefined, topicId ?? undefined)
					.then((att) => {
						console.log("[staging-dbg] upload resolved", att?.id ?? "NULL");
						if (att) {
							this.stagedAttachments = [...this.stagedAttachments, att];
							onUploaded?.(att);
						} else {
							this.failedUploads = [...this.failedUploads, f.name];
						}
						return att;
					});
				this.trackPendingUpload(p);
				await p; // sequential per-batch behavior preserved
			}
		} finally {
			this.uploadingFiles = false;
		}
	}

	private trackPendingUpload(p: Promise<Attachment | null>) {
		this.pendingUploads = [...this.pendingUploads, p];
		void p.finally(() => {
			this.pendingUploads = this.pendingUploads.filter((x) => x !== p);
		});
	}

	/** Send paths await this so Enter during an in-flight upload sends WITH
	 *  the attachment instead of dropping it (the "uploads aren't showing up
	 *  after sent" race). Bounded: a stuck upload must not block sending
	 *  forever — on timeout the send proceeds with whatever has landed. */
	async waitPendingUploads(timeoutMs = 45000): Promise<void> {
		const pending = [...this.pendingUploads];
		if (pending.length === 0) return;
		const settled = Promise.allSettled(pending);
		const timeout = new Promise<void>((resolve) => setTimeout(resolve, timeoutMs));
		await Promise.race([settled, timeout]);
	}

	/** 📎 input change handler — forwards to stageFiles and resets the input. */
	stageFromInput(
		event: Event,
		streamId?: string,
		topicId?: string,
		onUploaded?: (att: Attachment) => void,
	) {
		const input = event.currentTarget as HTMLInputElement;
		const files = Array.from(input.files || []);
		input.value = "";
		if (files.length === 0) return;
		void this.stageFiles(files, streamId, topicId, onUploaded);
	}

	removeStagedAttachment(id: string) {
		this.stagedAttachments = this.stagedAttachments.filter((a) => a.id !== id);
	}

	// ── staged-media conversion (2026-10) ────────────────────────────────
	// Staged chips for gif/video attachments offer one-click conversion:
	// GIF → animated WebP entirely in the browser (convertGifToWebp — new
	// upload replaces the tray row), video → WebM via the server's ffmpeg
	// endpoint (same attachment id, re-encoded bytes).

	/** Attachment ids with a conversion in flight (chips show a spinner). */
	convertingIds = $state<string[]>([]);
	/** Conversion progress per attachment id (0–100, WASM ffmpeg events). */
	convertingProgress = $state<Record<string, number>>({});
	/** Last conversion error, drained by the owning composer's error line. */
	conversionError = $state<string | null>(null);

	private beginConvert(id: string): boolean {
		if (this.convertingIds.includes(id)) return false;
		this.convertingIds = [...this.convertingIds, id];
		this.convertingProgress = { ...this.convertingProgress, [id]: 0 };
		this.conversionError = null;
		return true;
	}

	private endConvert(id: string) {
		this.convertingIds = this.convertingIds.filter((c) => c !== id);
		const { [id]: _dropped, ...rest } = this.convertingProgress;
		this.convertingProgress = rest;
	}

	replaceStagedAttachment(next: Attachment) {
		const exists = this.stagedAttachments.some((a) => a.id === next.id);
		this.stagedAttachments = exists
			? this.stagedAttachments.map((a) => (a.id === next.id ? next : a))
			: [...this.stagedAttachments, next];
	}

	/** GIF → animated WebP (browser-side): download the staged gif, encode,
	 *  upload the .webp, swap it into the tray. Resolves the NEW attachment
	 *  (different id) or an error message. */
	async convertStagedGifToWebp(id: string): Promise<{ attachment: Attachment | null; error: string | null }> {
		const att = this.stagedAttachments.find((a) => a.id === id);
		if (!att) return { attachment: null, error: "Attachment is gone" };
		if (!this.beginConvert(id)) return { attachment: null, error: null };
		try {
			const res = await fetch(IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url, { credentials: "include" });
			if (!res.ok) return { attachment: null, error: "Could not fetch the GIF for conversion" };
			const blob = await res.blob();
			const gifFile = new File([blob], att.filename, { type: att.mime_type || "image/gif" });
			const out = await convertGifToWebp(gifFile);
			const uploaded = await topicsApi.uploadAttachment(
				out.file,
				att.stream_id ?? undefined,
				att.topic_id ?? undefined,
			);
			if (!uploaded) return { attachment: null, error: "Upload of the converted WebP failed" };
			this.removeStagedAttachment(id);
			this.replaceStagedAttachment(uploaded);
			return { attachment: uploaded, error: null };
		} catch (e: any) {
			return { attachment: null, error: e?.message || "GIF → WebP conversion failed" };
		} finally {
			this.endConvert(id);
		}
	}

	/** Video → WebM (WASM ffmpeg in the browser): download the staged video,
	 *  re-encode client-side, upload the .webm, swap it into the tray. */
	async convertStagedVideoToWebm(id: string): Promise<{ attachment: Attachment | null; error: string | null }> {
		const att = this.stagedAttachments.find((a) => a.id === id);
		if (!att) return { attachment: null, error: "Attachment is gone" };
		if (!this.beginConvert(id)) return { attachment: null, error: null };
		try {
			const res = await fetch(IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url, { credentials: "include" });
			if (!res.ok) return { attachment: null, error: "Could not fetch the video for conversion" };
			const blob = await res.blob();
			const videoFile = new File([blob], att.filename, { type: att.mime_type || "video/mp4" });
			const out = await convertVideoToWebm(videoFile, {
				onProgress: (pct) => {
					this.convertingProgress = { ...this.convertingProgress, [id]: pct };
				},
			});
			const uploaded = await topicsApi.uploadAttachment(
				out.file,
				att.stream_id ?? undefined,
				att.topic_id ?? undefined,
			);
			if (!uploaded) return { attachment: null, error: "Upload of the converted WebM failed" };
			this.removeStagedAttachment(id);
			this.replaceStagedAttachment(uploaded);
			return { attachment: uploaded, error: null };
		} catch (e: any) {
			return { attachment: null, error: e?.message || "Video → WebM conversion failed" };
		} finally {
			this.endConvert(id);
		}
	}

	// ── staged-image annotation (2026-10-31) ─────────────────────────────
	// Same contract as the conversions: the composer hosts the DoodleModal
	// (annotate mode) and pipes the exported file back here — the edited
	// image uploads as a NEW row and replaces the tray chip.

	/** The image waiting in the annotation editor (its staged row id in
	 *  `annotateId`). */
	pendingAnnotate = $state<File | null>(null);
	private annotateId: string | null = null;

	/** Open the annotation editor for one staged IMAGE row. */
	async annotateStaged(id: string): Promise<void> {
		const att = this.stagedAttachments.find((a) => a.id === id);
		if (!att || att.preview_kind !== "image") return;
		try {
			const res = await fetch(IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url, { credentials: "include" });
			if (!res.ok) {
				this.conversionError = "Could not fetch the image for annotation";
				return;
			}
			const blob = await res.blob();
			this.annotateId = id;
			this.pendingAnnotate = new File([blob], att.filename, { type: att.mime_type || "image/png" });
		} catch {
			this.conversionError = "Could not fetch the image for annotation";
		}
	}

	/** Annotation confirmed — upload the edited file and swap the row. */
	async acceptAnnotation(annotated: File): Promise<void> {
		const att = this.annotateId
			? this.stagedAttachments.find((a) => a.id === this.annotateId)
			: null;
		this.pendingAnnotate = null;
		this.annotateId = null;
		if (!att) return;
		const uploaded = await topicsApi.uploadAttachment(
			annotated,
			att.stream_id ?? undefined,
			att.topic_id ?? undefined,
		);
		if (!uploaded) {
			this.conversionError = "Upload of the annotated image failed";
			return;
		}
		this.removeStagedAttachment(att.id);
		this.replaceStagedAttachment(uploaded);
	}

	/** Annotation canceled — nothing changes. */
	cancelAnnotation(): void {
		this.pendingAnnotate = null;
		this.annotateId = null;
	}

	acceptCrop(cropped: File, streamId?: string, topicId?: string, onUploaded?: (att: Attachment) => void) {
		this.pendingCrop = null;
		void this.stageFilesDirect([cropped], streamId, topicId, onUploaded);
	}

	useOriginal(original: File, streamId?: string, topicId?: string, onUploaded?: (att: Attachment) => void) {
		this.pendingCrop = null;
		void this.stageFilesDirect([original], streamId, topicId, onUploaded);
	}

	cancelCrop() {
		this.pendingCrop = null;
	}

	/** Drop every staged attachment (parent saved/cancelled the draft). */
	clear() {
		this.stagedAttachments = [];
		this.failedUploads = [];
		this.pendingCrop = null;
		this.pendingAnnotate = null;
		this.annotateId = null;
	}
}
