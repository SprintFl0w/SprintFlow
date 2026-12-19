<!--
	CalendarView.svelte — Education Edition Phase 4: the dashboard calendar.

	Cal.com's proven trio (month grid / week columns / agenda list) over the
	user's upcoming lessons: source rows come from ONE batched backend read
	(`GET /api/classroom/calendar?from=&to=` — classroom-enabled streams the
	viewer can access). Times are stored UTC on the wire (ISO with offset)
	and rendered in the VIEWER's local timezone via Intl — never a hardcoded
	zone. Each card carries a LIVE badge driven by the shared call store's
	realtime map (`sf-topic-{id}` — no second request) and a Join affordance
	deep-linking into the lesson's meeting (?call=meeting auto-joins).

	Self-degrades: a 403 (classroom edition off) hides the whole card
	silently — the fetch is coalesced per window (in-flight + TTL in
	_classroom.ts), so month/week navigation costs one request per window.

	Svelte 5 rules honored: every `$state` declared before the `$effect`
	that reads it (TDZ), no reactive Set/Map mutations (groupings are
	recreated inside `$derived`), the effect only tracks the window key.
-->
<script lang="ts">
	import EmptyState from "$lib/components/EmptyState.svelte";
	import {
		classroomApi,
		type CalendarLesson,
	} from "$lib/services/api/_classroom";
	import { callStore } from "$lib/services/calls.svelte";
	import { featureFlags } from "$lib/services/features.svelte";

	type ViewMode = "month" | "week" | "agenda";

	// ── state (ALL $state before the $effect — TDZ rule) ────────────────
	let view = $state<ViewMode>(
		typeof matchMedia !== "undefined" && matchMedia("(max-width: 767px)").matches
			? "agenda"
			: "month",
	);
	// Local midnight of the anchor day — month view shows its month, week
	// view its Monday-start week.
	let anchor = $state<Date>(startOfToday());
	let lessons = $state<CalendarLesson[]>([]);
	let loading = $state(true);
	let failed = $state(false);
	let forbidden = $state(false);
	let loadedKey = $state("");
	/** Course slice: "all" | stream_id. Client-side — every row already
	 *  carries stream_id/stream_name, so no second request. Falls back to
	 *  "all" in the derived when the selection isn't in the window. */
	let courseFilter = $state<string>("all");

	// ── date helpers (local-timezone math; never a hardcoded zone) ──────
	function startOfToday(): Date {
		const d = new Date();
		d.setHours(0, 0, 0, 0);
		return d;
	}
	function addDays(d: Date, n: number): Date {
		const c = new Date(d);
		c.setDate(c.getDate() + n);
		return c;
	}
	/** Monday-start week (Cal.com-style work week grid). */
	function mondayOf(d: Date): Date {
		return addDays(d, -((d.getDay() + 6) % 7));
	}
	/** Stable per-LOCAL-day key (cache + grouping buckets). */
	function dayKey(d: Date): string {
		return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
	}
	function isSameMonth(a: Date, b: Date): boolean {
		return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth();
	}

	// ── the visible window (drives the fetch — key is the tracked dep) ──
	interface WindowRange {
		key: string;
		from: Date;
		to: Date; // exclusive
		cells: Date[]; // month grid cells (empty otherwise)
	}

	const range = $derived.by(() => {
		if (view === "agenda") {
			const from = new Date();
			return {
				key: `agenda:${dayKey(startOfToday())}`,
				from,
				to: addDays(startOfToday(), 30),
				cells: [],
			} satisfies WindowRange;
		}
		if (view === "week") {
			const from = mondayOf(anchor);
			const cells = Array.from({ length: 7 }, (_, i) => addDays(from, i));
			return { key: `week:${dayKey(from)}`, from, to: addDays(from, 7), cells } satisfies WindowRange;
		}
		const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
		const gridStart = addDays(first, -((first.getDay() + 6) % 7));
		const cells = Array.from({ length: 42 }, (_, i) => addDays(gridStart, i));
		return {
			key: `month:${dayKey(gridStart)}`,
			from: gridStart,
			to: addDays(gridStart, 42),
			cells,
		} satisfies WindowRange;
	});

	$effect(() => {
		// Classroom-off workspaces never fire the request (2026-12-19: the boot
		// 403 noise) — reading the flag here tracks it, so when flags land the
		// effect re-runs and the window loads once.
		if (!featureFlags.classroomEnabled) {
			// edition off — hide the card entirely, never fire the 403
			forbidden = true;
			loading = false;
			return;
		}
		// Tracks the window ONLY (primitive key inside the object; the
		// object itself is recreated per view/anchor change — no loops,
		// because nothing this effect writes is read back by it).
		void loadWindow(range);
	});

	async function loadWindow(w: WindowRange) {
		if (forbidden || loadedKey === w.key) return;
		loadedKey = w.key;
		loading = true;
		failed = false;
		try {
			const rows = await classroomApi.calendar(w.from.toISOString(), w.to.toISOString());
			if (loadedKey !== w.key) return; // the viewer moved on mid-flight
			lessons = rows;
		} catch (e: any) {
			if (loadedKey !== w.key) return;
			if (e?.status === 403) {
				forbidden = true; // edition off — hide silently
				loading = false;
				return;
			}
			failed = true;
		} finally {
			if (loadedKey === w.key) loading = false;
		}
	}

	// ── grouping (recreated per recompute — no reactive collections) ────
	/** Distinct courses across the loaded window (chip list) — sorted by
	 *  name so the row is stable as windows change. */
	const courses = $derived.by(() => {
		const map = new Map<string, string>();
		for (const l of lessons) {
			if (l.stream_id && !map.has(l.stream_id)) map.set(l.stream_id, l.stream_name || "Course");
		}
		return [...map.entries()].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name));
	});
	const courseActive = $derived(courseFilter !== "all" && courses.some((c) => c.id === courseFilter));
	const visibleLessons = $derived(courseActive ? lessons.filter((l) => l.stream_id === courseFilter) : lessons);
	const byDay = $derived.by(() => {
		const map = new Map<string, CalendarLesson[]>();
		for (const l of visibleLessons) {
			const k = dayKey(new Date(l.starts_at));
			const arr = map.get(k);
			if (arr) arr.push(l);
			else map.set(k, [l]);
		}
		return map;
	});
	const agendaDays = $derived([...byDay.entries()]);
	const hasLessons = $derived(visibleLessons.length > 0);

	// ── Intl formatters — the viewer's locale + zone, always ────────────
	const timeFmt = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
	const dayFmt = new Intl.DateTimeFormat(undefined, { weekday: "long", month: "long", day: "numeric" });
	const monthFmt = new Intl.DateTimeFormat(undefined, { month: "long", year: "numeric" });
	const weekdayFmt = new Intl.DateTimeFormat(undefined, { weekday: "short" });

	function timeRange(l: CalendarLesson): string {
		const start = new Date(l.starts_at);
		const end = l.ends_at ? new Date(l.ends_at) : null;
		return end ? `${timeFmt.format(start)} – ${timeFmt.format(end)}` : timeFmt.format(start);
	}
	function dayLabel(d: Date): string {
		return dayFmt.format(d);
	}
	function isToday(d: Date): boolean {
		return dayKey(d) === dayKey(new Date());
	}

	// ── navigation ──────────────────────────────────────────────────────
	function prev() {
		if (view === "month") anchor = new Date(anchor.getFullYear(), anchor.getMonth() - 1, 1);
		else if (view === "week") anchor = addDays(anchor, -7);
	}
	function next() {
		if (view === "month") anchor = new Date(anchor.getFullYear(), anchor.getMonth() + 1, 1);
		else if (view === "week") anchor = addDays(anchor, 7);
	}
	function today() {
		anchor = startOfToday();
	}

	const periodLabel = $derived.by(() => {
		if (view === "agenda") return "Next 30 days";
		if (view === "week") {
			const from = mondayOf(anchor);
			const to = addDays(from, 6);
			return `${dayFmt.format(from)} – ${dayFmt.format(to)}`;
		}
		return monthFmt.format(anchor);
	});

	function lessonHref(l: CalendarLesson): string {
		return `/streams/${l.stream_id}/topics/${l.topic_id}?call=meeting`;
	}
	function liveCall(l: CalendarLesson): boolean {
		return callStore.roomLiveCall(`sf-topic-${l.topic_id}`) !== null;
	}

	const VIEWS: { id: ViewMode; label: string }[] = [
		{ id: "month", label: "Month" },
		{ id: "week", label: "Week" },
		{ id: "agenda", label: "Agenda" },
	];

	const WEEKDAYS = $derived.by(() => {
		// Monday-first weekday header labels in the viewer's locale
		const monday = mondayOf(startOfToday());
		return Array.from({ length: 7 }, (_, i) => weekdayFmt.format(addDays(monday, i)));
	});
</script>

{#if !forbidden}
	<section class="cal-card" data-cal-section aria-label="Lesson calendar">
		<header class="head">
			<h2><i class="ph ph-calendar-blank"></i> Lessons</h2>
			<span class="period">{periodLabel}</span>
			<div class="nav" role="group" aria-label="Calendar navigation">
				{#if view !== "agenda"}
					<button class="nav-btn" onclick={prev} aria-label="Previous" title="Previous">
						<i class="ph ph-caret-left"></i>
					</button>
					<button class="nav-btn today" onclick={today}>Today</button>
					<button class="nav-btn" onclick={next} aria-label="Next" title="Next">
						<i class="ph ph-caret-right"></i>
					</button>
				{/if}
			</div>
			<div class="views" role="tablist" aria-label="Calendar view">
				{#each VIEWS as v (v.id)}
					<button
						class="view-btn"
						role="tab"
						aria-selected={view === v.id}
						data-cal-view={v.id}
						onclick={() => (view = v.id)}
					>
						{v.label}
					</button>
				{/each}
			</div>
		</header>

		{#if courses.length > 0}
			<div class="filters" role="group" aria-label="Filter by course" data-cal-filters>
				<button
					class="filter-chip"
					class:on={!courseActive}
					onclick={() => (courseFilter = "all")}
					data-filter="all"
				>
					All courses
				</button>
				{#each courses as c (c.id)}
					<button
						class="filter-chip"
						class:on={courseFilter === c.id}
						onclick={() => (courseFilter = courseFilter === c.id ? "all" : c.id)}
						data-filter={c.id}
						title={c.name}
					>
						{c.name}
					</button>
				{/each}
			</div>
		{/if}

		{#if loading && !hasLessons}
			<div class="state-row" data-cal-loading>
				<span class="ph ph-circle-notch spin"></span>
				<span>Loading lessons…</span>
			</div>
		{:else if failed}
			<EmptyState icon="ph ph-calendar-x" title="Couldn't load the calendar" subtitle="Try again in a moment.">
				<button
					class="retry"
					onclick={() => {
						loadedKey = "";
						void loadWindow(range);
					}}
				>
					Retry
				</button>
			</EmptyState>
		{:else if !hasLessons && lessons.length > 0}
			<!-- rows exist in the window, just not for this course -->
			<EmptyState
				icon="ph ph-funnel"
				title="No lessons for this course"
				subtitle="Pick another course, or All courses."
			/>
		{:else if !hasLessons}
			<EmptyState
				icon="ph ph-calendar-blank"
				title="No lessons scheduled"
				subtitle="When your lecturers schedule lessons, they land here in your local time."
			/>
		{:else if view === "month"}
			<div class="month" data-cal-month>
				{#each WEEKDAYS as wd (wd)}
					<div class="wd">{wd}</div>
				{/each}
				{#each range.cells as cell (dayKey(cell))}
					{@const dayLessons = byDay.get(dayKey(cell)) ?? []}
					<div
						class="cell"
						class:dim={!isSameMonth(cell, anchor)}
						class:today={isToday(cell)}
						data-cell={dayKey(cell)}
					>
						<span class="daynum">{cell.getDate()}</span>
						{#each dayLessons as l (l.lesson_id)}
							<a class="chip" href={lessonHref(l)} data-lesson data-topic-id={l.topic_id} data-starts={l.starts_at} title={l.title}>
								<span class="chip-time">{timeFmt.format(new Date(l.starts_at))}</span>
								<span class="chip-title">{l.title}</span>
								{#if liveCall(l)}<span class="live-dot" title="Live now">LIVE</span>{/if}
							</a>
						{/each}
					</div>
				{/each}
			</div>
		{:else if view === "week"}
			<div class="week" data-cal-week>
				{#each range.cells as cell (dayKey(cell))}
					<div class="wcol" data-cell={dayKey(cell)}>
						<div class="whead" class:today={isToday(cell)}>
							<span class="wd">{weekdayFmt.format(cell)}</span>
							<span class="daynum">{cell.getDate()}</span>
						</div>
						<div class="wlist">
							{#each byDay.get(dayKey(cell)) ?? [] as l (l.lesson_id)}
								<div class="wcard" data-lesson data-topic-id={l.topic_id} data-starts={l.starts_at}>
									<div class="wtime">
										{timeRange(l)}
										{#if liveCall(l)}<span class="live-dot" title="Live now">LIVE</span>{/if}
									</div>
									<a class="wtitle" href={lessonHref(l)}>{l.title}</a>
									<span class="wstream">{l.stream_name}</span>
									<a class="join" href={lessonHref(l)}>Join <i class="ph ph-arrow-up-right"></i></a>
								</div>
							{/each}
						</div>
					</div>
				{/each}
			</div>
		{:else}
			<div class="agenda" data-cal-agenda>
				{#each agendaDays as [key, dayLessons], i (key)}
					{@const first = new Date(dayLessons[0].starts_at)}
					<div class="aday" class:today={isToday(first)}>
						<div class="adate">
							{#if isToday(first)}<span class="today-pill">Today</span>{/if}
							<span class="adate-label">{dayLabel(first)}</span>
						</div>
						<div class="arows" data-cal-day={key}>
							{#each dayLessons as l (l.lesson_id)}
								<div class="arow" data-lesson data-topic-id={l.topic_id} data-starts={l.starts_at}>
									<span class="atime">{timeRange(l)}</span>
									<a class="atitle" href={lessonHref(l)}>{l.title}</a>
									<span class="astream">{l.stream_name}</span>
									{#if liveCall(l)}<span class="live-dot" title="Live now">LIVE</span>{/if}
									<a class="join" href={lessonHref(l)}>Join <i class="ph ph-arrow-up-right"></i></a>
								</div>
							{/each}
						</div>
					</div>
					{#if i < agendaDays.length - 1}<div class="aday-sep"></div>{/if}
				{/each}
			</div>
		{/if}
	</section>
{/if}

<style>
	.cal-card {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		padding: 14px 16px;
		display: flex;
		flex-direction: column;
		gap: 12px;
		min-width: 0;
	}

	.head {
		display: flex;
		align-items: baseline;
		gap: 10px;
		flex-wrap: wrap;
	}

	.head h2 {
		margin: 0;
		font-size: 13px;
		font-weight: var(--font-semibold, 500);
		color: var(--text-primary);
		display: flex;
		align-items: center;
		gap: 7px;
		letter-spacing: -0.01em;
	}

	.head h2 i {
		color: var(--text-tertiary);
		font-size: 14px;
	}

	.period {
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.nav {
		display: inline-flex;
		gap: 4px;
		margin-left: auto;
	}

	.nav-btn {
		width: 24px;
		height: 24px;
		border-radius: 4px;
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-tertiary);
		display: inline-flex;
		align-items: center;
		justify-content: center;
		font-size: 12px;
		cursor: pointer;
		transition: color 0.15s, border-color 0.15s;
	}

	.nav-btn.today {
		width: auto;
		padding: 0 8px;
		font-size: 10.5px;
	}

	.nav-btn:hover {
		color: var(--text-primary);
		border-color: var(--border-default);
	}

	.views {
		display: inline-flex;
		gap: 2px;
		background: var(--bg-highlight);
		border-radius: 4px;
		padding: 2px;
	}

	.view-btn {
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 10.5px;
		padding: 3px 9px;
		border-radius: 3px;
		cursor: pointer;
		transition: color 0.15s, background 0.15s;
	}

	.view-btn:hover {
		color: var(--text-primary);
	}

	.view-btn[aria-selected="true"] {
		background: var(--bg-surface);
		color: var(--text-primary);
		box-shadow: 0 1px 2px rgb(0 0 0 / 0.2);
	}

	.filters {
		display: flex;
		flex-wrap: wrap;
		gap: 4px;
		padding: 8px 14px 0;
	}

	.filter-chip {
		border: 1px solid var(--border-default);
		background: transparent;
		color: var(--text-tertiary);
		font-size: 10.5px;
		padding: 3px 10px;
		border-radius: 999px;
		cursor: pointer;
		max-width: 180px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		transition: color 0.15s, border-color 0.15s, background 0.15s;
	}

	.filter-chip:hover {
		color: var(--text-primary);
	}

	.filter-chip.on {
		background: var(--bg-highlight);
		border-color: var(--accent, var(--border-default));
		color: var(--text-primary);
	}

	.state-row {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 8px;
		padding: 28px 0;
		color: var(--text-tertiary);
		font-size: 11.5px;
	}

	.spin {
		animation: rot 0.9s linear infinite;
	}

	@keyframes rot {
		to {
			transform: rotate(360deg);
		}
	}

	.retry {
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-secondary);
		font-size: 11px;
		border-radius: 4px;
		padding: 4px 12px;
		cursor: pointer;
	}

	.retry:hover {
		color: var(--text-primary);
		border-color: var(--border-default);
	}

	/* ── month grid ── */
	.month {
		display: grid;
		grid-template-columns: repeat(7, 1fr);
		gap: 1px;
		background: var(--border-subtle);
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		overflow: hidden;
	}

	.month .wd {
		background: var(--bg-highlight);
		font-size: 9.5px;
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-tertiary);
		padding: 4px 6px;
		text-align: center;
	}

	.cell {
		background: var(--bg-surface);
		min-height: 62px;
		padding: 4px 5px;
		display: flex;
		flex-direction: column;
		gap: 2px;
		position: relative;
	}

	.cell.dim {
		opacity: 0.45;
	}

	.cell .daynum {
		font-size: 10px;
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
	}

	.cell.today .daynum {
		color: var(--accent, var(--text-primary));
		font-weight: var(--font-semibold, 500);
	}

	.chip {
		display: flex;
		align-items: center;
		gap: 4px;
		font-size: 9.5px;
		color: var(--text-secondary);
		background: var(--bg-highlight);
		border-radius: 2px;
		padding: 1px 4px;
		text-decoration: none;
		overflow: hidden;
		transition: background 0.15s;
	}

	.chip:hover {
		background: var(--bg-hover, var(--bg-highlight));
	}

	.chip-time {
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
		flex-shrink: 0;
	}

	.chip-title {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	/* ── week columns ── */
	.week {
		display: grid;
		grid-template-columns: repeat(7, 1fr);
		gap: 6px;
	}

	.wcol {
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	.whead {
		display: flex;
		align-items: baseline;
		gap: 4px;
		padding-bottom: 4px;
		border-bottom: 1px solid var(--border-subtle);
	}

	.whead .wd {
		font-size: 9.5px;
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-tertiary);
	}

	.whead .daynum {
		font-size: 11px;
		color: var(--text-secondary);
		font-variant-numeric: tabular-nums;
	}

	.whead.today .daynum {
		color: var(--accent, var(--text-primary));
		font-weight: var(--font-semibold, 500);
	}

	.wlist {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	.wcard {
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		padding: 6px 7px;
		display: flex;
		flex-direction: column;
		gap: 3px;
	}

	.wtime {
		font-size: 9.5px;
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
		display: flex;
		align-items: center;
		gap: 5px;
	}

	.wtitle {
		font-size: 11px;
		color: var(--text-primary);
		text-decoration: none;
		overflow: hidden;
		text-overflow: ellipsis;
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
	}

	.wtitle:hover {
		text-decoration: underline;
	}

	.wstream {
		font-size: 9.5px;
		color: var(--text-tertiary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	/* ── agenda ── */
	.agenda {
		display: flex;
		flex-direction: column;
	}

	.aday {
		display: grid;
		grid-template-columns: 150px 1fr;
		gap: 12px;
	}

	.adate {
		display: flex;
		align-items: baseline;
		gap: 7px;
		padding-top: 4px;
	}

	.today-pill {
		font-size: 9px;
		text-transform: uppercase;
		letter-spacing: 0.06em;
		background: var(--accent, var(--bg-highlight));
		color: var(--text-inverse, #fff);
		border-radius: 3px;
		padding: 1px 5px;
		flex-shrink: 0;
	}

	.adate-label {
		font-size: 11.5px;
		color: var(--text-secondary);
	}

	.aday-sep {
		border-top: 1px solid var(--border-subtle);
		margin: 8px 0;
	}

	.arows {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
	}

	.arow {
		display: flex;
		align-items: center;
		gap: 10px;
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		padding: 6px 10px;
		min-width: 0;
	}

	.atime {
		font-size: 10.5px;
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
		flex-shrink: 0;
		width: 155px;
	}

	.atitle {
		font-size: 11.5px;
		color: var(--text-primary);
		text-decoration: none;
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.atitle:hover {
		text-decoration: underline;
	}

	.astream {
		font-size: 10px;
		color: var(--text-tertiary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		flex-shrink: 0;
		max-width: 180px;
	}

	/* ── shared bits ── */
	.live-dot {
		font-size: 8.5px;
		font-weight: var(--font-semibold, 500);
		letter-spacing: 0.05em;
		color: #34d399;
		border: 1px solid currentColor;
		border-radius: 3px;
		padding: 0 4px;
		line-height: 1.5;
		flex-shrink: 0;
		animation: pulse 1.6s ease-in-out infinite;
	}

	@keyframes pulse {
		50% {
			opacity: 0.55;
		}
	}

	.join {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		font-size: 10px;
		color: var(--accent, var(--text-secondary));
		text-decoration: none;
		border: 1px solid var(--border-subtle);
		border-radius: 3px;
		padding: 2px 7px;
		flex-shrink: 0;
		transition: border-color 0.15s, color 0.15s;
	}

	.join:hover {
		border-color: var(--border-default);
		color: var(--text-primary);
	}

	.join i {
		font-size: 9px;
	}

	@media (max-width: 1000px) {
		.week {
			grid-template-columns: repeat(4, 1fr);
		}
		.week .wcol:nth-child(n + 5) {
			grid-column: auto;
		}
	}

	@media (max-width: 767px) {
		.week {
			grid-template-columns: 1fr;
		}
		.aday {
			grid-template-columns: 1fr;
			gap: 4px;
		}
		.atime {
			width: auto;
		}
		.cell {
			min-height: 44px;
		}
		.chip .chip-title {
			display: none;
		}
		.nav {
			order: 3;
			width: 100%;
			justify-content: flex-start;
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.spin,
		.live-dot {
			animation: none;
		}
	}
</style>
