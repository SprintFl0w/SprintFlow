/**
 * Pinned-item chip helpers — pure module, no Svelte imports.
 *
 * The merged pinned-items endpoint (stream pins + every topic's message
 * pins) feeds the ChatBox pinned bar; the TOPIC-SCOPED filter
 * (`topicPins` = `p.topic_id === topicId`) stays in the component. Chips
 * are keyed by `id`, never `message_id` — stream topic pins have no
 * message id.
 */
import type { Message } from "$lib/types";
import type { StreamPinnedItem } from "$lib/services/api";

/** One-line text for a chip (topic pins have a label, no content). */
export function pinText(p: StreamPinnedItem): string {
	return (p.content || p.label || "").slice(0, 140);
}

/** A message pin that lives in a SIBLING topic — click must navigate. */
export function pinIsForeign(p: StreamPinnedItem, topicId: string): boolean {
	return p.kind === "message" && !!p.topic_id && p.topic_id !== topicId;
}

/** Client-side entry so a pin made here shows instantly. */
export function pinEntryFromMessage(
	message: Message,
	topicId: string,
	topicSubject: string | null,
	senderName: string,
	pinnedBy: string | null,
): StreamPinnedItem {
	return {
		id: `topic-pin:local:${message.id}`,
		pin_id: null,
		source: "topic",
		kind: "message",
		message_id: message.id,
		topic_id: topicId,
		topic_subject: topicSubject,
		label: (message.content || "").slice(0, 120),
		content: message.content,
		sender_name: senderName,
		position: null,
		pinned_by: pinnedBy,
		pinned_at: new Date().toISOString(),
		created_at: new Date().toISOString(),
	};
}
