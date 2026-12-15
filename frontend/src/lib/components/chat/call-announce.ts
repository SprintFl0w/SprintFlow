/**
 * Call-announcement collapsing (T1, 2026-10).
 *
 * Meeting starts post a bot message with `meta.kind === "call_started"`
 * (backend: calls/services/_join.py). Back-to-back announcements for the
 * same room — retries, topic rejoins, agent echoes — rendered one row
 * each turn a feed into noise, so consecutive runs collapse into a single
 * compact group row. Non-adjacent announcements stay separate: a NEW
 * meeting between other chat must stay visible.
 *
 * Generic over the row shape: both the topic view (Message) and the
 * lobby feed (StreamActivityItem) carry id/created_at/content/meta.
 */

export interface CallAnnounceGroup<T> {
	kind: "call-announce";
	/** First message id of the run — the stable each-key. */
	id: string;
	count: number;
	/** Latest announcement in the run (newest join link + time). */
	last: T;
}

export type CallAnnounceDisplay<T> = T | CallAnnounceGroup<T>;

interface AnnounceLike {
	id: string;
	created_at: string;
	content?: string | null;
	meta?: { kind?: string; room?: string } | null;
}

export function isCallAnnounce(item: AnnounceLike): boolean {
	return item.meta?.kind === "call_started";
}

export function isCallAnnounceGroup<T>(
	item: CallAnnounceDisplay<T>,
): item is CallAnnounceGroup<T> {
	return (
		typeof item === "object" &&
		item !== null &&
		(item as { kind?: string }).kind === "call-announce"
	);
}

/** The `[🎧 Join the meeting](href)` target of an announcement row. */
export function joinHrefOf(item: { content?: string | null }): string | null {
	return /\[[^\]]*\]\(([^)\s]+)\)/.exec(item.content ?? "")?.[1] ?? null;
}

/** The bolded room label from "📞 **Meeting call started** by X in **Y**". */
export function roomLabelOf(item: { content?: string | null }): string | null {
	return /in \*\*(.+?)\*\*/.exec(item.content ?? "")?.[1] ?? null;
}

/**
 * Collapse runs of ≥2 consecutive call_started announcements (same room)
 * into one CallAnnounceGroup. Singles pass through untouched, so lists
 * without announcements are byte-identical to the input order.
 */
export function collapseCallAnnounces<T extends AnnounceLike>(
	items: T[],
): Array<CallAnnounceDisplay<T>> {
	const out: Array<CallAnnounceDisplay<T>> = [];
	let run: T[] = [];
	let runRoom: string | undefined;

	const flush = () => {
		if (run.length === 0) return;
		if (run.length === 1) {
			out.push(run[0]);
		} else {
			out.push({ kind: "call-announce", id: run[0].id, count: run.length, last: run[run.length - 1] });
		}
		run = [];
	};

	for (const item of items) {
		if (isCallAnnounce(item)) {
			const room = item.meta?.room;
			if (run.length > 0 && room !== runRoom) flush();
			runRoom = room;
			run.push(item);
		} else {
			flush();
			out.push(item);
		}
	}
	flush();
	return out;
}
