<!--
	SprintEditModal — edit a planned/active sprint's identity (name, goal,
	window) or delete it (planned/closed only — the backend refuses the
	active sprint). Opened from the task board's sprint section header ⋯
	menu and the SprintStrip planner.

	Takes a MINIMAL planning slice (satisfied by StreamBoardState) so the
	modal stays reusable outside the stream route.
-->
<script lang="ts">
	import Modal from "$lib/components/Modal.svelte";
	import type { SprintSummary } from "$lib/types";

	/** The planning surface the modal drives — structurally satisfied by
	 *  StreamBoardState (stream-board-state.svelte.ts). */
	interface SprintPlanningApi {
		planningBusy: boolean;
		planningError: string;
		editSprint(
			sprintId: string,
			patch: { name?: string; goal?: string | null; starts_at?: string; ends_at?: string },
		): Promise<unknown>;
		deleteSprint(sprintId: string): Promise<boolean>;
	}

	let {
		sprint,
		planning,
		onclose,
	}: {
		sprint: SprintSummary | null;
		planning: SprintPlanningApi;
		onclose: () => void;
	} = $props();

	let name = $state("");
	let goal = $state("");
	let startDate = $state("");
	let endDate = $state("");
	let busy = $state(false);
	let error = $state("");
	let confirmDelete = $state(false);

	$effect(() => {
		if (!sprint) return;
		name = sprint.name;
		goal = sprint.goal ?? "";
		startDate = isoToDate(sprint.starts_at);
		endDate = isoToDate(sprint.ends_at);
		error = "";
		confirmDelete = false;
	});

	function isoToDate(iso: string): string {
		const d = new Date(iso);
		if (Number.isNaN(d.getTime())) return "";
		const p = (n: number) => String(n).padStart(2, "0");
		return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
	}

	function dateToIso(value: string, endOfDay = false): string | undefined {
		if (!value) return undefined;
		const d = new Date(`${value}T${endOfDay ? "23:59:00" : "00:00:00"}`);
		return Number.isNaN(d.getTime()) ? undefined : d.toISOString();
	}

	async function save() {
		if (!sprint || busy) return;
		// Client-side window validation (the backend double-checks): the
		// date inputs are day-granular, so compare the raw strings.
		if (startDate && endDate && endDate <= startDate) {
			error = "The end must be after the start";
			return;
		}
		busy = true;
		error = "";
		try {
			// Send ONLY what changed — untouched dates keep their original
			// timestamps (the inputs are day-granular; always-sending would
			// silently rewrite the stored instants to local midnight).
			const patch: {
				name?: string;
				goal?: string | null;
				starts_at?: string;
				ends_at?: string;
			} = {};
			if (name.trim() && name.trim() !== sprint.name) patch.name = name.trim();
			if (goal.trim() !== (sprint.goal ?? "")) patch.goal = goal.trim();
			const nextStart = dateToIso(startDate);
			if (nextStart && isoToDate(sprint.starts_at) !== startDate) patch.starts_at = nextStart;
			const nextEnd = dateToIso(endDate, true);
			if (nextEnd && isoToDate(sprint.ends_at) !== endDate) patch.ends_at = nextEnd;
			const updated = await planning.editSprint(sprint.sprint_id, patch);
			if (!updated) throw new Error(planning.planningError || "Could not update the sprint");
			onclose();
		} catch (e) {
			error = e instanceof Error ? e.message : "Could not update the sprint";
		} finally {
			busy = false;
		}
	}

	async function remove() {
		if (!sprint || busy) return;
		busy = true;
		error = "";
		try {
			const ok = await planning.deleteSprint(sprint.sprint_id);
			if (!ok) throw new Error(planning.planningError || "Could not delete the sprint");
			onclose();
		} catch (e) {
			error = e instanceof Error ? e.message : "Could not delete the sprint";
		} finally {
			busy = false;
		}
	}
</script>

{#if sprint}
<Modal open onclose={onclose}>
	<div class="sprint-edit" role="form" aria-label="Edit sprint">
		<header class="se-head">
			<span class="se-emoji">⚡</span>
			<div>
				<h3>Edit sprint</h3>
				<span class="se-status {sprint.status}">{sprint.status}</span>
			</div>
		</header>

		<label class="se-field">
			<span>Name</span>
			<input type="text" bind:value={name} maxlength="80" placeholder="Sprint name" />
		</label>

		<label class="se-field">
			<span>Goal <em>— one line, what should be true at the end?</em></span>
			<input type="text" bind:value={goal} maxlength="280" placeholder="e.g. Ship the board overhaul" />
		</label>

		<div class="se-dates">
			<label class="se-field">
				<span>Starts</span>
				<input type="date" bind:value={startDate} />
			</label>
			<label class="se-field">
				<span>Ends</span>
				<input type="date" bind:value={endDate} min={startDate} />
			</label>
		</div>

		{#if sprint.status === "active"}
			<p class="se-hint">⚡ This sprint is live — its window is editable any time, and moving the end date reschedules the automatic close.</p>
		{/if}

		{#if error}
			<p class="se-error">{error}</p>
		{/if}

		<footer class="se-actions">
			{#if sprint.status !== "active"}
				<button
					type="button"
					class="se-delete"
					class:armed={confirmDelete}
					onclick={() => (confirmDelete ? remove() : (confirmDelete = true))}
					disabled={busy}
				>
					{confirmDelete ? "Really delete?" : "Delete sprint"}
				</button>
			{/if}
			<span class="se-spacer"></span>
			<button type="button" class="se-cancel" onclick={onclose} disabled={busy}>Cancel</button>
			<button type="button" class="se-save" onclick={save} disabled={busy || !name.trim()}>
				{busy ? "Saving…" : "Save"}
			</button>
		</footer>
	</div>
</Modal>
{/if}

<style>
	.sprint-edit {
		display: flex;
		flex-direction: column;
		gap: 12px;
		min-width: 320px;
		max-width: 440px;
		/* OPAQUE popup rule (2026-10, user mandate): dialogs NEVER show the
		   page through. The Modal host is a transparent full-viewport
		   <dialog> — the wrapped panel owns its chrome, and --popover-tint
		   carries an alpha-1 base layer in every theme (classic themes fall
		   through to the already-opaque --bg-surface). This panel shipped
		   with NO background (board-through-the-dialog bug, 2026-10-28). */
		padding: 16px;
		background: var(--popover-tint, var(--bg-surface));
		border: 1px solid var(--border-default);
		border-radius: var(--rounded-xl, 12px);
		box-shadow: 0 20px 60px rgba(0, 0, 0, 0.5);
	}
	.se-head {
		display: flex;
		align-items: center;
		gap: 10px;
	}
	.se-emoji {
		font-size: 20px;
	}
	.se-head h3 {
		margin: 0;
		font-size: 14px;
		color: var(--text-primary);
	}
	.se-status {
		font-size: 9px;
		font-weight: var(--font-bold, 700);
		text-transform: uppercase;
		letter-spacing: 0.06em;
		border-radius: 4px;
		padding: 1px 6px;
		margin-left: 6px;
	}
	.se-status.active { color: #fff; background: var(--status-completed, #34d399); }
	.se-status.planned { color: var(--text-primary); background: var(--bg-highlight); }
	.se-status.closed { color: var(--text-tertiary); background: var(--bg-highlight); }

	.se-field {
		display: flex;
		flex-direction: column;
		gap: 4px;
		font-size: 11px;
		color: var(--text-secondary);
	}
	.se-field em {
		color: var(--text-tertiary);
		font-style: normal;
	}
	.se-field input {
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-primary);
		font-size: 12px;
		padding: 6px 9px;
		outline: none;
	}
	.se-field input:focus {
		border-color: var(--accent);
	}
	.se-dates {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 10px;
	}
	.se-hint {
		margin: 0;
		font-size: 10.5px;
		line-height: 1.45;
		color: var(--text-tertiary);
	}
	.se-error {
		margin: 0;
		font-size: 11px;
		color: var(--status-blocked);
	}
	.se-actions {
		display: flex;
		align-items: center;
		gap: 8px;
		margin-top: 4px;
	}
	.se-spacer {
		flex: 1;
	}
	.se-actions button {
		border: 1px solid var(--border-default);
		background: transparent;
		color: var(--text-secondary);
		border-radius: 6px;
		font-size: 11.5px;
		font-weight: var(--font-semibold, 600);
		padding: 6px 14px;
		cursor: pointer;
	}
	.se-actions button:hover:not(:disabled) {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}
	.se-actions button:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}
	.se-save {
		background: var(--accent) !important;
		border-color: var(--accent) !important;
		color: #fff !important;
	}
	.se-save:hover:not(:disabled) {
		background: var(--accent-hover, var(--accent)) !important;
	}
	.se-delete {
		color: var(--status-blocked) !important;
		border-color: var(--status-blocked) !important;
	}
	.se-delete.armed {
		background: var(--status-blocked) !important;
		color: #fff !important;
	}

	/* Mobile (≤767px): the panel becomes the full-screen sheet (Modal's
	   host rule flattens radius/shadow) — drop the border line too, like
	   Dialog.svelte's sheet. */
	@media (max-width: 767px) {
		.sprint-edit {
			min-width: 0;
			border: none;
			border-radius: 0;
		}
	}
</style>
