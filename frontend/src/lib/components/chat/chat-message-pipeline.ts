/**
 * Message rendering pipeline glue for the chat — pure helpers with no
 * Svelte imports: sender classification, mention/self detection and the
 * divider/time formatting used by the message list.
 */
import type { Message } from "$lib/types";
import { BACKLINKS_CAP, escChipText, shortIdOf, type ShortIdMaps } from "$lib/utils/chat-refs";
import { senderNameStyle } from "./name-colors.svelte";
import { isoChipTitle } from "$lib/utils/date-chip";

/** True when a message was authored by a bot (Sprinty) rather than a human. */
export function isBotMessage(message: Message): boolean {
	return message.sender_type === "bot" || message.sender_type === "system" || message.sender?.is_bot === true;
}

/** Sender role flags from the wire (any casing the serializers use). */
export function senderIsSuperuser(m: Message): boolean {
	return !!(m.sender?.is_superuser || m.sender?.isSuperuser);
}

export function isOwnMessage(m: Message, currentUserId: string): boolean {
	return !!currentUserId && m.sender_id === currentUserId && !isBotMessage(m);
}

// ── SEPARATE-LINES single-line row (2026-12 user ask) ────────────────────
// The meta cluster is INJECTED INTO THE TEXT FLOW (like inline mode's
// #shortid): `#id time name` lead the FIRST text line and wraps return
// to the left edge naturally — no float, no column, nothing to break.
// The body renders this via leadingChipsHtml; the id/name click ride
// ChatMessageBody's delegation (.msg-short-id-inline / .flat-sender).
export interface FlatMetaInput {
	id: string;
	/** sender_id (Message) / actor.id (lobby item) — keys the hue. */
	senderId: string | null | undefined;
	/** sender.name / actor.name. */
	senderName: string | null | undefined;
	createdAt: string | null | undefined;
	isEdited?: boolean;
	isBot?: boolean;
	isOwn?: boolean;
	maps: ShortIdMaps;
	refs: string[];
	backlinkIds?: string[] | null;
}

export function buildFlatLeadingMeta(input: FlatMetaInput): string {
	const own = !!input.isOwn;
	const bot = !!input.isBot;
	const parts: string[] = [];
	// the reply affordance leads the row (click → reply, via delegation)
	parts.push(
		`<span class="msg-short-id msg-short-id-inline" data-self-id="${input.id}" title="Reply to #${shortIdOf(input.maps, input.id)}">#${shortIdOf(input.maps, input.id)}</span>`,
	);
	// timestamp — hover = full ISO (date-chip contract)
	parts.push(
		`<span class="flat-time" title="${isoChipTitle(input.createdAt)}">${formatMessageTime(input.createdAt ?? "")}</span>`,
	);
	// sender name — colors follow the Settings → Appearance → Name colors
	// preference (multi / duotone / single) via senderNameStyle — bots
	// muted (+ BOT badge). Name click → profile card (humans only).
	if (bot) {
		parts.push(
			`<span class="flat-name flat-bot">${escChipText(input.senderName || "Sprinty")}</span><span class="flat-bot-badge" title="Automated system message">BOT</span>`,
		);
	} else {
		const style = senderNameStyle(input.senderId, own, false);
		const styleAttr = style ? ` style="${style}"` : "";
		parts.push(
			`<span class="flat-name flat-sender${own ? " own" : ""}"${styleAttr} title="View profile">${escChipText(input.senderName || "User")}</span>`,
		);
	}
	// >>reply refs + backlinks ride the row beside the id (2026-10-31)
	for (const ref of input.refs) {
		const full = input.maps.byShort.get(ref) ?? "";
		parts.push(
			`<span class="msg-backlink reply-ref" data-target-id="${full}" title="Jump to reply #${shortIdOf(input.maps, full) || ref}">&gt;&gt;${escChipText(ref)}</span>`,
		);
	}
	const bl = input.backlinkIds ?? [];
	if (bl.length > 0) {
		parts.push('<span class="msg-backlinks">');
		for (const rid of bl.slice(0, BACKLINKS_CAP)) {
			parts.push(`<span class="msg-backlink" data-target-id="${rid}" title="Jump to reply #${shortIdOf(input.maps, rid)}">&gt;&gt;${shortIdOf(input.maps, rid)}</span>`);
		}
		const extra = bl.length - BACKLINKS_CAP;
		if (extra > 0) parts.push(`<span class="msg-backlink-extra" title="${extra} more replies">+${extra}</span>`);
		parts.push("</span>");
	}
	if (input.isEdited) parts.push('<span class="flat-edited">(edited)</span>');
	return parts.join(" ");
}

/** True when the message mentions the CURRENT user — the composer writes
 * mentions as [Name](user:<uuid>) raw markdown, so a self-mention is
 * detectable from content alone (Message carries no mentions field).
 * These rows get the accent treatment: the ONE thing in chat that should
 * demand attention (bots and routine messages are demoted instead). */
export function mentionsMe(m: Message, currentUserId: string): boolean {
	return (
		!!currentUserId &&
		m.sender_id !== currentUserId &&
		(m.content ?? "").includes(`(user:${currentUserId})`)
	);
}

/** Oldest-first ordering — the wire returns newest-first pages. */
export function sortMessages(list: Message[]): Message[] {
	return [...list].sort(
		(a, b) =>
			new Date(a.created_at).getTime() - new Date(b.created_at).getTime(),
	);
}

export function formatMessageTime(dateString: string): string {
	const date = new Date(dateString);
	return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function startOfDay(date: Date): Date {
	return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

function sameCalendarDay(a: Date, b: Date): boolean {
	return (
		a.getFullYear() === b.getFullYear() &&
		a.getMonth() === b.getMonth() &&
		a.getDate() === b.getDate()
	);
}

/** True when two stamps fall on the same CALENDAR day (either may be
 *  missing/unparseable — that is never "the same day"). The date divider
 *  must key off this, never off label equality or the is_first_message
 *  flag: the flag marks a task description, and trusting it for layout
 *  spams a date pill above EVERY row when the stored flags are dirty
 *  (the "date divider on every DM message" bug). */
export function isSameCalendarDay(a?: string | null, b?: string | null): boolean {
	if (!a || !b) return false;
	const da = new Date(a);
	const db = new Date(b);
	if (Number.isNaN(da.getTime()) || Number.isNaN(db.getTime())) return false;
	return sameCalendarDay(da, db);
}

export function formatMessageDate(dateString: string): string {
	const date = new Date(dateString);
	// Unparseable stamp → no pill (an "Invalid Date" pill is worse than none).
	if (Number.isNaN(date.getTime())) return "";

	const now = new Date();
	// Same CALENDAR day as now → no divider. The old 24h-bucket floor
	// (`diffDays = floor((now - date) / 86400s)`) showed no label for a
	// yesterday-evening message read this morning, and fell through to the
	// weekday branch for FUTURE stamps (negative diff), pill-ing every row
	// of a clock-skewed thread.
	if (sameCalendarDay(date, now)) return "";
	if (sameCalendarDay(date, new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1))) {
		return "Yesterday";
	}

	const daySpan = Math.round(
		(startOfDay(now).getTime() - startOfDay(date).getTime()) / 86_400_000,
	);
	// Weekday label only for the past week (2–6 days back); anything else —
	// older history OR a future stamp (clock skew) — gets the explicit date.
	if (daySpan >= 2 && daySpan <= 6) {
		return date.toLocaleDateString([], { weekday: "long" });
	}
	return date.toLocaleDateString([], {
		month: "short",
		day: "numeric",
		year: "numeric",
	});
}
