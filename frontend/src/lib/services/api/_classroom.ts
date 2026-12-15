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

async function req<T>(path: string, init?: RequestInit): Promise<T> {
	const response = await fetchWithAuth(`${API_BASE}${path}`, init);
	if (!response.ok) {
		const body = (await response.json().catch(() => ({}))) as { detail?: string };
		throw new Error(body?.detail || `Classroom request failed (${response.status})`);
	}
	return response.json() as Promise<T>;
}

const json = (method: string, body: unknown): RequestInit => ({
	method,
	headers: { "Content-Type": "application/json" },
	body: JSON.stringify(body),
});

class ClassroomApi {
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

	/** GET …/topics/{id}/quiz/scores — per-student rollup for the lesson. */
	async quizScores(topicId: string): Promise<QuizScores> {
		return req(`/classroom/topics/${topicId}/quiz/scores`);
	}
}

export const classroomApi = new ClassroomApi();
