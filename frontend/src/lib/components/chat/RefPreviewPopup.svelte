<!--
	RefPreviewPopup — the hover overview card for ref ids (4chan-style).

	Floating, fixed-position, pointer-events:none preview of the message a
	hovered ref id points at: sender + time + #shortid header, the body
	(rendered through the same memoized pipeline as message rows), and a
	compact attachment strip. Shared by the topic ChatBox and the Stream
	Lobby feed; positioning/fetching logic lives in ./ref-hover.ts.
-->
<script lang="ts">
	import { attachmentImage, authenticateMarkdownImages } from "$lib/utils/attachment-image";
	import type { Message } from "$lib/types";
	import { renderMessageHtml, type ShortIdMaps } from "$lib/utils/chat-refs";
	import { attachmentIcon } from "$lib/utils/chat-format";
	import { formatMessageTime, isBotMessage } from "./chat-message-pipeline";
	import type { RefPreviewData } from "./ref-hover";

	interface Props {
		data: RefPreviewData | null;
		/** Maps of the OWNING surface — popup refs resolve within them. */
		maps: ShortIdMaps;
	}

	let { data, maps }: Props = $props();

	let bodyEl = $state<HTMLElement | null>(null);
	const MAX_BODY_CHARS = 1200;
	const MAX_ATTACHMENTS = 5;

	const msg = $derived(data?.message ?? null);

	/** Sliced content keeps pathological bodies out of the memoized render. */
	const bodyHtml = $derived.by(() => {
		if (!msg) return "";
		const content = (msg.content || "").slice(0, MAX_BODY_CHARS);
		return renderMessageHtml(content, maps);
	});

	$effect(() => {
		void bodyHtml;
		return authenticateMarkdownImages(bodyEl);
	});

	const shownAttachments = $derived((msg?.attachments ?? []).slice(0, MAX_ATTACHMENTS));
	const extraAttachments = $derived(
		Math.max(0, (msg?.attachments?.length ?? 0) - shownAttachments.length),
	);
</script>

{#if data}
	<div
		class="ref-pop"
		class:below={data.below}
		style="left:{data.x}px; top:{data.y}px;"
		data-testid="ref-preview"
	>
		<div class="ref-pop-head">
			<span class="ref-pop-sender">{msg?.sender?.name || (msg ? "Unknown" : "…")}</span>
			{#if msg && isBotMessage(msg)}
				<span class="ref-pop-badge">BOT</span>
			{/if}
			<span class="ref-pop-time">{msg ? formatMessageTime(msg.created_at) : ""}</span>
			<span class="ref-pop-id">#{data.short}</span>
		</div>
		{#if msg}
			{#if msg.content?.trim()}
				<div class="ref-pop-body" bind:this={bodyEl}>{@html bodyHtml}</div>
			{/if}
			{#if shownAttachments.length > 0}
				<div class="ref-pop-atts">
					{#each shownAttachments as att (att.id)}
						{#if att.preview_kind === "image"}
							<img class="ref-pop-thumb" use:attachmentImage={att.raw_url} alt={att.filename} loading="lazy" />
						{:else}
							<span class="ref-pop-att" title={att.filename}>
								<span>{attachmentIcon(att.preview_kind)}</span>
								<span class="ref-pop-att-name">{att.filename}</span>
							</span>
						{/if}
					{/each}
					{#if extraAttachments > 0}
						<span class="ref-pop-att-more">+{extraAttachments}</span>
					{/if}
				</div>
			{/if}
		{:else}
			<div class="ref-pop-loading">loading message…</div>
		{/if}
	</div>
{/if}

<style>
	.ref-pop {
		position: fixed;
		z-index: 560; /* above rows/action strips (2) and the call dock (450) — below top-layer <dialog>s */
		width: min(360px, calc(100vw - 16px));
		/* OPAQUE popup rule (2026-10): --bg-elevated is translucent on frost/
		   glass themes, so the hovered page bled through. Same recipe as every
		   other popover — --popover-tint here, plus a frost-base override that
		   paints the opaque pane (alpha-1 base layer in every theme). */
		background: var(--popover-tint, var(--bg-elevated));
		border: 1px solid var(--border-focus, var(--border-default));
		border-radius: 8px;
		box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
		padding: 7px 9px 8px;
		pointer-events: none; /* pure preview — the ref below keeps the click */
		font-size: 11px;
	}
	/* hang BELOW the anchor when short on headroom, else grow UP from it */
	.ref-pop:not(.below) {
		transform: translateY(-100%);
	}

	.ref-pop-head {
		display: flex;
		align-items: baseline;
		gap: 7px;
		margin-bottom: 3px;
		flex-wrap: wrap;
	}
	.ref-pop-sender {
		font-weight: 600;
		font-size: 11.5px;
		color: var(--text-primary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		max-width: 200px;
	}
	.ref-pop-badge {
		font-size: 8px;
		font-weight: 600;
		letter-spacing: 0.06em;
		color: var(--text-tertiary);
		border: 1px solid var(--border-default);
		border-radius: 4px;
		padding: 0.5px 4px;
	}
	.ref-pop-time {
		font-size: 10px;
		color: var(--text-tertiary);
	}
	.ref-pop-id {
		margin-left: auto;
		font-family: var(--font-mono, monospace);
		font-size: 9.5px;
		color: var(--text-tertiary);
	}

	.ref-pop-body {
		color: var(--text-secondary);
		font-size: 11px;
		line-height: 1.45;
		max-height: 150px;
		overflow: hidden;
		mask-image: linear-gradient(to bottom, #000 82%, transparent 100%);
		word-wrap: break-word;
	}
	.ref-pop-body :global(p) {
		margin: 2px 0;
	}
	.ref-pop-body :global(blockquote) {
		margin: 2px 0;
		padding-left: 7px;
		border-left: 2px solid var(--border-subtle);
		color: var(--text-tertiary);
	}
	.ref-pop-body :global(pre) {
		margin: 2px 0;
		max-height: 90px;
		overflow: hidden;
	}
	.ref-pop-body :global(img) {
		max-width: 160px;
		max-height: 90px;
		border-radius: 4px;
	}

	.ref-pop-atts {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 4px;
		margin-top: 5px;
	}
	.ref-pop-thumb {
		width: 40px;
		height: 40px;
		object-fit: cover;
		border-radius: 5px;
		border: 1px solid var(--border-subtle);
	}
	.ref-pop-att {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 9.5px;
		color: var(--text-secondary);
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 5px;
		padding: 2px 6px;
		max-width: 150px;
	}
	.ref-pop-att-name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.ref-pop-att-more {
		font-size: 9px;
		color: var(--text-tertiary);
	}

	.ref-pop-loading {
		color: var(--text-tertiary);
		font-size: 10px;
		padding: 2px 0;
	}
</style>
