/**
 * Omni WebSocket path builder.
 *
 * The backend omni listener (`/ws/omni/{resource_path:path}`) parses
 * hierarchical segments into channel subscriptions:
 *
 *   stream/{id}/topic/{topicId}/user/{userId}
 *     → stream:{id} + topic:{topicId} + user:{userId}
 *
 * This helper composes that path from the current route **plus** every
 * stream the user subscribes to, so `message.created` events (and the
 * notification sounds they drive) arrive for subscribed streams even
 * when the user is elsewhere in the app. The personal `user/{id}`
 * channel (notification pings) is always included.
 *
 * Duplicate segments are skipped; the backend also dedupes channels
 * defensively. A cap bounds the path length for users subscribed to a
 * huge number of streams.
 */

/** Max subscribed-stream segments added on top of the current route. */
export const MAX_EXTRA_STREAMS = 20;

export interface OmniPathInput {
	userId: string | null | undefined;
	streamId?: string | null;
	topicId?: string | null;
	subscribedStreamIds?: Iterable<string>;
	/** Extra topic channels (e.g. the Sprinty assistant DM) beyond the route. */
	extraTopicIds?: Iterable<string>;
}

export function buildOmniPath(input: OmniPathInput): string | null {
	const { userId, streamId, topicId, subscribedStreamIds, extraTopicIds } = input;

	const segments: string[] = [];
	const seen = new Set<string>();
	const push = (kind: "stream" | "topic" | "user", id?: string | null) => {
		if (!id || seen.has(id)) return;
		seen.add(id);
		segments.push(`${kind}/${id}`);
	};

	// Current route first — its channels must never be crowded out.
	if (streamId) {
		push("stream", streamId);
		if (topicId) push("topic", topicId);
	}

	if (userId) {
		let extras = 0;
		for (const id of subscribedStreamIds ?? []) {
			if (extras >= MAX_EXTRA_STREAMS) break;
			if (seen.has(id)) continue;
			push("stream", id);
			extras++;
		}
		// Fixed topic channels (Sprinty DM) — bounded, not user-scaled.
		for (const id of extraTopicIds ?? []) {
			push("topic", id);
		}
		// Notification pings ride the personal channel — always subscribe.
		push("user", userId);
	}

	return segments.length > 0 ? segments.join("/") : null;
}
