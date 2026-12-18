/**
 * _classroom.ts — Classroom Edition API client.
 *
 * A CLASS IS A LESSON TOPIC (2026-12 consolidation): every route anchors
 * to a lesson `topic_id` — the topic owns identity/materials/homework;
 * the `classroom_lesson` extension row carries the meeting time; the
 * lesson's own call room (`sf-topic-{id}`) is the attendance source.
 * Wire is snake_case both directions (the msgspec structs are the truth).
 *
 * Quiz privacy contract (enforced server-side): `correct_index` rides
 * LECTURER payloads only; the student payload exposes prompt/options and
 * the verdict only AFTER the quiz closes.
 */
import { API_BASE, fetchWithAuth } from "./_client";

export interface LessonSchedule {
	topic_id: string;
	starts_at: string | null;
	ends_at: string | null;
}

export interface AttendanceRow {
	user_id: string;
	joined_at: string;
	left_at: string | null;
	late: boolean;
	attended: boolean;
	source: "calls" | "manual";
}

export interface StudentQuestion {
	id: string;
	position: number;
	prompt: string;
	options: string[];
	points: number;
	/** Rides only once the student answered. */
	my_answer?: number;
	/** Rides only after the quiz closed (grade-at-close). */
	correct?: boolean;
}

export interface StudentQuiz {
	id: string;
	title: string;
	status: "draft" | "live" | "closed";
	questions: StudentQuestion[];
}

export interface LecturerQuestion extends Omit<StudentQuestion, "my_answer" | "correct"> {
	correct_index: number;
	/** How many students answered this question. */
	answers: number;
	/** answer_index → count. */
	tally: Record<string, number>;
}

export interface LecturerQuiz {
	id: string;
	title: string;
	status: "draft" | "live" | "closed";
	topic_id: string;
	questions: LecturerQuestion[];
}

export interface QuizScores {
	topic_id: string;
	students: Record<string, { points: number; max: number }>;
}

export interface QuizQuestionDraft {
	prompt: string;
	options: string[];
	correct_index: number;
	points: number;
}

export interface CalendarLesson {
	lesson_id: string;
	topic_id: string;
	stream_id: string;
	stream_name: string;
	title: string;
	/** ISO-8601 WITH offset — render client-local, never hardcode a zone. */
	starts_at: string;
	ends_at: string | null;
}

/** Phase 5 — one course's attendance summary (falling-behind radar). */
export interface ClassroomCourse {
	stream_id: string;
	stream_name: string;
	lessons_held: number;
	attended: number;
	ratio: number;
	last_lessons: { topic_id: string; starts_at: string; attended: boolean; late: boolean }[];
}

/** Phase 5 — an open assigned topic in a classroom-enabled stream. */
export interface ClassroomHomeworkRow {
	topic_id: string;
	stream_id: string;
	stream_name: string;
	title: string;
	status: string;
	progress: string;
	due_date: string | null;
	/** Lesson meeting time when the homework IS a scheduled lesson task. */
	starts_at: string | null;
}

/** GET /classroom/me — the role-conditioned dashboard payload. */
export interface ClassroomMe {
	assignments: {
		id: string;
		subject: string;
		status: string;
		progress: string;
		due_date: string | null;
		lesson_id: string | null;
		lesson_title: string | null;
		stream_id: string;
	}[];
	grades: { topic_id: string; title: string; points: number; max: number }[];
	upcoming: { topic_id: string; stream_id: string; title: string; starts_at: string }[];
	attendance: Record<string, { total: number; attended: number; late: number }>;
	/** "lecturer" when the caller owns a classroom-enabled stream (or is a
	 *  superuser); "student" otherwise. */
	role: "student" | "lecturer";
	lecturer_streams: { id: string; name: string }[];
	homework: ClassroomHomeworkRow[];
	courses: ClassroomCourse[];
}

/** GET /classroom/streams/{id}/dashboard — the lecturer rollup. */
export interface LecturerDashboard {
	stream_id: string;
	today: {
		lesson_id: string;
		topic_id: string;
		title: string;
		starts_at: string;
		ends_at: string | null;
	}[];
	falling_behind: { user_id: string; name: string; attended_last3: number; missed_last3: number }[];
	total_students: number;
}

/** GET /classroom/topics/{id}/replay — transcript lines for the player.
 *  `start_s` is null when the line carries no [mm:ss] stamp (rendered
 *  plain — the wall-clock HH:MM the pipeline files can never map onto the
 *  recording timeline). */
export interface ReplayLine {
	start_s: number | null;
	text: string;
}

export interface ReplayPayload {
	topic_id: string;
	lines: ReplayLine[];
}

interface CacheEntry<T> {
	at: number;
	promise: Promise<T>;
}

const ME_TTL_MS = 15_000;
const DASHBOARD_TTL_MS = 20_000;
const REPLAY_TTL_MS = 60_000;

async function req<T>(path: string, init?: RequestInit): Promise<T> {
	const response = await fetchWithAuth(`${API_BASE}${path}`, init);
	if (!response.ok) {
		const body = (await response.json().catch(() => ({}))) as { detail?: string };
		// `.status` rides the error so surfaces can degrade on a policy 403
		// (the classroom edition hides itself silently when off).
		const err = new Error(body?.detail || `Classroom request failed (${response.status})`) as Error & {
			status?: number;
		};
		err.status = response.status;
		throw err;
	}
	return response.json() as Promise<T>;
}

const json = (method: string, body: unknown): RequestInit => ({
	method,
	headers: { "Content-Type": "application/json" },
	body: JSON.stringify(body),
});

class ClassroomApi {
	/** Per-window coalescer (in-flight + 60s TTL, failures evict) — one
	 *  request per window however often the view re-derives it. */
	private calendarCache = new Map<string, CacheEntry<CalendarLesson[]>>();
	/** Boot-path coalescer for /classroom/me — the dashboard mount may
	 *  re-fire it (DashboardHome + both Home cards share ONE request). */
	private meCache: CacheEntry<ClassroomMe> | null = null;
	/** Per-stream dashboard rollups (in-flight + short TTL). */
	private dashboardCache = new Map<string, CacheEntry<LecturerDashboard>>();
	/** Per-lesson replay lines. */
	private replayCache = new Map<string, CacheEntry<ReplayPayload>>();

	/** PUT …/topics/{id}/schedule — set the lesson's meeting time (lecturer). */
	async scheduleLesson(
		topicId: string,
		data: { starts_at: string; ends_at?: string },
	): Promise<LessonSchedule> {
		return req(`/classroom/topics/${topicId}/schedule`, json("PUT", data));
	}

	/** GET …/topics/{id}/schedule — the meeting time (any participant). */
	async lessonSchedule(topicId: string): Promise<LessonSchedule> {
		return req(`/classroom/topics/${topicId}/schedule`);
	}

	/** GET …/topics/{id}/attendance — lecturer-only. */
	async lessonAttendance(topicId: string): Promise<{ topic_id: string; students: AttendanceRow[] }> {
		return req(`/classroom/topics/${topicId}/attendance`);
	}

	/** POST …/topics/{id}/quiz — create a DRAFT quiz on a lesson (lecturer). */
	async createQuiz(
		topicId: string,
		data: { title: string; questions: QuizQuestionDraft[]; auto_close_seconds?: number },
	): Promise<{ id: string; status: string }> {
		return req(`/classroom/topics/${topicId}/quiz`, json("POST", data));
	}

	/** GET …/topics/{id}/quiz/list — quiz index for the lesson. */
	async listQuizzes(topicId: string): Promise<{ id: string; title: string; status: string; auto_close_seconds?: number | null }[]> {
		return req(`/classroom/topics/${topicId}/quiz/list`);
	}

	/** POST …/topics/{id}/quiz/open { quiz_id } — draft → live. */
	async openQuiz(topicId: string, quizId: string): Promise<{ id: string; status: string }> {
		return req(`/classroom/topics/${topicId}/quiz/open`, json("POST", { quiz_id: quizId }));
	}

	/** POST …/topics/{id}/quiz/close { quiz_id } — live → closed (grades). */
	async closeQuiz(topicId: string, quizId: string): Promise<{ closed: boolean; graded: number }> {
		return req(`/classroom/topics/${topicId}/quiz/close`, json("POST", { quiz_id: quizId }));
	}

	/** POST …/topics/{id}/quiz/answer — students submit while live. */
	async answerQuiz(
		topicId: string,
		answers: { question_id: string; answer_index: number }[],
	): Promise<{ accepted: number }> {
		return req(`/classroom/topics/${topicId}/quiz/answer`, json("POST", { answers }));
	}

	/** GET …/topics/{id}/quiz?quiz_id= — the STUDENT payload. */
	async studentQuiz(topicId: string, quizId: string): Promise<StudentQuiz> {
		return req(`/classroom/topics/${topicId}/quiz?quiz_id=${quizId}`);
	}

	/** GET …/topics/{id}/quiz/lecturer?quiz_id= — everything + tallies. */
	async lecturerQuiz(topicId: string, quizId: string): Promise<LecturerQuiz> {
		return req(`/classroom/topics/${topicId}/quiz/lecturer?quiz_id=${quizId}`);
	}

	/** GET …/quiz/scores — per-student rollup for the lesson. */
	async quizScores(topicId: string): Promise<QuizScores> {
		return req(`/classroom/topics/${topicId}/quiz/scores`);
	}

	/** GET /classroom/calendar?from=&to= — lessons with meeting times in
	 *  the window across the caller's classroom-enabled streams. A 403
	 *  (feature off) throws with `.status = 403` so callers can hide. */
	calendar(fromIso: string, toIso: string): Promise<CalendarLesson[]> {
		const key = `${fromIso}~${toIso}`;
		const hit = this.calendarCache.get(key);
		const now = Date.now();
		if (hit && now - hit.at < CALENDAR_TTL_MS) return hit.promise;
		const promise = req<CalendarLesson[]>(
			`/classroom/calendar?from=${encodeURIComponent(fromIso)}&to=${encodeURIComponent(toIso)}`,
		).catch((err) => {
			this.calendarCache.delete(key);
			throw err;
		});
		this.calendarCache.set(key, { at: now, promise });
		if (this.calendarCache.size > 8) {
			for (const [k, v] of this.calendarCache) {
				if (now - v.at >= CALENDAR_TTL_MS) this.calendarCache.delete(k);
			}
		}
		return promise;
	}

	/** GET /classroom/me — the role-conditioned payload (single-flight +
	 *  15s TTL; failures evict so a retry is one request). A 403 rides
	 *  `err.status` when the edition is off. */
	myWork(): Promise<ClassroomMe> {
		const now = Date.now();
		if (this.meCache && now - this.meCache.at < ME_TTL_MS) return this.meCache.promise;
		const promise = req<ClassroomMe>("/classroom/me").catch((err) => {
			this.meCache = null;
			throw err;
		});
		this.meCache = { at: now, promise };
		return promise;
	}

	/** Drop the /me cache — call after a mutation that moves role data. */
	invalidateMyWork(): void {
		this.meCache = null;
	}

	/** GET /classroom/streams/{id}/dashboard — lecturer rollup
	 *  (in-flight + 20s TTL per stream; failures evict). */
	streamDashboard(streamId: string): Promise<LecturerDashboard> {
		const now = Date.now();
		const hit = this.dashboardCache.get(streamId);
		if (hit && now - hit.at < DASHBOARD_TTL_MS) return hit.promise;
		const promise = req<LecturerDashboard>(
			`/classroom/streams/${streamId}/dashboard`,
		).catch((err) => {
			this.dashboardCache.delete(streamId);
			throw err;
		});
		this.dashboardCache.set(streamId, { at: now, promise });
		if (this.dashboardCache.size > 8) {
			for (const [k, v] of this.dashboardCache) {
				if (now - v.at >= DASHBOARD_TTL_MS) this.dashboardCache.delete(k);
			}
		}
		return promise;
	}

	/** GET /classroom/topics/{id}/replay — transcript lines for the
	 *  replay player (in-flight + 60s TTL; failures evict). */
	lessonReplay(topicId: string): Promise<ReplayPayload> {
		const now = Date.now();
		const hit = this.replayCache.get(topicId);
		if (hit && now - hit.at < REPLAY_TTL_MS) return hit.promise;
		const promise = req<ReplayPayload>(
			`/classroom/topics/${topicId}/replay`,
		).catch((err) => {
			this.replayCache.delete(topicId);
			throw err;
		});
		this.replayCache.set(topicId, { at: now, promise });
		if (this.replayCache.size > 16) {
			for (const [k, v] of this.replayCache) {
				if (now - v.at >= REPLAY_TTL_MS) this.replayCache.delete(k);
			}
		}
		return promise;
	}
}

const CALENDAR_TTL_MS = 60_000;

export const classroomApi = new ClassroomApi();
