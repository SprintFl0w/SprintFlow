<!--
	LecturerHome.svelte — Education Edition Phase 5: the lecturer dashboard.

	Rendered by DashboardHome when /api/classroom/me answers with
	role="lecturer". The rollup (`GET /classroom/streams/{id}/dashboard`)
	is fetched for the SELECTED course — a plain `<select>` when the
	lecturer owns several (mandated: no custom dropdown). Shows today's
	schedule, the falling-behind radar (attended <2 of last 3) with
	deep-links, and the student count. Times render CLIENT-LOCAL (the
	Phase 4 tz rule). The LIVE call strip is ALREADY solved by the
	dashboard shell/CallDock — deliberately NOT duplicated here.
-->
<script lang="ts">
	import EmptyState from "$lib/components/EmptyState.svelte";
	import {
		classroomApi,
		type ClassroomMe,
		type LecturerDashboard,
	} from "$lib/services/api/_classroom";

	interface Props {
		me: ClassroomMe;
	}

	let { me }: Props = $props();

	let selected = $state<string>("");
	/** Falls back to the first course until the user picks one — `me` rides
	 *  in as a prop, so reading it during init would capture a stale value. */
	const effectiveSelected = $derived(selected || me.lecturer_streams[0]?.id || "");
	let rollup = $state<LecturerDashboard | null>(null);
	let loading = $state(false);
	let failed = $state(false);
	let loadedFor = $state("");

	const timeFmt = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });

	function fmt(iso: string): string {
		const d = new Date(iso);
		return Number.isNaN(d.getTime()) ? "—" : timeFmt.format(d);
	}

	function topicHref(topicId: string, streamId: string): string {
		return `/streams/${streamId}/topics/${topicId}`;
	}

	const streams = $derived(me.lecturer_streams ?? []);
	const selectedName = $derived(streams.find((s) => s.id === selected)?.name ?? "");

	$effect(() => {
		// tracks the SELECTED STREAM ID only — loadRollup writes state the
		// effect never reads back, so this can't loop.
		void loadRollup(effectiveSelected);
	});

	async function loadRollup(streamId: string): Promise<void> {
		if (!streamId) return;
		if (loadedFor === streamId && rollup) return;
		loadedFor = streamId;
		loading = true;
		failed = false;
		try {
			const data = await classroomApi.streamDashboard(streamId);
			if (loadedFor !== streamId) return; // the picker moved on mid-flight
			rollup = data;
		} catch {
			if (loadedFor !== streamId) return;
			failed = true;
		} finally {
			if (loadedFor === streamId) loading = false;
		}
	}
</script>

<section class="lecturer-home" data-testid="lecturer-home" aria-label="Course dashboard">
	<header class="lh-head">
		<h3><i class="ph ph-chalkboard-teacher"></i> Course dashboard</h3>
		{#if streams.length > 1}
			<select class="picker" bind:value={selected} aria-label="Course">
				{#each streams as s (s.id)}
					<option value={s.id}>{s.name}</option>
				{/each}
			</select>
		{:else if streams.length === 1}
			<span class="course-name">{selectedName}</span>
		{/if}
	</header>

	{#if streams.length === 0}
		<EmptyState
			icon="ph ph-chalkboard-teacher"
			title="No courses yet"
			subtitle="Classroom streams you own will appear here."
		/>
	{:else if loading && !rollup}
		<div class="lh-state"><i class="ph ph-circle-notch spin"></i> Loading…</div>
	{:else if failed}
		<EmptyState
			icon="ph ph-warning"
			title="Couldn't load the course dashboard"
			subtitle="Try again in a moment."
		>
			<button class="retry" onclick={() => void loadRollup(effectiveSelected)}>Retry</button>
		</EmptyState>
	{:else if rollup}
		<div class="lh-grid">
			<div class="card" data-card="today">
				<span class="card-k">Today's schedule</span>
				{#if rollup.today.length === 0}
					<span class="card-empty">No lessons scheduled today.</span>
				{:else}
					{#each rollup.today as lesson (lesson.lesson_id)}
						<a class="today-row" href={topicHref(lesson.topic_id, rollup.stream_id)}>
							<span class="t-time">{fmt(lesson.starts_at)}</span>
							<span class="t-title">{lesson.title}</span>
						</a>
					{/each}
				{/if}
			</div>

			<div class="card" data-card="falling">
				<span class="card-k">Falling behind</span>
				{#if rollup.falling_behind.length === 0}
					<span class="card-empty" data-falling-empty>Everyone's keeping up.</span>
				{:else}
					{#each rollup.falling_behind as student (student.user_id)}
						<a
							class="fall-row"
							href={`/streams/${rollup.stream_id}`}
							data-falling
							title={`attended ${student.attended_last3} of the last 3 lessons`}
						>
							<span class="f-name">{student.name || student.user_id.slice(0, 8)}</span>
							<span class="f-missed">missed {student.missed_last3}</span>
						</a>
					{/each}
				{/if}
			</div>

			<div class="card" data-card="students">
				<span class="card-k">Students</span>
				<span class="big-num" data-student-count>{rollup.total_students}</span>
				<span class="card-empty">known to the course</span>
			</div>
		</div>
	{/if}
</section>

<style>
	.lecturer-home {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-left: 3px solid var(--accent);
		border-radius: var(--rounded-md, 6px);
		padding: 12px 16px 14px;
		display: flex;
		flex-direction: column;
		gap: 10px;
	}

	.lh-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 10px;
	}

	.lh-head h3 {
		margin: 0;
		font-size: 10px;
		font-weight: var(--font-semibold, 500);
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-tertiary);
		display: flex;
		align-items: center;
		gap: 6px;
	}

	.picker {
		font: inherit;
		font-size: 11px;
		color: var(--text-secondary);
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		border-radius: 4px;
		padding: 3px 8px;
		max-width: 220px;
	}

	.course-name {
		font-size: 11px;
		color: var(--text-secondary);
	}

	.lh-state {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 11px;
		color: var(--text-tertiary);
		padding: 6px 0;
	}

	.spin {
		animation: rotate 0.9s linear infinite;
	}

	@keyframes rotate {
		to {
			transform: rotate(360deg);
		}
	}

	.lh-grid {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
		gap: 10px;
	}

	.card {
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		padding: 10px 12px;
		display: flex;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
	}

	.card-k {
		font-size: 9px;
		font-weight: var(--font-semibold, 500);
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-tertiary);
	}

	.card-empty {
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.today-row {
		display: flex;
		align-items: baseline;
		gap: 8px;
		font-size: 11px;
		text-decoration: none;
		color: var(--text-secondary);
		padding: 2px 0;
		min-width: 0;
	}

	.today-row:hover .t-title {
		color: var(--accent);
	}

	.t-time {
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
		flex-shrink: 0;
	}

	.t-title {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		min-width: 0;
	}

	.fall-row {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 10px;
		font-size: 11px;
		text-decoration: none;
		color: var(--text-secondary);
		padding: 2px 0;
		min-width: 0;
	}

	.fall-row:hover .f-name {
		color: var(--accent);
	}

	.f-name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		min-width: 0;
	}

	.f-missed {
		color: #f87171;
		flex-shrink: 0;
		font-variant-numeric: tabular-nums;
	}

	.big-num {
		font-size: 20px;
		font-weight: var(--font-semibold, 500);
		color: var(--text-primary);
		font-variant-numeric: tabular-nums;
	}

	.retry {
		font: inherit;
		font-size: 11px;
		color: var(--accent);
		background: transparent;
		border: 1px solid color-mix(in srgb, var(--accent) 45%, transparent);
		border-radius: 4px;
		padding: 3px 10px;
		cursor: pointer;
	}

	@media (prefers-reduced-motion: reduce) {
		.spin {
			animation: none;
		}
	}
</style>
