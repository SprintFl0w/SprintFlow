/**
 * task-full-view.svelte.ts — which topic's FULL DETAIL view is open.
 *
 * The board's expand chevron opens the TaskFullView dialog (description,
 * participants, activities, fields — everything the topic has), so the
 * state lives here: ONE dialog instance mounted on the board serves every
 * card row. `null` = closed. Cards call `open(topic.id)`; the mounted
 * TaskFullView calls `close()` on dismiss.
 */
class TaskFullViewState {
	topicId = $state<string | null>(null);

	open(id: string) {
		this.topicId = id;
	}

	close() {
		this.topicId = null;
	}
}

export const taskFullView = new TaskFullViewState();
