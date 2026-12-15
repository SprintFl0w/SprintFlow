<script module lang="ts">
	import type { Attachment } from "$lib/types";

	// Session-wide memory of decoded image sizes, keyed by URL, shared by
	// EVERY mounted ChatMessageBody (topic ChatBox + Stream Lobby feed).
	// Once an image has rendered once, any later mount reserves its exact
	// box up front — images no longer grow after decode, which is what made
	// the chat scroll jump before/after render. (Attachment rows prefer the
	// backend-stored width/height captured at upload time; this cache covers
	// legacy uploads and repeat renders within the session.)
	const imageDimsCache = new Map<string, { w: number; h: number }>();

	/** Fit natural dimensions into the attachment preview box (≤240×180 CSS px;
	 *  videos get the player's 320×240 budget). */
	function fitPreviewBox(dims: { w: number; h: number }, cap = { w: 240, h: 180 }): { w: number; h: number } {
		const scale = Math.min(1, cap.w / dims.w, cap.h / dims.h);
		return { w: Math.max(1, Math.round(dims.w * scale)), h: Math.max(1, Math.round(dims.h * scale)) };
	}

	// Session-wide set of attachment URLs whose media failed to load (404s,
	// deleted files…). Broken files render a static "missing" placeholder —
	// NEVER the shimmer, which would otherwise animate forever since the
	// load event never fires. Shared per session so remounts don't re-request
	// known-broken files.
	const brokenMediaUrls = new Set<string>();
</script>

<script lang="ts">
	/**
	 * ChatMessageBody — the message-content core shared by the topic
	 * ChatBox and the Stream Lobby feed (extracted from ChatBox so both
	 * surfaces render identical bodies):
	 *   - markdown with >>shortid reply-ref jump links
	 *   - long-message collapse behind "Show more"
	 *   - rich attachment previews (image / video / audio / pdf popup)
	 *   - motion prefs (2026-10): animated attachments freeze/play-icon,
	 *     videos hold behind a play button, markdown gifs freeze
	 *
	 * The parent owns the message list, meta row and actions; this component
	 * owns everything INSIDE the message body.
	 */
	import { IS_MOBILE, getApiUrl } from "$lib/api/config";
	import { renderMessageHtml, type ShortIdMaps } from "$lib/utils/chat-refs";
	import { attachmentIcon, formatSize } from "$lib/utils/chat-format";
	import { isAnimatedMediaUrl } from "$lib/utils/animated-media";
	import { tameMarkdownAnimatedImages } from "$lib/utils/markdown-media";
	import { settingsStore } from "$lib/utils/sound";
	import AnimatedImage from "$lib/components/AnimatedImage.svelte";
	import { attachmentDownloadUrl, type PreviewKind } from "$lib/utils/attachment-file";
	import AttachmentPreviewModal from "$lib/components/AttachmentPreviewModal.svelte";
	import VoiceMessagePlayer from "$lib/components/VoiceMessagePlayer.svelte";
	import { isVoiceNote } from "$lib/utils/voice-note";
	import { mermaidEnhance } from "$lib/utils/mermaid-action";
	import { attachmentImage, authenticateMarkdownImages } from "$lib/utils/attachment-image";

	interface Props {
		content: string;
		attachments?: Attachment[] | null;
		/** Short-id maps over the loaded message set — enables >>ref links. */
		maps?: ShortIdMaps | null;
		/** Reply affordance for THIS message — when set, hovering an
		 *  attachment offers a Reply button right on the attachment (the
		 *  row-level strip sits at the row top, far from a tall preview). */
		onreply?: () => void;
		/** When set, the row's #shortid is injected as an inline span at the
		 *  END of the last text block — `text #id` wraps WITH the text
		 *  (2026-11-02 user spec) — instead of riding the meta corner. */
		selfId?: { full: string; short: string } | null;
		onSelfIdClick?: () => void;
		/** Leading `>>` chip HTML (reply refs + backlinks) injected at the
		 *  START of the first text block — `>>ref text` on one line. */
		leadingChipsHtml?: string | null;
		/** Trailing chip HTML (lobby topic chip + created flag) injected at
		 *  the END of the last text block, after the #shortid — it wraps
		 *  WITH the text instead of carving its width out of the body
		 *  column (2026-11-05 user report: long topic titles shrank the
		 *  body; the body column must span to the timestamp). */
		trailingChipsHtml?: string | null;
		onTopicOpen?: () => void;
		/** Click on the injected flat-mode sender name (.flat-sender) —
		 *  opens the profile card. The span itself is plain injected HTML;
		 *  the delegation below resolves it. */
		onSenderClick?: (e: MouseEvent) => void;
	}

	let {
		content,
		attachments = null,
		maps = null,
		onreply = undefined,
		selfId = null,
		onSelfIdClick = undefined,
		leadingChipsHtml = null,
		trailingChipsHtml = null,
		onTopicOpen = undefined,
		onSenderClick = undefined,
	}: Props = $props();

	// Collapse very long chat messages (auto-generated hub-doc scope dumps)
	// behind a Show more expander — local per row instance.
	const LONG_MESSAGE_CHARS = 600;
	let expanded = $state(false);

	let attachmentPopup = $state<{
		kind: PreviewKind;
		url: string;
		filename: string;
		downloadUrl?: string;
	} | null>(null);
	/** Native <dialog> hosting the preview (top layer — frost-proof). The
	 *  download URL is the server's `?download=1` route, so saving keeps the
	 *  real filename and the browser never executes file content inline. */
	function openAttachmentPopup(kind: PreviewKind, att: Attachment) {
		attachmentPopup = {
			kind,
			url: IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url,
			filename: att.filename,
			downloadUrl: getApiUrl(attachmentDownloadUrl(att)),
		};
	}

	function closeAttachmentPopup() {
		attachmentPopup = null;
	}

	// NOTE (2026-10-25): the >>shortid reply ref stays a bare jump chip BY
	// DESIGN (4chan-style cross refs — the ref-hover popup carries the full
	// quoted message). A quoted-content card was tried and reverted.

	/** Inject the #shortid span — and any trailing chips (lobby topic chip
	 *  + created flag) — before the LAST block's closing tag so they flow
	 *  inline with the text (wrapping naturally). Trailing containers are
	 *  peeled first: a span placed directly inside <ul>/<blockquote>/
	 *  <table> is invalid there and the parser HOISTS it out — the id must
	 *  land in the last INNER block (the last <li>/<p>) or it appears on
	 *  its own row (2026-11-02 user report). */
	function injectTrailingMeta(
		rendered: string,
		id: { full: string; short: string } | null,
		trailing: string | null,
	): string {
		const parts: string[] = [];
		if (id) parts.push(` <span class="msg-short-id msg-short-id-inline" data-self-id="${id.full}" title="Reply to #${id.short}">#${id.short}</span>`);
		if (trailing) parts.push(` ${trailing}`);
		if (parts.length === 0) return rendered;
		const chip = parts.join("");
		let body = rendered;
		let suffix = "";
		let peeled: RegExpMatchArray | null;
		while ((peeled = body.match(/(<\/(ul|ol|blockquote|table|dl)>)\s*$/i))) {
			suffix = peeled[1] + suffix;
			// slice off the FULL match (it may swallow the trailing newline)
			body = body.slice(0, body.length - peeled[0].length);
		}
		const tail = body.match(/<\/(p|li|h[1-6]|pre|dd|dt|div)>\s*$/i);
		if (!tail || tail.index === undefined) return rendered + chip;
		return body.slice(0, tail.index) + chip + body.slice(tail.index) + suffix;
	}

	/** Leading `>>` chips go INSIDE the first text block (in front of the
	 *  text, wrapping with it) — but ONLY for blocks that render flush-left
	 *  (p/h/div). Lists, quotes and code would indent or panel the chips
	 *  (2026-11-02 user report) — those get a flush banner line instead. */
	function injectLeadingChips(rendered: string, chips: string | null): string {
		if (!chips) return rendered;
		const open = rendered.match(/^\s*<(p|h[1-6]|div)(\s[^>]*)?>/i);
		if (!open || open.index === undefined) return `<p class="reply-banner-line">${chips}</p>` + rendered;
		const at = open.index + open[0].length;
		return rendered.slice(0, at) + chips + " " + rendered.slice(at);
	}

	const html = $derived(injectLeadingChips(injectTrailingMeta(injectImageGuards(renderMessageHtml(content, maps)), selfId, trailingChipsHtml), leadingChipsHtml));

	/** Markdown-embedded images: decode lazily/asynchronously so they neither
	 *  block rendering nor load mid-viewport during scroll; the chat
	 *  surfaces' media-load listener re-anchors the scroll once they land. */
	function injectImageGuards(rendered: string): string {
		const apiRouted = IS_MOBILE ? rendered.replace(
			/\b(src|href)=("|')(\/api\/[^"']*)\2/g,
			(_match, attribute: string, quote: string, path: string) =>
				`${attribute}=${quote}${getApiUrl(path)}${quote}`,
		) : rendered;
		if (!apiRouted.includes("<img")) return apiRouted;
		return apiRouted.replace(/<img\b(?![^>]*\bloading=)/g, '<img loading="lazy" decoding="async" ');
	}

	// Image URLs that already decoded (this session) — flips the placeholder
	// shimmer off and swaps in the exact reserved box without touching the
	// DOM behind Svelte's back.
	let loadedImages = $state<Record<string, boolean>>({});

	// Media URLs that FAILED to load (this row's reactive mirror of the
	// module-level brokenMediaUrls set).
	let brokenMedia = $state<Record<string, boolean>>({});

	function isBrokenMedia(url: string): boolean {
		return !!brokenMedia[url] || brokenMediaUrls.has(url);
	}

	function markMediaBroken(e: Event, attachmentUrl?: string) {
		const el = e.currentTarget as HTMLImageElement | HTMLVideoElement | HTMLAudioElement | null;
		const src = (IS_MOBILE ? attachmentUrl : undefined) ?? el?.getAttribute("src");
		if (!src) return;
		brokenMediaUrls.add(src);
		brokenMedia[src] = true;
	}

	// ── declared-dimension sanity (big-dims decision 2026-10) ───────────
	// width/height come from the uploader's browser (query params) and the
	// backend stores them UNCHECKED — a crafted upload can declare 99999².
	// Absurd metadata is IGNORED (→ stable pending placeholder, then the
	// decode cache self-heals with the real natural size); the render caps
	// below stay the single source of truth for on-screen size.
	const MAX_PLAUSIBLE_DIM = 20000;

	function plausibleDims(w: unknown, h: unknown): boolean {
		return (
			typeof w === "number" &&
			typeof h === "number" &&
			Number.isFinite(w) &&
			Number.isFinite(h) &&
			w >= 1 &&
			h >= 1 &&
			w <= MAX_PLAUSIBLE_DIM &&
			h <= MAX_PLAUSIBLE_DIM
		);
	}

	/** Reserved preview box for an attachment image: backend-provided
	 *  dimensions when the uploader's browser measured them, else the
	 *  session decode cache, else null → stable placeholder until first
	 *  decode. Reserving the box is what keeps the message list from
	 *  jumping when the image finally renders. */
	function attachmentBox(att: Attachment): { w: number; h: number } | null {
		const cap = att.preview_kind === "video" ? { w: 320, h: 240 } : { w: 240, h: 180 };
		if (plausibleDims(att.width, att.height)) return fitPreviewBox({ w: att.width!, h: att.height! }, cap);
		const cached = imageDimsCache.get(att.raw_url);
		return cached ? fitPreviewBox(cached, cap) : null;
	}

	function rememberImageDims(url: string, dims: { w: number; h: number }) {
		imageDimsCache.set(url, dims);
		loadedImages[url] = true;
	}

	function onImgLoad(url: string) {
		return (e: Event) => {
			const img = e.currentTarget as HTMLImageElement | null;
			if (!img?.naturalWidth || !img?.naturalHeight) return;
			rememberImageDims(url, { w: img.naturalWidth, h: img.naturalHeight });
		};
	}

	/** Whether this attachment animates: server-probed metadata when present
	 *  (2026-10 uploads), else the mime/extension heuristic for legacy rows. */
	function isAnimatedAttachment(att: Attachment): boolean {
		if (att.animated === true) return true;
		if (att.animated === false) return false;
		return att.mime_type === "image/gif" || isAnimatedMediaUrl(att.raw_url);
	}

	// ── file thumbnail card (mixed attachments) ─────────────────────────
	// A file format that cannot generate a preview (xlsx, zip, …) attached
	// ALONGSIDE a format that can (image/video) renders as a thumbnail card
	// matching that preview's dimensions — icon + extension inside, file
	// name below — instead of a small chip that would stretch empty next to
	// the tall preview. Alone in the message it keeps the small chip.
	const PREVIEW_BOX_KINDS = new Set(["image", "video"]);

	/** Box of the message's first visual preview — SAME source the preview
	 *  itself uses (attachmentBox: stored dims → decode cache → pending
	 *  placeholder), so the card and the preview always agree, including
	 *  after a lying-metadata row self-heals on decode. Touches loadedImages
	 *  so a late image decode re-derives the card's box. */
	function siblingPreviewBox(atts: Attachment[]): { w: number; h: number } | null {
		for (const a of atts) {
			if (!PREVIEW_BOX_KINDS.has(a.preview_kind)) continue;
			void loadedImages[a.raw_url]; // reactive touch (decode → resize)
			return (
				attachmentBox(a) ??
				// metadata still unknown: the box those previews hold while pending
				(a.preview_kind === "video" ? { w: 320, h: 240 } : { w: 200, h: 140 })
			);
		}
		return null;
	}

	/** Extension label for the file tile (e.g. "XLSX"), blank when none. */
	function fileExtLabel(filename: string): string {
		const dot = filename.lastIndexOf(".");
		if (dot <= 0 || dot === filename.length - 1) return "";
		return filename.slice(dot + 1, dot + 6).toUpperCase();
	}

	// ── markdown-embedded animated images ──────────────────────────────
	// The body renders via {@html}; gif/webp URLs there are frozen with a
	// play button when "disable animated content" is on (utils/markdown-media).
	let messageTextEl = $state<HTMLElement | null>(null);
	$effect(() => {
		void html;
		return authenticateMarkdownImages(messageTextEl);
	});


	$effect(() => {
		const disabled = $settingsStore.disable_animated_content;
		void html; // re-run after every body re-render
		tameMarkdownAnimatedImages(messageTextEl, disabled);
	});

	// ── shy videos (disable_animated_content) ──────────────────────────
	// Videos hold behind a play button; playback is strictly user-initiated.
	const shyVideos = $state<Record<string, boolean>>({});
	let videoEls: Record<string, HTMLVideoElement | null> = {};

	async function toggleShyVideo(att: Attachment) {
		const el = videoEls[att.id];
		if (!el) return;
		if (el.paused) {
			try {
				await el.play();
				shyVideos[att.id] = true;
			} catch {
				/* autoplay policy — the click IS the gesture, so this is rare */
			}
		} else {
			el.pause();
		}
	}

	function onShyVideoEnded(att: Attachment) {
		shyVideos[att.id] = false;
	}
</script>

<svelte:window
	onkeydown={(e) => {
		if (e.key === "Escape" && attachmentPopup) closeAttachmentPopup();
	}}
/>

<!-- onclick: the injected inline #shortid and lobby topic chip are plain
     HTML — delegate their clicks here (Svelte handlers cannot ride
     {@html} content) -->
<div
	class="message-text"
	class:clamped={content.length > LONG_MESSAGE_CHARS && !expanded}
	bind:this={messageTextEl}
	use:mermaidEnhance
	onclick={(e) => {
		const t = e.target as HTMLElement | null;
		if (t?.closest?.('.msg-short-id-inline')) onSelfIdClick?.();
		else if (t?.closest?.('.topic-chip-inline')) onTopicOpen?.();
		else if (t?.closest?.('.flat-sender')) onSenderClick?.(e);
	}}
>
	{@html html}
</div>
{#if content.length > LONG_MESSAGE_CHARS}
	<!-- Very long messages (e.g. auto-generated hub-doc scope) collapse
	     behind Show more — the sprint dashboard shows the live scope. -->
	<button class="msg-expand" onclick={() => (expanded = !expanded)}>
		{expanded ? "Show less" : "Show more"}
	</button>
{/if}
{#if attachments && attachments.length > 0}
	<div class="msg-attachments">
		{#each attachments as att (att.id)}
			{@const rawUrl = IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url}
			{#if att.preview_kind === "image"}
				{@const box = attachmentBox(att)}
				{@const animatedAtt = isAnimatedAttachment(att)}
				<span class="att-hoverwrap">
					{#if isBrokenMedia(att.raw_url)}
						<!-- File missing (404 / deleted): static placeholder, no shimmer -->
						<div
							class="att-404"
							style={box ? `width:${box.w}px;height:${box.h}px;` : ""}
							title="{att.filename} — file unavailable"
						>
							<i class="ph ph-image"></i>
							<span class="att-404-code">Unavailable</span>
							<span class="att-404-name">{att.filename}</span>
						</div>
					{:else if animatedAtt}
						<!-- gif/webp: AnimatedImage honors the motion prefs — freeze
						     behind a play button, or loop-pause between cycles. The
						     play/pause overlay stops propagation; the anchor click
						     still opens the preview popup. -->
						<a
							class="att-image"
							href={rawUrl}
							target="_blank"
							rel="noreferrer"
							title="Preview {att.filename}"
							onclick={(e) => {
								e.preventDefault();
								openAttachmentPopup("image", att);
							}}
						>
							<AnimatedImage
								protectedAttachment
								mode="content"
								src={rawUrl}
								alt={att.filename}
								title={att.filename}
								likelyAnimated={att.animated === true || isAnimatedMediaUrl(att.raw_url) || att.mime_type === "image/gif"}
								durationMs={att.duration_ms ?? null}
								class={`att-media ${loadedImages[att.raw_url] ? "img-loaded" : "img-pending"}`}
								style={box ? `width:${box.w}px;height:${box.h}px;aspect-ratio:${box.w}/${box.h};` : ""}
								onerror={(e) => markMediaBroken(e, att.raw_url)}
								ondecode={(dims) => rememberImageDims(att.raw_url, dims)}
							/>
						</a>
					{:else}
						<a
							class="att-image"
							href={rawUrl}
							target="_blank"
							rel="noreferrer"
							title="Preview {att.filename}"
							onclick={(e) => {
								e.preventDefault();
								openAttachmentPopup("image", att);
							}}
						>
							<img
								use:attachmentImage={att.raw_url}
								alt={att.filename}
								loading="lazy"
								decoding="async"
								class:img-pending={!box && !loadedImages[att.raw_url]}
								class:img-loaded={!!loadedImages[att.raw_url]}
								style={box ? `width:${box.w}px;height:${box.h}px;aspect-ratio:${box.w}/${box.h};` : ""}
								onload={onImgLoad(att.raw_url)}
								onerror={(e) => markMediaBroken(e, att.raw_url)}
							/>
						</a>
					{/if}
					{#if onreply}
						<button class="att-quick-reply" title="Reply (r)" onclick={(e) => { e.preventDefault(); e.stopPropagation(); onreply(); }}>
							<i class="ph ph-arrow-bend-up-left"></i>
						</button>
					{/if}
				</span>
			{:else if att.preview_kind === "video"}
				<div class="att-video">
					{#if isBrokenMedia(att.raw_url)}
						<div class="att-404 att-404-chip" title="{att.filename} — file unavailable">
							<i class="ph ph-file-x"></i>
							<span class="att-404-code">Unavailable</span>
							<span class="att-404-name">{att.filename}</span>
						</div>
					{:else if $settingsStore.disable_animated_content}
						<!-- shy video: static first frame (preload=metadata), playback
						     strictly on click, controls only while playing -->
						<!-- svelte-ignore a11y_media_has_caption -- user-uploaded chat videos have no caption tracks -->
						<span class="shy-video">
							<video
								preload="metadata"
								playsinline
								src={rawUrl}
								title={att.filename}
								controls={!!shyVideos[att.id]}
								bind:this={videoEls[att.id]}
								onended={() => onShyVideoEnded(att)}
								onerror={(e) => markMediaBroken(e, att.raw_url)}
							></video>
							{#if !shyVideos[att.id]}
								<button
									type="button"
									class="shy-video-play"
									title="Play video"
									aria-label="Play {att.filename}"
									onclick={() => toggleShyVideo(att)}
								>
									<i class="ph ph-play-fill" aria-hidden="true"></i>
								</button>
							{/if}
						</span>
					{:else}
						<!-- svelte-ignore a11y_media_has_caption -- user-uploaded chat videos have no caption tracks -->
						<video
							controls
							preload="metadata"
							src={rawUrl}
							title={att.filename}
							onerror={(e) => markMediaBroken(e, att.raw_url)}
						></video>
					{/if}
					{#if onreply}
						<button class="att-quick-reply" title="Reply (r)" onclick={(e) => { e.preventDefault(); e.stopPropagation(); onreply(); }}>
							<i class="ph ph-arrow-bend-up-left"></i>
						</button>
					{/if}
					<div class="att-file-meta">
						<span class="att-name">{att.filename}</span>
						<span class="att-size">{formatSize(att.size_bytes)}</span>
					</div>
				</div>
			{:else if att.preview_kind === "audio"}
				<div class="att-audio" class:voice={isVoiceNote(att)} title={isVoiceNote(att) ? att.filename : undefined}>
					{#if isVoiceNote(att)}
						<!-- WhatsApp-style one-row voice note: play/pulse/waveform/
						     countdown/speed. isBrokenMedia is checked at row level —
						     a 404 keeps the static placeholder below. -->
						{#if isBrokenMedia(att.raw_url)}
							<span class="att-404-code">Unavailable</span>
						{:else}
							<VoiceMessagePlayer {att} />
						{/if}
						{#if onreply}
							<button class="att-quick-reply" title="Reply (r)" onclick={(e) => { e.preventDefault(); e.stopPropagation(); onreply(); }}>
								<i class="ph ph-arrow-bend-up-left"></i>
							</button>
						{/if}
					{:else if isBrokenMedia(att.raw_url)}
						<span class="att-404-code">Unavailable</span>
						<span class="att-name">{att.filename}</span>
					{:else}
						<span class="att-icon">🎧</span>
						<audio controls preload="metadata" src={rawUrl} onerror={(e) => markMediaBroken(e, att.raw_url)}></audio>
						<span class="att-name">{att.filename}</span>
						{#if onreply}
							<button class="att-quick-reply" title="Reply (r)" onclick={(e) => { e.preventDefault(); e.stopPropagation(); onreply(); }}>
								<i class="ph ph-arrow-bend-up-left"></i>
							</button>
						{/if}
					{/if}
				</div>
			{:else if att.preview_kind === "pdf"}
				<div class="att-pdf">
					<div class="att-file">
						<span class="att-icon">📕</span>
						<span class="att-name">{att.filename}</span>
						<span class="att-size">{formatSize(att.size_bytes)}</span>
						<button
							class="att-pdf-toggle"
							title="Preview in a popup"
							onclick={() => openAttachmentPopup("pdf", att)}
						>
							Preview
						</button>
						<a class="att-pdf-open" href={rawUrl} target="_blank" rel="noreferrer">Open</a>
						{#if onreply}
							<button class="att-quick-reply" title="Reply (r)" onclick={(e) => { e.preventDefault(); e.stopPropagation(); onreply(); }}>
								<i class="ph ph-arrow-bend-up-left"></i>
							</button>
						{/if}
					</div>
				</div>
			{:else}
				{@const sibBox = siblingPreviewBox(attachments ?? [])}
				{#if sibBox}
					<!-- Non-previewable file attached with a real preview: thumbnail
					     card matching the preview's dimensions, name below -->
					<span class="att-thumbwrap">
						<span class="att-hoverwrap">
							<a
								class="att-thumbfile"
								href={rawUrl}
								target="_blank"
								rel="noreferrer"
								title="Open {att.filename}"
								style={`width:${sibBox.w}px;height:${sibBox.h}px;`}
							>
								<span class="att-thumbfile-icon">{attachmentIcon(att.preview_kind)}</span>
								{#if fileExtLabel(att.filename)}
									<span class="att-thumbfile-ext">{fileExtLabel(att.filename)}</span>
								{/if}
							</a>
							{#if onreply}
								<button class="att-quick-reply" title="Reply (r)" onclick={(e) => { e.preventDefault(); e.stopPropagation(); onreply(); }}>
									<i class="ph ph-arrow-bend-up-left"></i>
								</button>
							{/if}
						</span>
						<span class="att-thumbfile-name" title={att.filename}>{att.filename}</span>
						<span class="att-thumbfile-size">{formatSize(att.size_bytes)}</span>
					</span>
				{:else}
					<!-- Non-previewable file alone: a readable file card — big icon,
					     extension badge, regular font sizes (was a tiny 9.5px chip). -->
					<span class="att-hoverwrap">
						<a class="att-filecard" href={rawUrl} target="_blank" rel="noreferrer" title="Open {att.filename}">
							<span class="att-filecard-icon">{attachmentIcon(att.preview_kind)}</span>
							<span class="att-filecard-info">
								<span class="att-filecard-name">{att.filename}</span>
								<span class="att-filecard-sub">
									{#if fileExtLabel(att.filename)}
										<span class="att-ext-badge">{fileExtLabel(att.filename)}</span>
									{/if}
									<span class="att-size">{formatSize(att.size_bytes)}</span>
								</span>
							</span>
						</a>
						{#if onreply}
							<button class="att-quick-reply" title="Reply (r)" onclick={(e) => { e.preventDefault(); e.stopPropagation(); onreply(); }}>
								<i class="ph ph-arrow-bend-up-left"></i>
							</button>
						{/if}
					</span>
				{/if}
			{/if}
		{/each}
	</div>
{/if}

{#if attachmentPopup}
	<AttachmentPreviewModal popup={attachmentPopup} onclose={closeAttachmentPopup} />
{/if}

<style>
	.message-text {
		color: var(--text-secondary);
		font-size: 13px;
		font-weight: 400;
		line-height: 1.5;
		word-wrap: break-word;
	}
	.message-text.clamped {
		max-height: 200px; /* ~10 lines */
		overflow: hidden;
		mask-image: linear-gradient(to bottom, #000 75%, transparent 100%);
	}

	/* Rendered markdown (from {@html renderMarkdown(...)}) — browser-default
	   margins read loose, especially in bot command results. Tighten to the
	   MarkdownRenderer scale (:global is required for HTML-injected elements). */
	/* the leading >> chips (reply refs + backlinks): same chip look as the
	   meta variants, flowing at the start of the first text line */
	.message-text :global(.reply-ref),
	.message-text :global(.msg-backlink) {
		cursor: pointer;
		color: var(--accent);
		text-decoration: none;
		font-family: var(--font-mono, monospace);
		font-size: 11px;
	}
	.message-text :global(.reply-ref:hover),
	.message-text :global(.msg-backlink:hover) {
		text-decoration: underline;
	}
	.message-text :global(.msg-backlinks) {
		display: inline-flex;
		gap: 4px;
	}
	.message-text :global(.reply-banner-line) {
		font-size: 11.5px;
		margin: 0 0 2px;
	}

	/* the injected inline #shortid (2026-11-02): same look as the meta
	   button — muted mono, accent on hover — but flowing WITH the text */
	.message-text :global(.msg-short-id-inline) {
		font-family: var(--font-mono, monospace);
		font-size: 9.5px;
		color: var(--text-tertiary);
		opacity: 0.75;
		cursor: pointer;
		text-decoration: none;
	}
	.message-text :global(.msg-short-id-inline:hover) {
		opacity: 1;
		color: var(--accent);
		text-decoration: underline;
	}

	/* ── FLAT-mode meta cluster (Separate lines, 2026-12 user ask) ──
	   #id · time · name ride the FIRST text line as inline spans (via
	   buildFlatLeadingMeta → leadingChipsHtml) — wraps return to the left
	   edge NATURALLY because everything is plain inline content. */
	.message-text :global(.flat-time) {
		font-family: var(--font-mono, monospace);
		font-size: 10px;
		color: var(--text-tertiary);
	}
	.message-text :global(.flat-name) {
		font-weight: 600;
		font-size: 12.5px;
		color: var(--text-primary);
	}
	.message-text :global(.flat-name.own) {
		color: var(--accent);
	}
	.message-text :global(.flat-name.flat-bot) {
		color: var(--text-secondary) !important;
	}
	.message-text :global(.flat-name.flat-sender) {
		cursor: pointer;
	}
	.message-text :global(.flat-name.flat-sender:hover) {
		text-decoration: underline;
	}
	.message-text :global(.flat-bot-badge) {
		font-size: 8px;
		font-weight: 600;
		letter-spacing: 0.06em;
		color: var(--text-tertiary);
		background: transparent;
		border: 1px solid var(--border-default);
		border-radius: 4px;
		padding: 0.5px 5px;
		line-height: 1.5;
		text-transform: uppercase;
	}
	.message-text :global(.flat-edited) {
		font-size: 9px;
		color: var(--text-tertiary);
	}

	/* the injected lobby topic chip + created flag (2026-11-05): they ride
	   the body's END beside the #shortid so they wrap WITH the text — the
	   trailing corner keeps only (edited) + the timestamp, so the body
	   column always spans to the timestamp and a long topic title can
	   never carve its width out of the body. Mirrors LobbyFeed's .tchip
	   and .created-flag looks (scoped CSS cannot cross components). */
	.message-text :global(.topic-chip-inline) {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 9.5px;
		cursor: pointer;
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
		border-radius: 6px;
		padding: 1px 7px;
		white-space: nowrap;
		max-width: min(240px, 62vw);
		overflow: hidden;
		text-overflow: ellipsis;
		transition: border-color 0.15s, color 0.15s;
	}
	.message-text :global(.topic-chip-inline .tid) {
		overflow: hidden;
		text-overflow: ellipsis;
		min-width: 0;
	}
	.message-text :global(.topic-chip-inline:hover) {
		border-color: var(--border-focus);
		color: var(--tag-text-accent);
	}
	.message-text :global(.topic-chip-inline.lobby-chip) {
		border-color: color-mix(in srgb, var(--accent) 45%, transparent);
		color: var(--tag-text-accent);
	}
	.message-text :global(.topic-chip-inline.lobby-chip .tid::before) {
		content: "\25C9 ";
	}
	.message-text :global(.created-flag-inline) {
		font-size: 10px;
		color: var(--tag-text-accent);
		background: var(--accent-dim);
		border-radius: 5px;
		padding: 1px 7px;
		font-weight: 700;
		white-space: nowrap;
	}

	.message-text :global(p) {
		margin: 3px 0;
	}
	.message-text :global(ul),
	.message-text :global(ol) {
		margin: 3px 0;
		padding-left: 18px;
	}
	.message-text :global(li) {
		margin: 1px 0;
	}
	.message-text :global(li > p) {
		margin: 0;
	}
	.message-text :global(h1),
	.message-text :global(h2),
	.message-text :global(h3),
	.message-text :global(h4),
	.message-text :global(h5),
	.message-text :global(h6) {
		margin: 6px 0 3px;
		font-size: 12.5px;
		color: var(--text-primary);
	}
	.message-text :global(blockquote) {
		margin: 3px 0;
		padding: 1px 0 1px 8px;
		border-left: 2px solid var(--border-subtle);
		color: var(--text-tertiary);
	}
	.message-text :global(pre) {
		margin: 4px 0;
	}
	.message-text :global(hr) {
		margin: 6px 0;
		border: none;
		border-top: 1px solid var(--border-subtle);
	}
	.message-text :global(> :first-child) {
		margin-top: 0;
	}
	.message-text :global(> :last-child) {
		margin-bottom: 0;
	}

	/* >>shortid reply reference links */
	.message-text :global(.msg-ref) {
		color: var(--accent);
		text-decoration: none;
		font-weight: 600;
		cursor: pointer;
	}

	.message-text :global(.msg-ref:hover) {
		text-decoration: underline;
	}

	.msg-expand {
		background: transparent;
		border: none;
		color: var(--accent);
		font-size: 11px;
		cursor: pointer;
		padding: 2px 0 0;
		text-align: left;
		width: fit-content;
	}
	.msg-expand:hover {
		text-decoration: underline;
	}

	.msg-attachments {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start; /* chips never stretch to a tall preview's height */
		gap: 6px;
		margin-top: 6px;
	}

	.att-image {
		display: block;
		line-height: 0;
	}

	/* Attachment image previews hold their layout box BEFORE the image
	   decodes (exact size when dimensions are known, stable placeholder
	   otherwise) — this is the core fix for scroll jumping around images. */
	.att-image img {
		display: block;
		max-width: 240px;
		max-height: 180px;
		border-radius: 8px;
		border: 1px solid var(--border-subtle);
		object-fit: cover;
		background: linear-gradient(
			110deg,
			var(--bg-elevated) 30%,
			var(--bg-highlight) 50%,
			var(--bg-elevated) 70%
		);
		background-size: 200% 100%;
		animation: att-shimmer 1.6s linear infinite;
	}

	/* No dimensions known yet (legacy upload / cold cache): hold a stable
	   placeholder box so the row doesn't collapse and re-grow on decode. */
	.att-image img.img-pending {
		width: 200px;
		height: 140px;
	}

	.att-image img.img-loaded {
		animation: none;
		background: none;
	}

	/* AnimatedImage internals (gif/webp) get the SAME box/shimmer contract —
	   the component renders its own <img>/<canvas>, so these are :global. */
	.att-image :global(.ai-media) {
		display: block;
		max-width: 240px;
		max-height: 180px;
		border-radius: 8px;
		border: 1px solid var(--border-subtle);
		object-fit: cover;
		background: linear-gradient(
			110deg,
			var(--bg-elevated) 30%,
			var(--bg-highlight) 50%,
			var(--bg-elevated) 70%
		);
		background-size: 200% 100%;
		animation: att-shimmer 1.6s linear infinite;
	}

	.att-image :global(.ai-media.img-pending) {
		width: 200px;
		height: 140px;
	}

	.att-image :global(.ai-media.img-loaded) {
		animation: none;
		background: none;
	}

	.att-image :global(.ai-placeholder) {
		width: 200px;
		height: 140px;
		border-radius: 8px;
		border: 1px solid var(--border-subtle);
	}

	.att-image :global(.ai-placeholder.img-loaded) {
		width: auto;
		height: auto;
		border: none;
	}

	/* ── shy videos (disable_animated_content) ────────────────────────── */
	.shy-video {
		position: relative;
		display: inline-block;
		line-height: 0;
	}

	.shy-video video {
		display: block;
		max-width: 320px;
		max-height: 240px;
		border-radius: 8px;
		border: 1px solid var(--border-subtle);
		background: var(--bg-deepest);
	}

	.shy-video-play {
		position: absolute;
		top: 50%;
		left: 50%;
		transform: translate(-50%, -50%);
		width: 44px;
		height: 44px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border: none;
		border-radius: 50%;
		background: rgba(8, 10, 14, 0.72);
		color: #fff;
		font-size: 22px;
		cursor: pointer;
		transition: background 0.15s, transform 0.15s;
	}

	.shy-video-play:hover {
		background: rgba(8, 10, 14, 0.9);
		transform: translate(-50%, -50%) scale(1.06);
	}

	/* ── markdown-embedded gif freeze (imperative DOM, utils/markdown-media) ── */
	.message-text :global(span.md-gif-freeze) {
		position: relative;
		display: inline-block;
		line-height: 0;
	}

	.message-text :global(span.md-gif-freeze canvas) {
		max-width: 100%;
		border-radius: 6px;
		display: block;
	}

	.message-text :global(span.md-gif-freeze .md-gif-play) {
		position: absolute;
		top: 6px;
		left: 6px;
		width: 26px;
		height: 26px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border: none;
		border-radius: 50%;
		background: rgba(8, 10, 14, 0.72);
		color: #fff;
		font-size: 14px;
		cursor: pointer;
		padding: 0;
	}

	.message-text :global(span.md-gif-freeze .md-gif-play:hover) {
		background: rgba(8, 10, 14, 0.9);
	}

	@keyframes att-shimmer {
		from {
			background-position: 200% 0;
		}
		to {
			background-position: -200% 0;
		}
	}

	/* Broken attachment (404 / deleted file): STATIC placeholder — the
	   shimmer must never keep animating for a file that will never load.
	   Keeps the reserved box when dimensions are known (no layout shift),
	   falls back to the pending placeholder size otherwise. */
	.att-404 {
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 2px;
		width: 200px;
		height: 140px;
		max-width: 240px;
		max-height: 180px;
		padding: 8px;
		border: 1px dashed var(--border-subtle);
		border-radius: 8px;
		background: var(--bg-elevated);
		color: var(--text-tertiary);
		overflow: hidden;
	}
	.att-404 i {
		font-size: 24px;
		line-height: 1;
		opacity: 0.8;
	}
	.att-404-code {
		font-family: var(--font-mono, monospace);
		font-size: 11px;
		font-weight: 700;
		letter-spacing: 0.04em;
	}
	.att-404-name {
		font-size: 11px;
		max-width: 170px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	/* compact row variant for video/audio attachments */
	.att-404-chip {
		flex-direction: row;
		gap: 8px;
		width: auto;
		height: auto;
		padding: 6px 12px;
	}
	.att-404-chip i {
		font-size: 16px;
	}

	/* Markdown-embedded images (![](url) in the message text).
	   CAPPED (big-dims decision 2026-10): attachment thumbnails already cap
	   at 240×180, but a raw markdown img had no height bound — a 300×2400
	   screenshot rendered a 2458px row and wrecked the chat scroll. Inline
	   images now also scale down to a 320px height bound (width ≤ 100%,
	   ratio preserved by the max-constraint algorithm); the full-size view
	   stays available through the preview/Open surfaces. */
	.message-text :global(img) {
		max-width: 100%;
		max-height: 320px;
		border-radius: 6px;
	}

	.att-file {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		font-size: 13px;
		color: var(--text-primary);
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 6px 12px;
		text-decoration: none;
		transition: border-color 0.15s;
	}

	.att-file:hover {
		border-color: var(--accent);
	}

	/* ── attachment hover wrapper + quick reply ──────────────────────────
	   The row-level action strip lives at the row's top edge — far from a
	   tall preview. When the body owns an `onreply`, every attachment gets
	   its own Reply button ON the attachment (hover/focus revealed), so an
	   attachment is always replyable right where the pointer is. */
	.att-hoverwrap {
		position: relative;
		display: inline-flex;
		max-width: 100%;
	}
	.att-quick-reply {
		position: absolute;
		top: 6px;
		right: 6px;
		width: 26px;
		height: 26px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border: none;
		border-radius: 6px;
		background: rgba(8, 10, 14, 0.72);
		color: #fff;
		font-size: 14px;
		cursor: pointer;
		opacity: 0;
		pointer-events: none;
		transition: opacity 0.12s, background 0.12s;
		z-index: 2;
	}
	.att-hoverwrap:hover .att-quick-reply,
	.att-quick-reply:focus-visible {
		opacity: 1;
		pointer-events: auto;
	}
	.att-quick-reply:hover {
		background: rgba(8, 10, 14, 0.9);
	}

	/* ── file card (non-previewable file alone) — replaces the tiny 9.5px
	   chip: big icon, extension badge, regular font sizes ─────────────── */
	.att-filecard {
		display: inline-flex;
		align-items: center;
		gap: 10px;
		max-width: 360px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 8px 14px 8px 10px;
		text-decoration: none;
		color: var(--text-primary);
		transition: border-color 0.15s;
	}
	.att-filecard:hover {
		border-color: var(--accent);
	}
	.att-filecard-icon {
		font-size: 26px;
		line-height: 1;
		flex-shrink: 0;
	}
	.att-filecard-info {
		display: flex;
		flex-direction: column;
		gap: 3px;
		min-width: 0;
	}
	.att-filecard-name {
		font-size: 13px;
		font-weight: 500;
		color: var(--text-primary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.att-filecard-sub {
		display: flex;
		align-items: center;
		gap: 6px;
	}
	.att-ext-badge {
		font-family: var(--font-mono, monospace);
		font-size: 10px;
		font-weight: 700;
		letter-spacing: 0.05em;
		color: var(--text-tertiary);
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		padding: 0 5px;
		text-transform: uppercase;
		line-height: 1.5;
	}

	/* ── file thumbnail card (non-previewable file + a real preview) ───── */
	.att-thumbwrap {
		display: inline-flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 3px;
		max-width: 240px;
	}
	.att-thumbfile {
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 4px;
		border-radius: 8px;
		border: 1px solid var(--border-subtle);
		background: var(--bg-elevated);
		text-decoration: none;
		overflow: hidden;
		transition: border-color 0.15s;
	}
	.att-thumbfile:hover {
		border-color: var(--accent);
	}
	.att-thumbfile-icon {
		font-size: 28px;
		line-height: 1;
		opacity: 0.9;
	}
	.att-thumbfile-ext {
		font-family: var(--font-mono, monospace);
		font-size: 10px;
		font-weight: 700;
		letter-spacing: 0.06em;
		color: var(--text-tertiary);
		text-transform: uppercase;
	}
	.att-thumbfile-name {
		font-size: 12px;
		color: var(--text-primary);
		max-width: 200px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.att-thumbfile-size {
		font-size: 10.5px;
		color: var(--text-tertiary);
	}

	.att-size {
		color: var(--text-tertiary);
		font-size: 11px;
	}

	/* ── rich message previews ─────────────────────────────────────────── */
	.att-video {
		position: relative; /* anchors the quick-reply overlay */
	}
	.att-video video {
		display: block;
		max-width: 320px;
		max-height: 240px;
		border-radius: 8px;
		border: 1px solid var(--border-subtle);
		background: var(--bg-deepest);
	}

	.att-file-meta {
		display: flex;
		gap: 6px;
		align-items: center;
		font-size: 11px;
		color: var(--text-secondary);
		margin-top: 3px;
	}

	.att-file-meta .att-name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.att-audio {
		position: relative; /* anchors the quick-reply overlay */
		display: flex;
		align-items: center;
		gap: 8px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 6px 10px;
	}

	.att-audio audio {
		height: 30px;
		max-width: 240px;
	}

	.att-audio .att-name {
		font-size: 12px;
		color: var(--text-secondary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	/* Voice notes (2026-11): the player owns the whole row — ONE row, pill
	   hugging it, filename demoted to the tooltip. */
	.att-audio.voice {
		min-width: 216px;
		max-width: 100%;
		padding: 4px 10px;
	}

	.att-audio.voice :global(.voice-player) {
		flex: 1 1 auto;
	}

	.att-pdf {
		width: 100%;
	}

	.att-pdf .att-file {
		width: fit-content;
		position: relative; /* anchors the quick-reply overlay */
	}

	/* inline emoji icon of the audio/pdf rows */
	.att-icon {
		font-size: 20px;
		line-height: 1;
	}

	.att-pdf-toggle {
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		color: var(--text-secondary);
		font-size: 11px;
		padding: 2px 8px;
		cursor: pointer;
	}

	.att-pdf-toggle:hover {
		border-color: var(--accent);
		color: var(--accent);
	}

	.att-pdf-open {
		font-size: 11px;
		color: var(--text-tertiary);
		text-decoration: none;
	}

	.att-pdf-open:hover {
		color: var(--accent);
	}
	@media (max-width: 767px) {
		.att-image, .att-image :global(.ai-root), .att-404 { max-width: 100%; }
		.att-image :global(.ai-root) { height: auto !important; }
		.att-image img, .att-image :global(.ai-media) { max-width: 100%; height: auto !important; }
		.att-image img.img-pending { aspect-ratio: 10 / 7; }
		.att-image :global(.ai-placeholder) { max-width: 100%; height: 100% !important; }
		.att-audio.voice {
			width: min(100%, 320px);
			min-width: 0;
			box-sizing: border-box;
			container: voice-player / inline-size;
		}
		.att-video, .shy-video { max-width: 100%; min-width: 0; }
		.att-video video { max-width: 100%; height: auto; }
		.att-file-meta { flex-wrap: wrap; }
		.att-file-meta .att-name { flex: 1 1 100%; min-width: 0; white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.att-filecard { max-width: 100%; min-width: 0; box-sizing: border-box; }
		.att-filecard-name, .att-thumbfile-name {
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}
		.att-audio:not(.voice), .att-pdf .att-file {
			width: 100%;
			max-width: 100%;
			min-width: 0;
			box-sizing: border-box;
			flex-wrap: wrap;
		}
		.att-audio:not(.voice) audio { flex: 1 1 160px; min-width: 0; max-width: 100%; }
		.att-audio:not(.voice) .att-name, .att-pdf .att-name {
			flex: 1 1 100%;
			min-width: 0;
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}
		.att-pdf .att-name { flex-basis: calc(100% - 30px); }
	}
</style>
