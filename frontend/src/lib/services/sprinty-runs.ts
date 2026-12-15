/**
 * Sprinty run watcher — live progress for the agent's background runs.
 *
 * Sprinty executes @mention requests as SAQ background jobs (no timeout).
 * Progress reaches the UI through two channels, and this watcher merges
 * both so it works in every deployment shape:
 *
 * 1. `sprinty.progress` realtime events on the topic channel (worker redis
 *    bridge in prod — instant), and
 * 2. polling `GET /api/bots/sprinty/runs?topic_id=…` (works even when the
 *    worker can't broadcast, e.g. dev memory-channels mode) — adaptive:
 *    every 3s while a run is active, every 20s idle.
 *
 * Usage:
 *   const stop = watchSprintyRuns(() => topicId, {
 *     onActive:   (run) => { … },   // queued|running (start/refresh the pill)
 *     onProgress: (run) => { … },   // stage/detail/progress update
 *     onFinished: (run) => { … },   // completed|failed (clear pill; refetch)
 *   });
 *   // call stop() when the component unmounts
 */
import { getApiUrl } from "$lib/api/config";

export interface SprintyRun {
	job_id: string;
	topic_id: string;
	requester_id?: string;
	requester_name?: string;
	status: "queued" | "running" | "stopping" | "completed" | "failed" | "stopped";
	stage?: string;
	detail?: string | null;
	progress?: number;
	error?: string | null;
	reply_message_id?: string | null;
	content?: string | null;
	message_id?: string | null;
	context_stream_id?: string | null;
	created_at?: string;
	updated_at?: string;
}

const ACTIVE_STATUSES = new Set(["queued", "running", "stopping"]);
const ACTIVE_POLL_MS = 3000;
const IDLE_POLL_MS = 20000;
/** perf(2026-10-25): two ChatBox instances overlap ~35ms during an SPA
 *  topic navigation (the outgoing watcher re-fires on the prop flip before
 *  the incoming one mounts) — one poll per topic per window covers it. */
const POLL_DEDUPE_MS = 2000;
const lastPollAt = new Map<string, number>();

export function watchSprintyRuns(
	getTopicId: () => string | null | undefined,
	handlers: {
		onActive?: (run: SprintyRun) => void;
		onProgress?: (run: SprintyRun) => void;
		onFinished?: (run: SprintyRun) => void;
	}
): () => void {
	let stopped = false;
	let timer: ReturnType<typeof setTimeout> | null = null;
	let currentRun: SprintyRun | null = null;
	let seenFinishedJobId: string | null = null;

	function apply(run: SprintyRun, via: "event" | "poll") {
		if (stopped) return;
		const topicId = getTopicId();
		if (!topicId || run.topic_id !== topicId) return;
		if (via === "event" && currentRun && run.job_id !== currentRun.job_id && ACTIVE_STATUSES.has(run.status)) {
			// a newer run started — adopt it
			currentRun = run;
		}
		const previous = currentRun;
		currentRun = run;

		if (ACTIVE_STATUSES.has(run.status)) {
			// suppress re-notify for a finished run we already reported
			if (!previous || previous.job_id !== run.job_id) {
				handlers.onActive?.(run);
			} else {
				handlers.onProgress?.(run);
			}
			schedule(ACTIVE_POLL_MS);
			return;
		}

		// terminal status
		const isNewFinish = seenFinishedJobId !== run.job_id;
		seenFinishedJobId = run.job_id;
		if (isNewFinish) handlers.onFinished?.(run);
		currentRun = null;
		schedule(IDLE_POLL_MS);
	}

	async function poll() {
		const topicId = getTopicId();
		if (!topicId || stopped) return;
		const now = Date.now();
		const last = lastPollAt.get(topicId);
		if (last !== undefined && now - last < POLL_DEDUPE_MS) {
			// the overlapping sibling watcher just polled — let its cadence own
			// this topic; our next tick re-checks
			schedule(IDLE_POLL_MS);
			return;
		}
		lastPollAt.set(topicId, now);
		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = {};
			if (token) headers["Authorization"] = `Bearer ${token}`;
			const res = await fetch(getApiUrl(`/bots/sprinty/runs?topic_id=${encodeURIComponent(topicId)}`), { headers });
			if (res.ok) {
				const body = await res.json();
				if (body?.run) apply(body.run as SprintyRun, "poll");
			}
		} catch {
			// polling is best-effort
		}
		if (!stopped) schedule(currentRun ? ACTIVE_POLL_MS : IDLE_POLL_MS);
	}

	function schedule(delay: number) {
		if (stopped) return;
		if (timer) clearTimeout(timer);
		timer = setTimeout(poll, delay);
	}

	const progressHandler = (data: any) => {
		if (!data || data.type === undefined) return;
		apply(
			{
				job_id: String(data.job_id ?? ""),
				topic_id: String(data.topic_id ?? ""),
				status: (data.status as SprintyRun["status"]) ?? "running",
				stage: data.stage,
				detail: data.detail,
				progress: typeof data.progress === "number" ? data.progress : undefined,
			},
			"event"
		);
	};

	// realtime path (instant when the worker can broadcast)
	if (typeof window !== "undefined") {
		// lazy import avoids a hard dependency cycle in tests
		void import("$lib/services/websocket").then(({ wsService }) => {
			if (stopped) return;
			wsService.on("sprinty.progress", progressHandler);
			cleanupFns.push(() => wsService.off("sprinty.progress", progressHandler));
		});
	}

	const cleanupFns: Array<() => void> = [];

	// prime immediately, then keep the adaptive cadence
	void poll();

	return () => {
		stopped = true;
		if (timer) clearTimeout(timer);
		timer = null;
		for (const fn of cleanupFns) fn();
	};
}

/** Human label for a run stage (used by typing pills). */
export function sprintyStageLabel(run: Pick<SprintyRun, "stage" | "detail"> | null): string {
	if (!run) return "";
	switch (run.stage) {
		case "queued":
			return "warming up";
		case "starting":
			return "getting ready";
		case "thinking":
			return "thinking";
		case "tool":
			return run.detail ? `running ${run.detail.replace(/_/g, " ")}` : "using tools";
		case "replying":
			return "writing the answer";
		case "stopping":
			return "stopping";
		default:
			return run.detail ? String(run.detail) : "";
	}
}

// ── Flow control (2026-12): stop the current run / resend a finished one ──

async function sprintyApi(url: string, body: Record<string, string>): Promise<Response> {
	const token = localStorage.getItem("token");
	const headers: Record<string, string> = { "Content-Type": "application/json" };
	if (token) headers["Authorization"] = `Bearer ${token}`;
	return fetch(getApiUrl(url), { method: "POST", headers, body: JSON.stringify(body) });
}

/** Ask Sprinty to stop the topic's current run (cooperative cancel). */
export async function stopSprintyRun(topicId: string, jobId?: string | null): Promise<boolean> {
	const body: Record<string, string> = jobId ? { job_id: jobId } : { topic_id: topicId };
	try {
		const res = await sprintyApi("/bots/sprinty/runs/stop", body);
		return res.ok;
	} catch {
		return false;
	}
}

/** Re-dispatch a finished/stopped run's original request (new run). */
export async function resendSprintyRun(topicId: string, jobId?: string | null): Promise<boolean> {
	const body: Record<string, string> = jobId ? { job_id: jobId } : { topic_id: topicId };
	try {
		const res = await sprintyApi("/bots/sprinty/runs/resend", body);
		return res.ok;
	} catch {
		return false;
	}
}
