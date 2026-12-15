/**
 * features.svelte.ts — feature-flag client state (community edition).
 *
 * One boot fetch of GET /api/features (the server is the enforcement
 * authority — these flags only HIDE surfaces); every gated UI reads
 * `featureFlags.sprintsDisabled` etc. Refresh after superuser toggles
 * (or call `refresh()` on the settings page after a save).
 *
 * Timesheet, points and payroll are ENTERPRISE-ONLY: their flags default
 * to false and the community server never serves them.
 */
import { browser } from "$app/environment";
import { featuresApi } from "$lib/services/api";
import type { FeatureFlags } from "$lib/types";

const DEFAULTS: FeatureFlags = {
	// Enterprise-only surfaces — always off in the community edition.
	timesheet: false,
	points: false,
	payroll: false,
	template: "default",
	sprintsDisabled: false,
	// classroom is an EDITION module — default OFF (opt-in per deployment)
	classroom: false,
};

class FeatureFlagsStore {
	flags = $state<FeatureFlags>({ ...DEFAULTS });
	loaded = $state(false);

	#fetching: Promise<void> | null = null;

	/** idempotent boot fetch — safe to call from several surfaces. */
	refresh(): Promise<void> {
		if (!browser) return Promise.resolve();
		if (this.#fetching) return this.#fetching;
		this.#fetching = (async () => {
			try {
				this.flags = { ...DEFAULTS, ...(await featuresApi.get()) };
				this.loaded = true;
			} catch {
				/* flags are best-effort — defaults keep the UI whole */
				this.loaded = true;
			} finally {
				this.#fetching = null;
			}
		})();
		return this.#fetching;
	}

	isEnabled(name: keyof FeatureFlags): boolean {
		return this.flags[name] !== false;
	}

	/** The workspace edition ('vanilla' | 'default' | 'enterprise'). */
	get template(): string {
		return this.flags.template ?? "default";
	}

	/** True when the workspace runs the Vanilla edition (simple streams/topics only). */
	get isVanilla(): boolean {
		return this.template === "vanilla";
	}

	/** The org-wide sprint gate — when ON, sprints are off for EVERY stream. */
	get sprintsDisabled(): boolean {
		return this.flags.sprintsDisabled === true;
	}

	/** Classroom Edition module — opt-in; hides every classroom surface. */
	get classroomEnabled(): boolean {
		return this.flags.classroom === true;
	}

	/** Optimistic local set (the server response is the truth). */
	apply(flags: FeatureFlags): void {
		this.flags = { ...flags };
		this.loaded = true;
	}
}

export const featureFlags = new FeatureFlagsStore();
