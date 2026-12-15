import { browser } from "$app/environment";
import { writable } from "svelte/store";

export type ComposerMode = "compact" | "fluid";

const KEY = "sprintflow-composer-mode";

/** Shared composer layout mode — one preference across chat + lobby. */
export const composerMode = writable<ComposerMode>(
	browser && localStorage.getItem(KEY) === "fluid" ? "fluid" : "compact",
);

export function toggleComposerMode(): void {
	composerMode.update((mode) => {
		const next: ComposerMode = mode === "compact" ? "fluid" : "compact";
		if (browser) localStorage.setItem(KEY, next);
		return next;
	});
}
