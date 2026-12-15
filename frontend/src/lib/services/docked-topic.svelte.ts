import type { Topic } from "$lib/types";

/**
 * docked-topic — the single topic docked into the right user panel's
 * "Topic" tab (the tabbed dock: Topic / Users / Activities, CallDock at
 * the bottom). Minimalist: one dock at a time — docking a topic replaces
 * the previous dock; Undock clears it. Docking lives in
 * `dockedTopic.dock(topic)` (topic header accordion) and the panel opens
 * on the Topic tab via `openUserListTab("topic")` (user-list store).
 */
const state = $state<{ topic: Topic | null }>({ topic: null });

export const dockedTopic = {
	get topic(): Topic | null {
		return state.topic;
	},
	dock(t: Topic) {
		state.topic = t;
	},
	undock() {
		state.topic = null;
	},
};
