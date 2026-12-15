/**
 * Compose-box placeholder context (2026-10-26) — every compose box's
 * placeholder opens with WHERE its content will land: "Stream › Topic".
 *
 * `streamTopicLabel` builds that breadcrumb from the two display names and
 * degrades gracefully: whichever half is missing is dropped, and an empty
 * string means "no context known yet" (callers fall back to their original
 * placeholder). DMs pass the hidden host stream's display name
 * ("Direct Messages") as the stream half and the peer name as the topic.
 */
export function streamTopicLabel(
	streamName: string | null | undefined,
	topicName: string | null | undefined,
): string {
	const stream = (streamName ?? "").trim();
	const topic = (topicName ?? "").trim();
	if (stream && topic) return `${stream} › ${topic}`;
	return stream || topic;
}
