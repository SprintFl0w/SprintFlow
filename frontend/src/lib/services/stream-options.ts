/**
 * stream-options.ts — small helpers around the Stream Options feature
 * (2026-11) for the client paths that POST topics OUTSIDE the full modal:
 * the chat `/create-topic` slash command, the omnibox `/create-topic`,
 * the board's QuickAddTask capture bar and the dashboard quick form.
 *
 * Mode resolution rides the coalesced `streamsApi.getById` cache (4s TTL,
 * shared with the stream layout's boot probe), so a call in an open-stream
 * context is a cache HIT — these helpers must only fire on USER ACTION
 * (palette open, composer submit), never at mount: no new boot requests.
 */
import { streamsApi } from "$lib/services/api";

/** Does this stream run in simple mode (chat-only — plain task creation
 *  is refused server-side, so clients must post topic_type "simple")?
 *  Unknown/unreachable streams default to false (task semantics). */
export async function streamIsSimple(
	streamId: string | null | undefined,
): Promise<boolean> {
	if (!streamId) return false;
	try {
		const stream = await streamsApi.getById(streamId);
		return stream.mode === "simple";
	} catch {
		return false;
	}
}
