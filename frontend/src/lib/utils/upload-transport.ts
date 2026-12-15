/**
 * upload-transport.ts — the ONE multipart POST that reports real progress
 * (ATT-010…ATT-011).
 *
 * `fetch` cannot report upload progress at all, so every progress bar in this
 * app needs `XMLHttpRequest.upload`. That single job lives here: no routes, no
 * auth store, no refresh logic — callers hand in the URL, the FormData body and
 * the headers, and get back a result that says what happened and whether a retry
 * could help. Keeping it dependency-free is deliberate: the lifecycle harness
 * (`scripts/upload-lifecycle-check.tmp.ts`) drives it through a fake XHR.
 */

/** Bytes moved of bytes to move for one in-flight upload. */
export interface UploadProgress {
	loaded: number;
	total: number;
}

export type UploadProgressSink = (progress: UploadProgress) => void;

export interface UploadTransportOptions {
	/** Absolute or relative URL, query included. */
	url: string;
	/** Multipart body. `partName` selects the part that sizes the progress. */
	form: FormData;
	partName?: string;
	headers?: Record<string, string>;
	onProgress?: UploadProgressSink;
	/** Abort in flight — `signal` may also be pre-aborted. */
	signal?: AbortSignal;
}

export interface UploadTransportResult {
	ok: boolean;
	/** HTTP status; 0 means the request never got an answer (abort/network). */
	status: number;
	/** Parsed JSON body on success, else null. */
	data: unknown;
	/** Human-readable reason on failure — the server's own words when it had any. */
	reason: string | null;
	/** True when retrying is worth a shot (network, 5xx, 408/429). */
	retryable: boolean;
	/** Cancelled by the caller, not refused by anyone. */
	aborted: boolean;
}

export const UPLOAD_ABORTED_REASON = "Upload cancelled";

/** Size of the part being uploaded — the progress denominator. */
export function uploadPartSize(form: FormData, partName = "file"): number {
	const part = form.get(partName);
	return part instanceof Blob ? part.size : 0;
}

/**
 * Litestar answers a failed request with `{"status":…,"detail":…}` and puts the
 * human reason in `detail`, or in `title` for the policy refusals; a reverse
 * proxy can answer plain HTML instead. Unwrap all three into one line the
 * composer can show. WHICH field carries the human reason depends on who raised
 * it: an `HTTPException` writes it into `detail` and leaves `title` the bare
 * status phrase, a policy refusal does the exact opposite (AGENTS.md: the DM
 * toasts read `title || detail`, because reading only `detail` reported every
 * refusal as the word "Forbidden"). The longest non-empty field satisfies both
 * shapes with ONE rule — the phrase is always the shorter of the two.
 */
export function parseUploadFailure(raw: string, status: number): string {
	const fallback = status ? `Upload failed (HTTP ${status})` : "Network error — upload failed";
	if (!raw) return fallback;
	let body: unknown;
	try {
		body = JSON.parse(raw);
	} catch {
		const text = raw.trim();
		// An HTML error page from Caddy/nginx must not print as markup.
		if (!text || text.startsWith("<")) return fallback;
		return text.slice(0, 200);
	}
	if (body && typeof body === "object") {
		const record = body as Record<string, unknown>;
		// The longest non-empty field wins — the status phrase is always shorter.
		let human = "";
		for (const key of ["title", "detail", "message"]) {
			const value = record[key];
			if (typeof value === "string" && value.trim().length > human.length) {
				human = value.trim();
			}
		}
		if (human) return human;
		if (Array.isArray(record["form_errors"]) && record["form_errors"].length > 0) {
			return String(record["form_errors"][0]);
		}
	}
	return fallback;
}

/** Whether another attempt could plausibly succeed (vs. a policy refusal). */
export function isRetryableStatus(status: number): boolean {
	return status === 0 || status === 408 || status === 429 || status >= 500;
}

function parseJson(raw: string): unknown {
	if (!raw) return null;
	try {
		return JSON.parse(raw);
	} catch {
		return null;
	}
}

/**
 * POST `form` to `url` with live upload progress. Never throws: every failure
 * mode (server refusal, dead network, user cancel) comes back in the result so
 * the caller can offer the right affordance — Retry, or just a message.
 */
export async function uploadWithProgress(
	options: UploadTransportOptions,
): Promise<UploadTransportResult> {
	const { url, form, onProgress, signal } = options;
	const total = uploadPartSize(form, options.partName ?? "file");
	const headers = options.headers ?? {};

	const fail = (status: number, reason: string | null, aborted = false): UploadTransportResult => ({
		ok: false,
		status,
		data: null,
		reason,
		retryable: !aborted && isRetryableStatus(status),
		aborted,
	});

	if (signal?.aborted) return fail(0, UPLOAD_ABORTED_REASON, true);

	return new Promise<UploadTransportResult>((resolve) => {
		const xhr = new XMLHttpRequest();
		xhr.open("POST", url, true);
		// Cookie parity with `fetchWithAuth` (refresh-token cookie); the old
		// fetch-based upload sent them too, so the transport must not lose them.
		xhr.withCredentials = true;
		for (const [name, value] of Object.entries(headers)) {
			// A forced Content-Type would hide the multipart boundary (AGENTS.md).
			if (value === "") continue;
			xhr.setRequestHeader(name, value);
		}
		let cancelled = false;
		const onAbort = () => {
			cancelled = true;
			xhr.abort();
		};
		signal?.addEventListener("abort", onAbort, { once: true });
		xhr.upload.onprogress = (event: ProgressEvent) => {
			onProgress?.({ loaded: event.loaded, total: event.total || total });
		};
		const settle = () => {
			signal?.removeEventListener("abort", onAbort);
			if (cancelled) {
				// A cancel that lands after the server already answered still
				// owes the caller the row id, so the surface can purge the draft.
				resolve({
					...fail(0, UPLOAD_ABORTED_REASON, true),
					data: parseJson(xhr.responseText ?? ""),
				});
				return;
			}
			const raw = xhr.responseText ?? "";
			if (xhr.status >= 200 && xhr.status < 300) {
				resolve({
					ok: true,
					status: xhr.status,
					data: parseJson(raw),
					reason: null,
					retryable: false,
					aborted: false,
				});
				return;
			}
			resolve(fail(xhr.status, parseUploadFailure(raw, xhr.status)));
		};
		xhr.onload = settle;
		xhr.onerror = settle;
		xhr.ontimeout = settle;
		xhr.onabort = settle;
		xhr.send(form);
	});
}
