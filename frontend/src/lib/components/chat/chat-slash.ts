/**
 * Chat HTTP glue — raw fetches for posting messages and running slash
 * commands. Pure module, no Svelte imports: every function takes its ids
 * as arguments and returns parsed results; orchestration (optimistic
 * state, error banners, refetches) stays with the caller.
 */
import { getApiUrl } from "$lib/api/config";
import type { Message } from "$lib/types";

function authJsonHeaders(): Record<string, string> {
	const token = localStorage.getItem("token");
	const headers: Record<string, string> = {
		"Content-Type": "application/json",
	};
	if (token) headers["Authorization"] = `Bearer ${token}`;
	return headers;
}

/** POST the message to the topic. `ok` mirrors `res.ok` (a 200 with an
    unexpected body still counts as ok — the caller's upsert guards it);
    non-OK responses are logged here (caller owns the error banner). */
export async function postTopicMessage(
	topicId: string,
	content: string,
	attachmentIds: string[],
): Promise<{ ok: boolean; message: Message | null }> {
	const res = await fetch(getApiUrl(`/messages/topics/${topicId}`), {
		method: "POST",
		headers: authJsonHeaders(),
		body: JSON.stringify({
			content,
			...(attachmentIds.length ? { attachment_ids: attachmentIds } : {}),
		}),
	});

	if (res.ok) {
		return { ok: true, message: await res.json() };
	}
	console.error("Failed to send message:", res.status, res.statusText);
	const errorText = await res.text();
	console.error("Error response:", errorText);
	return { ok: false, message: null };
}

/** POST /topics — create a topic in the stream. Logs non-OK responses.
 *  Stream Options (2026-11): a simple-mode stream refuses plain task
 *  creation server-side, so the command creates the 💬 simple chat topic
 *  there instead (no priority — simple topics carry no task semantics).
 *  The mode rides the coalesced getById cache; this fires on user action
 *  only (slash submit), never at boot. */
export async function createTopicRequest(
	streamId: string,
	subject: string,
): Promise<boolean> {
	const { streamIsSimple } = await import("$lib/services/stream-options");
	const body: Record<string, unknown> = { subject, stream_id: streamId };
	if (await streamIsSimple(streamId)) body.topic_type = "simple";
	else body.priority = "high";

	const res = await fetch(getApiUrl("/topics"), {
		method: "POST",
		headers: authJsonHeaders(),
		body: JSON.stringify(body),
	});

	if (res.ok) return true;

	console.error("Failed to create topic:", res.status, res.statusText);
	const errorText = await res.text();
	console.error("Error response:", errorText);
	return false;
}

export type SlashParseResult =
	| { ok: true; preview: string }
	| { ok: false; error: string };

/** Validate the command server-side (also yields the preview line). */
export async function parseSlashCommand(
	topicId: string,
	content: string,
): Promise<SlashParseResult> {
	const res = await fetch(getApiUrl("/slash-commands/parse"), {
		method: "POST",
		headers: authJsonHeaders(),
		body: JSON.stringify({
			content,
			topic_id: topicId,
		}),
	});

	if (!res.ok) {
		const errorText = await res.text();
		console.error("Failed to parse command:", errorText);
		return { ok: false, error: `Failed to parse command: ${errorText}` };
	}

	const parseResult = await res.json();

	// Check if there's an error in parsing
	if (parseResult.error) {
		return { ok: false, error: parseResult.error };
	}

	return { ok: true, preview: parseResult.preview };
}

export type SlashExecResult =
	| { ok: true; result: any }
	| { ok: false; error: string };

/** Run the command (server derives the sender from the auth token). */
export async function requestSlashExecute(
	topicId: string,
	content: string,
	userId: string,
): Promise<SlashExecResult> {
	const res = await fetch(getApiUrl("/slash-commands/execute"), {
		method: "POST",
		headers: authJsonHeaders(),
		body: JSON.stringify({
			content,
			topic_id: topicId,
			user_id: userId,
		}),
	});

	if (!res.ok) {
		const errorText = await res.text();
		console.error("Failed to execute command:", errorText);
		return { ok: false, error: `Failed to execute command: ${errorText}` };
	}

	const execResult = await res.json();

	if (!execResult.success) {
		return { ok: false, error: execResult.error };
	}

	return { ok: true, result: execResult };
}
