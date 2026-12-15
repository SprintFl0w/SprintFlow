/**
 * Stream custom status vocabularies — client-side cache.
 *
 * A stream MAY define its own status workflow (`stream.statuses`, settable
 * via the streams API). Components resolve status labels/emoji/colors and
 * picker options through this store: custom values win, global fallbacks
 * (emoji-utils STATUS_META) apply when the stream has no workflow.
 *
 * Svelte 5 runes module: `byId` is deeply reactive via $state.
 */
import { streamsApi } from "$lib/services/api";
import type { StreamStatusDef } from "$lib/types";

const byId = $state<Record<string, StreamStatusDef[] | null>>({});
let loaded = false;
let pending: Promise<void> | null = null;

export const streamStatuses = {
	/** Custom workflow for a stream, or null when none/global. */
	get(streamId: string | null | undefined): StreamStatusDef[] | null {
		if (!streamId) return null;
		const value = byId[streamId];
		return value === undefined ? null : value;
	},

	/**
	 * Kick off (once) the bulk load of all streams' workflows. Safe to call
	 * from many components — the fetch is shared. On failure it schedules
	 * one delayed retry (the post-login request burst can transiently fail
	 * proxied requests); later callers re-arm it since `loaded` stays false.
	 */
	ensure(): Promise<void> {
		if (loaded) return Promise.resolve();
		if (!pending) {
			pending = (async () => {
				try {
					const streams = await streamsApi.getAll();
					const next: Record<string, StreamStatusDef[] | null> = {};
					for (const s of streams) next[s.id] = s.statuses ?? null;
					for (const key of Object.keys(byId)) delete byId[key];
					Object.assign(byId, next);
					loaded = true;
				} catch {
					setTimeout(() => {
						pending = null;
						void streamStatuses.ensure();
					}, 2000);
				} finally {
					pending = null;
				}
			})();
		}
		return pending;
	},

	/** Write-through update after editing a stream's workflow. */
	set(streamId: string, statuses: StreamStatusDef[] | null) {
		byId[streamId] = statuses ?? null;
		loaded = true;
	},

	/** Drop the cache (e.g. after stream create/delete). */
	invalidate() {
		loaded = false;
		for (const key of Object.keys(byId)) delete byId[key];
	},
};
