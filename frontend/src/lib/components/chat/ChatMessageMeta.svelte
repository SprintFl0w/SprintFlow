<!--
	ChatMessageMeta — the sender line of a message row: avatar-adjacent
	metadata (bot demotion, role badges on their own line, @-mention chip,
	time, edited badge) + the BACKLINK chip row: every loaded reply that
	>>refs this message shows its ref id here (4chan-style cross refs) —
	click jumps to the reply, hover previews it (delegated in the owning
	surface's container via ref-hover.ts).

	The #shortid does NOT live here anymore (2026-10-31): the hover action
 strip parks on the meta corner and made "click #id to reply" impossible
	— it now rides NEXT TO THE MESSAGE BODY via the dedicated `id` variant,
	leaving the timestamp the only meta there (not clickable, nothing lost).
-->
<script lang="ts">
	import type { Message } from "$lib/types";
	import RoleBadges from "$lib/components/RoleBadges.svelte";
	import { isBotMessage, senderIsSuperuser, mentionsMe, isOwnMessage, formatMessageTime } from "./chat-message-pipeline";
	import { BACKLINKS_CAP, shortIdOf, type ShortIdMaps } from "$lib/utils/chat-refs";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import { senderNameStyle } from "./name-colors.svelte";

	interface Props {
		message: Message;
		currentUserId: string;
		/** Stream owner — powers the OWNER role badge. */
		streamOwnerId: string | null;
		maps: ShortIdMaps;
		/**
		 * full    (default) name, roles, @you, >>refs (separate-lines ONLY
		 *         — the caller passes them there, before the timestamp),
		 *         time, backlinks, edited
		 * header  INLINE-MODE run start: name/roles only — time and refs
		 *         ride the body row instead
		 * inline  INLINE-MODE trailing corner at the end of a message
		 *         body: @you, (edited), >>refs, TIMESTAMP always
		 *         right-most — no name/roles/#id/backlinks
		 * id      the #shortid reply button next to the body; >>refs AND
		 *         backlinks ride here at EVERY level (2026-11-02 user
		 *         report: one home per >> chip, never the header/corner)
		 */
		variant?: "full" | "header" | "inline" | "id" | "banner";
		/** Full ids of the loaded replies that >>ref this message. */
		backlinks?: string[] | null;
		/** Leading `>>shortid` lines split off the body by the caller —
		 * MULTIPLE REPLIES render as several inline chips (2026-10-28). */
		replyRefs?: string[];
		/** Clicking the row's own #shortid starts a REPLY to it (2026-10-28
		 * — the self-hover popup was removed as noise). */
		onreply?: () => void;
		/** Clicking the sender NAME opens the user profile card (2026-12
		 * user profile cards). Absent = plain text name (bot rows etc.).
		 * Receives the click event so the card can anchor to the name. */
		onprofile?: (e: MouseEvent) => void;
	}

	let { message, currentUserId, streamOwnerId, maps, variant = "full", backlinks = null, replyRefs = [], onreply, onprofile }: Props = $props();

	/** Resolve the ref through byShort so ref-click/hover just work. */
	const replyRefFull = (short: string) => maps.byShort.get(short) ?? null;

	// ── Self vs Other (2026-12 user ask) ── name colors follow the
	// Settings → Appearance → Name colors preference (multi / duotone /
	// single) via senderNameStyle — ONE helper for every surface. Bots
	// stay demoted/muted. One look across all meta variants, both surfaces.
	const own = $derived(isOwnMessage(message, currentUserId));
	const senderHueStyle = $derived(
		senderNameStyle(message.sender_id, own, isBotMessage(message)),
	);

	const chips = $derived.by(() => {
		const all = backlinks ?? [];
		if (all.length === 0) return null;
		return {
			ids: all.slice(0, BACKLINKS_CAP),
			extra: Math.max(0, all.length - BACKLINKS_CAP),
		};
	});
</script>

<div class="message-meta meta-{variant}">
	{#if variant === "banner"}
		<!-- LEAN reply banner at the START of the text body (2026-11-02
		     user spec, inline mode): the >>replyid used to sit in the
		     trailing corner — exactly where the hover action strip parks —
		     so it could not be clicked or hovered. -->
		{#each replyRefs as ref (ref)}
			<button
				type="button"
				class="msg-backlink reply-ref"
				data-target-id={replyRefFull(ref)}
				title={replyRefFull(ref) ? `Jump to reply #${shortIdOf(maps, replyRefFull(ref) as string)}` : `Reply to ${ref}`}
			>&gt;&gt;{ref}</button>
		{/each}
		{#if chips}
			<span class="msg-backlinks">
				{#each chips.ids as rid (rid)}
					<button
						type="button"
						class="msg-backlink"
						data-target-id={rid}
						title="Jump to reply #{shortIdOf(maps, rid)}"
					>&gt;&gt;{shortIdOf(maps, rid)}</button>
				{/each}
				{#if chips.extra > 0}
					<span class="msg-backlink-extra" title="{chips.extra} more replies">+{chips.extra}</span>
				{/if}
			</span>
		{/if}
	{:else if variant === "id"}
		<!-- The reply affordance, riding next to the body — clear of the
		     hover action strip that parks on the meta corner. The >>refs
		     ride here ONLY in the merged level (the caller passes them
		     per level: off → header before the timestamp, inline → the
		     trailing corner cluster). -->
		{#each replyRefs as ref (ref)}
			<button
				type="button"
				class="msg-backlink reply-ref"
				data-target-id={replyRefFull(ref)}
				title={replyRefFull(ref) ? `Jump to reply #${shortIdOf(maps, replyRefFull(ref) as string)}` : `Reply to ${ref}`}
			>&gt;&gt;{ref}</button>
		{/each}
		<!-- data-self-id: the hover popup previews THIS message (ref-hover.ts) -->
		{#if chips}
			<!-- Backlinks ride the BODY ROW too (2026-11-02 user report: a
			     >>backlink in the header while >>refs sat beside the id read
			     as the SAME chip living in two different places). -->
			<span class="msg-backlinks">
				{#each chips.ids as rid (rid)}
					<button
						type="button"
						class="msg-backlink"
						data-target-id={rid}
						title="Jump to reply #{shortIdOf(maps, rid)}"
					>&gt;&gt;{shortIdOf(maps, rid)}</button>
				{/each}
				{#if chips.extra > 0}
					<span class="msg-backlink-extra" title="{chips.extra} more replies">+{chips.extra}</span>
				{/if}
			</span>
		{/if}
		<button
			type="button"
			class="msg-short-id"
			title="Reply to #{shortIdOf(maps, message.id)}"
			data-self-id={message.id}
			onclick={() => onreply?.()}
		>#{shortIdOf(maps, message.id)}</button>
	{:else if variant === "inline"}
		<!-- INLINE trailing corner (2026-10-31 user spec): backlinks,
		     (edited), @you and the >>replyRefs first — the TIMESTAMP is
		     always the right-most element. -->
		{#if mentionsMe(message, currentUserId)}
			<span class="mention-you" title="This message mentioned you">@ you</span>
		{/if}
		{#if message.is_edited}
			<span class="edited-badge">(edited)</span>
		{/if}
		{#each replyRefs as ref (ref)}
			<button
				type="button"
				class="msg-backlink reply-ref"
				data-target-id={replyRefFull(ref)}
				title={replyRefFull(ref) ? `Jump to reply #${shortIdOf(maps, replyRefFull(ref) as string)}` : `Reply to ${ref}`}
			>&gt;&gt;{ref}</button>
		{/each}
		<!-- Hover = full ISO datetime of the message (date-chip contract) -->
		<span class="message-time" title={isoChipTitle(message.created_at)}>{formatMessageTime(message.created_at)}</span>
	{:else if variant === "header"}
		<!-- INLINE-MODE run start: the NAME (and roles) ONLY. Time, >>refs,
		     backlinks and (edited) ride the trailing corner cluster — a
		     header that repeated them read as stray duplicate meta on
		     Sprinty/bot rows (2026-11-01 user report). -->
		{#if isBotMessage(message)}
			<span class="message-sender bot-name">{message.sender?.name || 'Sprinty'}</span>
			<span class="bot-badge" title="Automated system message">BOT</span>
		{:else if onprofile}
			<button type="button" class="message-sender sender-link" class:own-sender={own} style={senderHueStyle} onclick={onprofile}
				title="View profile">{message.sender?.name || 'User'}</button>
			<RoleBadges
				userId={message.sender_id}
				isSuperuser={senderIsSuperuser(message)}
				{streamOwnerId}
			/>
		{:else}
			<span class="message-sender" class:own-sender={own} style={senderHueStyle}>{message.sender?.name || 'User'}</span>
			<RoleBadges
				userId={message.sender_id}
				isSuperuser={senderIsSuperuser(message)}
				{streamOwnerId}
			/>
		{/if}
	{:else}
		<!-- FULL (separate-lines + merged levels): name/roles, @you, then
		     — in separate-lines ONLY (the caller passes refs there) — the
		     >>refs BEFORE the timestamp; time, backlinks, edited. -->
		{#if isBotMessage(message)}
			<span class="message-sender bot-name">{message.sender?.name || 'Sprinty'}</span>
			<span class="bot-badge" title="Automated system message">BOT</span>
		{:else if onprofile}
			<button type="button" class="message-sender sender-link" class:own-sender={own} style={senderHueStyle} onclick={onprofile}
				title="View profile">{message.sender?.name || 'User'}</button>
			<!-- Role badges AFTER the name (user request 2026-10-28), inline on
			     the same row. Renders nothing without roles. -->
			<RoleBadges
				userId={message.sender_id}
				isSuperuser={senderIsSuperuser(message)}
				{streamOwnerId}
			/>
		{/if}
		{#if mentionsMe(message, currentUserId)}
			<span class="mention-you" title="This message mentioned you">@ you</span>
		{/if}
		{#each replyRefs as ref (ref)}
			<button
				type="button"
				class="msg-backlink reply-ref"
				data-target-id={replyRefFull(ref)}
				title={replyRefFull(ref) ? `Jump to reply #${shortIdOf(maps, replyRefFull(ref) as string)}` : `Reply to ${ref}`}
			>&gt;&gt;{ref}</button>
		{/each}
		<span class="message-time" title={isoChipTitle(message.created_at)}>{formatMessageTime(message.created_at)}</span>
		{#if message.is_edited}
			<span class="edited-badge">(edited)</span>
		{/if}
	{/if}
</div>

<style>
	.message-meta {
		display: flex;
		align-items: baseline;
		gap: 8px;
		row-gap: 1px;
		flex-wrap: wrap;
		margin-bottom: 4px;
	}

	/* FLAT lead cluster (Separate lines, 2026-12 user spec — Discord style):
	   the cluster FLOATS inside the row (the parent flat-row owns the
	   float) — it must keep one line, so no wrap; no bottom margin. */
	/* Role badges take a full-width line ABOVE the sender name; when the
	   sender has no roles the span doesn't render and the meta stays a
	   single line. */
	.bot-name {
		color: var(--text-secondary) !important;
	}

	/* MY OWN name (2026-12 user ask): accent — instantly distinguishes my
	   lines from everyone else's, whose names carry their deterministic
	   per-id hue (inline style on the element). */
	.message-sender.own-sender {
		color: var(--accent);
	}

	.bot-badge {
		font-size: 9px;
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

	.mention-you {
		font-size: 9px;
		font-weight: 700;
		letter-spacing: 0.05em;
		/* mention token, NOT --accent — same reason as .mention-badge-user */
		color: var(--mention-user, #c084fc);
		background: color-mix(in srgb, var(--mention-user, #c084fc) 14%, transparent);
		border: 1px solid color-mix(in srgb, var(--mention-user, #c084fc) 55%, transparent);
		border-radius: 4px;
		padding: 0.5px 5px;
		line-height: 1.5;
		white-space: nowrap;
	}

	/* short id in the meta row — clicking it REPLIES to the message
	 * (2026-10-28); the self-hover popup is gone */
	.msg-short-id {
		font-family: var(--font-mono, monospace);
		font-size: 9.5px;
		color: var(--text-tertiary);
		opacity: 0.75;
		cursor: pointer;
		padding: 0;
		border: none;
		background: none;
		font-weight: inherit;
	}

	.msg-short-id:hover {
		opacity: 1;
		color: var(--accent);
		text-decoration: underline;
	}

	/* backlink chip row (cross refs to the replies of this message) */
	.msg-backlinks {
		display: inline-flex;
		align-items: baseline;
		gap: 6px;
		flex-wrap: wrap;
	}
	.msg-backlink {
		background: none;
		border: none;
		padding: 0;
		font: inherit;
		font-family: var(--font-mono, monospace);
		font-size: 9.5px;
		font-weight: 600;
		color: var(--accent);
		opacity: 0.8;
		text-decoration: none;
		cursor: pointer;
	}
	.msg-backlink:hover {
		opacity: 1;
		text-decoration: underline;
	}
	.msg-backlink-extra {
		font-size: 9px;
		color: var(--text-tertiary);
	}

	.message-sender {
		font-weight: 600;
		font-size: 13px;
		color: var(--text-primary);
	}

	/* Name-as-button variant (user profile cards): identical look, plus a
	   hover underline affordance that the plain span never had. */
	button.message-sender.sender-link {
		background: none;
		border: none;
		padding: 0;
		font: inherit;
		font-size: 13px;
		font-weight: 600;
		text-align: left;
		cursor: pointer;
		overflow-wrap: anywhere;
	}
	button.message-sender.sender-link:hover {
		text-decoration: underline;
	}

	.message-time {
		font-size: 11px;
		font-weight: 400;
		color: var(--text-tertiary);
	}

	.edited-badge {
		font-size: 9.5px;
		color: var(--text-tertiary);
		font-style: italic;
	}

	/* ── MOBILE (≤767px) — compact meta and distinct touch targets. ── */
	@media (max-width: 767px) {
		.message-meta { gap: 6px; margin-bottom: 2px; }
		.message-sender { font-size: 14px; min-width: 0; max-width: 100%; overflow-wrap: anywhere; }
		.message-time { font-size: 10.5px; }
		.msg-short-id { font-size: 10px; }
		.msg-backlink {
			font-size: 10px;
			padding: 0 4px;
			min-height: var(--tap-min, 40px);
		}
		.msg-backlink-extra { font-size: 9.5px; }
		.edited-badge { font-size: 10px; }
	}
</style>
