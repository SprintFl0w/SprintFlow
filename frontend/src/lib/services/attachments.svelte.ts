/**
 * attachments.svelte.ts — the universal attachment manager (shared foundation).
 *
 * One place for the pick → validate → crop → upload → hold pipeline that every
 * file surface in the app uses (chat composer, lobby composer, task file lists).
 * Components keep their own markup and wording; the manager owns the shared
 * reactive state and the upload loop:
 *
 * ```ts
 * const files = new AttachmentManager({ crop: true });
 * files.stageFromInput(event);              // hidden <input type="file">
 * files.jobs                                // per-file upload lifecycle
 * files.retryJob(id) / files.cancelJob(id)  // ATT-011
 * files.items                               // Attachment[] held by this surface
 * ```
 *
 * Part 4 (ATT-010…ATT-015) turned the fire-and-forget upload loop into a job
 * board: every file keeps its own state (`queued → uploading → done | error |
 * cancelled`), counts real bytes through the XHR transport, can be cancelled
 * mid-flight and retried after a failure. The rules live in the pure
 * `utils/upload-jobs` / `utils/upload-limits` modules so the lifecycle harness
 * can drive them without a browser.
 *
 * Contracts untouched: uploads go through the existing `POST /api/attachments`
 * (`topicsApi.uploadAttachment`, dimension probe included) unless a surface
 * supplies its own uploader. Size limits now come from the server
 * (`GET /api/attachments/capabilities`) with the mirrored 50 MB literal kept
 * only as the fallback; the backend stays the authority — see
 * `AttachmentService` (exactly-one-owner, caps) and `AttachmentService.remove`
 * (uploader or superuser).
 */
import { topicsApi } from "$lib/services/api";
import type { AttachmentUploadOutcome } from "$lib/services/api";
import { getSessionUser } from "$lib/services/session";
import type { Attachment } from "$lib/types";
import type { UploadJob } from "$lib/utils/upload-jobs";
import { convertGifToWebp } from "$lib/utils/animated-media";
import { convertVideoToWebm } from "$lib/utils/video-convert";
import { IS_MOBILE, getApiUrl } from "$lib/api/config";
import {
	createUploadJob,
	dedupeUploads,
	fileDedupeKey,
	isLiveJob,
	isRetryableJob,
	markCancelled,
	markDone,
	markFailed,
	markProgress,
	markUploading,
	resetForRetry,
} from "$lib/utils/upload-jobs";
import {
	DEFAULT_MAX_UPLOAD_BYTES,
	configureUploadCapabilitiesFetcher,
	ensureUploadCapabilities,
	uploadCapBytes,
	validateUploadFile,
} from "$lib/utils/upload-limits";
import type { UploadProgressSink } from "$lib/utils/upload-transport";

/** Mirrors backend `AttachmentService.MAX_FILE_SIZE` — the fallback cap. */
export const MAX_ATTACHMENT_BYTES = DEFAULT_MAX_UPLOAD_BYTES;

// The server is the authority on the cap; the manager is the one place that
// asks (once per tab — `ensureUploadCapabilities` latches).
configureUploadCapabilitiesFetcher(() => topicsApi.attachmentCapabilities());

/** Progress sink + cancellation handed to a surface's own uploader. */
export interface AttachmentUploadContext {
	onProgress: UploadProgressSink;
	signal?: AbortSignal;
	/** Client-measured audio length (voice notes) — forwarded to the wire
	 *  as `duration_ms`; uploaders that don't care may ignore it. */
	durationMs?: number;
}

/**
 * How one File reaches the server. A surface may return just the row (or null,
 * the pre-Part-4 contract) or the full outcome with the server's refusal — the
 * manager understands both.
 */
export type AttachmentUploader = (
	file: File,
	context: AttachmentUploadContext,
) => Promise<Attachment | null | AttachmentUploadOutcome>;
/** Refusal reason for a File (null = accepted). */

export type AttachmentValidator = (file: File) => string | null;

export interface AttachmentManagerOptions {
	/**
	 * How a File reaches the server. Defaults to the shared transport bound to
	 * `streamId`/`topicId` (read at call time, so a topic switch never strands a
	 * stale id) and reports progress + cancellation through. Pass a custom fn for
	 * other attachable surfaces (stream descriptions, reading-room shelf, …).
	 */
	upload?: AttachmentUploader;
	/** Owner id for the default uploader — chat/lobby composers stage on the stream. */
	streamId?: string;
	/** Owner id for the default uploader — the task's own file list. */
	topicId?: string;
	/**
	 * Client-side size gate. Omit it to follow the SERVER cap (capabilities
	 * endpoint, fallback 50 MB); `null` disables the gate entirely.
	 */
	maxBytes?: number | null;
	/** Full replacement for the built-in size gate (policy per surface). */
	validate?: AttachmentValidator;
	/** A single picked image opens the crop editor first (chat parity). Default true. */
	crop?: boolean;
	/** True when removing an item also deletes the server row (persistent
	 *  file lists). Default false — composer staging is local-only. */
	deletesOnRemove?: boolean;
	/**
	 * Composer parity (ATT-015): removing a staged chip also deletes its server
	 * row, as long as that row is the caller's own and no message claimed it yet.
	 * This is what stops an abandoned draft from leaving a row plus its bytes
	 * behind forever (docs/ATTACHMENTS.md §5.2).
	 */
	deletesStagedOnRemove?: boolean;
	/** Refuse a file this surface already holds instead of uploading it twice
	 *  (ATT-015). Default true. */
	dedupe?: boolean;
	/** Optional side-channel for problems (chat surfaces report through the
	 *  composer's command-error slot instead of their own banner). */
	onError?: (message: string) => void;
	/** 2026-12 — CALLED WHEN AN UPLOAD LANDS (att + its File). Chat/lobby
	 *  composers splice the markdown reference into the draft body here.
	 *  Voice notes bypass runJob, so they never splice. */
	onUploaded?: ((att: Attachment, file: File) => void) | null;
}


/**
 * Reactive pick/upload/hold state shared by every attachment surface.
 *
 * Class fields (never exported `$state` bindings) — `$state` reassignment does
 * not cross module boundaries, but class-field writes are reactive everywhere.
 */
export class AttachmentManager {
	/** Files this surface holds: staged (composer) or attached (file list). */
	items = $state<Attachment[]>([]);
	/** Per-file upload lifecycle — the progress/cancel/retry board. */
	jobs = $state<UploadJob[]>([]);
	/** Picked/pasted image waiting in the crop editor ("Attach original" escapes). */
	pendingCrop = $state<File | null>(null);
	/** Last refusal / upload-failure message (null = clean). */
	error = $state<string | null>(null);

	/** Owner ids read at CALL time by the default uploader. */
	streamId?: string;
	topicId?: string;

	private uploader: AttachmentUploader;
	private validator: AttachmentValidator;
	private cropEnabled: boolean;
	private deletesOnRemove: boolean;
	private deletesStagedOnRemove: boolean;
	private dedupeEnabled: boolean;
	private onErrorHook: ((message: string) => void) | null;
	/** Non-reactive side tables: the File behind a job (retry reuses it) and the
	 *  AbortController that cancels it. */
	private jobFiles = new Map<string, File>();
	private jobControllers = new Map<string, AbortController>();
	private jobSeq = 0;
	/** Rows handed to a send but not yet claimed by the server (see markClaimed). */
	private claiming = new Set<string>();
	/** Settable post-construction — surfaces wire it after building the manager. */
	onUploaded: ((att: Attachment, file: File) => void) | null;

	constructor(options: AttachmentManagerOptions = {}) {
		this.streamId = options.streamId;
		this.topicId = options.topicId;
		this.cropEnabled = options.crop ?? true;
		this.deletesOnRemove = options.deletesOnRemove ?? false;
		this.deletesStagedOnRemove = options.deletesStagedOnRemove ?? false;
		this.dedupeEnabled = options.dedupe ?? true;
		this.onErrorHook = options.onError ?? null;
		this.onUploaded = options.onUploaded ?? null;
		this.uploader =
			options.upload ??
			((file, context) =>
				topicsApi.uploadAttachmentDetailed(file, {
					streamId: this.streamId,
					topicId: this.topicId,
					onProgress: context.onProgress,
					signal: context.signal,
					durationMs: context.durationMs,
				}));

		const maxBytes = "maxBytes" in options ? options.maxBytes : undefined;
		if (options.validate) {
			this.validator = options.validate;
		} else if (maxBytes === null) {
			this.validator = () => null; // surface opted out of the size gate
		} else {
			// Resolved at VALIDATE time, so a capabilities answer that arrives
			// after this manager was built still takes effect.
			this.validator = (file) =>
				validateUploadFile(file, maxBytes === undefined ? uploadCapBytes() : maxBytes);
		}
	}


	/** Ids of the held rows (message create claims them via attachment_ids). */
	get itemIds(): string[] {
		return this.items.map((att) => att.id);
	}

	get hasItems(): boolean {
		return this.items.length > 0;
	}

	/** True while any job is queued or uploading. */
	get uploading(): boolean {
		return this.jobs.some(isLiveJob);
	}

	/** Names of the files currently in flight (per-row "uploading…" UI). */
	get pendingNames(): string[] {
		return this.jobs.filter(isLiveJob).map((job) => job.name);
	}

	/** Failed jobs a "try again" could rescue. */
	get retryableJobs(): UploadJob[] {
		return this.jobs.filter(isRetryableJob);
	}

	/**
	 * Identity keys this surface already holds — held rows and live jobs. Feeds
	 * the duplicate refusal (ATT-015).
	 */
	get heldKeys(): Set<string> {
		const keys = new Set<string>();
		for (const att of this.items)
			keys.add(fileDedupeKey({ name: att.filename, size: att.size_bytes }));
		for (const job of this.jobs) if (isLiveJob(job)) keys.add(fileDedupeKey(job));
		return keys;
	}

	/** Drop the held list (after a send / when the surface closes). */
	clearItems(): void {
		this.items = [];
		this.error = null;
		// Rows that were handed to a send are claimed server-side by now (or the
		// send failed and the user re-picks); nothing left to protect.
		this.claiming.clear();
	}

	/**
	 * Record the rows a send is claiming (ATT-015). A composer can be torn down
	 * while its POST is still in flight; without this, the teardown purge could
	 * race the claim and delete rows the message is about to reference.
	 */
	markClaimed(attachmentIds: string[]): void {
		for (const id of attachmentIds) this.claiming.add(id);
	}

	/** Held row a discard may delete: our own, unclaimed, not mid-send. */
	private discardable(att: Attachment): boolean {
		return !this.claiming.has(att.id) && isDiscardableDraft(att);
	}

	/**
	 * Hand the rows a FAILED send back to the surface (ATT-015). A send that
	 * never reached the server claimed nothing, so those rows must become
	 * discardable again — otherwise a chip the user later removes would leave
	 * its row and its bytes behind forever.
	 */
	releaseClaims(attachmentIds: string[]): void {
		for (const id of attachmentIds) this.claiming.delete(id);
	}


	/**
	 * Entry point for picked/pasted/dropped files: a single image opens the crop
	 * editor first (big screenshots are cropped/downscaled before they ever hit
	 * the wire); everything else — and every multi-file batch, so bulk stays
	 * fast — uploads directly. Files this surface already holds are refused
	 * instead of uploaded a second time (ATT-015).
	 */
	async stageFiles(files: File[]): Promise<void> {
		if (files.length === 0) return;
		await ensureUploadCapabilities();
		let accepted = files;
		if (this.dedupeEnabled) {
			const split = dedupeUploads(files, this.heldKeys);
			accepted = split.accepted;
			if (split.duplicates.length > 0) this.reportDuplicates(split.duplicates);
		}
		if (accepted.length === 0) return;
		if (this.cropEnabled && accepted.length === 1 && accepted[0].type.startsWith("image/")) {
			this.pendingCrop = accepted[0];
			return;
		}
		await this.stageFilesDirect(accepted);
	}

	/**
	 * Queue one job per file, then run them in order while every row keeps its
	 * own state and byte counter.
	 */
	async stageFilesDirect(files: File[]): Promise<void> {
		if (files.length === 0) return;
		this.error = null;
		const queued: { id: string; file: File }[] = [];
		for (const file of files) {
			const problem = this.validator(file);
			if (problem) {
				this.fail(problem);
				continue;
			}
			const job = createUploadJob(file, this.nextJobId());
			this.jobFiles.set(job.id, file);
			this.jobs = [...this.jobs, job];
			queued.push({ id: job.id, file });
		}
		for (const entry of queued) await this.runJob(entry.id, entry.file);
	}

	/** `<input type="file">` change glue — forwards the picks, resets the input. */
	async stageFromInput(event: Event): Promise<void> {
		const input = event.currentTarget as HTMLInputElement | null;
		const files = Array.from(input?.files || []);
		if (input) input.value = ""; // re-selecting the same file must re-fire onchange
		await this.stageFiles(files);
	}

	/**
	 * Stage a recorded voice note (2026-11). One upload, no job row — the
	 * recording bar was the progress surface and a ≤10-minute Opus file is
	 * tiny; the finished chip appears in the tray (and rides the next send)
	 * exactly like any other staged attachment. Failures land on `error` so
	 * the composer's error line carries them. Returns the row or null.
	 */
	async stageVoiceNote(file: File, durationMs: number): Promise<Attachment | null> {
		this.error = null;
		const problem = this.validator(file);
		if (problem) {
			this.fail(problem);
			return null;
		}
		const outcome = await this.callUploader(file, { onProgress: () => {}, durationMs });
		const att = outcome.attachment;
		if (!att) {
			const reason = outcome.aborted ? "Voice note upload cancelled" : outcome.reason ?? "Voice note upload failed";
			this.fail(reason);
			return null;
		}
		this.items = [...this.items, att];
		return att;
	}
	/**
	 * Run a failed file again (ATT-011). Only a job that can still be rescued
	 * moves: a size/empty refusal stays where it is — retry cannot change it. The
	 * job keeps its File, so no re-pick is needed.
	 */
	async retryJob(jobId: string): Promise<void> {
		const job = this.jobs.find((candidate) => candidate.id === jobId);
		const file = this.jobFiles.get(jobId);
		if (!job || !file || !isRetryableJob(job)) return;
		this.error = null;
		this.updateJob(jobId, resetForRetry);
		await this.runJob(jobId, file);
	}

	/** Retry every rescuable failure (the composer's "Retry all"). */
	async retryFailed(): Promise<void> {
		for (const job of [...this.retryableJobs]) await this.retryJob(job.id);
	}

	/**
	 * Stop one upload mid-flight. The transport reports the abort, so the row
	 * lands in `cancelled` rather than pretending to be a failure; a request the
	 * server had already answered is purged instead of orphaned.
	 */
	cancelJob(jobId: string): void {
		const controller = this.jobControllers.get(jobId);
		if (controller) {
			controller.abort();
			return;
		}
		this.updateJob(jobId, markCancelled); // queued job: nothing was sent yet
	}

	/** Drop a finished/cancelled progress row from the UI. */
	dismissJob(jobId: string): void {
		this.removeJob(jobId);
	}

	/** Abort everything in flight (surface teardown, navigation). */
	cancelAllJobs(): void {
		for (const controller of this.jobControllers.values()) controller.abort();
	}


	/**
	 * Remove one held file. With `deletesOnRemove` the server row goes too
	 * (uploader or superuser — enforced server-side); on the composer surfaces
	 * `deletesStagedOnRemove` deletes a staged row that is still the caller's own
	 * and unclaimed, which is what stopped abandoned drafts from piling up as
	 * stream attachments (docs/ATTACHMENTS.md §5.2). Otherwise removal stays local.
	 */
	async removeItem(attachmentId: string): Promise<boolean> {
		const held = this.items.find((att) => att.id === attachmentId) ?? null;
		if (this.deletesOnRemove) {
			const removed = await topicsApi.deleteAttachment(attachmentId);
			if (!removed) return false;
		} else if (this.deletesStagedOnRemove && held && this.discardable(held)) {
			await topicsApi.purgeAttachmentDrafts([attachmentId]);
		}
		this.items = this.items.filter((att) => att.id !== attachmentId);
		return true;
	}

	/**
	 * Tear the surface down — navigate away with a draft still staged, close the
	 * tab. Jobs in flight are aborted and every held row that is still the
	 * caller's own UNCLAIMED upload is deleted server-side, so abandoning a draft
	 * no longer leaves a row and its bytes behind. A row a message already claimed
	 * is never touched, so a send cannot be undone by a fast navigation.
	 */
	async discardHeld(): Promise<void> {
		const drafts = this.items.filter((att) => this.discardable(att)).map((att) => att.id);
		this.cancelAllJobs();
		this.items = [];
		this.jobs = [];
		this.jobFiles.clear();
		this.error = null;
		if (drafts.length > 0) await topicsApi.purgeAttachmentDrafts(drafts);
	}

	// ── staged-media conversion (2026-10 master parity) ───────────────────
	// Staged chips for gif/video attachments offer one-click conversion:
	// GIF → animated WebP entirely in the browser (convertGifToWebp — new
	// upload replaces the tray row), video → WebM via WASM ffmpeg (same).
	// Operates on the manager's own held rows; the superseded row is purged
	// through the same discard path removeItem uses (drafts only).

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

	/** Upload converted bytes through the surface's uploader WITHOUT a job
	 *  row — the chip's spinner is the progress surface here. */
	private async uploadConverted(file: File): Promise<Attachment | null> {
		const outcome = await this.callUploader(file, { onProgress: () => {} });
		return outcome.attachment;
	}

	private async fetchStagedBytes(att: Attachment, fallbackType: string): Promise<File | null> {
		try {
			const res = await fetch(IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url, { credentials: "include" });
			if (!res.ok) return null;
			const blob = await res.blob();
			return new File([blob], att.filename, { type: att.mime_type || fallbackType });
		} catch {
			return null;
		}
	}

	/** GIF → animated WebP (browser-side): download the staged gif, encode,
	 *  upload the .webp, swap it into the tray. Resolves the NEW attachment
	 *  (different id) or an error message. */
	async convertStagedGifToWebp(id: string): Promise<{ attachment: Attachment | null; error: string | null }> {
		const att = this.items.find((a) => a.id === id);
		if (!att) return { attachment: null, error: "Attachment is gone" };
		if (!this.beginConvert(id)) return { attachment: null, error: null };
		try {
			const gifFile = await this.fetchStagedBytes(att, "image/gif");
			if (!gifFile) return { attachment: null, error: "Could not fetch the GIF for conversion" };
			const out = await convertGifToWebp(gifFile);
			const uploaded = await this.uploadConverted(out.file);
			if (!uploaded) return { attachment: null, error: "Upload of the converted WebP failed" };
			await this.removeItem(id);
			this.items = [...this.items, uploaded];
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
		const att = this.items.find((a) => a.id === id);
		if (!att) return { attachment: null, error: "Attachment is gone" };
		if (!this.beginConvert(id)) return { attachment: null, error: null };
		try {
			const videoFile = await this.fetchStagedBytes(att, "video/mp4");
			if (!videoFile) return { attachment: null, error: "Could not fetch the video for conversion" };
			const out = await convertVideoToWebm(videoFile, {
				onProgress: (pct) => {
					this.convertingProgress = { ...this.convertingProgress, [id]: pct };
				},
			});
			const uploaded = await this.uploadConverted(out.file);
			if (!uploaded) return { attachment: null, error: "Upload of the converted WebM failed" };
			await this.removeItem(id);
			this.items = [...this.items, uploaded];
			return { attachment: uploaded, error: null };
		} catch (e: any) {
			return { attachment: null, error: e?.message || "Video → WebM conversion failed" };
		} finally {
			this.endConvert(id);
		}
	}

	// ── staged-image annotation (2026-10-31) ─────────────────────────────
	// Same shape as the staged-media conversions: download the staged
	// bytes, edit them in the DoodleModal (annotate mode), upload the
	// result and swap the tray row. The modal HOST lives in the owning
	// composer; the manager only holds the pending file.

	/** The image waiting in the annotation editor (its staged row in
	 *  `annotateId`). */
	pendingAnnotate = $state<File | null>(null);
	private annotateId: string | null = null;

	/** Open the annotation editor for one staged IMAGE row. */
	async annotateStaged(id: string): Promise<void> {
		const att = this.items.find((a) => a.id === id);
		if (!att || att.preview_kind !== "image") return;
		const file = await this.fetchStagedBytes(att, att.mime_type || "image/png");
		if (!file) {
			this.fail("Could not fetch the image for annotation");
			return;
		}
		this.annotateId = id;
		this.pendingAnnotate = file;
	}

	/** Annotation confirmed — upload the edited file and swap the row. */
	async acceptAnnotation(annotated: File): Promise<void> {
		const id = this.annotateId;
		this.pendingAnnotate = null;
		this.annotateId = null;
		if (!id) return;
		const uploaded = await this.uploadConverted(annotated);
		if (!uploaded) {
			this.fail("Upload of the annotated image failed");
			return;
		}
		await this.removeItem(id);
		this.items = [...this.items, uploaded];
	}

	/** Annotation canceled — nothing changes. */
	cancelAnnotation(): void {
		this.pendingAnnotate = null;
		this.annotateId = null;
	}

	// ── ImageCropModal glue ─────────────────────────────────────────────────

	/** Crop confirmed — upload the edited file. */
	acceptCrop(cropped: File): void {
		this.pendingCrop = null;
		void this.stageFilesDirect([cropped]);
	}

	/** "Attach original" — upload the picked file untouched. */
	useOriginal(original: File): void {
		this.pendingCrop = null;
		void this.stageFilesDirect([original]);
	}

	cancelCrop(): void {
		this.pendingCrop = null;
	}

	// ── internals ───────────────────────────────────────────────────────────

	private nextJobId(): string {
		this.jobSeq += 1;
		return `job:${this.jobSeq}`;
	}

	private fail(message: string): void {
		this.error = message;
		this.onErrorHook?.(message);
	}

	/** Named apart from `fail`: a duplicate is a refusal, not an upload failure. */
	private reportDuplicates(duplicates: File[]): void {
		const names = duplicates.map((file) => file.name).join(", ");
		this.fail(
			duplicates.length === 1
				? `${names} is already attached`
				: `${names} are already attached`,
		);
	}

	private updateJob(jobId: string, mutate: (job: UploadJob) => void): void {
		const job = this.jobs.find((candidate) => candidate.id === jobId);
		if (job) mutate(job); // mutating the $state proxy is what re-renders the row
	}

	private removeJob(jobId: string): void {
		this.jobFiles.delete(jobId);
		this.jobControllers.delete(jobId);
		this.jobs = this.jobs.filter((job) => job.id !== jobId);
	}

	/** One upload, every failure mode collapsed into one outcome. */
	private async callUploader(
		file: File,
		context: AttachmentUploadContext,
	): Promise<AttachmentUploadOutcome> {
		try {
			const result = await this.uploader(file, context);
			if (!result) {
				return {
					attachment: null,
					ok: false,
					reason: `Upload failed: ${file.name}`,
					status: 0,
					retryable: true,
					aborted: false,
				};
			}
			if ("attachment" in result) return result; // uploader reported in detail
			return {
				attachment: result,
				ok: true,
				reason: null,
				status: 200,
				retryable: false,
				aborted: false,
			};
		} catch (error) {
			const name = error instanceof Error ? error.name : "";
			const aborted = name === "AbortError";
			const reason =
				error instanceof Error && error.message && !aborted
					? error.message
					: aborted
						? "Upload cancelled"
						: `Upload failed: ${file.name}`;
			return {
				attachment: null,
				ok: false,
				reason,
				status: 0,
				retryable: !aborted,
				aborted,
			};
		}
	}

	private async runJob(jobId: string, file: File): Promise<void> {
		const controller = new AbortController();
		this.jobControllers.set(jobId, controller);
		this.updateJob(jobId, markUploading);
		const outcome = await this.callUploader(file, {
			onProgress: ({ loaded, total }) =>
				this.updateJob(jobId, (job) => markProgress(job, loaded, total)),
			signal: controller.signal,
		});
		this.jobControllers.delete(jobId);

		if (outcome.aborted) {
			this.updateJob(jobId, markCancelled);
			// A cancel that raced a finished request: the row exists server-side,
			// so delete it rather than orphan it.
			const late = outcome.attachment;
			if (late) void topicsApi.purgeAttachmentDrafts([late.id]);
			return;
		}
		const att = outcome.attachment;
		if (!att) {
			const reason = outcome.reason ?? "Upload failed";
			this.updateJob(jobId, (job) => markFailed(job, reason, outcome.retryable));
			this.fail(reason);
			return;
		}
		this.updateJob(jobId, (job) => markDone(job, att.id));
		this.items = [...this.items, att]; // the row itself replaces the progress row
		this.removeJob(jobId);
		// The body IS the display: hand the landed row to the surface so it
		// can splice the markdown reference into the draft (chip stays).
		try {
			this.onUploaded?.(att, file);
		} catch (e) {
			console.error("onUploaded splice failed:", e);
		}
	}
}

/**
 * A row a composer staged that no message has claimed yet and that belongs to
 * the caller — the only rows `POST /api/attachments/purge-drafts` can delete, and
 * therefore the only ones a client may offer to discard.
 */
export function isDiscardableDraft(att: Attachment): boolean {
	const me = getSessionUser();
	if (!me?.id || att.uploader_id !== me.id) return false;
	// No message AND no task owns it: ATT-019's claim hands staged rows to the
	// task they were drafted for, and a row a task owns is content, not a draft.
	// The server refuses the same rows from purge-drafts — mirror, don't fork.
	return !att.message_id && !att.topic_id;
}

/**
 * Uploader or superuser may delete a row (the server's rule mirrored so the
 * button is offered to the right people). The session snapshot carries the
 * camelCase `isSuperuser`; the legacy snake_case key is still honoured for
 * rows written before the user-DTO fix.
 */
export function canManageAttachment(att: Attachment): boolean {
	const me = getSessionUser();
	if (!me?.id) return false;
	if (att.uploader_id === me.id) return true;
	return Boolean(me.isSuperuser ?? me.is_superuser);
}

