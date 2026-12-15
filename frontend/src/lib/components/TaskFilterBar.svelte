<!--
	TaskFilterBar (2026-10) — the Task Board's advanced filter bar.

	Speaks the SAME Zulip-style operator vocabulary as the main search
	(omnibox → backend `search_query.py`): status:, priority:, progress:,
	due:, assignee:, sprint:, is:, topic: — evaluated client-side over the
	loaded board (utils/task-filter-query.ts mirrors the backend semantics).

	Surface: one slim input with operator discovery + value completion
	(people, statuses, sprint names, due quick-picks), removable chips for
	every active filter, and a match count while filtering.
-->
<script lang="ts">
	import { tick } from "svelte";
	import {
		parseTaskFilterQuery,
		removeTaskFilterToken,
		taskQueryActive,
		activeTaskFilterKeys,
		type ParsedTaskQuery,
	} from "$lib/utils/task-filter-query";
	import { STATUS_ORDER, PRIORITY_ORDER, PROGRESS_ORDER } from "$lib/utils/emoji-utils";
	import { viewport } from "$lib/utils/viewport.svelte";
	import type { SprintSummary } from "$lib/types";

	interface Props {
		/** The raw filter query — two-way with the board page. */
		query: string;
		users?: Array<{ id: string; name?: string; email?: string; username?: string }>;
		sprints?: SprintSummary[];
		/** Match/total counts shown while a filter is active. */
		matchCount?: number;
		totalCount?: number;
		/** V3 toolbar-owned mode (the board's one-row mobile toolbar). When
		 *  PASSED (not undefined), the v2 funnel strip hides and the filter
		 *  row shows iff this is true — the caller owns the trigger.
		 *  Absent (desktop / standalone mounts) → renders exactly as
		 *  before. */
		mobileOpen?: boolean;
	}

	let {
		query = $bindable(""),
		users = [],
		sprints = [],
		matchCount = 0,
		totalCount = 0,
		mobileOpen = $bindable(),
	}: Props = $props();

	// Toolbar-owned mode is only ever active on phones — a desktop mount
	// that passes the prop still renders the classic two-row bar.
	const toolbarMode = $derived(mobileOpen !== undefined && viewport.isMobile);

	let inputEl: HTMLInputElement | null = $state(null);
	let wrapEl: HTMLDivElement | null = $state(null);
	let dropdownOpen = $state(false);
	let highlight = $state(0);

	// Mobile (≤767px): the filter row starts COLLAPSED — a one-row funnel
	// strip represents it (accent + match count while filtering) and
	// expands the real row beneath on tap. Desktop keeps both rows always.
	let filterExpanded = $state(false);

	const parsed: ParsedTaskQuery = $derived(parseTaskFilterQuery(query));
	const filtering: boolean = $derived(taskQueryActive(parsed));
	const activeKeys = $derived(activeTaskFilterKeys(parsed));

	// ── Operator catalog (the task-relevant slice of the omnibox list) ──
	type OpRow = { op: string; hint: string; insert: string; group: string };
	const OPERATORS: OpRow[] = [
		{ op: "status:<value>", hint: "Status — open, wip, done, review, blocked…", insert: "status:", group: "Task fields" },
		{ op: "priority:<value>", hint: "Priority — urgent…trivial, p0…p3", insert: "priority:", group: "Task fields" },
		{ op: "progress:<value>", hint: "Progress — started…complete", insert: "progress:", group: "Task fields" },
		{ op: "assignee:me", hint: "Assigned to you", insert: "assignee:me ", group: "Task fields" },
		{ op: "assignee:@name", hint: "Assigned to a user — pick below", insert: "assignee:", group: "Task fields" },
		{ op: "assignee:none", hint: "Unassigned tasks", insert: "assignee:none ", group: "Task fields" },
		{ op: "due:today", hint: "Due today", insert: "due:today ", group: "Due date" },
		{ op: "due:soon", hint: "Due within a week", insert: "due:soon ", group: "Due date" },
		{ op: "due:overdue", hint: "Past due and not done", insert: "due:overdue ", group: "Due date" },
		{ op: "due:none", hint: "No due date set", insert: "due:none ", group: "Due date" },
		{ op: "due:dd/mm/yyyy", hint: "Due on a date — day-first", insert: "due:", group: "Due date" },
		{ op: "sprint:current", hint: "In the active sprint", insert: "sprint:current ", group: "Sprint" },
		{ op: "sprint:none", hint: "Not in any sprint (backlog)", insert: "sprint:none ", group: "Sprint" },
		{ op: "sprint:<name>", hint: "Restrict to a sprint by name — pick below", insert: "sprint:", group: "Sprint" },
		{ op: "tag:<name>", hint: "Tagged with… — pick below", insert: "tag:", group: "Tags" },
		{ op: "is:task", hint: "Task threads only", insert: "is:task ", group: "Type" },
		{ op: "is:doc", hint: "Doc threads only", insert: "is:doc ", group: "Type" },
		{ op: "seen:yes|no", hint: "Caught up / has unread (read: alias)", insert: "seen:", group: "Type" },
		{ op: "topic:<subject>", hint: "Subject contains…", insert: "topic:", group: "Type" },
	];

	/** Canonical value vocabulary per key (+ the alias words the parser
	    folds). Mirrors TopBar's completion vocab. Rows are deduped by their
	    completed token — workspace user lists can carry duplicates and a
	    keyed each must never collide. */
	function dedupeRows(rows: OpRow[]): OpRow[] {
		const seen = new Set<string>();
		return rows.filter((r) => (seen.has(r.op) ? false : (seen.add(r.op), true)));
	}

	function valueRows(key: string, typed: string): OpRow[] {
		const n = typed.toLowerCase();
		const norm = (s: string) => s.toLowerCase().replace(/[\s-]+/g, "_");
		const match = (v: string) => !n || v.includes(n) || norm(v).includes(norm(n));
		switch (key) {
			case "status":
				return [
					...["open", "active", "todo", "wip", "done", "closed"].filter(match).map((v) => ({
						op: `status:${v}`,
						hint: "Status alias",
						insert: `status:${v} `,
						group: "Aliases",
					})),
					...STATUS_ORDER.filter((v) => match(v)).map((v) => ({
						op: `status:${v}`,
						hint: "Status value",
						insert: `status:${v} `,
						group: "Statuses",
					})),
				];
			case "priority":
				return [
					...["critical", "p0", "p1", "p2", "p3"].filter(match).map((v) => ({
						op: `priority:${v}`,
						hint: "Priority alias",
						insert: `priority:${v} `,
						group: "Aliases",
					})),
					...PRIORITY_ORDER.filter((v) => match(v)).map((v) => ({
						op: `priority:${v}`,
						hint: "Priority value",
						insert: `priority:${v} `,
						group: "Priorities",
					})),
				];
			case "progress":
				return [
					...["done", "half"].filter(match).map((v) => ({
						op: `progress:${v}`,
						hint: "Progress alias",
						insert: `progress:${v} `,
						group: "Aliases",
					})),
					...PROGRESS_ORDER.filter((v) => match(v)).map((v) => ({
						op: `progress:${v}`,
						hint: "Progress value",
						insert: `progress:${v} `,
						group: "Progress",
					})),
				];
			case "due":
				return ["today", "tomorrow", "yesterday", "soon", "week", "month", "overdue", "none", "any"]
					.filter(match)
					.map((v) => ({
						op: `due:${v}`,
						hint:
							v === "soon"
								? "Due within 7 days"
								: v === "any"
									? "Has any due date"
									: v === "overdue"
										? "Past due, not done"
										: "Due-date filter",
						insert: `due:${v} `,
						group: "Quick picks",
					}));
			case "assignee": {
				const rows: OpRow[] = [];
				if (match("me")) rows.push({ op: "assignee:me", hint: "Assigned to you", insert: "assignee:me ", group: "People" });
				if (match("none")) rows.push({ op: "assignee:none", hint: "Unassigned", insert: "assignee:none ", group: "People" });
				for (const u of users) {
					const name = u.name || u.email || u.id;
					if (!match(name) && !(u.email || "").toLowerCase().includes(n)) continue;
					rows.push({
						op: `assignee:${name}`,
						hint: u.email || "Workspace user",
						insert: `assignee:${name} `,
						group: "People",
					});
				}
				return rows;
			}
			case "sprint":
				return [
					...(["current", "none", "any"] as const)
						.filter((v) => match(v))
						.map((v) => ({
							op: `sprint:${v}`,
							hint: v === "current" ? "The active sprint" : v === "none" ? "Not in a sprint" : "In any sprint",
							insert: `sprint:${v} `,
							group: "Quick picks",
						})),
					...sprints
						.filter((s) => match(s.name))
						.map((s) => ({
							op: `sprint:${s.name}`,
							hint: s.status === "active" ? "Active sprint" : `${s.status} sprint`,
							insert: `sprint:"${s.name}" `,
							group: "Sprints",
						})),
				];
			case "is":
				return [
					{ op: "is:task", hint: "Task threads only", insert: "is:task ", group: "Type" },
					{ op: "is:doc", hint: "Doc threads only", insert: "is:doc ", group: "Type" },
				].filter((r) => match(r.op.slice(3)));
			case "seen":
				return [
					{ op: "seen:no", hint: "Has unread messages", insert: "seen:no ", group: "Read state" },
					{ op: "seen:yes", hint: "Fully caught up", insert: "seen:yes ", group: "Read state" },
				].filter((r) => match(r.op.slice(5)));
			case "topic":
				return [
					{
						op: `topic:${typed || "<subject>"}`,
						hint: "Subject contains this text",
						insert: `topic:${typed} `,
						group: "Type",
					},
				];
			case "tag":
				return [
					// classroom: "lesson" is the canonical bucket tag — always offered
					{ op: "tag:lesson", hint: "Lessons (classroom)", insert: "tag:lesson ", group: "Tags" },
					...knownTags
						.filter(match)
						.slice(0, 8)
						.map((t) => ({
							op: `tag:${t}`,
							hint: "Tag",
							insert: `tag:${t} `,
							group: "Tags",
						})),
					{
						op: `tag:${typed || "<name>"}`,
						hint: "Tag name (new tags work too)",
						insert: `tag:${typed} `,
						group: "Tags",
					},
				];
			default:
				return [];
		}
	}

	// Workspace tags for the tag: completion — one lazily-cached fetch per
	// bar mount (GET /api/tags is plain authenticated).
	let knownTags = $state<string[]>([]);
	let tagsFetched = $state(false);
	async function fetchTags() {
		if (tagsFetched) return;
		tagsFetched = true;
		try {
			const token = localStorage.getItem("token");
			const res = await fetch("/api/tags?pageSize=100&orderBy=name&sortOrder=asc", {
				headers: token ? { Authorization: `Bearer ${token}` } : {},
			});
			if (!res.ok) return;
			const data = await res.json();
			knownTags = (data.items ?? []).map((t: { name: string }) => t.name);
		} catch {
			/* completion is best-effort */
		}
	}
	$effect(() => {
		// prefetch once the bar is on screen (completion reads it)
		void fetchTags();
	});

	/** Whitespace tokenizer keeping "quoted segments" intact — same contract
	    as the omnibox, so `sprint:"Sprint Sep 17"` is ONE token. */
	function tokens(input: string): string[] {
		return input.match(/(?:[^\s"]+|"[^"]*")+/g) ?? [];
	}

	type Completion =
		| { kind: "operators"; rows: OpRow[] }
		| { kind: "values"; key: string; typed: string; rows: OpRow[] }
		| null;

	const completion: Completion = $derived.by(() => {
		const list = tokens(query);
		const last = list[list.length - 1] ?? "";
		if (!query.trim()) {
			return { kind: "operators", rows: OPERATORS };
		}
		// Value completion: the last token is key: or key:partial
		const kv = last.match(/^([A-Za-z_]+):(.*)$/);
		if (kv) {
			const key = kv[1].toLowerCase();
			const canonical =
				key === "state" ? "status"
				: key === "prio" ? "priority"
				: key === "deadline" || key === "dueon" ? "due"
				: key === "assigned" ? "assignee"
				: key === "type" ? "is"
				: key === "label" ? "tag"
				: key === "read" ? "seen"
				: key;
			if (["status", "priority", "progress", "due", "assignee", "sprint", "is", "seen", "topic", "tag"].includes(canonical)) {
				return {
					kind: "values",
					key: canonical,
					typed: kv[2] ?? "",
					rows: dedupeRows(valueRows(canonical, kv[2] ?? "")),
				};
			}
			return null;
		}
		// Operator discovery: a half-typed key with no colon yet ("sta")
		const lower = last.toLowerCase();
		if (lower && !lower.includes(":")) {
			const opKeys = ["status", "state", "priority", "prio", "progress", "due", "deadline", "assignee", "assigned", "sprint", "tag", "is", "type", "seen", "read", "topic"];
			if (opKeys.some((k) => k.startsWith(lower))) {
				const rows = OPERATORS.filter((o) => o.insert.toLowerCase().startsWith(lower));
				if (rows.length > 0) return { kind: "operators", rows };
			}
		}
		return null;
	});

	const rows: OpRow[] = $derived(
		completion?.kind === "operators" || completion?.kind === "values" ? completion.rows : [],
	);

	// Keep the highlight inside bounds when the row list changes.
	$effect(() => {
		if (highlight >= rows.length) highlight = Math.max(0, rows.length - 1);
	});

	function openDropdown() {
		dropdownOpen = true;
		highlight = 0;
	}

	/** External focus hook (board pager-strip search icons): focus the
	 *  input and park the caret at the end so a dropped-in token reads
	 *  naturally. The completion menu opens with the focus. On phones the
	 *  behavior splits by owner: toolbar mode (mobileOpen passed) — the
	 *  caller opens the panel and we just focus; standalone v2 funnel —
	 *  expand our own row first, then focus after it mounts. */
	export function focusInput(): void {
		if (viewport.isMobile && !toolbarMode) {
			filterExpanded = true;
			void tick().then(() => {
				inputEl?.focus();
				if (inputEl) {
					const end = inputEl.value.length;
					inputEl.setSelectionRange(end, end);
				}
			});
			return;
		}
		inputEl?.focus();
		if (inputEl) {
			const end = inputEl.value.length;
			inputEl.setSelectionRange(end, end);
		}
	}

	/** The funnel strip's tap: expand/collapse the real row. Expanding
	 *  focuses the input so the keyboard comes up ready to type. */
	function toggleExpanded() {
		filterExpanded = !filterExpanded;
		if (filterExpanded) {
			void tick().then(() => inputEl?.focus());
		} else {
			inputEl?.blur();
		}
	}

	function closeDropdown() {
		dropdownOpen = false;
	}

	/** Replace the last (partial) token with the picked insertion. */
	function pick(row: OpRow) {
		const list = tokens(query);
		const last = list[list.length - 1] ?? "";
		let base = query;
		if (last) {
			const idx = query.lastIndexOf(last);
			base = idx >= 0 ? query.slice(0, idx) : query;
		}
		query = `${base}${row.insert}`;
		// A complete key:value closes the menu; a bare key: keeps it open so
		// value completion offers the concrete values immediately.
		const justKey = row.insert.trim().endsWith(":");
		if (justKey) {
			highlight = 0;
			inputEl?.focus();
		} else {
			closeDropdown();
			inputEl?.focus();
		}
	}

	function onKeydown(e: KeyboardEvent) {
		if (!dropdownOpen || rows.length === 0) {
			if (e.key === "Escape") (e.target as HTMLInputElement).blur();
			return;
		}
		if (e.key === "ArrowDown") {
			e.preventDefault();
			highlight = (highlight + 1) % rows.length;
		} else if (e.key === "ArrowUp") {
			e.preventDefault();
			highlight = (highlight - 1 + rows.length) % rows.length;
		} else if (e.key === "Enter") {
			if (rows[highlight]) {
				e.preventDefault();
				pick(rows[highlight]);
			}
		} else if (e.key === "Escape") {
			e.stopPropagation();
			closeDropdown();
		} else if (e.key === "Tab" && rows[highlight]) {
			e.preventDefault();
			pick(rows[highlight]);
		}
	}

	// Outside click closes the completion menu.
	$effect(() => {
		if (!dropdownOpen) return;
		const onDown = (e: PointerEvent) => {
			if (wrapEl && !wrapEl.contains(e.target as Node)) closeDropdown();
		};
		document.addEventListener("pointerdown", onDown);
		return () => document.removeEventListener("pointerdown", onDown);
	});

	function clearAll() {
		query = "";
		inputEl?.focus();
	}

	function chipLabel(key: string): string {
		return parsed.tokens[key as keyof ParsedTaskQuery["tokens"]] ?? key;
	}

	const FILTER_KEY_TITLES: Record<string, string> = {
		status: "Status",
		priority: "Priority",
		progress: "Progress",
		due: "Due date",
		assignee: "Assignee",
		sprint: "Sprint",
		is: "Type",
		seen: "Read state",
		topic: "Subject",
	};

	function formatCount(n: number): string {
		return n > 999 ? "999+" : String(n);
	}
</script>

<div class="task-filter-bar" class:toolbar-mode={toolbarMode} class:mobile-open={mobileOpen === true} bind:this={wrapEl}>
	<!-- Mobile (≤767px) collapsed strip: one funnel button represents the
	     filter row — accent + match count badge while a filter is active,
	     plus the active query preview. Tap slide-expands the real row
	     beneath. Desktop hides this (the row is always visible there). -->
	<div class="filter-collapsed mobile-only">
		<button
			type="button"
			class="filter-funnel"
			class:active={filtering}
			onclick={toggleExpanded}
			aria-expanded={filterExpanded}
			aria-label={filtering
				? `Filters active — ${formatCount(matchCount)} of ${formatCount(totalCount)} tasks match — tap to edit`
				: "Filter tasks"}
			title={filtering
				? `${formatCount(matchCount)} of ${formatCount(totalCount)} tasks match — tap to edit`
				: "Filter tasks"}
		>
			<i class="ph ph-funnel"></i>
			{#if filtering}
				<span class="funnel-badge">{formatCount(matchCount)}</span>
			{/if}
		</button>
		{#if query}
			<span class="funnel-preview">{query}</span>
		{/if}
	</div>

	<div class="filter-row" class:mobile-open={filterExpanded}>
		<i class="ph ph-funnel" aria-hidden="true"></i>
		<div class="filter-input-wrap">
			<input
				bind:this={inputEl}
				bind:value={query}
				class="filter-input"
				type="text"
				placeholder='Filter tasks — try status:open  tag:lesson  due:overdue  assignee:me'
				spellcheck="false"
				autocomplete="off"
				aria-label="Filter tasks with operators"
				onfocus={openDropdown}
				oninput={openDropdown}
				onkeydown={onKeydown}
			/>
			{#if query}
				<button
					type="button"
					class="filter-clear"
					onclick={clearAll}
					title="Clear all filters"
					aria-label="Clear all filters"
				>
					<i class="ph ph-x"></i>
				</button>
			{/if}

			{#if dropdownOpen && rows.length > 0}
				<div class="filter-completion" role="listbox" aria-label="Filter operators">
					{#if completion?.kind === "operators"}
						<div class="completion-head">Operators — the same filters as main search</div>
					{:else if completion}
						<div class="completion-head">{completion.key} values</div>
					{/if}
					{#each rows as row, i (row.op + row.insert)}
						<button
							type="button"
							class="completion-row"
							class:hl={i === highlight}
							role="option"
							aria-selected={i === highlight}
							onpointerdown={(e) => e.preventDefault()}
							onclick={() => pick(row)}
							onpointerenter={() => (highlight = i)}
						>
							<span class="row-op">{row.op}</span>
							<span class="row-hint">{row.hint}</span>
						</button>
					{/each}
					<div class="completion-foot">Free text matches subject + task id · Esc closes</div>
				</div>
			{/if}
		</div>

		{#if filtering}
			<span class="filter-count" title="Matching tasks of all loaded tasks">
				{formatCount(matchCount)} of {formatCount(totalCount)}
			</span>
		{/if}
	</div>

</div>

<style>
	.task-filter-bar {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
	}

	.filter-row {
		display: flex;
		align-items: center;
		gap: 7px;
		min-width: 0;
	}

	.filter-row > i {
		color: var(--text-tertiary);
		font-size: 12px;
		flex-shrink: 0;
	}

	.filter-input-wrap {
		position: relative;
		flex: 1;
		min-width: 0;
		display: flex;
		align-items: center;
	}

	.filter-input {
		width: 100%;
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 5px;
		padding: 4px 26px 4px 9px;
		color: var(--text-primary);
		font-size: 11px;
		font-family: inherit;
		outline: none;
		transition: border-color 0.15s;
	}

	.filter-input::placeholder {
		color: var(--text-tertiary);
		opacity: 0.8;
	}

	.filter-input:focus {
		border-color: var(--accent);
	}

	.filter-clear {
		position: absolute;
		right: 4px;
		display: flex;
		align-items: center;
		justify-content: center;
		width: 18px;
		height: 18px;
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		cursor: pointer;
		border-radius: 4px;
		padding: 0;
		font-size: 10px;
	}

	.filter-clear:hover {
		color: var(--text-primary);
		background: var(--bg-highlight);
	}

	/* Completion menu — floats over the board below (the sticky head already
	   owns a z-index above the board's stacking context). OPAQUE: frost/glass
	   themes define --bg-elevated at ~60% alpha and a translucent menu lets
	   the board bleed through while reading it — rebuild the tint at full
	   alpha (plain fallback first for engines without relative colors). */
	.filter-completion {
		position: absolute;
		top: calc(100% + 4px);
		left: 0;
		min-width: 320px;
		max-width: min(560px, 92vw);
		max-height: 300px;
		overflow-y: auto;
		background: var(--bg-elevated, var(--bg-surface));
		background: rgb(from var(--bg-elevated, var(--bg-surface)) r g b / 1);
		border: 1px solid var(--border-default);
		border-radius: 8px;
		box-shadow: 0 12px 32px rgba(0, 0, 0, 0.35);
		z-index: 50;
		padding: 4px;
	}

	.completion-head,
	.completion-foot {
		font-size: 9px;
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--text-tertiary);
		padding: 4px 8px 2px;
	}

	.completion-foot {
		text-transform: none;
		letter-spacing: normal;
		border-top: 1px solid var(--border-subtle);
		margin-top: 3px;
		padding-top: 5px;
	}

	.completion-row {
		display: flex;
		align-items: baseline;
		gap: 10px;
		width: 100%;
		text-align: left;
		border: none;
		background: transparent;
		padding: 5px 8px;
		border-radius: 5px;
		cursor: pointer;
		color: var(--text-primary);
	}

	.completion-row.hl {
		background: var(--bg-highlight);
	}

	.row-op {
		font-size: 11px;
		font-weight: var(--font-semibold, 600);
		color: var(--accent);
		white-space: nowrap;
	}

	.row-hint {
		font-size: 10.5px;
		color: var(--text-tertiary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.filter-count {
		flex-shrink: 0;
		font-size: 10px;
		font-variant-numeric: tabular-nums;
		color: var(--accent);
		white-space: nowrap;
	}

	.filter-chips {
		display: flex;
		align-items: center;
		gap: 5px;
		flex-wrap: wrap;
	}

	.filter-chip {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		background: var(--accent-dim, var(--bg-highlight));
		border: 1px solid var(--border-focus, var(--border-default));
		border-radius: 999px;
		padding: 1px 4px 1px 8px;
		font-size: 10px;
		color: var(--tag-text-accent, var(--text-primary));
		line-height: 16px;
	}

	.chip-key {
		color: var(--text-tertiary);
	}

	.chip-val {
		font-weight: var(--font-semibold, 600);
		max-width: 160px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.chip-x {
		display: flex;
		align-items: center;
		justify-content: center;
		width: 14px;
		height: 14px;
		border: none;
		background: transparent;
		color: inherit;
		cursor: pointer;
		padding: 0;
		font-size: 9px;
		border-radius: 999px;
		opacity: 0.7;
	}

	.chip-x:hover {
		opacity: 1;
		background: rgba(255, 255, 255, 0.14);
	}

	.chips-clear {
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 10px;
		cursor: pointer;
		padding: 2px 6px;
		border-radius: 4px;
		text-decoration: underline;
		text-underline-offset: 2px;
	}

	.chips-clear:hover {
		color: var(--text-primary);
	}

	@media (max-width: 767px) {
		/* Phone: the filter row starts HIDDEN — the funnel strip below
		   represents it (accent + match count while filtering) and slide-
		   expands the real row on tap. Desktop keeps both rows always. */
		.filter-row { display: none; }
		.filter-row.mobile-open {
			display: flex;
			animation: filter-slide 0.16s ease-out;
		}
		@keyframes filter-slide {
			from {
				opacity: 0;
				transform: translateY(-4px);
			}
		}

		.filter-collapsed {
			display: flex;
			align-items: center;
			gap: 8px;
			min-height: var(--tap-min, 40px);
			min-width: 0;
		}
		.filter-funnel {
			display: inline-flex;
			align-items: center;
			justify-content: center;
			gap: 5px;
			min-width: var(--tap-min, 40px);
			min-height: var(--tap-min, 40px);
			padding: 0 10px;
			background: var(--bg-deep);
			border: 1px solid var(--border-default);
			border-radius: 6px;
			color: var(--text-secondary);
			font-size: 14px;
			cursor: pointer;
			flex-shrink: 0;
			transition: border-color 0.15s, color 0.15s, background 0.15s;
		}
		.filter-funnel.active {
			background: var(--accent-dim, var(--bg-highlight));
			border-color: var(--accent);
			color: var(--accent);
		}
		.funnel-badge {
			display: inline-flex;
			align-items: center;
			justify-content: center;
			min-width: 18px;
			height: 16px;
			padding: 0 5px;
			border-radius: 999px;
			background: var(--accent);
			color: #fff;
			font-size: 10px;
			font-weight: 700;
			line-height: 1;
			font-variant-numeric: tabular-nums;
		}
		.funnel-preview {
			font-size: 11px;
			color: var(--text-tertiary);
			white-space: nowrap;
			overflow: hidden;
			text-overflow: ellipsis;
			min-width: 0;
		}

		/* Expanded row: 40px input (the global rule already floors the text
		   at 16px to stop focus-zoom), a matching clear target, and a
		   completion menu that can never leave a 360px screen. */
		.filter-input {
			min-height: var(--tap-min, 40px);
			padding-right: 44px;
			border-radius: 6px;
		}
		.filter-clear {
			width: var(--tap-min, 40px);
			height: var(--tap-min, 40px);
			right: 0;
			font-size: 13px;
		}
		.filter-completion {
			left: 0;
			width: calc(100vw - 48px);
			min-width: 0;
			max-width: none;
			max-height: min(300px, 45dvh);
		}
		.completion-row { padding: 8px 8px; }
		.row-op { flex-shrink: 0; }
		.row-hint { min-width: 0; overflow: visible; white-space: normal; overflow-wrap: anywhere; }
		.filter-count { font-size: 11px; }

		/* V3 toolbar-owned mode: the board's one-row toolbar owns the
		   trigger — the funnel hides and the row follows mobileOpen.
		   (Specificity outranks the v2 .filter-row.mobile-open rule.) */
		.task-filter-bar.toolbar-mode .filter-collapsed { display: none; }
		.task-filter-bar.toolbar-mode .filter-row { display: none; }
		.task-filter-bar.toolbar-mode.mobile-open .filter-row { display: flex; }
	}
</style>
