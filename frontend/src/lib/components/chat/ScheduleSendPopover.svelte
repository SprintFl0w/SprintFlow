<!--
	ScheduleSendPopover — the schedule-send popover for the chat composer.

	Rendered by ChatComposer inside the composer's `leading` snippet, so the
	panel (position:absolute) anchors to the composer pill (.input-container,
	position:relative) and opens ABOVE it. Two tabs:

	  Schedule   — pick a datetime (+ recurrence) for the current draft.
	               Attachments cannot ride a scheduled send (v1): with staged
	               files but no text the form disables with a hint.
	  Scheduled  — this topic's pending scheduled sends; cancel removes the
	               row optimistically and restores it if the API refuses.

	Fetches the pending list when the popover opens and refreshes after
	every create/cancel; the pending count is bound upward for the
	composer's "⏰ N" badge. Closes on outside click / Esc.
-->
<script lang="ts">
	import { scheduleApi, type ScheduledMessage } from "$lib/services/api";
	import { isoChipTitle } from "$lib/utils/date-chip";

	interface Props {
		topicId: string;
		/** Open state — two-way (outside click / Esc close it). */
		open?: boolean;
		/** Tab shown on open — the clock button opens "schedule", the
		 *  ⏰ badge opens "scheduled". */
		tab?: "schedule" | "scheduled";
		/** Current composer draft (getter — stays reactive). */
		draft: () => string;
		/** Staged/uploading attachment count (getter — stays reactive). */
		stagedCount?: () => number;
		/** The button that toggles the popover — outside clicks on it are
		 *  ignored so the button keeps toggling itself. */
		trigger?: HTMLElement | null;
		/** Pending count sync — powers the composer's ⏰ badge. */
		pendingCount?: number;
		/** Fired after a successful schedule (ISO time) — the composer
		 *  clears its draft and flashes the transient confirmation. */
		onScheduled?: (scheduledAtIso: string) => void;
	}

	let {
		topicId,
		open = $bindable(false),
		tab = $bindable<"schedule" | "scheduled">("schedule"),
		draft,
		stagedCount = () => 0,
		trigger = null,
		pendingCount = $bindable(0),
		onScheduled,
	}: Props = $props();

	// ── Schedule form state ─────────────────────────────────────────────
	let when = $state(""); // datetime-local value (local time)
	let minWhen = $state(""); // min = now, anchored when the panel opens
	let recurrence = $state("");
	let scheduling = $state(false);
	let error = $state("");

	// ── Scheduled tab state ─────────────────────────────────────────────
	let pending = $state<ScheduledMessage[]>([]);
	let loading = $state(false);
	let panel = $state<HTMLDivElement | null>(null);

	const RECURRENCE_LABELS: Record<string, string> = {
		daily: "Daily",
		weekly: "Weekly",
		weekdays: "Weekdays (Mon–Fri)",
		monthly: "Monthly",
	};

	// Pending rows, soonest first (filter copies — the sort never touches
	// the `pending` source array).
	const pendingRows = $derived(
		pending
			.filter((m) => m.status === "pending")
			.sort((a, b) => a.scheduled_at.localeCompare(b.scheduled_at)),
	);

	const draftText = $derived(draft().trim());
	const staged = $derived(stagedCount());
	const hasDraft = $derived(draftText.length > 0);
	const draftPreview = $derived(collapse(draftText, 80));
	const canSchedule = $derived(hasDraft && !!when && !scheduling);

	/** Disabled hint under the form — the composer-empty cases reuse the
	 *  sendable pattern (draft OR staged attachments, as the send button). */
	const scheduleHint = $derived.by(() => {
		if (hasDraft && !when) return "Pick a date and time";
		if (hasDraft) return "";
		return staged > 0
			? "Attachments can't be scheduled yet — write a message"
			: "Write a message to schedule a send";
	});

	function collapse(text: string, max: number): string {
		const t = text.replace(/\s+/g, " ").trim();
		return t.length > max ? `${t.slice(0, max)}…` : t;
	}

	function pad(n: number): string {
		return String(n).padStart(2, "0");
	}

	/** datetime-local value in LOCAL time (toISOString would shift UTC). */
	function toLocalInput(d: Date): string {
		return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
	}

	function recurrenceLabel(r: string | null): string {
		return (r && RECURRENCE_LABELS[r]) || "";
	}

	// ── Fetch / refresh ─────────────────────────────────────────────────
	async function refresh(): Promise<void> {
		loading = true;
		try {
			pending = await scheduleApi.listMessages(topicId);
			// Nothing pending → the Scheduled tab has nothing to show.
			if (pendingRows.length === 0) tab = "schedule";
		} catch {
			error = "Failed to load scheduled messages";
		} finally {
			loading = false;
		}
		pendingCount = pendingRows.length;
	}

	// Prefill the datetime (now + 10 min) once per open so the Schedule
	// button is immediately usable; cleared again after a successful send.
	$effect(() => {
		if (!open || when) return;
		when = toLocalInput(new Date(Date.now() + 10 * 60 * 1000));
	});

	// On open: anchor min=now and fetch the pending list (also refetches
	// if the topic changes while open). The fetch's state writes happen
	// after the await — outside this effect's dependency tracking.
	$effect(() => {
		if (!open) return;
		error = "";
		minWhen = toLocalInput(new Date());
		void refresh();
	});

	// ── Outside click / Esc ─────────────────────────────────────────────
	$effect(() => {
		if (!open) return;
		const onDown = (event: PointerEvent) => {
			const target = event.target as Node;
			if (panel?.contains(target)) return;
			if (trigger?.contains(target)) return; // the clock button toggles
			open = false;
		};
		document.addEventListener("pointerdown", onDown, true);
		return () => document.removeEventListener("pointerdown", onDown, true);
	});

	function handleWindowKeydown(event: KeyboardEvent) {
		if (!open || event.key !== "Escape") return;
		open = false;
	}

	// ── Actions ─────────────────────────────────────────────────────────
	async function schedule(): Promise<void> {
		if (!canSchedule || !when) return;
		const at = new Date(when);
		if (Number.isNaN(at.getTime())) {
			error = "Pick a valid date and time";
			return;
		}
		scheduling = true;
		error = "";
		try {
			await scheduleApi.createMessage({
				topic_id: topicId,
				content: draftText,
				scheduled_at: at.toISOString(),
				recurrence: recurrence || null,
			});
			when = "";
			recurrence = "";
			await refresh(); // badge count is current BEFORE the popover closes
			onScheduled?.(at.toISOString());
		} catch (e: any) {
			error = e?.message || "Failed to schedule the message";
		} finally {
			scheduling = false;
		}
	}

	async function cancelRow(message: ScheduledMessage): Promise<void> {
		const index = pending.findIndex((m) => m.id === message.id);
		if (index < 0) return;
		// Optimistic removal — restore at the same spot if the API refuses.
		pending = pending.filter((m) => m.id !== message.id);
		pendingCount = Math.max(0, pendingCount - 1);
		try {
			await scheduleApi.cancelMessage(message.id);
		} catch (e: any) {
			if (!pending.some((m) => m.id === message.id)) {
				const restored = [...pending];
				restored.splice(index, 0, message);
				pending = restored;
			}
			pendingCount = pendingRows.length;
			error = e?.message || "Failed to cancel the scheduled message";
			return;
		}
		await refresh();
	}
</script>

<svelte:window onkeydown={handleWindowKeydown} />

{#if open}
	<div class="sched-panel" bind:this={panel} role="dialog" aria-label="Schedule send">
		{#if pendingRows.length > 0}
			<div class="sched-tabs" role="tablist">
				<button
					class="sched-tab"
					class:active={tab === "schedule"}
					role="tab"
					aria-selected={tab === "schedule"}
					onclick={() => (tab = "schedule")}
				>
					Schedule
				</button>
				<button
					class="sched-tab"
					class:active={tab === "scheduled"}
					role="tab"
					aria-selected={tab === "scheduled"}
					onclick={() => (tab = "scheduled")}
				>
					Scheduled ({pendingRows.length})
				</button>
			</div>
		{/if}

		{#if tab === "scheduled"}
			{#if loading && pendingRows.length === 0}
				<div class="sched-empty">Loading…</div>
			{:else if pendingRows.length === 0}
				<div class="sched-empty">No scheduled sends</div>
			{:else}
				<div class="sched-list">
					{#each pendingRows as row (row.id)}
						<div class="sched-row">
							<div class="sched-row-main">
								<div class="sched-row-top">
									{#if row.sender_type === "bot"}
										<span class="sched-author">Sprinty</span>
									{/if}
									<span class="sched-when" title={isoChipTitle(row.scheduled_at)}>{new Date(row.scheduled_at).toLocaleString()}</span>
								</div>
								<div class="sched-content" title={row.content}>{collapse(row.content, 60)}</div>
								{#if recurrenceLabel(row.recurrence)}
									<div class="sched-repeat">{recurrenceLabel(row.recurrence)}</div>
								{/if}
							</div>
							<button
								class="sched-cancel"
								onclick={() => cancelRow(row)}
								aria-label="Cancel scheduled send"
								title="Cancel scheduled send"
							>
								<i class="ph ph-x"></i>
							</button>
						</div>
					{/each}
				</div>
			{/if}
		{:else}
			<div class="sched-form">
				<label class="sched-field">
					<span class="sched-label">Send at</span>
					<input type="datetime-local" bind:value={when} min={minWhen} />
				</label>
				<label class="sched-field">
					<span class="sched-label">Repeat</span>
					<select bind:value={recurrence}>
						<option value="">Does not repeat</option>
						<option value="daily">Daily</option>
						<option value="weekly">Weekly</option>
						<option value="weekdays">Weekdays (Mon–Fri)</option>
						<option value="monthly">Monthly</option>
					</select>
				</label>
				<div class="sched-preview" title={draftText}>
					{#if hasDraft}
						“{draftPreview}”
					{:else if staged > 0}
						📎 {staged} attachment{staged === 1 ? "" : "s"} staged
					{:else}
						Nothing to schedule yet
					{/if}
				</div>
				{#if scheduleHint}
					<div class="sched-hint">{scheduleHint}</div>
				{/if}
				<button class="sched-confirm" onclick={schedule} disabled={!canSchedule}>
					{scheduling ? "Scheduling…" : "Schedule"}
				</button>
			</div>
		{/if}

		{#if error}
			<!-- API refusals (time in the past, load/cancel failures) — shows
			     on BOTH tabs so a failed cancel is explained where it happened -->
			<div class="sched-error" role="alert">{error}</div>
		{/if}
	</div>
{/if}

<style>
	/* Anchors to the composer pill (.input-container, position:relative —
	   the nearest positioned ancestor of the leading snippet). Opens ABOVE
	   the pill; the composer overlay already stacks above the feed. */
	.sched-panel {
		position: absolute;
		bottom: calc(100% + 10px);
		left: 0;
		z-index: 5;
		width: 320px;
		max-width: min(340px, calc(100vw - 48px));
		display: flex;
		flex-direction: column;
		gap: 8px;
		/* OPAQUE popup rule (2026-10 user mandate): --bg-elevated is
		   translucent on frost/glass themes (alpha .58 on obsidian-glass),
		   so the chat behind bled through and the QA contrast complaint
		   came from there. Consume the shared --popover-tint token — its
		   base layer is alpha 1 in every theme — like every other popup;
		   inert on classic themes, where the token is undefined and the
		   fallback keeps today's --bg-elevated. The frost-base override
		   list paints the same opaque pane for html[data-frost]. */
		background: var(--popover-tint, var(--bg-elevated));
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		box-shadow: 0 12px 32px rgba(0, 0, 0, 0.4);
		padding: 10px;
		animation: sched-panel-in 0.14s ease-out;
	}
	@keyframes sched-panel-in {
		from { opacity: 0; transform: translateY(4px); }
		to { opacity: 1; transform: translateY(0); }
	}

	/* ── Tabs ── */
	.sched-tabs {
		display: flex;
		gap: 2px;
		border-bottom: 1px solid var(--border-subtle);
		padding-bottom: 6px;
	}
	.sched-tab {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		font-size: 10.5px;
		padding: 3px 8px;
		border-radius: 6px;
		cursor: pointer;
		transition: all 0.15s;
	}
	.sched-tab:hover {
		color: var(--text-primary);
		background: var(--bg-highlight);
	}
	.sched-tab.active {
		color: var(--accent);
		background: var(--bg-highlight);
		font-weight: 600;
	}

	/* ── Schedule form ── */
	.sched-form {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.sched-field {
		display: flex;
		flex-direction: column;
		gap: 3px;
	}
	.sched-label {
		font-size: 9.5px;
		/* --text-secondary, not tertiary: 9.5px uppercase meta text must stay
		   ≥4.5:1 on the opaque popup base in every theme (QA readability). */
		color: var(--text-secondary);
		text-transform: uppercase;
		letter-spacing: 0.04em;
	}
	.sched-field input,
	.sched-field select {
		width: 100%;
		box-sizing: border-box;
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-primary);
		font-family: inherit;
		font-size: 11.5px;
		padding: 5px 7px;
		outline: none;
	}
	.sched-field input:focus,
	.sched-field select:focus {
		border-color: var(--border-focus);
	}

	/* Draft preview — first ~80 chars, or the staged-attachments note. */
	.sched-preview {
		font-size: 10.5px;
		color: var(--text-secondary);
		background: var(--bg-deep);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		padding: 5px 7px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.sched-hint {
		font-size: 10px;
		color: var(--text-tertiary);
	}
	.sched-error {
		font-size: 10px;
		color: var(--status-blocked);
	}

	.sched-confirm {
		background: var(--accent);
		color: white;
		border: none;
		border-radius: 8px;
		font-size: 11px;
		font-weight: 600;
		padding: 7px 10px;
		cursor: pointer;
		transition: all 0.15s;
	}
	.sched-confirm:hover:not(:disabled) {
		background: var(--accent-hover);
	}
	.sched-confirm:disabled {
		opacity: 0.45;
		cursor: not-allowed;
	}

	/* ── Scheduled list ── */
	.sched-list {
		display: flex;
		flex-direction: column;
		gap: 2px;
		max-height: 240px;
		overflow-y: auto;
	}
	.sched-row {
		display: flex;
		align-items: flex-start;
		gap: 6px;
		padding: 6px;
		border-radius: 6px;
	}
	.sched-row:hover {
		background: var(--bg-highlight);
	}
	.sched-row-main {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	.sched-row-top {
		display: flex;
		align-items: center;
		gap: 6px;
		min-width: 0;
	}
	.sched-author {
		font-size: 9px;
		font-weight: 600;
		line-height: 14px;
		color: var(--accent);
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 0 6px;
		flex-shrink: 0;
	}
	.sched-when {
		font-size: 9.5px;
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.sched-content {
		font-size: 11px;
		color: var(--text-primary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.sched-repeat {
		font-size: 9.5px;
		color: var(--text-tertiary);
	}
	.sched-cancel {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		width: 20px;
		height: 20px;
		display: grid;
		place-items: center;
		border-radius: 50%;
		font-size: 12px;
		flex-shrink: 0;
		transition: all 0.15s;
	}
	.sched-cancel:hover {
		color: var(--status-blocked);
		background: var(--bg-highlight);
	}
	.sched-empty {
		font-size: 10.5px;
		color: var(--text-tertiary);
		padding: 8px 4px;
	}
	@media (max-width: 767px) {
		.sched-panel { max-height: calc(100dvh - 100px); overflow-y: auto; overscroll-behavior: contain; }
		.sched-preview, .sched-content {
			white-space: normal;
			overflow-wrap: anywhere;
		}
		.sched-cancel { width: var(--tap-min, 40px); height: var(--tap-min, 40px); }
		.sched-tab, .sched-confirm { min-height: var(--tap-min, 40px); }
		.sched-error { overflow-wrap: anywhere; }
	}
</style>
