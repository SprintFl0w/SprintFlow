<!--
	StudentHome.svelte — Education Edition Phase 5: the student dashboard.

	Rendered by DashboardHome when /api/classroom/me answers with
	role="student" (the payload rides in as a prop — ONE boot request for
	the whole dashboard, coalesced in _classroom.ts). Cards match the
	app-chrome aesthetic (CheckInCard: bg-surface, hairline border, inset
	accent bar, 10px uppercase headers). Every time renders CLIENT-LOCAL
	via Intl (the Phase 4 tz rule); the LIVE badge derives from the shared
	call store's realtime map — no second request.

	SELF-DEGRADES: when there is no classroom activity at all (no courses,
	no homework, no upcoming) the whole card hides — the generic dashboard
	stays the surface.
-->
<script lang="ts">
	import {
		classroomApi,
		type ClassroomMe,
	} from "$lib/services/api/_classroom";
	import { callStore } from "$lib/services/calls.svelte";

	interface Props {
		me: ClassroomMe;
	}

	let { me }: Props = $props();

	const timeFmt = new Intl.DateTimeFormat(undefined, {
		weekday: "short",
		hour: "numeric",
		minute: "2-digit",
	});

	function fmt(iso: string | null): string {
		if (!iso) return "—";
		const d = new Date(iso);
		return Number.isNaN(d.getTime()) ? "—" : timeFmt.format(d);
	}

	function lessonHref(topicId: string, streamId: string): string {
		return `/streams/${streamId}/topics/${topicId}?call=meeting`;
	}

	function topicHref(topicId: string, streamId: string): string {
		return `/streams/${streamId}/topics/${topicId}`;
	}

	function liveCall(topicId: string): boolean {
		return callStore.roomLiveCall(`sf-topic-${topicId}`) !== null;
	}

	const nextLesson = $derived(me.upcoming[0] ?? null);
	const homework = $derived(me.homework ?? []);
	const courses = $derived(me.courses ?? []);
	const grades = $derived(me.grades ?? []);

	/** Hidden only when the student has NO classroom presence at all. */
	const visible = $derived(
		Boolean(nextLesson || homework.length > 0 || courses.length > 0 || grades.length > 0),
	);

	function attendancePct(attended: number, held: number): string {
		return held > 0 ? `${Math.round((attended / held) * 100)}%` : "—";
	}
</script>

{#if visible}
	<section class="student-home" data-testid="student-home" aria-label="My courses">
		<header class="sh-head">
			<h3><i class="ph ph-graduation-cap"></i> My courses</h3>
		</header>

		<div class="sh-grid">
			{#if nextLesson}
				<div class="card next-lesson" data-card="next-lesson">
					<span class="card-k">Next lesson</span>
					<a class="nl-title" href={lessonHref(nextLesson.topic_id, nextLesson.stream_id)}>
						{nextLesson.title}
					</a>
					<div class="nl-meta">
						<span class="nl-time">{fmt(nextLesson.starts_at)}</span>
						{#if liveCall(nextLesson.topic_id)}
							<span class="live-dot" data-live title="Live now"></span>
						{/if}
					</div>
					<a class="join" href={lessonHref(nextLesson.topic_id, nextLesson.stream_id)}>
						Join <i class="ph ph-arrow-up-right"></i>
					</a>
				</div>
			{/if}

			{#if courses.length > 0}
				<div class="card" data-card="attendance">
					<span class="card-k">Attendance</span>
					{#each courses as course (course.stream_id)}
						<div class="att-row" data-course={course.stream_id}>
							<span class="att-name" title={course.stream_name}>{course.stream_name}</span>
							<span class="att-count">{course.attended}/{course.lessons_held}</span>
							<span class="att-pct">{attendancePct(course.attended, course.lessons_held)}</span>
							<span class="dots" title="Last 3 lessons">
								{#each course.last_lessons as lesson (lesson.topic_id)}
									<span
										class="dot"
										class:on={lesson.attended}
										class:late={lesson.attended && lesson.late}
									></span>
								{/each}
							</span>
						</div>
					{/each}
				</div>
			{/if}

			{#if homework.length > 0}
				<div class="card" data-card="homework">
					<span class="card-k">Homework</span>
					{#each homework.slice(0, 6) as row (row.topic_id)}
						<a class="hw-row" href={topicHref(row.topic_id, row.stream_id)} data-homework>
							<span class="hw-title">{row.title}</span>
							<span class="hw-due">due {fmt(row.due_date)}</span>
						</a>
					{/each}
				</div>
			{/if}

			{#if grades.length > 0}
				<div class="card" data-card="scores">
					<span class="card-k">My scores</span>
					{#each grades.slice(0, 6) as grade (grade.topic_id)}
						<div class="grade-row">
							<span class="grade-title" title={grade.title}>{grade.title || grade.topic_id.slice(0, 8)}</span>
							<span class="grade-pts">{grade.points}/{grade.max}</span>
						</div>
					{/each}
				</div>
			{/if}
		</div>
	</section>
{/if}

<style>
	.student-home {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-left: 3px solid var(--accent);
		border-radius: var(--rounded-md, 6px);
		padding: 12px 16px 14px;
		display: flex;
		flex-direction: column;
		gap: 10px;
	}

	.sh-head h3 {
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

	.sh-grid {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
		gap: 10px;
	}

	.card {
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		padding: 10px 12px;
		display: flex;
		flex-direction: column;
		gap: 8px;
		min-width: 0;
	}

	.card-k {
		font-size: 9px;
		font-weight: var(--font-semibold, 500);
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-tertiary);
	}

	/* next lesson */
	.nl-title {
		font-size: 12px;
		font-weight: var(--font-semibold, 500);
		color: var(--text-primary);
		text-decoration: none;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.nl-title:hover {
		color: var(--accent);
	}

	.nl-meta {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 11px;
		color: var(--text-secondary);
	}

	.live-dot {
		width: 7px;
		height: 7px;
		border-radius: 50%;
		background: #34d399;
		animation: pulse 1.6s ease-in-out infinite;
	}

	@keyframes pulse {
		0%, 100% { opacity: 1; }
		50% { opacity: 0.35; }
	}

	.join {
		align-self: flex-start;
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 11px;
		color: var(--accent);
		text-decoration: none;
		border: 1px solid color-mix(in srgb, var(--accent) 45%, transparent);
		border-radius: 4px;
		padding: 3px 10px;
	}

	.join:hover {
		background: color-mix(in srgb, var(--accent) 9%, transparent);
	}

	/* attendance */
	.att-row {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 11px;
		min-width: 0;
	}

	.att-name {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--text-secondary);
	}

	.att-count,
	.att-pct {
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
		flex-shrink: 0;
	}

	.dots {
		display: inline-flex;
		gap: 3px;
		flex-shrink: 0;
	}

	.dot {
		width: 7px;
		height: 7px;
		border-radius: 50%;
		border: 1px solid var(--border-default);
	}

	.dot.on {
		background: var(--accent);
		border-color: var(--accent);
	}

	.dot.late {
		background: color-mix(in srgb, #f59e0b 65%, transparent);
		border-color: transparent;
	}

	/* homework */
	.hw-row {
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

	.hw-row:hover .hw-title {
		color: var(--accent);
	}

	.hw-title {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		min-width: 0;
	}

	.hw-due {
		color: var(--text-tertiary);
		flex-shrink: 0;
		font-variant-numeric: tabular-nums;
	}

	/* scores */
	.grade-row {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 10px;
		font-size: 11px;
		padding: 2px 0;
		min-width: 0;
	}

	.grade-title {
		color: var(--text-secondary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		min-width: 0;
	}

	.grade-pts {
		color: var(--text-primary);
		font-variant-numeric: tabular-nums;
		flex-shrink: 0;
	}

	@media (prefers-reduced-motion: reduce) {
		.live-dot {
			animation: none;
		}
	}
</style>
