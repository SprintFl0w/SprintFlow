/**
 * upload-jobs.ts — the upload lifecycle, kept free of runes (ATT-010…ATT-015).
 *
 * One job is one file's trip through `queued → uploading → done | error |
 * cancelled`. `AttachmentManager` owns the reactive array; this module owns the
 * transitions, so the rules a UI must never re-implement (progress never runs
 * backwards, only a failed job can be retried, a duplicate never becomes a
 * second upload) are testable without a browser and identical on every surface.
 */

export type UploadJobState = "queued" | "uploading" | "done" | "error" | "cancelled";

export interface UploadJob {
	/** Stable client id — never a server id, a failed upload has none. */
	id: string;
	name: string;
	size: number;
	/** Bytes acknowledged by the transport. */
	loaded: number;
	/** Denominator for the bar (part size, 0 when unknown). */
	total: number;
	state: UploadJobState;
	/** Human reason for `error`; null while healthy. */
	error: string | null;
	/** False for a policy refusal (size, empty file) — retry cannot help. */
	retryable: boolean;
	/** Row id once the server has the file (used to purge a cancelled one). */
	attachmentId: string | null;
}

/** The shape a File must have to be staged (also how the harness fakes one). */
export interface StagedFileShape {
	name: string;
	size: number;
	lastModified?: number;
}

export function createUploadJob(file: StagedFileShape, id: string): UploadJob {
	return {
		id,
		name: file.name,
		size: file.size,
		loaded: 0,
		total: file.size,
		state: "queued",
		error: null,
		retryable: true,
		attachmentId: null,
	};
}

export function markUploading(job: UploadJob): void {
	job.state = "uploading";
	job.error = null;
}

/**
 * Feed the transport's byte counter into the job. Monotonic on purpose: a
 * retried request restarts from 0 and the UI must not appear to lose ground.
 */
export function markProgress(job: UploadJob, loaded: number, total?: number): void {
	if (total && total > 0) job.total = total;
	if (loaded > job.loaded) job.loaded = Math.min(Math.max(loaded, 0), job.total || loaded);
	if (job.state === "queued") job.state = "uploading";
}

export function markDone(job: UploadJob, attachmentId: string | null = null): void {
	job.state = "done";
	job.error = null;
	job.loaded = job.total || job.size;
	job.attachmentId = attachmentId ?? job.attachmentId;
}

export function markFailed(job: UploadJob, reason: string, retryable: boolean): void {
	job.state = "error";
	job.error = reason;
	job.retryable = retryable;
}

export function markCancelled(job: UploadJob): void {
	job.state = "cancelled";
	job.error = null;
}

/** Back to `queued` with the counters wiped, ready for one more attempt. */
export function resetForRetry(job: UploadJob): void {
	job.state = "queued";
	job.loaded = 0;
	job.total = job.size;
	job.error = null;
	job.retryable = true;
	job.attachmentId = null;
}

/** Still in flight (or waiting for its turn). */
export function isLiveJob(job: UploadJob): boolean {
	return job.state === "queued" || job.state === "uploading";
}

/** A failed job the user can press Retry on — a refusal cannot come back. */
export function isRetryableJob(job: UploadJob): boolean {
	return job.state === "error" && job.retryable;
}

/** Whole-percent for the label (never negative, never over 100). */
export function jobPercent(job: UploadJob): number {
	if (job.state === "done") return 100;
	if (!job.total) return 0;
	return Math.min(100, Math.max(0, Math.round((job.loaded / job.total) * 100)));
}

/**
 * Identity of a file across picks. Deliberately cheap — name + size, no hashing,
 * no read of the bytes — and the same key a server row maps onto (`filename` plus
 * `size_bytes`), so a file that is already held blocks a repeat upload of itself.
 */
export function fileDedupeKey(file: Pick<StagedFileShape, "name" | "size">): string {
	return `${file.name}::${file.size}`;
}

/**
 * Drop files this surface already holds (as rows or as jobs) plus repeats inside
 * the same pick, keeping the first occurrence of each. This is what stops a
 * double-picked screenshot from uploading twice and becoming two rows.
 */
export function dedupeUploads<FILE extends StagedFileShape>(
	files: FILE[],
	heldKeys: Iterable<string>,
): { accepted: FILE[]; duplicates: FILE[] } {
	const seen = new Set(heldKeys);
	const accepted: FILE[] = [];
	const duplicates: FILE[] = [];
	for (const file of files) {
		const key = fileDedupeKey(file);
		if (seen.has(key)) {
			duplicates.push(file);
			continue;
		}
		seen.add(key);
		accepted.push(file);
	}
	return { accepted, duplicates };
}
