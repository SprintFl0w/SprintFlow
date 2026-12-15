/**
 * Direct-message policy — the client's single copy of the server's decision.
 *
 * `GET /api/dms/policy` returns the SAME evaluation the write endpoints
 * enforce (`app/domain/dms/policy.py::decide_dm`), so hiding an affordance
 * here can never drift from the 403 the server would have returned. Two
 * knobs feed it: the org-wide switch (superuser) and any team's own switch
 * (team admin) — `source` names which one refused.
 *
 * ⚠️ Only OPENING a thread and POSTING are refused; READING is never revoked.
 * So a denied policy must hide/disable the compose affordances and explain
 * itself — it must never hide the DM list or an already-open thread.
 *
 * Defaults to ALLOWED while loading/unresolved: both switches default ON, so
 * the common case is "messaging works", and gating the other way would flash
 * the whole DM surface out of the sidebar on every boot.
 *
 * Svelte 5 runes module — `state` is reactive via $state, consumers read it
 * through the exported singleton's getters.
 */
import { dmsApi, type DmPolicy } from "$lib/services/api";

const state = $state<{
	allowed: boolean;
	reason: string | null;
	source: DmPolicy["source"];
	loading: boolean;
}>({ allowed: true, reason: null, source: null, loading: false });

let loaded = false;
let inflight: Promise<void> | null = null;

function apply(decision: DmPolicy | null | undefined): void {
	if (!decision || typeof decision.allowed !== "boolean") return;
	state.allowed = decision.allowed;
	state.reason = decision.reason ?? null;
	state.source = decision.source ?? null;
	loaded = true;
}

async function fetchPolicy(): Promise<void> {
	state.loading = true;
	try {
		apply(await dmsApi.policy());
	} catch (e) {
		// unresolved — keep the permissive default; a real refusal still
		// arrives as a 403 on open/post and those surface the server reason
		console.warn("[dm-policy] load failed:", e);
	} finally {
		state.loading = false;
	}
}

export const dmPolicy = {
	get allowed(): boolean {
		return state.allowed;
	},
	get reason(): string | null {
		return state.reason;
	},
	get source(): DmPolicy["source"] {
		return state.source;
	},
	get loading(): boolean {
		return state.loading;
	},

	/** Fetch once per page load; concurrent callers share one request. */
	load(): Promise<void> {
		if (loaded) return Promise.resolve();
		if (!inflight) inflight = fetchPolicy().finally(() => (inflight = null));
		return inflight;
	},

	/** Re-read after a settings change (org switch or team switch). */
	refresh(): Promise<void> {
		loaded = false;
		if (!inflight) inflight = fetchPolicy().finally(() => (inflight = null));
		return inflight;
	},

	/**
	 * Write-through from a response that already carries the decision —
	 * `GET /api/dms` embeds the caller's policy, so the sidebar learns the
	 * policy from its existing list request without a second round trip.
	 */
	apply(policy: DmPolicy | null | undefined): void {
		apply(policy);
	},
};
