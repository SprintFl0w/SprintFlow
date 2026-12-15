import { writable } from "svelte/store";

/**
 * Store for managing topic list refetching in the Sidebar
 * Debounces and coordinates refetches to prevent redundant API calls
 */

interface TopicListStore {
	// Stream IDs that need refetching
	streamsNeedingRefetch: Set<string>;

	// Debounce timers
	refetchTimers: Record<string, number>;

	// Minimum time between refetches (ms)
	MIN_REFETCH_INTERVAL: number;
}

function createTopicListStore() {
	const { subscribe, update } = writable<TopicListStore>({
		streamsNeedingRefetch: new Set(),
		refetchTimers: {},
		MIN_REFETCH_INTERVAL: 2000, // 2 seconds
	});

	return {
		subscribe,

		/**
		 * Mark a stream as needing refetch
		 * Debounces to prevent rapid-fire API calls
		 */
		markForRefetch(streamId: string) {
			update((store) => {
				// Clear existing timer if any
				if (store.refetchTimers[streamId]) {
					clearTimeout(store.refetchTimers[streamId]);
				}

				// Add to set
				const newSet = new Set(store.streamsNeedingRefetch);
				newSet.add(streamId);

				// Set new timer
				const timer = window.setTimeout(() => {
					update((s) => {
						const timers = { ...s.refetchTimers };
						delete timers[streamId];
						return { ...s, refetchTimers: timers };
					});
				}, store.MIN_REFETCH_INTERVAL);

				return {
					...store,
					streamsNeedingRefetch: newSet,
					refetchTimers: {
						...store.refetchTimers,
						[streamId]: timer,
					},
				};
			});
		},

		/**
		 * Clear refetch flag for a stream
		 * Call this after successful refetch
		 */
		clearRefetch(streamId: string) {
			update((store) => {
				const newSet = new Set(store.streamsNeedingRefetch);
				newSet.delete(streamId);

				// Clear timer if exists
				if (store.refetchTimers[streamId]) {
					clearTimeout(store.refetchTimers[streamId]);
				}

				const timers = { ...store.refetchTimers };
				delete timers[streamId];

				return {
					...store,
					streamsNeedingRefetch: newSet,
					refetchTimers: timers,
				};
			});
		},
	};
}

export const topicListStore = createTopicListStore();
