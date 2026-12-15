/**
 * _notes.ts — self-note ("Note to self") API.
 *
 * Self-notes are the DM-mode note topics: private threads living in the
 * hidden DM host stream with reporter == assignee == owner. In-stream notes
 * are plain topics (topic_type "note") fetched through topicsApi.getAll's
 * includeNotes variant — they never come from here.
 */

import { fetchWithAuth, API_BASE } from "./_client";

/** One self-note row as the sidebar's NOTES section renders it. */
export interface SelfNote {
	topic_id: string;
	stream_id: string;
	subject: string;
	topic_type: string;
	last_activity_at: string | null;
	created_at: string | null;
}

export const notesApi = {
	/** All of the caller's self-note threads, newest activity first. */
	async listSelf(): Promise<SelfNote[]> {
		const response = await fetchWithAuth(`${API_BASE}/notes/self`);
		if (!response.ok) {
			throw new Error(`Failed to load self-notes (${response.status})`);
		}
		const data = await response.json();
		return data.items ?? [];
	},

	/** Add one more self-note thread ("add multiple sections"). */
	async createSelf(subject?: string): Promise<{ topic_id: string; stream_id: string; subject: string }> {
		const response = await fetchWithAuth(`${API_BASE}/notes/self`, {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify(subject?.trim() ? { subject: subject.trim() } : {}),
		});
		if (!response.ok) {
			throw new Error(`Failed to create the note (${response.status})`);
		}
		return response.json();
	},
};
