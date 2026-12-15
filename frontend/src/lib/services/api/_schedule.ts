// Scheduled sends + scheduled agent jobs (/api/schedule/*).
//
// The wire is snake_case (same convention as the bots endpoints). Created
// rows echo back under `{message: ...}` / `{job: ...}`.

import { fetchWithAuth, API_BASE } from "./_client";

export interface ScheduledMessage {
	id: string;
	topic_id: string;
	author_id: string;
	created_by_id: string | null;
	sender_type: string;
	content: string;
	scheduled_at: string;
	recurrence: string | null;
	status: string;
	sent_message_id: string | null;
	sent_at: string | null;
	error: string | null;
	run_count: number;
	created_at: string | null;
}

export interface ScheduledJob {
	id: string;
	topic_id: string;
	requester_id: string;
	created_by_id: string | null;
	kind: "prompt" | "tool";
	prompt: string | null;
	tool_name: string | null;
	tool_args: Record<string, unknown>;
	scheduled_at: string;
	recurrence: string | null;
	status: string;
	result: string | null;
	error: string | null;
	last_run_at: string | null;
	run_count: number;
	created_at: string | null;
}

async function readError(response: Response, fallback: string): Promise<never> {
	const body = (await response.json().catch(() => ({}))) as Record<string, string>;
	throw new Error(body.detail || body.title || fallback);
}

export const scheduleApi = {
	/** Pending scheduled messages for one topic (own rows; all for superusers). */
	async listMessages(topicId: string, includeDone = false): Promise<ScheduledMessage[]> {
		const response = await fetchWithAuth(
			`${API_BASE}/schedule/messages?topic_id=${encodeURIComponent(topicId)}${includeDone ? "&include_done=true" : ""}`,
		);
		if (!response.ok) throw new Error("Failed to load scheduled messages");
		const data = (await response.json()) as { messages: ScheduledMessage[] };
		return data.messages ?? [];
	},

	/** Schedule a send: {topic_id, content, scheduled_at, recurrence?}. */
	async createMessage(payload: {
		topic_id: string;
		content: string;
		scheduled_at: string;
		recurrence?: string | null;
	}): Promise<ScheduledMessage> {
		const response = await fetchWithAuth(`${API_BASE}/schedule/messages`, {
			method: "POST",
			body: JSON.stringify(payload),
		});
		if (!response.ok) await readError(response, "Failed to schedule the message");
		const data = (await response.json()) as { message: ScheduledMessage };
		return data.message;
	},

	/** Move a pending schedule: {scheduled_at?, recurrence?}. */
	async rescheduleMessage(
		id: string,
		payload: { scheduled_at?: string; recurrence?: string | null },
	): Promise<ScheduledMessage> {
		const response = await fetchWithAuth(`${API_BASE}/schedule/messages/${id}`, {
			method: "PATCH",
			body: JSON.stringify(payload),
		});
		if (!response.ok) await readError(response, "Failed to reschedule");
		const data = (await response.json()) as { message: ScheduledMessage };
		return data.message;
	},

	/** Cancel a pending scheduled message (owner or superuser). */
	async cancelMessage(id: string): Promise<ScheduledMessage> {
		const response = await fetchWithAuth(`${API_BASE}/schedule/messages/${id}`, {
			method: "DELETE",
		});
		if (!response.ok) await readError(response, "Failed to cancel the scheduled message");
		const data = (await response.json()) as { message: ScheduledMessage };
		return data.message;
	},

	/** Scheduled agent jobs (own by default; all=true for superusers). */
	async listJobs(options?: {
		topicId?: string;
		all?: boolean;
		includeDone?: boolean;
	}): Promise<ScheduledJob[]> {
		const params = new URLSearchParams();
		if (options?.topicId) params.set("topic_id", options.topicId);
		if (options?.all) params.set("all", "true");
		if (options?.includeDone) params.set("include_done", "true");
		const response = await fetchWithAuth(`${API_BASE}/schedule/jobs?${params.toString()}`);
		if (!response.ok) throw new Error("Failed to load scheduled jobs");
		const data = (await response.json()) as { jobs: ScheduledJob[] };
		return data.jobs ?? [];
	},

	/** Schedule agent work: {kind, topic_id, prompt|tool_name+tool_args, scheduled_at, recurrence?}. */
	async createJob(payload: {
		kind: "prompt" | "tool";
		topic_id: string;
		prompt?: string;
		tool_name?: string;
		tool_args?: Record<string, unknown>;
		scheduled_at: string;
		recurrence?: string | null;
	}): Promise<ScheduledJob> {
		const response = await fetchWithAuth(`${API_BASE}/schedule/jobs`, {
			method: "POST",
			body: JSON.stringify(payload),
		});
		if (!response.ok) await readError(response, "Failed to schedule the job");
		const data = (await response.json()) as { job: ScheduledJob };
		return data.job;
	},

	/** Cancel a pending scheduled job (owner or superuser). */
	async cancelJob(id: string): Promise<ScheduledJob> {
		const response = await fetchWithAuth(`${API_BASE}/schedule/jobs/${id}`, {
			method: "DELETE",
		});
		if (!response.ok) await readError(response, "Failed to cancel the scheduled job");
		const data = (await response.json()) as { job: ScheduledJob };
		return data.job;
	},
};
