/**
 * vocabulary.ts — L1 label layer (classroom edition).
 *
 * One map, keyed by surface role. When the workspace edition is classroom
 * the UI shows education words for the SAME entities — no routes, no
 * payloads, nothing structural changes. Default (null) falls back to the
 * core word everywhere, so non-classroom deployments render exactly as
 * before.
 */

import { featureFlags } from "$lib/services/features.svelte";

const CLASSROOM_TERMS: Record<string, string> = {
	// entity names (sentence case)
	stream: "Course",
	streams: "Courses",
	task: "Lesson item",
	tasks: "Lessons",
	subtask: "Assignment",
	subtasks: "Assignments",
	lesson: "Lecture",
	call: "Lecture",
	lobby: "Announcements",
	poll: "Quiz",
	doc: "Handout",
	docs: "Handouts",
	owner: "Lecturer",
	member: "Student",
	subscriber: "Student",
	note: "Draft",
	notebook: "Notebook",
	// phrases
	backlog: "Upcoming work",
	checkin: "Attendance",
	"add task": "Add assignment",
	"new task": "New assignment",
};

const DEFAULT_TERMS: Record<string, string> = {};

/** The active term map (classroom map only when the edition is on). */
function activeTerms(): Record<string, string> {
	return featureFlags.classroomEnabled ? CLASSROOM_TERMS : DEFAULT_TERMS;
}

/** The classroom word for a core term, or the input when unmapped. */
export function term(key: string): string {
	return activeTerms()[key] ?? key;
}

/** Capitalize the first letter — for sentence-start placements. */
export function Term(key: string): string {
	const t = term(key);
	return t.charAt(0).toUpperCase() + t.slice(1);
}

/** True when the classroom vocabulary is active. */
export function isClassroomVocabulary(): boolean {
	return featureFlags.classroomEnabled;
}
