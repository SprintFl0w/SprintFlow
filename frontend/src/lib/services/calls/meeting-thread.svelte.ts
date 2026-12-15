/**
 * Meeting thread store (2026-11 meeting overhaul) — the maximized call
 * view's reply thread.
 *
 * The "meeting started" message in the meeting place's channel is the
 * thread ROOT: the dock's compose replies to it (`>>{shortId}\n<text>`)
 * and every loaded message of the meeting topic whose `>>ref` resolves
 * to it is thread content. This singleton owns that data:
 *
 * - `load(topicId)` — ONE coalesced newest-page read
 *   (`messagesApi.getByTopic(topicId, 100)`, in-flight + 4s TTL keyed by
 *   topic|pageSize) — never a raw fetch, never polling. Zero requests
 *   per idle second: live updates ride the omni socket.
 * - SENDING (2026-11): the thread compose (CallThreadCompose) is the
 *   FULL ChatComposer pipeline — `createChatSend` POSTs the
 *   `>>{rootShortId}\n<text>` content into the meeting topic and
 *   upserts through `upsertPublic`; the socket's own `message.created`
 *   copy dedupes by id.
 * - A module-level `message.created` handler filters
 *   `topic_id === meeting topic` and upserts — plus ONE coalesced
 *   refetch on socket (re)connect to repair publishes lost in a
 *   reconnect window (history=0: there is no replay).
 *
 * The topic id comes from `callStore.topicId` (set for topic AND lobby
 * joins); the root message id from `callStore.meetingMessageId` (join
 * response / `call.active`, null for pre-feature calls → the compose
 * sends plain messages and the thread stays hidden).
 */
import { messagesApi } from "$lib/services/api/_messages";
import { wsService } from "$lib/services/websocket";
import { callStore } from "./state.svelte";
import { getSessionUserId } from "$lib/services/session";
import {
	extractRefShorts,
	resolveShortId,
	stableShortIdMaps,
	type ShortIdMaps,
} from "$lib/utils/chat-refs";
import type { Message } from "$lib/types";

/** Page size for the thread load — the backend caps at 100. */
const THREAD_PAGE_SIZE = 100;

/**
 * ANNOUNCE a stage event (doodle board / screen share / media share) in
 * the meeting thread (2026-10-27): a real message with
 * `meta={kind:"share_event", share}` so the thread renders it as a
 * clickable "open maximized" pill. Fire-and-forget — a share must never
 * fail because the announcement did.
 */
/**
 * THE ONE ROLLING STAGE LINE (2026-10-27): per-event announcements
 * spammed the thread on every toggle — now there is a SINGLE message per
 * meeting topic that is EDITED IN PLACE to always describe the current
 * stage ("✏️ whiteboard — Ann · 🖥 screen — Soe"). Subtle, clickable,
 * never spams. Call `refreshStageLine()` after any share state change.
 */
const stageMessageByTopic = new Map<string, string>();

export async function refreshStageLine(): Promise<void> {
	const tid = meetingThread.topicId ?? callStore.topicId;
	if (!tid) return;
	const { doodleStore } = await import("./doodles.svelte");
	const { mediaShareStore } = await import("./media-share.svelte");
	const nameOf = (identity: string | null) =>
		callStore.participants.find((p) => p.identity === identity)?.name ?? "someone";
	const me = callStore.participants.find((p) => p.isLocal)?.name ?? "someone";
	const parts: string[] = [];
	if (doodleStore.boardOpen || doodleStore.boardRemoteOpen) {
		parts.push(`✏️ whiteboard — ${doodleStore.boardOwner ? nameOf(doodleStore.boardOwner) : me}`);
	}
	for (const p of callStore.participants) {
		if (p.sharingScreen) parts.push(`🖥 screen — ${p.name}`);
	}
	if (mediaShareStore.isPresenter) {
		parts.push(`🎬 media — ${me}`);
	} else if (mediaShareStore.viewerState) {
		parts.push(`🎬 media — ${nameOf(mediaShareStore.viewerState.presenterIdentity)}`);
	}
	const content = parts.length > 0 ? `🎚 Stage: ${parts.join(" · ")}` : "🎚 Stage: idle";
	try {
		const existing = stageMessageByTopic.get(tid);
		if (existing) {
			await messagesApi.updateMessage(existing, content);
			return;
		}
		const msg = await messagesApi.create(tid, content, false, undefined, [], null, {
			kind: "share_event",
			share: "stage",
		});
		stageMessageByTopic.set(tid, msg.id);
		meetingThread.upsertPublic(msg);
	} catch {
		/* the stage line is best-effort */
	}
}

class MeetingThreadStore {
	/** Meeting place topic currently tracked (null = nothing loaded). */
	topicId = $state<string | null>(null);
	/** ALL loaded messages of the topic — CHRONOLOGICAL (oldest first).
	 * Reassigned on every write (array identity drives reactivity; Set
	 * mutations would not). */
	messages = $state<Message[]>([]);
	/** Coalesced refetch in flight (thread-head spinner). */
	loading = $state(false);
	/** Set once a load for the current topic completed. */
	loaded = $state(false);
	/** Last load failure (surfaced quietly in the thread head). */
	error = $state("");
	/** Compose send in flight (send button spinner). */
	sending = $state(false);
	/** Last send failure (surfaced under the compose pill). */
	sendError = $state("");

	/** Collapses concurrent loads for the same topic. */
	private inflight: Promise<void> | null = null;

	constructor() {
		// Module-singleton WS wiring, exactly once per app. The handlers
		// filter on the tracked topic, so idle cost is zero bytes/CPU.
		wsService.on("message.created", this.handleMessageCreated);
		// the rolling stage line is EDITED in place — live-update it
		wsService.on("message.edited", this.handleMessageEdited);
		// Reconnect-gap repair: publishes landing in a reconnect window are
		// silently dropped (no replay) — ONE coalesced refetch heals it.
		wsService.on("connected", this.handleConnected);
	}

	/**
	 * Load (or refresh) the meeting topic's newest page. Every call rides
	 * the coalesced `messagesApi.getByTopic` — mounting the maximized
	 * view repeatedly costs at most one request per 4s window.
	 */
	async load(topicId: string): Promise<void> {
		if (topicId !== this.topicId) {
			this.topicId = topicId;
			this.messages = [];
			this.loaded = false;
			this.error = "";
			this.sendError = "";
		}
		if (this.inflight) return this.inflight;
		const wanted = topicId;
		this.loading = true;
		this.inflight = (async () => {
			try {
				const page = await messagesApi.getByTopic(wanted, THREAD_PAGE_SIZE);
				if (this.topicId !== wanted) return; // superseded by a newer place
				// The wire is newest-first — restore chronological order
				// (created_at compare with an id tiebreak; UUIDv7 ids are
				// time-ordered so this is stable even for same-ms rows).
				this.messages = [...page.items].sort(
					(a, b) =>
						String(a.created_at).localeCompare(String(b.created_at)) ||
						String(a.id).localeCompare(String(b.id)),
				);
				this.loaded = true;
				this.error = "";
			} catch (e: unknown) {
				if (this.topicId !== wanted) return;
				this.error = e instanceof Error ? e.message : "Could not load the meeting thread";
			} finally {
				this.inflight = null;
				this.loading = false;
			}
		})();
		return this.inflight;
	}

	/** Drop all thread state (call ended / switching places). */
	reset(): void {
		this.topicId = null;
		this.messages = [];
		this.loaded = false;
		this.loading = false;
		this.error = "";
		this.sending = false;
		this.sendError = "";
	}

	/**
	 * Short-id maps over the loaded set. The meeting message id is
	 * FORCE-INCLUDED even when it fell out of the newest-100 window, so
	 * the composed `>>{shortId}` is the canonical unique tail (not a
	 * blind slice) and renders as a resolvable .msg-ref everywhere.
	 */
	maps(): ShortIdMaps {
		const ids = new Set<string>(this.messages.map((m) => m.id));
		const mid = callStore.meetingMessageId;
		if (mid) ids.add(mid);
		return stableShortIdMaps([...ids]);
	}

	/**
	 * Thread content: the loaded messages whose `>>ref` resolves to the
	 * meeting-start message (the root itself excluded). Empty when the
	 * call has no anchor message or nobody replied yet.
	 */
	threadMessages(): Message[] {
		const mid = callStore.meetingMessageId;
		if (!mid) return [];
		const maps = this.maps();
		return this.messages.filter((m) => {
			if (m.id === mid) return false;
			return extractRefShorts(m.content).some((short) => resolveShortId(maps, short) === mid);
		});
	}

	/**
	 * The LOCAL USER's last reply in the thread (the hero card), or null.
	 */
	lastMine(): Message | null {
		const me = getSessionUserId();
		if (!me) return null;
		const thread = this.threadMessages();
		for (let i = thread.length - 1; i >= 0; i--) {
			if (thread[i].sender_id === me) return thread[i];
		}
		return null;
	}

	/** Public upsert for the share-announcement helper (same dedupe). */
	upsertPublic(msg: Message): void {
		this.upsert(msg);
	}

	/** Dedupe-by-id upsert keeping chronological order. */
	private upsert(msg: Message): void {
		if (!msg?.id) return;
		const idx = this.messages.findIndex((m) => m.id === msg.id);
		if (idx >= 0) {
			// keep the fresher copy — never roll a row back (house rule)
			const next = [...this.messages];
			next[idx] = msg;
			this.messages = next;
		} else {
			this.messages = [...this.messages, msg].sort(
				(a, b) =>
					String(a.created_at).localeCompare(String(b.created_at)) ||
					String(a.id).localeCompare(String(b.id)),
			);
		}
	}

	/** The rolling stage line arrives edited (full payload in `message`). */
	private handleMessageEdited = (data: { topic_id?: string; message?: Message }) => {
		const tid = this.topicId;
		const msg = data.message;
		if (!tid || !msg?.id || data.topic_id !== tid) return;
		this.upsert(msg);
	};

	private handleMessageCreated = (data: {
		topic_id?: string;
		message_id?: string;
		message?: Message;
	}): void => {
		if (!this.topicId || data?.topic_id !== this.topicId) return;
		if (data.message?.id) {
			this.upsert(data.message);
		} else if (data.message_id) {
			// Payload without the row (rare) — one coalesced refetch repairs
			// the gap (the API layer collapses repeats within its TTL).
			void this.load(this.topicId);
		}
	};

	private handleConnected = (): void => {
		// Only while a meeting is live AND its thread was loaded — never
		// on boot (the store is empty then) and never after the call ends.
		if (this.topicId && callStore.active) void this.load(this.topicId);
	};
}

export const meetingThread = new MeetingThreadStore();
