/**
 * Sprinty DM session-divider math — pure module, no Svelte imports.
 *
 * A Sprinty DM renders one divider per conversation segment. Sessions are
 * the backend's grouping unit (a session = a continuous exchange; a >30-min
 * idle gap or "New session" starts one), and since resume support a session
 * can also be RE-OPENED — the conversation timeline is a sequence of
 * EVENTS: every session start AND every resume opens a segment that runs
 * until the next event. Messages belong to the segment open at their time,
 * which is exactly how the backend attributes the agent's history. See
 * backend bots/agent/sessions.py (``session_segments``).
 */
import type { Message } from "$lib/types";
import type { SprintySession } from "$lib/services/api";

/** Sessions oldest→newest (the API returns newest-first). */
export function orderSessions(sessions: SprintySession[]): SprintySession[] {
	return [...sessions]
		.filter((s) => s.created_at)
		.sort(
			(a, b) =>
				new Date(a.created_at ?? 0).getTime() - new Date(b.created_at ?? 0).getTime(),
		);
}

/** One conversation-timeline event: a session opening or being resumed. */
export interface SessionEvent {
	session: SprintySession;
	kind: "start" | "resume";
	at: number; // epoch ms
}

/** Start + resume events, chronological (the segment boundary timeline). */
export function sessionEvents(sessions: SprintySession[]): SessionEvent[] {
	const events: SessionEvent[] = [];
	for (const session of sessions) {
		if (session.created_at) {
			events.push({ session, kind: "start", at: new Date(session.created_at).getTime() });
		}
		if (session.resumed_at) {
			events.push({ session, kind: "resume", at: new Date(session.resumed_at).getTime() });
		}
	}
	return events.sort((a, b) => a.at - b.at);
}

/** What a session divider renders. */
export interface SessionDividerInfo {
	title: string;
	when: string;
	/** Full ISO datetime of the segment boundary (date-chip hover contract). */
	raw: string;
	/** start = a session opening · resume = an older session re-opened here. */
	kind: "start" | "resume";
	/** The owning session — the resume action's target. */
	sessionId: string;
	/** False for the currently-active session (nothing to resume into). */
	resumable: boolean;
}

function dividerInfo(event: SessionEvent): SessionDividerInfo {
	const title = event.session.title?.trim() || "New session";
	return {
		// a resume divider reads as re-opening that conversation
		title: event.kind === "resume" ? `Resumed — ${title}` : title,
		when: new Date(event.at).toLocaleString(),
		raw: new Date(event.at).toISOString(),
		kind: event.kind,
		sessionId: event.session.id,
		resumable: event.session.is_current !== true,
	};
}

/**
 * message id → divider info for the message that OPENS a segment.
 * Sweep messages oldest→newest with an event cursor: a message belongs to
 * the LATEST event opened at-or-before it (a start or a resume), and the
 * divider renders ONLY on that segment's first message. Resume events
 * re-anchor their session — messages after the resume point render under
 * the resumed session's block, exactly like the backend's history windows.
 */
export function sessionStartsMap(
	orderedSessions: SprintySession[],
	messages: Message[],
): Map<string, SessionDividerInfo> {
	const map = new Map<string, SessionDividerInfo>();
	const events = sessionEvents(orderedSessions);
	if (events.length === 0 || messages.length === 0) return map;
	let cursor = -1; // index of the event currently open at the sweep head
	const claimed = new Set<number>();
	for (const message of messages) {
		const at = new Date(message.created_at).getTime();
		while (
			cursor + 1 < events.length &&
			events[cursor + 1].at - 2000 <= at // 2s slack
		) {
			cursor++;
		}
		if (cursor < 0 || claimed.has(cursor)) continue;
		claimed.add(cursor);
		map.set(message.id, dividerInfo(events[cursor]));
	}
	return map;
}

/**
 * The (single) trailing divider for a segment opened AFTER every loaded
 * message — its first message does not exist yet, so no row can carry the
 * divider. This is ALSO the immediate feedback for "New session" AND for
 * "Resume" (the pending block appears the moment the request succeeds),
 * handing over to the message-attached divider as soon as the next message
 * lands.
 */
export function pendingDivider(
	orderedSessions: SprintySession[],
	messages: Message[],
): SessionDividerInfo | null {
	const events = sessionEvents(orderedSessions);
	if (events.length === 0 || messages.length === 0) return null;
	const lastMessageAt = new Date(messages[messages.length - 1].created_at).getTime();
	const pending = events.filter((e) => e.at > lastMessageAt);
	return pending.length > 0 ? dividerInfo(pending[pending.length - 1]) : null;
}
