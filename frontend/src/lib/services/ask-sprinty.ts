/**
 * Ask Sprinty — the ONE pipeline every "send this to Sprinty" surface rides.
 *
 * Consumers:
 *   • the command menu's `/ask <question>` (topic chat, DM chat, lobby),
 *   • the task-board capture bar's Sprinty mode (QuickAddTask).
 *
 * Flow (product decision 2026-10): every ask is ITS OWN session. The DM
 * thread itself is the user's persistent assistant conversation; each ask
 * force-starts a fresh SprintySession first (POST /api/bots/sprinty/sessions
 * — "the next message in that topic opens the new session"), THEN posts the
 * question as the caller. DMs with Sprinty need no @mention: the messages
 * controller auto-dispatches the agent on every peer message, so an HTTP
 * post is all it takes for the reply to stream back over realtime.
 *
 * The resolved DM topic id is published to the shared `sprintyTopicId`
 * store — the (dashboard) root layout reads it into the omni socket path,
 * so Sprinty's reply + typing arrive live wherever the user happens to be
 * (and the notification layer's DM cue fires from `dm.message`).
 */
import { dashboardApi, dmsApi, messagesApi, sprintyApi } from "$lib/services/api";
import { sprintyTopicId } from "$lib/stores/sprinty-topic";

export interface SprintyAskResult {
	/** The Sprinty DM topic the question landed in. */
	topicId: string;
	/** The hidden host stream the DM lives in (for routing). */
	streamId: string;
	/** The fresh session row's id, when the session start succeeded. */
	sessionId: string | null;
	/** The posted question message. */
	messageId: string | null;
}

/** Cached bot user id — `/api/bots` is hit once per tab. */
let cachedSprintyUserId: string | null = null;

/** Resolve the Sprinty bot's user-account id (DM target). */
export async function resolveSprintyUserId(): Promise<string> {
	if (cachedSprintyUserId) return cachedSprintyUserId;
	const bots = await dashboardApi.bots();
	const sprinty =
		bots.find((b) => String((b as any).key ?? "").toLowerCase() === "sprinty") ??
		bots.find((b) => String(b.slug ?? "").toLowerCase() === "sprinty") ??
		bots.find((b) => String(b.name ?? "").toLowerCase().includes("sprinty")) ??
		bots[0];
	const id = sprinty?.user_id ?? sprinty?.id;
	if (!id) {
		throw new Error("Sprinty is not configured on this server yet.");
	}
	cachedSprintyUserId = String(id);
	return cachedSprintyUserId;
}

/**
 * Send one question/brief to the user's Sprinty DM as a FRESH session.
 *
 * @param text the question (already trimmed by callers)
 * @param opts.sessionTitle labels the session divider (defaults to the
 *        question's first line, trimmed to ~80 chars)
 * @param opts.freshSession set false to keep the thread's current session
 *        (unused today — both shipped surfaces want fresh sessions)
 */
export async function askSprinty(
	text: string,
	opts: {
		sessionTitle?: string;
		freshSession?: boolean;
		/** Staged attachment ids — ride along into the DM (claimed there). */
		attachmentIds?: string[];
		/** Asked-from scoping (2026-10): the stream the ask happens in —
		 * the task-board capture bar sends its stream so Sprinty's
		 * stream-scoped tools (tasks, sprints, docs) default to THAT
		 * project instead of the hidden DM host stream. Never stored on
		 * the message; validated + access-checked server-side. */
		contextStreamId?: string | null;
	} = {},
): Promise<SprintyAskResult> {
	const question = text.trim();
	if (!question) throw new Error("Nothing to send to Sprinty.");
	const attachmentIds = opts.attachmentIds ?? [];

	const sprintyUserId = await resolveSprintyUserId();
	// An existing thread reopens; the first ask creates it. The POST is a
	// no-op (same pair → same topic) so this is safe to call every time.
	const dm = await dmsApi.open(sprintyUserId);
	const topicId = String(dm.topic_id);
	const streamId = String(dm.stream_id);

	const post = () =>
		messagesApi.create(topicId, question, false, streamId, attachmentIds, opts.contextStreamId ?? null);

	if (opts.freshSession !== false) {
		try {
			const title =
				opts.sessionTitle?.trim() ||
				question.split("\n")[0].trim().slice(0, 80) ||
				undefined;
			const session = await sprintyApi.newSession(topicId, title);
			// Publish BEFORE posting so the omni path already subscribes the
			// topic channel when the reply's realtime frame lands.
			sprintyTopicId.set(topicId);
			const message = await post();
			return { topicId, streamId, sessionId: session?.id ?? null, messageId: message?.id ?? null };
		} catch (e) {
			// A failed session start must not eat the ask — fall through to a
			// plain thread post (the agent still runs; the divider just won't
			// mark a new session).
			console.warn("Sprinty session start failed — posting without one:", e);
		}
	}

	sprintyTopicId.set(topicId);
	const message = await post();
	return { topicId, streamId, sessionId: null, messageId: message?.id ?? null };
}
