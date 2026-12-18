<script lang="ts">
	/**
	 * SprintStrip — the stream header's sprint surface (2026-10 planner
	 * rework). Shows the ACTIVE sprint as before, PLUS the sprint planning
	 * surface: upcoming (planned) sprints with their window/goal, "▶ Start"
	 * to activate one, edit/delete, and "+ Plan sprint" to prepare the next
	 * sprint without starting it.
	 *
	 * When a board state is passed (the stream page passes its board), all
	 * planning actions ride the board (so group pages + stats refresh); the
	 * fallback path calls the API directly for standalone mounts.
	 */
	import { goto } from "$app/navigation";
	import { topicsApi } from "$lib/services/api";
	import { confirmDialog } from "$lib/services/dialogs.svelte";
	import OptionMenu, { type OptionMenuItem } from "$lib/components/OptionMenu.svelte";
	import Select from "$lib/components/Select.svelte";
	import SprintEditModal from "$lib/components/SprintEditModal.svelte";
	import { viewport } from "$lib/utils/viewport.svelte";
	import type { SprintStats, SprintSummary } from "$lib/types";
	import { isoRangeTitle } from "$lib/utils/date-chip";

	/** The planning surface SprintStrip drives — structurally satisfied by
	 *  StreamBoardState (stream route); the API-only fallback is used when
	 *  no board is passed. */
	interface SprintPlanningApi {
		planningBusy: boolean;
		planningError: string;
		planSprint(name: string, startsAt: string, endsAt: string, goal?: string | null): Promise<unknown>;
		activateSprint(sprintId: string): Promise<unknown>;
		editSprint(
			sprintId: string,
			patch: { name?: string; goal?: string | null; starts_at?: string; ends_at?: string },
		): Promise<unknown>;
		deleteSprint(sprintId: string): Promise<boolean>;
		closeSprint(sprintId: string, nextSprintId: string | null): Promise<unknown>;
		/** Sprint scope-doc unread (2026-11) — present on the stream page's
		 *  board state; the standalone fallback shows no doc badges. */
		sprintDocUnread?(docTopicId: string): { count: number; mention: boolean };
	}

	interface Props {
		streamId: string;
		/** The stream page's board state — planning actions refresh it. */
		board?: SprintPlanningApi | null;
		/** Stream owner / superuser (2026-11) — the sprint-automation
		 *  toggles are a lead-level lever and render only for managers. */
		canManage?: boolean;
		/** Stream-level kill switch (2026-11-16) — the STREAM row's flag;
		 *  an ACTIVE sprint's stats payload overrides via
		 *  `sprint.sprints_disabled` (both spellings of "off" count). */
		sprintsDisabled?: boolean;
	}

	let { streamId, board = null, canManage = false, sprintsDisabled = false }: Props = $props();

	let sprint = $state<SprintStats | null>(null);
	let plannedSprints = $state<SprintSummary[]>([]);
	let loading = $state(true);
	let busy = $state(false);
	let showPlanForm = $state(false);
	let showPlanned = $state(false);
	let newName = $state("");
	let newGoal = $state("");
	/** Sprint window configuration (2026-10 rework): free DATE inputs —
	 *  presets never fit every team. The length select is a quick-fill
	 *  that moves the end; the dates themselves stay freely editable. */
	let newDays = $state(14);
	let newStartDate = $state("");
	let newEndDate = $state("");
	let error = $state<string | null>(null);
	let editSprintRow: SprintSummary | null = $state(null);

	/** Sprints are OFF for this stream: the stream row's switch, or the
	 *  active sprint's live stats (they ride every stats payload). */
	const sprintsOff = $derived(sprintsDisabled === true || sprint?.sprints_disabled === true);

	function toDateInput(d: Date): string {
		const p = (n: number) => String(n).padStart(2, "0");
		return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
	}

	/** Local date input → full ISO instant (end of day for window ends). */
	function dateInputToIso(value: string, endOfDay = false): string | undefined {
		if (!value) return undefined;
		const d = new Date(`${value}T${endOfDay ? "23:59:00" : "00:00:00"}`);
		return Number.isNaN(d.getTime()) ? undefined : d.toISOString();
	}

	async function load() {
		loading = true;
		try {
			sprint = await topicsApi.currentSprint(streamId);
			const list = await topicsApi.listSprints(streamId);
			plannedSprints = list
				.filter((s) => s.status === "planned")
				.sort((a, b) => new Date(a.starts_at).getTime() - new Date(b.starts_at).getTime());
		} catch (e) {
			console.error("Failed to load sprint:", e);
			sprint = null;
		} finally {
			loading = false;
		}
	}

	// Reload when the stream changes
	$effect(() => {
		if (streamId) {
			load();
			showPlanForm = false;
		}
	});

	// Realtime: sprint lifecycle events trigger refetch (REST is source of truth)
	$effect(() => {
		let cleanup = () => {};
		(async () => {
			const { wsService } = await import("$lib/services/websocket");
			const refetch = () => load();
			wsService.on("sprint.started", refetch);
			wsService.on("sprint.updated", refetch);
			wsService.on("sprint.closed", refetch);
			wsService.on("sprint.planned", refetch);
			wsService.on("sprint.deleted", refetch);
			cleanup = () => {
				wsService.off("sprint.started", refetch);
				wsService.off("sprint.updated", refetch);
				wsService.off("sprint.closed", refetch);
				wsService.off("sprint.planned", refetch);
				wsService.off("sprint.deleted", refetch);
			};
		})();
		return () => cleanup();
	});

	function suggestName(): string {
		// Default sprint name (2026-10): the sprint's own window —
		// "Sprint Oct 23 - Nov 6" (matches the backend's blank-name default),
		// now derived from the CONFIGURED dates, not fixed presets.
		const fmt = (value: string) => {
			const d = new Date(`${value}T00:00:00`);
			return Number.isNaN(d.getTime()) ? "?" : d.toLocaleDateString("en", { month: "short", day: "numeric" });
		};
		return `Sprint ${fmt(newStartDate)} - ${fmt(newEndDate)}`;
	}

	function togglePlanForm() {
		showPlanForm = !showPlanForm;
		if (showPlanForm) {
			newStartDate = toDateInput(new Date());
			newEndDate = toDateInput(new Date(Date.now() + newDays * 86400000));
			newName = suggestName();
			newGoal = "";
			error = null;
		}
	}

	/** Length quick-pick: moves the END to start + N days (start untouched).
	 *  Manual end edits win until a length is picked again. */
	function applyLength() {
		const start = new Date(`${newStartDate}T00:00:00`);
		if (Number.isNaN(start.getTime())) return;
		newEndDate = toDateInput(new Date(start.getTime() + Math.max(newDays, 1) * 86400000));
	}

	/** Start moved: keep the window valid — bump a now-inverted end. */
	function onStartDateChange() {
		const s = new Date(`${newStartDate}T00:00:00`);
		const e = new Date(`${newEndDate}T00:00:00`);
		if (!Number.isNaN(s.getTime()) && (Number.isNaN(e.getTime()) || e <= s)) applyLength();
	}

	async function planSprint() {
		if (!newName.trim() || busy) return;
		const startsAt = dateInputToIso(newStartDate);
		const endsAt = dateInputToIso(newEndDate, true);
		if (!startsAt || !endsAt) {
			error = "Pick a start and an end date";
			return;
		}
		if (newEndDate <= newStartDate) {
			error = "The end must be after the start";
			return;
		}
		busy = true;
		error = null;
		try {
			const created = board
				? await board.planSprint(newName.trim(), startsAt, endsAt, newGoal)
				: await topicsApi.planSprint(streamId, newName.trim(), startsAt, endsAt, newGoal);
			if (created) {
				showPlanForm = false;
				await load();
			} else {
				error = board?.planningError || "Could not plan sprint";
			}
		} catch (e) {
			error = "Could not plan sprint";
			console.error(e);
		} finally {
			busy = false;
		}
	}

	/** Start the planned sprint NOW (planning surface's activate action). */
	async function startPlanned(id: string) {
		if (busy) return;
		busy = true;
		error = null;
		try {
			const ok = board
				? await board.activateSprint(id)
				: await topicsApi.activateSprint(id);
			if (!ok) error = board?.planningError || "Another sprint may still be active";
			await load();
		} finally {
			busy = false;
		}
	}

	async function startSprintNow() {
		if (!newName.trim() || busy) return;
		const endsAt = dateInputToIso(newEndDate, true);
		if (!endsAt || newEndDate < toDateInput(new Date())) {
			error = "Pick an end date (today or later)";
			return;
		}
		busy = true;
		error = null;
		try {
			const created = await topicsApi.startSprint(streamId, newName.trim(), endsAt);
			if (created) {
				showPlanForm = false;
				await load();
			} else {
				error = "Could not start sprint";
			}
		} catch (e) {
			error = "Could not start sprint";
			console.error(e);
		} finally {
			busy = false;
		}
	}

	// ── Active sprint editing (2026-11) ──────────────────────────────────
	// A started sprint's window is editable ANY time (backend allows
	// planned + active; only closed is frozen). The sweep reads ends_at
	// live, so extending defers the automatic close.
	function editActiveSprint() {
		if (!sprint) return;
		editSprintRow = {
			sprint_id: sprint.sprint_id,
			name: sprint.name,
			goal: sprint.goal ?? null,
			status: sprint.status,
			starts_at: sprint.starts_at,
			ends_at: sprint.ends_at,
			doc_topic_id: sprint.doc_topic_id ?? "",
		};
	}

	/** Standalone planning fallback (dashboard mount — no board state):
	 *  the edit modal rides the API directly and refreshes the strip. */
	const standalonePlanning = {
		planningBusy: false,
		planningError: "",
		async planSprint(name: string, startsAt: string, endsAt: string, goal?: string | null) {
			return topicsApi.planSprint(streamId, name, startsAt, endsAt, goal);
		},
		async activateSprint(sprintId: string) {
			return topicsApi.activateSprint(sprintId);
		},
		async editSprint(
			sprintId: string,
			patch: { name?: string; goal?: string | null; starts_at?: string; ends_at?: string },
		) {
			const updated = await topicsApi.editSprint(sprintId, patch);
			if (updated) await load();
			return updated;
		},
		async deleteSprint(sprintId: string) {
			const ok = await topicsApi.deleteSprint(sprintId);
			if (ok) await load();
			return ok;
		},
		async closeSprint(sprintId: string, nextSprintId: string | null) {
			return topicsApi.closeSprint(sprintId, nextSprintId);
		},
	};

	async function closeSprint() {
		if (!sprint || busy) return;
		const next = plannedSprints[0];
		const destination = next
			? `Incomplete tasks carry to “${next.name}”.`
			: "Incomplete tasks carry to the backlog.";
		// Carry-over review (2026-11): list what will move BEFORE the close
		// so the lead can drop stragglers first (/sprint carry or the
		// board). One coalesced group-page fetch — likely already cached.
		let review = "";
		try {
			const page = await topicsApi.getGroupPage(streamId, 1, 50, {
				sprintId: sprint.sprint_id,
				statuses: ["not_started", "in_progress", "checked-in", "blocked"],
				excludeLobby: true,
			});
			const names = page.items.map((t) => t.subject);
			if (names.length > 0) {
				review = `\nWill carry (${names.length}): ${names.slice(0, 5).join(" · ")}${names.length > 5 ? ` … +${names.length - 5} more` : ""}`;
			}
		} catch (e) {
			console.error("Carry-over review fetch failed:", e);
		}
		if (
			!(await confirmDialog({
				title: "Close sprint",
				message: `Close ${sprint.name}? ${destination}${review}`,
				confirmText: "Close sprint",
			}))
		)
			return;
		busy = true;
		try {
			if (board) await board.closeSprint(sprint.sprint_id, next?.sprint_id ?? null);
			else await topicsApi.closeSprint(sprint.sprint_id, next?.sprint_id ?? null);
			sprint = null;
			await load();
		} catch (e) {
			console.error("Failed to close sprint:", e);
		} finally {
			busy = false;
		}
	}

	async function deletePlanned(row: SprintSummary) {
		if (busy) return;
		busy = true;
		try {
			if (board) await board.deleteSprint(row.sprint_id);
			else await topicsApi.deleteSprint(row.sprint_id);
			await load();
		} finally {
			busy = false;
		}
	}

	function daysLeft(endsAt: string): number {
		return Math.max(0, Math.ceil((new Date(endsAt).getTime() - Date.now()) / 86400000));
	}

	// ── Sprint automation (2026-11) ──────────────────────────────────────
	// Two stream-level switches rendered ON the sprint bar: Auto-add sends
	// every NEW task to the active sprint; Auto-done marks checked-in
	// topics done at close (everything unchecked carries over). Both live
	// on the STREAM, so they survive sprint rollovers — automatic planning
	// AND its continuation are one switch each.
	let autoMenuOpen = $state(false);
	let autoMenuTrigger: HTMLButtonElement | null = $state(null);
	let autoBusy = $state(false);

	const autoMenuItems = $derived.by(() => {
		if (!sprint) return [] as OptionMenuItem[];
		const items: OptionMenuItem[] = [
			{
				value: "sprints_disabled",
				emoji: "🚫",
				label: "Disabled on this stream",
				selected: sprint.sprints_disabled === true,
			},
			{
				value: "auto_add_tasks",
				emoji: "➕",
				label: "Auto-add new tasks",
				selected: sprint.auto_add_tasks === true,
			},
			{
				value: "auto_done_checked_in",
				emoji: "✅",
				label: "Auto-done checked-in at close",
				selected: sprint.auto_done_checked_in === true,
			},
		];
		// WIP presets — the per-person over-limit warning threshold; the
		// current one carries the ✓ (OptionMenu's selected rendering).
		for (const n of WIP_PRESETS) {
			items.push({
				value: `wip:${n}`,
				emoji: "🚦",
				label: `WIP limit: ${n === 0 ? "off" : n}`,
				selected: (sprint.wip_limit ?? 0) === n,
			});
		}
		// Sprint tools: the report + the calendar export.
		items.push({ value: "report_csv", emoji: "📋", label: "Report (CSV)" });
		items.push({ value: "calendar_ics", emoji: "📅", label: "Calendar (.ics)" });
		return items;
	});

	async function toggleAutomation(key: "auto_add_tasks" | "auto_done_checked_in" | "sprints_disabled") {
		if (!sprint || autoBusy) return;
		// The kill switch is destructive-looking enough to confirm: closing
		// the flow of new sprints is the inverse of the "Close sprint" ask.
		if (key === "sprints_disabled" && sprint.sprints_disabled !== true) {
			const ok = await confirmDialog({
				title: "Disable sprints",
				message:
					`Turn sprints off for this stream? New sprints are refused and the next auto-close will NOT start another one — unfinished tasks carry to the backlog. Nothing is deleted — re-enable any time in stream options.`,
				confirmText: "Disable sprints",
			});
			if (!ok) return;
		}
		autoBusy = true;
		try {
			const updated = await topicsApi.setSprintAutomation(streamId, {
				[key]: !(sprint[key] === true),
			});
			if (updated && sprint) {
				sprint = {
					...sprint,
					auto_add_tasks: updated.auto_add_tasks,
					auto_done_checked_in: updated.auto_done_checked_in,
					sprints_disabled: updated.sprints_disabled,
				};
			}
		} catch (e) {
			console.error("Failed to set sprint automation:", e);
		} finally {
			autoBusy = false;
		}
	}

	// Check-in-all (2026-11): the self-serve counterpart to Sprinty's
	// closing ask — "I'm done with my part" for every unchecked task the
	// caller holds in the sprint. The count rides currentSprint's
	// my_tasks payload (no extra request).
	let checkinBusy = $state(false);

	async function checkinAll() {
		if (!sprint || checkinBusy) return;
		const mine = sprint.my_tasks;
		const n = mine?.unchecked.length ?? 0;
		if (n === 0) return;
		if (
			!(await confirmDialog({
				title: "Check in all",
				message: `Check in ${n} task${n === 1 ? "" : "s"} as done-with-your-part? They count as done when the sprint closes.`,
				confirmText: "Check in",
			}))
		)
			return;
		checkinBusy = true;
		try {
			await topicsApi.checkinAll(sprint.sprint_id);
			await load();
		} catch (e) {
			console.error("Failed to check in:", e);
		} finally {
			checkinBusy = false;
		}
	}

	// WIP presets (2026-11): the per-person over-limit warning threshold.
	// 0 = off; the board renders the amber chips from assignee_wip.
	const WIP_PRESETS = [0, 3, 5, 8];

	async function setWip(value: number) {
		if (!sprint || autoBusy) return;
		autoBusy = true;
		try {
			const updated = await topicsApi.setSprintAutomation(streamId, { wip_limit: value });
			if (updated && sprint) sprint = { ...sprint, wip_limit: updated.wip_limit };
		} catch (e) {
			console.error("Failed to set WIP limit:", e);
		} finally {
			autoBusy = false;
		}
	}

	/** Download helper for the sprint tools menu (CSV report / ICS). */
	function downloadBlob(content: string, type: string, name: string) {
		const blob = new Blob([content], { type });
		const a = document.createElement("a");
		a.href = URL.createObjectURL(blob);
		a.download = name;
		a.click();
		URL.revokeObjectURL(a.href);
	}

	async function downloadReport() {
		if (!sprint) return;
		const data = await topicsApi.sprintReport(sprint.sprint_id, "csv");
		const csv = data?.csv;
		if (typeof csv === "string" && csv) {
			downloadBlob(csv, "text/csv", `sprint-${sprint.name.replace(/[^\w-]+/g, "_")}.csv`);
		}
	}

	async function downloadIcs() {
		if (!sprint) return;
		const ics = await topicsApi.sprintIcs(sprint.sprint_id);
		if (ics) downloadBlob(ics, "text/calendar", `sprint-${sprint.name.replace(/[^\w-]+/g, "_")}.ics`);
	}

	function handleAutoPick(value: string) {
		if (value.startsWith("wip:")) {
			void setWip(Number(value.slice(4)));
			return;
		}
		if (value === "report_csv") {
			void downloadReport();
			return;
		}
		if (value === "calendar_ics") {
			void downloadIcs();
			return;
		}
		if (value === "sprints_disabled" || value === "auto_add_tasks" || value === "auto_done_checked_in") {
			void toggleAutomation(value);
		}
	}

	function formatDate(iso: string): string {
		return new Date(iso).toLocaleDateString("en", { month: "short", day: "numeric" });
	}

	// ── Mobile (≤767px) one-row collapse ─────────────────────────────────
	// The phone strip shows ⚡ name [ACTIVE] % and ONE ⋯ menu; the progress
	// bar, the days/velocity/window tail, the Scope/Close buttons and the
	// planner toggle all live in that menu. Desktop keeps the full strip
	// (the trigger is .mobile-only and every rule here sits in the media
	// query) — SprintStrip is also mounted on the dashboard, so nothing
	// leaks outside ≤767px.
	let mobileMenuOpen = $state(false);
	let mobileMenuTrigger: HTMLButtonElement | null = $state(null);

	const mobileSprintMenuItems = $derived.by(() => {
		if (!sprint) return [] as OptionMenuItem[];
		const items: OptionMenuItem[] = [];
		if (sprint.doc_topic_id) {
			// The scope-doc unread badge MUST survive the collapse — it rides
			// the menu row label (mention state included).
			const du = board?.sprintDocUnread?.(sprint.doc_topic_id);
			items.push({
				value: "scope",
				emoji: "📄",
				label:
					du && du.count > 0
						? `Scope doc — ${du.count > 99 ? "99+" : du.count} unread${du.mention ? " (mention)" : ""}`
						: "Scope doc",
			});
		}
		if (plannedSprints.length > 0) {
			items.push({
				value: "planned",
				emoji: "🗓",
				label: `Planned (${plannedSprints.length})`,
				selected: showPlanned,
			});
		}
		// The active sprint's window is editable any time — the kebab keeps
		// that reachable on phones (the desktop row has the Edit button).
		items.push({ value: "edit", emoji: "✏️", label: "Edit sprint…" });
		// Check-in-all (2026-11): mirror the desktop button on phones.
		const unchecked = sprint.my_tasks?.unchecked.length ?? 0;
		if (unchecked > 0) {
			items.push({ value: "checkin_all", emoji: "✅", label: `Check in (${unchecked})` });
		}
		// Sprint automation (2026-11) — manager-only, mirrors the desktop
		// ⚙ Auto menu; the ✓ rides the same selected rendering.
		if (canManage) {
			items.push({
				value: "sprints_disabled",
				emoji: "🚫",
				label: "Disabled on this stream",
				selected: sprint.sprints_disabled === true,
			});
			items.push({
				value: "auto_add_tasks",
				emoji: "➕",
				label: "Auto-add new tasks",
				selected: sprint.auto_add_tasks === true,
			});
			items.push({
				value: "auto_done_checked_in",
				emoji: "✅",
				label: "Auto-done checked-in at close",
				selected: sprint.auto_done_checked_in === true,
			});
		}
		items.push({ value: "close", emoji: "🏁", label: "Close sprint…" });
		return items;
	});

	function handleMobileSprintPick(value: string) {
		mobileMenuOpen = false;
		if (value === "scope" && sprint?.doc_topic_id) {
			goto(`/streams/${streamId}/topics/${sprint.doc_topic_id}`);
		} else if (value === "planned") {
			// Toggle the planned drawer; it renders below the strip as today.
			showPlanned = !showPlanned;
		} else if (value === "edit") {
			editActiveSprint();
		} else if (value === "sprints_disabled" || value === "auto_add_tasks" || value === "auto_done_checked_in") {
			void toggleAutomation(value);
		} else if (value === "checkin_all") {
			void checkinAll();
		} else if (value === "close") {
			void closeSprint();
		}
	}
</script>

{#if loading}
	<div class="sprint-strip skeleton">&nbsp;</div>
{:else if !sprintsOff || sprint}
	<!-- Sprints OFF with nothing running renders NOTHING (no manager
	     whisper — edition presets gate sprints org-wide; stream options
	     remain the re-enable path). -->
	<div class="sprint-strip active">
		<span class="sprint-icon">⚡</span>
		{#if sprint}
			<span class="sprint-name" title={sprint.goal || sprint.name}>{sprint.name}</span>
			<span class="sprint-badge">ACTIVE</span>

			<div class="progress-track" title="{sprint.completed}/{sprint.total} done">
				<div class="progress-fill" style="width: {sprint.percent}%"></div>
			</div>
			<span class="sprint-meta">{sprint.percent}% · {sprint.completed}/{sprint.total} done</span>
			<span class="sprint-meta">·</span>
			<span class="sprint-meta">{daysLeft(sprint.ends_at)}d left</span>
			<span class="sprint-meta">·</span>
			<span class="sprint-meta" title="Completed inside the window">⚡ {sprint.velocity} velocity</span>
			<span class="sprint-meta">·</span>
			<!-- Hover = full ISO window (date-chip contract) -->
			<span class="sprint-meta" title={isoRangeTitle(sprint.starts_at, sprint.ends_at)}>{formatDate(sprint.starts_at)} → {formatDate(sprint.ends_at)}</span>

			<div class="sprint-actions">
				{#if canManage}
					<!-- Sprint automation (2026-11): the stream-level switches live
					     ON the sprint bar — Auto-add puts new tasks in the sprint,
					     Auto-done marks checked-in topics done at close. -->
					<div class="auto-anchor">
						<button
							bind:this={autoMenuTrigger}
							class="sprint-btn"
							disabled={autoBusy}
							onclick={() => (autoMenuOpen = !autoMenuOpen)}
							title="Sprint tools — automation, WIP limit, report & calendar export"
							aria-expanded={autoMenuOpen}
						>⚙ Sprint</button>
						<OptionMenu
							open={autoMenuOpen}
							trigger={autoMenuTrigger}
							align="right"
							items={autoMenuItems}
							onclose={() => (autoMenuOpen = false)}
							onpick={handleAutoPick}
						/>
					</div>
				{/if}
				{#if (sprint.my_tasks?.unchecked.length ?? 0) > 0}
					<!-- Check-in-all (2026-11): the caller holds unchecked sprint
					     tasks — one click answers Sprinty's closing ask. -->
					<button
						class="sprint-btn primary"
						disabled={checkinBusy}
						onclick={checkinAll}
						title="Check in on all your unchecked sprint tasks — they count as done at close"
					>✅ Check in ({sprint.my_tasks!.unchecked.length})</button>
				{/if}
				{#if sprint.doc_topic_id}
					{@const du = board?.sprintDocUnread?.(sprint.doc_topic_id)}
					<button
						class="sprint-btn"
						onclick={() => goto(`/streams/${streamId}/topics/${sprint!.doc_topic_id}`)}
						title={du && du.count > 0
							? `Open the scope doc — ${du.count} unread message${du.count === 1 ? "" : "s"}${du.mention ? ", you were mentioned" : ""}`
							: "Open the auto-created scope doc"}
					>
						📄 Scope doc
						{#if du && du.count > 0}
							<span class="scope-unread" class:mention={du.mention}>{du.count > 99 ? "99+" : du.count}</span>
						{/if}
					</button>
				{/if}
				<!-- A started sprint's window stays configurable: rename, re-goal
				     or move the start–end any time (extending defers the auto-close). -->
				<button
					class="sprint-btn"
					onclick={editActiveSprint}
					disabled={busy}
					title="Edit name, goal or the start–end window"
				>Edit</button>
				<button class="sprint-btn danger" onclick={closeSprint} disabled={busy}>Close sprint</button>
			</div>

			<!-- Mobile (≤767px) ⋯: scope doc (unread badge rides the label),
			     the planned-sprint toggle and Close all live in this menu so
			     the strip stays one row. Desktop hides the whole anchor. -->
			<div class="sprint-kebab-anchor mobile-only">
				<button
					bind:this={mobileMenuTrigger}
					class="sprint-btn sprint-kebab"
					onclick={() => (mobileMenuOpen = !mobileMenuOpen)}
					title="Sprint actions"
					aria-label="Sprint actions"
					aria-expanded={mobileMenuOpen}
				>⋯</button>
				<OptionMenu
					open={mobileMenuOpen}
					trigger={mobileMenuTrigger}
					align="right"
					items={mobileSprintMenuItems}
					onclose={() => (mobileMenuOpen = false)}
					onpick={handleMobileSprintPick}
				/>
			</div>
		{:else if sprintsOff}
			<!-- Kill switch ON, nothing running: the strip renders NOTHING.
			     (Was a manager whisper "enable in stream options" — removed:
			     with edition presets gating sprints org-wide the hint is noise;
			     stream options remain the re-enable path.) -->
		{:else}
			<span class="sprint-meta">No active sprint</span>
			<button class="sprint-btn primary" onclick={togglePlanForm}>
				{showPlanForm ? "✕" : "+ Start / Plan Sprint"}
			</button>
		{/if}

		<!-- Desktop keeps the drawer toggle; on phones the active-sprint ⋯
		     covers it (mobile with NO active sprint still shows it — the
		     planned rows are the only way to reach a sprint then). -->
		{#if (plannedSprints.length > 0 || sprint) && (!viewport.isMobile || !sprint)}
			<button
				class="sprint-btn planner-toggle"
				onclick={() => (showPlanned = !showPlanned)}
				title="Sprint planning — upcoming sprints"
			>
				🗓 Planned ({plannedSprints.length}) {showPlanned ? "▾" : "▸"}
			</button>
		{/if}
	</div>

	{#if showPlanned && plannedSprints.length > 0}
		<div class="sprint-planned-list">
			{#each plannedSprints as row (row.sprint_id)}
				<div class="sprint-planned-row" style="--status-color: var(--accent)">
					<span class="sprint-icon">🗓</span>
					<span class="sprint-name" title={row.goal || row.name}>{row.name}</span>
					<span class="sprint-badge planned">PLANNED</span>
					<!-- Hover = full ISO window (date-chip contract) -->
					<span class="sprint-meta" title={isoRangeTitle(row.starts_at, row.ends_at)}>{formatDate(row.starts_at)} → {formatDate(row.ends_at)} · {daysLeft(row.ends_at)}d</span>
					{#if row.goal}
						<span class="sprint-meta sprint-goal" title={row.goal}>🎯 {row.goal}</span>
					{/if}
					<div class="sprint-actions">
						{#if !sprintsOff}
							<button
								class="sprint-btn primary"
								disabled={busy || !!sprint}
								title={sprint ? "Close the active sprint first" : "Start this sprint now"}
								onclick={() => startPlanned(row.sprint_id)}
							>▶ Start</button>
						{/if}
						<button class="sprint-btn" onclick={() => (editSprintRow = row)} disabled={busy} title="Edit name, goal or the window">Edit</button>
						<button
							class="sprint-btn danger"
							disabled={busy}
							onclick={() => deletePlanned(row)}
							title="Delete this planned sprint — its tasks fall back to the backlog"
						>Delete</button>
						{#if row.doc_topic_id}
							{@const du = board?.sprintDocUnread?.(row.doc_topic_id)}
							<button
								class="sprint-btn"
								onclick={() => goto(`/streams/${streamId}/topics/${row.doc_topic_id}`)}
								title={du && du.count > 0
									? `Open the scope doc — ${du.count} unread message${du.count === 1 ? "" : "s"}${du.mention ? ", you were mentioned" : ""}`
									: "Open the scope doc"}
							>📄{#if du && du.count > 0}<span class="scope-unread" class:mention={du.mention}>{du.count > 99 ? "99+" : du.count}</span>{/if}</button>
						{/if}
					</div>
				</div>
			{/each}
		</div>
	{/if}

	{#if showPlanForm}
		<div class="sprint-strip form">
			<span class="sprint-icon">🗓</span>
			<input
				class="sprint-input"
				bind:value={newName}
				placeholder="Sprint name"
				onkeydown={(e) => e.key === "Enter" && planSprint()}
			/>
			<input
				class="sprint-input goal-input"
				bind:value={newGoal}
				placeholder="Goal — what should be true at the end? (optional)"
				onkeydown={(e) => e.key === "Enter" && planSprint()}
			/>
			<label class="plan-date-label">
				starts
				<input
					type="date"
					class="sprint-input date-input"
					bind:value={newStartDate}
					onchange={onStartDateChange}
					aria-label="Sprint start date"
				/>
			</label>
			<label class="plan-date-label">
				ends
				<input
					type="date"
					class="sprint-input date-input"
					bind:value={newEndDate}
					min={newStartDate}
					aria-label="Sprint end date"
				/>
			</label>
			<label class="plan-start-label">
				length
				<Select
					bind:value={newDays}
					size="sm"
					ariaLabel="Sprint length (quick-fill for the end date)"
					onchange={() => applyLength()}
					options={[
						{ value: 7, label: "1 week" },
						{ value: 14, label: "2 weeks" },
						{ value: 21, label: "3 weeks" },
						{ value: 28, label: "4 weeks" },
					]}
				/>
			</label>
			<button class="sprint-btn primary" onclick={planSprint} disabled={busy || !newName.trim()}>Plan</button>
			{#if !sprint}
				<button class="sprint-btn" onclick={startSprintNow} disabled={busy || !newName.trim()} title="Create AND start immediately">
					Start now
				</button>
			{/if}
			<button class="sprint-btn" onclick={togglePlanForm}>Cancel</button>
			{#if error}<span class="sprint-error">{error}</span>{/if}
			<span class="form-hint">Pick any start–end window (or quick-fill the length) · planned sprints hold tasks + a scope doc · add topics with <code>/sprint</code></span>
		</div>
	{/if}
{/if}

{#if editSprintRow}
	<SprintEditModal sprint={editSprintRow} planning={board ?? standalonePlanning} onclose={() => (editSprintRow = null)} />
{/if}

<style>
	.sprint-strip {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 5px 16px;
		background: var(--bg-surface);
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
		font-size: 10px;
		color: var(--text-secondary);
	}

	.sprint-strip.skeleton {
		color: transparent;
	}

	.sprint-icon {
		font-size: 12px;
		line-height: 1;
	}

	.sprint-name {
		font-size: 10.5px;
		font-weight: var(--font-semibold);
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		max-width: 180px;
	}

	.sprint-badge {
		font-size: 8px;
		font-weight: var(--font-bold);
		letter-spacing: 0.06em;
		color: #fff;
		background: var(--status-completed, var(--accent));
		border-radius: 4px;
		padding: 1px 6px;
		flex-shrink: 0;
	}

	.sprint-badge.planned {
		color: var(--tag-text-accent, var(--text-primary));
		background: var(--accent-dim, var(--bg-highlight));
	}

	.progress-track {
		width: 90px;
		height: 4px;
		border-radius: 999px;
		background: var(--bg-highlight);
		overflow: hidden;
		flex-shrink: 0;
	}

	.progress-fill {
		height: 100%;
		border-radius: 999px;
		background: var(--accent);
		transition: width 0.4s var(--ease-out-soft, ease-out);
	}

	.sprint-meta {
		color: var(--text-tertiary);
		white-space: nowrap;
		font-size: 9.5px;
	}

	.sprint-goal {
		overflow: hidden;
		text-overflow: ellipsis;
		max-width: 260px;
	}

	.sprint-actions {
		margin-left: auto;
		display: flex;
		gap: 6px;
		flex-shrink: 0;
	}

	/* Anchor for the ⚙ Auto popover (desktop) — inline-flex keeps the bar
	   row height; `relative` pins the menu to the button. */
	.auto-anchor {
		position: relative;
		display: inline-flex;
		flex-shrink: 0;
	}

	.sprint-btn {
		background: transparent;
		border: 1px solid var(--border-default);
		border-radius: 4px;
		color: var(--text-secondary);
		font-size: 9.5px;
		font-weight: var(--font-medium);
		padding: 3px 9px;
		cursor: pointer;
		transition: all 0.15s;
		white-space: nowrap;
	}

	.sprint-btn:hover:not(:disabled) {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	/* scope-doc unread (2026-11): THE accent unread pill — the doc is a
	   chat thread and its unread surfaces on the strip too (board state
	   supplies the map; the standalone fallback shows no badge) */
	.sprint-btn .scope-unread {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-width: 15px;
		height: 14px;
		padding: 0 4px;
		margin-left: 4px;
		border-radius: 999px;
		background: var(--accent);
		color: #fff;
		font-size: 9px;
		font-weight: 700;
		line-height: 1;
	}
	.sprint-btn .scope-unread.mention {
		background: color-mix(in srgb, var(--accent) 88%, black);
		box-shadow: 0 0 6px color-mix(in srgb, var(--accent) 55%, transparent);
	}

	.sprint-btn:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	.sprint-btn.primary {
		color: var(--accent);
		border-color: var(--accent);
	}

	.sprint-btn.primary:hover:not(:disabled) {
		background: var(--accent);
		color: white;
	}

	/* Ending a sprint is rare + destructive: quiet until hovered, like the
	   delete button — a permanently red button is ambient noise, not a cue. */
	.sprint-btn.danger {
		color: var(--text-tertiary);
		border-color: var(--border-default);
	}

	.sprint-btn.danger:hover:not(:disabled) {
		background: var(--status-blocked);
		border-color: var(--status-blocked);
		color: white;
	}

	/* The planning drawer toggle — quiet until there's something planned */
	.planner-toggle {
		color: var(--text-tertiary);
	}

	.planner-toggle:hover {
		color: var(--text-primary);
	}

	/* Planned sprints drawer: one slim row per upcoming sprint */
	.sprint-planned-list {
		border-bottom: 1px solid var(--border-subtle);
		background: var(--bg-deep);
	}

	.sprint-planned-row {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 4px 16px 4px 28px;
		font-size: 10px;
		color: var(--text-secondary);
	}

	.sprint-planned-row + .sprint-planned-row {
		border-top: 1px solid var(--border-subtle);
	}

	.sprint-input {
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 4px;
		color: var(--text-primary);
		font-size: 10px;
		padding: 3px 8px;
		outline: none;
		width: 150px;
	}

	.sprint-input.goal-input {
		flex: 1;
		min-width: 120px;
		max-width: 320px;
	}

	.sprint-input:focus {
		border-color: var(--accent);
	}

	.plan-start-label {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		color: var(--text-tertiary);
		font-size: 9.5px;
		white-space: nowrap;
	}

	/* Free start/end configuration (2026-11): the strip's date inputs ride
	   the native pickers (color-scheme follows the active theme globally). */
	.plan-date-label {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		color: var(--text-tertiary);
		font-size: 9.5px;
		white-space: nowrap;
	}

	.sprint-input.date-input {
		width: 118px;
	}

	/* The reusable Select trigger, tuned to the strip's compact bar. */
	.sprint-strip :global(.sf-select) {
		background: var(--bg-deep);
		font-size: 10px;
		height: 26px;
	}

	.sprint-error {
		color: var(--status-blocked);
		font-size: 9.5px;
	}

	.form-hint {
		color: var(--text-tertiary);
		font-size: 9px;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.form-hint code {
		color: var(--accent);
		font-size: 9px;
	}

  @media (max-width: 767px) {
    .sprint-strip, .sprint-actions, .sprint-planned-row { flex-wrap: wrap; }
    .sprint-strip { padding: 6px 10px; }
    .sprint-input { max-width: 100%; min-width: 0; }

    /* V2: the ACTIVE strip collapses to ONE ~32px row — ⚡ name [ACTIVE]
       % ⋯. The progress bar, the days/velocity/window tail, the Scope/
       Close buttons and the planner toggle all live in the ⋯ menu now
       (children 6+ of the sprint branch are exactly that meta tail).
       The no-sprint state keeps its essential "No active sprint" +
       Start/Plan button, and the plan form keeps wrapping. */
    .sprint-strip.active {
      flex-wrap: nowrap;
      min-height: 32px;
      gap: 6px;
      padding: 0 10px;
    }
    .sprint-strip.active .sprint-name {
      flex: 1 1 auto;
      min-width: 0;
      font-size: 11.5px;
    }
    .sprint-strip.active > .progress-track,
    .sprint-strip.active > .sprint-meta:nth-child(n + 6),
    .sprint-strip.active > .sprint-actions,
    .sprint-strip.active > .planner-toggle { display: none; }
    /* Phone-sized sprint buttons everywhere (kebab excepted: it IS the
       32px row's own target). */
    .sprint-strip .sprint-btn {
      min-height: 36px;
      padding: 6px 12px;
      font-size: 11px;
    }
    .sprint-kebab-anchor {
      position: relative;
      display: inline-flex;
      margin-left: auto;
      flex-shrink: 0;
    }
    .sprint-btn.sprint-kebab {
      width: 32px;
      height: 32px;
      min-height: 0;
      padding: 0;
      font-size: 15px;
      line-height: 1;
      display: inline-flex;
      align-items: center;
      justify-content: center;
    }
  }

  /* ── MEDIUM-BAND COLLAPSE (2026-12-18) — LAST in the sheet so it wins
     the cascade. Desktop only (≥768px viewport): phones keep their own
     tested collapse. Keyed to the .stream-view container's REAL width
     (content-box; the sidebar/panels squeeze it well before the
     viewport does). The strip's natural width is ≈1025px:
     · ≤1080px — the days/velocity/window meta tail (children 6+, the
       same info the ⋯ menu carries on phones) drops; the strip fits
       ONE row down to ≈830px content-box.
     · ≤820px — WRAP as the safety net (row 2) for longer names, and the
       actions group loses its margin-left: auto.
     · On the DASHBOARD there is no `streamview` container, so these
       rules never match there — the strip keeps its desktop layout. */
  @container streamview (max-width: 1080px) {
    @media (min-width: 768px) {
      .sprint-strip.active > .sprint-meta:nth-child(n + 6) {
        display: none;
      }
    }
  }
  @container streamview (max-width: 820px) {
    @media (min-width: 768px) {
      .sprint-strip {
        flex-wrap: wrap;
        row-gap: 2px;
      }
      .sprint-actions {
        margin-left: 0;
      }
    }
  }
</style>
