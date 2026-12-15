/**
 * upload-limits.ts — upload caps and the file rules they imply (ATT-012).
 *
 * Until now the 50 MB ceiling lived as a literal in the client and as a
 * constant in `AttachmentService`, hand-mirrored between the two (gap §5.6 in
 * docs/ATTACHMENTS.md). The server now answers `GET /api/attachments/capabilities`
 * and this module becomes the single place the client reads its cap from, with
 * the old literal kept as the fallback for the first request (or a network that
 * cannot answer yet). Pure by design — the capability fetcher is injected — so
 * the same rules run in the lifecycle harness.
 */

export interface UploadCapabilities {
	max_bytes: number;
	max_files_per_request?: number;
	chunked?: boolean;
	filename_max_length?: number;
}

/** Mirrors backend `AttachmentService.MAX_FILE_SIZE` — the pre-cap fallback. */
export const DEFAULT_MAX_UPLOAD_BYTES = 50 * 1024 * 1024;

let capBytes = DEFAULT_MAX_UPLOAD_BYTES;
let fetcher: (() => Promise<UploadCapabilities | null>) | null = null;
let loaded: Promise<void> | null = null;

/** Wire the real endpoint in (the API barrel does this); tests inject a fake. */
export function configureUploadCapabilitiesFetcher(
	fn: () => Promise<UploadCapabilities | null>,
): void {
	fetcher = fn;
	loaded = null;
}

/** Apply a server answer; a null/absent cap keeps the mirrored default. */
export function applyServerUploadCapabilities(caps: UploadCapabilities | null): void {
	const bytes = caps?.max_bytes;
	capBytes = typeof bytes === "number" && bytes > 0 ? bytes : DEFAULT_MAX_UPLOAD_BYTES;
}

/** The cap to enforce right now. */
export function uploadCapBytes(): number {
	return capBytes;
}

/** Fetch once per tab; never fatal (a failed probe leaves the default in place). */
export function ensureUploadCapabilities(): Promise<void> {
	if (!loaded) {
		loaded = (fetcher ? fetcher() : Promise.resolve(null))
			.then((caps) => {
				applyServerUploadCapabilities(caps ?? null);
			})
			.catch(() => {
				applyServerUploadCapabilities(null);
			});
	}
	return loaded;
}

/** Back to the mirrored default (harness hygiene). */
export function resetUploadCapabilities(): void {
	capBytes = DEFAULT_MAX_UPLOAD_BYTES;
	loaded = null;
	fetcher = null;
}

/** Anything the client should refuse before it costs a request. */
export function validateUploadFile(
	file: { name: string; size: number },
	maxBytes: number = uploadCapBytes(),
): string | null {
	if (!file.name.trim()) return "File has no name";
	if (file.size <= 0) return `${file.name} is empty`;
	if (file.size > maxBytes) return `${file.name} is larger than the ${formatUploadCap(maxBytes)} limit`;
	return null;
}

/** 50 MB / 1.5 GB — the cap as a person reads it. */
export function formatUploadCap(bytes: number): string {
	if (bytes >= 1024 * 1024) {
		const mb = bytes / (1024 * 1024);
		return `${Number(mb.toFixed(mb >= 10 ? 0 : 1))} MB`;
	}
	if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
	return `${bytes} B`;
}
