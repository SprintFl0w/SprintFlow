<!--
	TaskFullView.svelte — the maximized, nearly-full-page task dialog.

	Replaces the topic header's inline "expandable details row": the task
	DESCRIPTION (always markdown), the LINK LIST (own row) and the ACTIVITY
	LOG open here, next to a RIGHT SIDEBAR that shows every header-cluster
	icon IN DETAIL (who: assignee/reporter/participants/presence — state:
	priority/progress/status/sprint/due/blockers — activity: counts+times).

	Nearly full page (96vw × 92vh, native <dialog> showModal → top layer,
	immune to stacking/backdrop traps — same house pattern as Popover).

	Reusable from any surface: pass `topicId` (+ optional `topic` for
	instant hydration and `viewers` when the caller knows them). The main
	task dashboard's MyWork rows open it with just the id.
-->
<script lang="ts">
	import {
		relationsApi,
		streamsApi,
		topicsApi,
		type TopicActivityRow,
	} from "$lib/services/api";
	import { fetchUsers } from "$lib/utils/mentions";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import { streamStatuses } from "$lib/services/stream-statuses.svelte";
	import {
		PRIORITY_META,
		PROGRESS_META,
		STATUS_META,
		PRIORITY_ORDER,
		PROGRESS_ORDER,
		getInitialsFromName,
		normalizePriority,
		normalizeProgress,
		normalizeStatus,
	} from "$lib/utils/emoji-utils";
	import MarkdownRenderer from "./MarkdownRenderer.svelte";
	import MarkdownEditor from "./MarkdownEditor.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import TagChips from "$lib/components/TagChips.svelte";
	import TopicRelations from "./TopicRelations.svelte";
import TopicAttachments from "./TopicAttachments.svelte";
import TopicEditModal from "./TopicEditModal.svelte";
import type { SprintSummary, Topic, TopicParticipant } from "$lib/types";
import { classroomApi } from "$lib/services/api/_classroom";
import { featureFlags } from "$lib/services/features.svelte";

	/** Lecturer check: the stream owner or a superuser. */
	const isSuperuser = $derived(
		(() => {
			try {
				return JSON.parse(localStorage.getItem("user") || "{}")?.is_superuser === true;
			} catch {
				return false;
			}
		})(),
	);
	/** Classroom edition — lesson schedule + quiz surfaces ride the sidebar. */
	const classroomOn = $derived(featureFlags.classroomEnabled);
	/** Lecturer check — server-gated to the stream owner/superuser; the
	 *  client mirrors it via `canManage` (the board's prop). Superusers
	 *  always pass. Declared AFTER the props destructure below. */

	// ── Classroom: the lesson's meeting time (classroom_lesson row) ───────
	let lessonStartsAt = $state<string | null>(null);
	let lessonEndsAt = $state<string | null>(null);
	let schedDraft = $state("");
	let schedEditing = $state(false);
	let schedSaving = $state(false);
	let schedError = $state("");

	function loadLessonSchedule() {
		if (!topicId || !classroomOn) return;
		classroomApi
			.lessonSchedule(topicId)
			.then((s) => {
				lessonStartsAt = s.starts_at;
				lessonEndsAt = s.ends_at;
			})
			.catch(() => {});
	}

	async function saveSchedule() {
		if (!schedDraft || !topicId) return;
		schedSaving = true;
		schedError = "";
		try {
			const starts = new Date(schedDraft);
			const res = await classroomApi.scheduleLesson(topicId, {
				starts_at: starts.toISOString(),
			});
			lessonStartsAt = res.starts_at;
			lessonEndsAt = res.ends_at;
			schedEditing = false;
		} catch (e) {
			schedError = e instanceof Error ? e.message : "Could not save";
		} finally {
			schedSaving = false;
		}
	}

	function fmtLessonTime(iso: string | null): string {
		if (!iso) return "Not scheduled";
		const d = new Date(iso);
		return d.toLocaleString([], {
			weekday: "short",
			month: "short",
			day: "numeric",
			hour: "2-digit",
			minute: "2-digit",
		});
	}

	/** Quiz state (both sides — the role split is server-enforced). */
	let quizzes = $state<{ id: string; title: string; status: string }[]>([]);
	let liveQuiz = $state<import("$lib/services/api/_classroom").StudentQuiz | null>(null);
	let quizAnswers = $state<Record<string, number>>({});
	let quizSubmitting = $state(false);
	let quizNotice = $state("");

	function loadQuizzes() {
		if (!topicId || !classroomOn) return;
		classroomApi
			.listQuizzes(topicId)
			.then((rows) => {
				quizzes = rows;
				// LIVE → the answerable card. CLOSED → the verdict card (the
				// grade-at-close contract: verdicts arrive only after close, so
				// the closed view IS the payload students need most).
				const showable = rows.find((q) => q.status === "live") ?? rows.find((q) => q.status === "closed");
				if (showable) {
					void classroomApi
						.studentQuiz(topicId, showable.id)
						.then((v) => (liveQuiz = v))
						.catch(() => {});
				}
			})
			.catch(() => {});
	}

	async function submitQuiz() {
		if (!liveQuiz || !topicId) return;
		quizSubmitting = true;
		quizNotice = "";
		try {
			const payload = liveQuiz.questions
				.filter((q) => quizAnswers[q.id] !== undefined)
				.map((q) => ({ question_id: q.id, answer_index: quizAnswers[q.id] }));
			if (!payload.length) {
				quizNotice = "Pick an answer first";
				return;
			}
			await classroomApi.answerQuiz(topicId, payload);
			quizNotice = "Answered — you can change it until the quiz closes";
			liveQuiz = await classroomApi.studentQuiz(topicId, liveQuiz.id);
		} catch (e) {
			quizNotice = e instanceof Error ? e.message : "Could not submit";
		} finally {
			quizSubmitting = false;
		}
	}

	interface Props {
		open: boolean;
		topicId: string;
		/** Optional hydration — skips the fetch flash when the caller has the row. */
		topic?: Topic | null;
		viewers?: Array<{ user_id: string; name: string }>;
		onclose?: () => void;
		/** "page" (default) = the centered near-full-page dialog;
		 *  "dock" = rendered INLINE in the board's inspector column —
		 *  part of the layout, no dialog element, no backdrop.
		 *  ("peek" is legacy — renders as the page dialog.) */
		variant?: "page" | "peek" | "dock";
		/** Stream-owner/superuser — gates classroom schedule editing. */
		canManage?: boolean;
	}

	let {
		open = $bindable(false),
		topicId,
		topic = null,
		viewers = [],
		onclose,
		variant = "page",
		canManage = false,
	}: Props = $props();

	/** Lecturer check — server-gated to the stream owner/superuser; the
	 *  client mirrors it via `canManage` (the board's prop). Superusers
	 *  always pass. */
	let canManageClassroom = $derived(canManage || isSuperuser);

	let detail = $state<Topic | null>(null);
	let participants = $state<TopicParticipant[]>([]);
	// Edit-dialog state (2026-10 user ask: ALL editable functions exist in
	// the peek/top-expanded panels too — the ✎ opens the topic edit dialog
	// and the +tick reloads every section in place).
	let showEditModal = $state(false);
	let reloadTick = $state(0);
	let messageCount = $state(0);
	let activities = $state<TopicActivityRow[]>([]);
	// Only a few recent entries — this is a glanceable log, not an archive;
	// the full edit/chat trail stays in the thread.
	const RECENT_ACTIVITIES = 5;
	let blockers = $state(0);
	let users = $state<Array<{ id: string; name: string; email?: string; avatarUrl?: string | null }>>([]);
	let loadError = $state("");
	/** Always-live field controls: per-field busy/error (keyed by field). */
	let fieldErrors = $state<Record<string, string>>({});
	let fieldBusy = $state<Record<string, boolean>>({});

	let dlg = $state<HTMLDialogElement | null>(null);

	// showModal is imperative — run once the dialog element exists.
	$effect(() => {
		if (dlg && open) dlg.showModal();
	});

	function requestClose() {
		open = false;
		onclose?.();
	}

	$effect(() => {
		streamStatuses.ensure();
	});

	$effect(() => {
		fetchUsers().then((list) => (users = list)).catch(() => {});
	});

	// Hydrate + (re)load everything while the dialog is open
	$effect(() => {
		if (!open || !topicId) return;
		void reloadTick; // an edit-save bumps this to refetch in place
		detail = topic ?? null;
		loadError = "";
		topicsApi
			.getById(topicId)
			.then((t) => (detail = t))
			.catch(() => (loadError = "Failed to load this task."));
		// Classroom edition: meeting time + quiz discovery for this lesson
		loadLessonSchedule();
		loadQuizzes();
		void loadLessonChoices();
		topicsApi
			.activity(topicId)
			.then((rows) => (activities = rows))
			.catch(() => (activities = []));
		relationsApi
			.list(topicId)
			.then(
				(r) =>
					(blockers = (r.incoming ?? []).filter((e) => e.relation === "blocks").length),
			)
			.catch(() => (blockers = 0));
	});

	// Sprint names — 2026-10 user ask: sprints are SHOWN for every peek
	// topic (name, not just "In sprint"); rides the coalesced list cache.
	let sprints = $state<SprintSummary[]>([]);
	$effect(() => {
		const sid = detail?.stream_id;
		if (!open || !sid) {
			sprints = [];
			return;
		}
		topicsApi
			.listSprints(sid)
			.then((list) => (sprints = list))
			.catch(() => (sprints = []));
	});
	const sprintName = $derived.by(() => {
		if (!detail?.sprint_id) return null;
		return sprints.find((s) => s.sprint_id === detail!.sprint_id)?.name ?? "Sprint";
	});

	// Participants + message volume ride the stream participants endpoint
	$effect(() => {
		const sid = detail?.stream_id;
		if (!open || !sid) return;
		streamsApi
			.getParticipants(sid)
			.then((res) => {
				const info = res.topics[topicId];
				participants = info?.participants || [];
				messageCount = info?.message_count || 0;
			})
			.catch(() => {
				participants = [];
			});
	});

	// ── M4: LESSON VARIANT — when the opened topic IS a lesson (tagged
	// #lesson), the sidebar reorders around what a lesson means: schedule,
	// quizzes, assignments rollup. Who/State collapse away (a lesson has no
	// assignee — its assignments do).
	const isLesson = $derived(
		classroomOn && (detail?.tags ?? []).some((t) => t.toLowerCase() === "lesson"),
	);

	/** Children rollup — rides the coalesced topics list (same cache the
	 *  Lesson picker uses). */
	let childStats = $state<{ total: number; done: number } | null>(null);
	$effect(() => {
		if (!open || !isLesson || !topicId) {
			childStats = null;
			return;
		}
		topicsApi
			.getAll()
			.then((all) => {
				const kids = all.filter((t) => t.parent_topic_id === topicId);
				childStats = {
					total: kids.length,
					done: kids.filter((t) => normalizeStatus(t.status) === "completed").length,
				};
			})
			.catch(() => (childStats = null));
	});

	// ── Derived display info ──────────────────────────────────────────
	const userAvatarOf = (id: string | null | undefined): string | null => userById.get(id ?? "")?.avatarUrl ?? null;
	const userById = $derived.by(() => {
		const map = new Map<string, { id: string; name: string; email?: string; avatarUrl?: string | null }>();
		for (const u of users) map.set(u.id, { ...u, avatarUrl: u.avatarUrl ?? (u as any).avatar_url ?? null });
		return map;
	});

	function displayName(id: string | null | undefined): string {
		if (!id) return "";
		return userById.get(id)?.name || "Unknown";
	}

	function actorName(id: string | null | undefined): string {
		if (!id) return "SprintFlow";
		return userById.get(id)?.name || "Someone";
	}

	const customStatuses = $derived(
		detail ? streamStatuses.get(detail.stream_id) : undefined,
	);

	const statusInfo = $derived.by(() => {
		if (!detail) return STATUS_META.not_started;
		// Snapshot the narrowed value — `detail` is reassignable $state, so
		// TS won't carry the null-check into the .find() closure below.
		const d = detail;
		const custom = customStatuses?.find((s) => s.value === d.status);
		if (custom) {
			return {
				label: custom.label,
				emoji: custom.emoji || "🏷️",
				color: custom.color || "#6E56CF",
			};
		}
		return STATUS_META[normalizeStatus(d.status)] ?? STATUS_META.not_started;
	});
	const priorityInfo = $derived(
		detail
			? (PRIORITY_META[normalizePriority(detail.priority)] ?? PRIORITY_META.normal)
			: PRIORITY_META.normal,
	);
	const progressInfo = $derived(
		detail
			? (PROGRESS_META[normalizeProgress(detail.progress)] ?? PROGRESS_META.empty)
			: PROGRESS_META.empty,
	);

	const assigneeId = $derived(
		detail
			? typeof detail.assignee === "object" && detail.assignee
				? detail.assignee.id
				: detail.assignee_id
			: null,
	);
	const reporterId = $derived(
		detail
			? typeof detail.reporter === "object" && detail.reporter
				? detail.reporter.id
				: detail.reporter_id
			: null,
	);

	/** Persist the tag list from the TagChips editor (PATCH tags). */
	async function persistTags(tags: string[]) {
		try {
			const updated = await topicsApi.update(topicId, { tags });
			if (updated && detail) {
				detail = { ...detail, tags: updated.tags ?? tags };
			}
		} catch (e) {
			console.error("Failed to update tags:", e);
		}
	}

	// ── Lesson choices — the "File under" select. Loads with the panel and
	// refreshes every open (choices change as lessons come and go).
	let lessonChoices = $state<Array<{ id: string; subject: string }>>([]);

	async function loadLessonChoices() {
		try {
			const all = await topicsApi.getAll();
			// any OTHER task in the stream can be the lesson (no self, no cycles)
			lessonChoices = all
				.filter((t) => t.id !== topicId && (t.topic_type ?? "task") === "task")
				.map((t) => ({ id: t.id, subject: t.subject }));
		} catch (e) {
			console.error("Failed to load lesson choices:", e);
		}
	}

	function dueColor(iso?: string | null): string {
		if (!iso) return "var(--text-tertiary)";
		const days = (new Date(iso).getTime() - Date.now()) / 86400000;
		if (days < 0) return "#F87171";
		if (days < 2) return "#FB923C";
		return "var(--text-secondary)";
	}

	function timeAgo(iso: string | null | undefined): string {
		if (!iso) return "";
		const diff = Date.now() - new Date(iso).getTime();
		const mins = Math.floor(diff / 60000);
		if (mins < 1) return "just now";
		if (mins < 60) return `${mins}m ago`;
		const hours = Math.floor(mins / 60);
		if (hours < 24) return `${hours}h ago`;
		const days = Math.floor(hours / 24);
		if (days < 7) return `${days}d ago`;
		return new Date(iso).toLocaleDateString();
	}

	function actIcon(a: TopicActivityRow): string {
		if (a.activity_type === "description_change") return "ph-text-aa";
		if (a.field_changed === "status") return "ph-arrows-clockwise";
		if (a.field_changed === "sprint_id") return "ph-person-simple-run";
		if (a.field_changed === "due_date") return "ph-calendar";
		if (a.field_changed === "assignee_id") return "ph-user-plus";
		if (a.field_changed === "priority") return "ph-flag";
		if (a.field_changed === "progress") return "ph-circle-dashed";
		return "ph-pencil-simple";
	}

	function actText(a: TopicActivityRow): string {
		if (a.activity_type === "description_change") return "updated the description";
		if (a.field_changed) {
			return `changed ${a.field_changed}: ${a.old_value || "—"} → ${a.new_value || "—"}`;
		}
		return a.activity_type.replace(/_/g, " ");
	}

	// ── REDESIGN 2026-12: ALWAYS-LIVE CONTROLS — no edit modes, no hover
	// pencils. Every field renders AS its control (Notion-style properties):
	// the value IS the select/input. Change it → saved. Title + description
	// save on blur; the rest save on change.
	/** Fallback status vocabulary when the stream has no custom workflow. */
	const FALLBACK_STATUSES = [
		{ value: "not_started", label: "Not started" },
		{ value: "in_progress", label: "In progress" },
		{ value: "review", label: "Review" },
		{ value: "completed", label: "Completed" },
		{ value: "blocked", label: "Blocked" },
		{ value: "cancelled", label: "Cancelled" },
	];

	const statusChoices = $derived.by(() => {
		const custom = detail ? streamStatuses.get(detail.stream_id) : null;
		return custom && custom.length > 0
			? custom.map((s) => ({ value: s.value, label: s.label }))
			: FALLBACK_STATUSES;
	});

	const priorityChoices = $derived(
		PRIORITY_ORDER.map((p) => ({ value: p, label: `${PRIORITY_META[p]?.emoji ?? ""} ${PRIORITY_META[p]?.label ?? p}`.trim() })),
	);
	const progressChoices = $derived(
		PROGRESS_ORDER.map((p) => ({ value: p, label: `${PROGRESS_META[p]?.emoji ?? ""} ${PROGRESS_META[p]?.label ?? p}`.trim() })),
	);
	const sprintChoices = $derived([
		{ value: "", label: "No sprint" },
		...sprints.map((s) => ({ value: s.sprint_id, label: s.name })),
	]);
	const assigneeChoices = $derived([
		{ value: "", label: "Unassigned" },
		...users.map((u) => ({ value: u.id, label: u.name || u.email })),
	]);

	async function persistField(field: string, value: string) {
		if (!detail) return;
		fieldErrors = { ...fieldErrors, [field]: "" };
		fieldBusy = { ...fieldBusy, [field]: true };
		try {
			const patch: Partial<Topic> =
				field === "assignee_id" || field === "sprint_id" || field === "due_date"
					? ({ [field]: value === "" ? null : value } as Partial<Topic>)
					: ({ [field]: value } as Partial<Topic>);
			const updated = await topicsApi.update(topicId, patch);
			detail = { ...detail, ...updated };
			reloadTick += 1; // activity log reflects the change
		} catch (e) {
			fieldErrors = { ...fieldErrors, [field]: e instanceof Error ? e.message : "Could not save" };
		} finally {
			fieldBusy = { ...fieldBusy, [field]: false };
		}
	}

	// Title — an input styled as the heading; Enter blurs (saves).
	let titleDraft = $state("");
	let titleBusy = $state(false);
	$effect(() => {
		// resync when a different topic opens or the server renames it
		if (detail && detail.id === topicId && document.activeElement?.tagName !== "INPUT") {
			titleDraft = detail.subject;
		}
	});
	async function persistTitle() {
		if (!detail || titleDraft.trim() === "" || titleDraft === detail.subject) return;
		titleBusy = true;
		try {
			const updated = await topicsApi.update(topicId, { subject: titleDraft.trim() });
			detail = { ...detail, ...updated };
			reloadTick += 1;
		} catch (e) {
			titleDraft = detail.subject; // revert on failure
		} finally {
			titleBusy = false;
		}
	}

	// Description — a prose textarea that saves on blur (change detection).
	let descDraft = $state("");
	let descDirty = $state(false);
	$effect(() => {
		if (detail && detail.id === topicId && !descDirty) descDraft = detail.description ?? "";
	});
	async function persistDesc() {
		if (!detail || !descDirty) return;
		descDirty = false;
		if (descDraft === (detail.description ?? "")) return;
		try {
			const updated = await topicsApi.updateDescription(topicId, descDraft);
			detail = { ...detail, ...updated };
			reloadTick += 1;
		} catch {
			descDirty = true; // keep draft so nothing is lost
		}
	}
</script>

{#snippet tfvContent()}
		<div class="tfv-head">
			<div class="tfv-head-left">
				{#if detail}
					<span class="tfv-emoji" title="Priority: {priorityInfo.label}">{priorityInfo.emoji}</span>
					<span class="tfv-emoji" title="Progress: {progressInfo.label}">{progressInfo.emoji}</span>
					<span class="tfv-emoji" title="Status: {statusInfo.label}">{statusInfo.emoji}</span>
				{/if}
				<!-- REDESIGN: the title IS an input (Notion-style) — click, type,
				     Enter/blur saves. -->
				<input
					class="tfv-title-input"
					bind:value={titleDraft}
					onblur={() => void persistTitle()}
					onkeydown={(e) => {
						if (e.key === "Enter") (e.currentTarget as HTMLInputElement).blur();
					}}
					disabled={titleBusy}
					aria-label="Task title"
				/>
				{#if detail?.stream}
					<a class="tfv-stream" href="/streams/{detail.stream.id}">{detail.stream.name}</a>
				{/if}
			</div>
			<button
				class="tfv-close"
				onclick={() => (showEditModal = true)}
				title="More settings (type, template)"
				aria-label="More settings"
			>
				<span class="ph ph-gear-six"></span>
			</button>
			<button class="tfv-close" onclick={requestClose} title="Close" aria-label="Close task view">
				<span class="ph ph-x"></span>
			</button>
		</div>

		{#if loadError}
			<div class="tfv-error">{loadError}</div>
		{:else if !detail}
			<div class="tfv-loading">Loading task…</div>
		{:else}
			<div class="tfv-body">
				<!-- MAIN COLUMN — description (live prose editor) · links · activity log -->
				<div class="tfv-main">
					<section class="tfv-section">
						<h3 class="tfv-label"><span class="ph ph-text-aa"></span> Description</h3>
						<!-- REDESIGN 2026-12: the description is a live CodeMirror (GFM)
						     editor styled as prose — click into it, type, blur saves.
						     No edit modes. -->
						<div class="tfv-desc-host">
							<MarkdownEditor
								bind:value={descDraft}
								rows={Math.min(14, Math.max(3, (descDraft.split("\n").length ?? 1) + 1))}
								placeholder="Write the brief, materials, links — markdown works"
								ariaLabel="Description"
								onInput={() => (descDirty = true)}
								onBlur={() => void persistDesc()}
							/>
						</div>
						{#if descDirty}<span class="tfv-hint">Unsaved — click away to save</span>{/if}
					</section>

					<!-- Links live in their OWN row/section, never inline -->
					<section class="tfv-section">
						<h3 class="tfv-label"><span class="ph ph-link"></span> Links</h3>
						<TopicRelations topicId={detail.id} compact />
					</section>

					<!-- The task's OWN files — bind to topic_id, not the thread.
					     TopicAttachments carries its own section header + Add
					     button, so no extra tfv-label here. -->
					<TopicAttachments topicId={detail.id} />

					<!-- Fully maximized → the activity log is part of the view -->
					<section class="tfv-section">
						<h3 class="tfv-label"><span class="ph ph-list-dashes"></span> Activity</h3>
						{#if activities.length === 0}
							<p class="tfv-desc empty">No recorded activity yet.</p>
						{:else}
							<div class="tfv-activity">
								{#each activities.slice(0, RECENT_ACTIVITIES) as a (a.id)}
									<div class="act-row">
										<i class="ph {actIcon(a)}"></i>
										<span class="act-text">
											<b>{actorName(a.user_id)}</b> {actText(a)}
										</span>
										<span class="act-time" title={isoChipTitle(a.created_at)}>
											{timeAgo(a.created_at)}
										</span>
									</div>
								{/each}
								{#if activities.length > RECENT_ACTIVITIES}
									<p class="act-more">+{activities.length - RECENT_ACTIVITIES} earlier changes</p>
								{/if}
							</div>
						{/if}
					</section>
				</div>

				<!-- RIGHT SIDEBAR — task variant: every header-cluster icon in
				     detail. LESSON variant (M4): schedule/quizzes/rollup first,
				     Who/State collapse away (a lesson has no assignee). -->
				<aside class="tfv-side">
					{#if isLesson}
						<!-- ORDER FOR A LESSON: Class time · Quizzes · Assignments -->
						{#if detail}
							<div class="side-section" data-testid="lesson-schedule">
								<h4>Class time</h4>
								<div class="side-row">
									<i class="ph ph-calendar-blank" title="Class time"></i>
									{#if schedEditing}
										<input class="sched-input" type="datetime-local" bind:value={schedDraft} />
										<button type="button" class="sched-btn" disabled={schedSaving} onclick={() => void saveSchedule()}>
											{schedSaving ? "…" : "Save"}
										</button>
										<button type="button" class="sched-btn" onclick={() => (schedEditing = false)}>✕</button>
									{:else}
										<span class="side-value lesson-time">{fmtLessonTime(lessonStartsAt)}</span>
										{#if canManageClassroom}
											<button
												type="button"
												class="sched-btn"
												onclick={() => {
													const d = lessonStartsAt ? new Date(lessonStartsAt) : new Date(Date.now() + 3600000);
													const pad = (n: number) => String(n).padStart(2, "0");
													schedDraft = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
													schedEditing = true;
												}}
												title="Set the class meeting time"
											><i class="ph ph-pencil-simple"></i></button>
										{/if}
									{/if}
								</div>
								{#if schedError}<div class="side-error">{schedError}</div>{/if}
							</div>

							{#if quizzes.length > 0}
								<div class="side-section" data-testid="lesson-quizzes">
									<h4>Quizzes</h4>
									{#each quizzes as q (q.id)}
										<div class="side-row">
											<i class="ph ph-list-checks" title="Quiz"></i>
											<span class="side-value">{q.title}</span>
											<span class="quiz-status {q.status}">{q.status.toUpperCase()}</span>
										</div>
									{/each}
									{#if liveQuiz}
										<div class="live-quiz" data-testid="live-quiz">
											{#each liveQuiz.questions as q (q.id)}
												<div class="lq-q">
													<div class="lq-prompt">{q.prompt}</div>
													{#if liveQuiz!.status === "closed"}
														<div class="lq-verdict {q.correct ? 'ok' : 'no'}">
															{q.correct === undefined ? "Not answered" : q.correct ? "Correct" : "Incorrect"}
														</div>
													{:else}
														<div class="lq-opts">
															{#each q.options as opt, oi}
																<label class="lq-opt" class:picked={quizAnswers[q.id] === oi}>
																	<input type="radio" name="lq-{q.id}" checked={quizAnswers[q.id] === oi} onchange={() => (quizAnswers[q.id] = oi)} />
																	<span>{opt}</span>
																</label>
															{/each}
														</div>
													{/if}
												</div>
											{/each}
											{#if liveQuiz.status !== "closed"}
												<button type="button" class="sched-btn accent" disabled={quizSubmitting} onclick={() => void submitQuiz()}>
													{quizSubmitting ? "…" : "Submit"}
												</button>
											{/if}
										</div>
									{/if}
									{#if quizNotice}<div class="side-error">{quizNotice}</div>{/if}
								</div>
							{/if}

							<div class="side-section">
								<h4>Assignments</h4>
								<div class="side-row">
									<i class="ph ph-clipboard-text" title="Assignments"></i>
									<span class="side-value">
										{childStats ? `${childStats.done}/${childStats.total} done` : "—"}
									</span>
								</div>
							</div>

							<div class="side-section">
								<h4>Tags</h4>
								<div class="side-row tags-row">
									<i class="ph ph-tag" title="Tags"></i>
									<TagChips
										tags={detail.tags ?? []}
										editable
										size="md"
										addTitle="Edit tags"
										onChanged={(next) => {
											if (!detail) return;
											detail = { ...detail, tags: next };
											void persistTags(next);
										}}
									/>
								</div>
							</div>
						{/if}
					{:else}
						<!-- TASK VARIANT (original order, now inline-editable) -->
						<div class="side-section">
							<h4>Who</h4>
						<label class="prop-row">
							<span class="prop-name">Assignee</span>
							<select
								class="prop-control"
								value={assigneeId ?? ""}
								disabled={fieldBusy.assignee_id}
								onchange={(e) => void persistField("assignee_id", e.currentTarget.value)}
							>
								{#each assigneeChoices as c (c.value)}<option value={c.value}>{c.label}</option>{/each}
							</select>
						</label>
						{#if fieldErrors.assignee_id}<div class="tfv-field-error">{fieldErrors.assignee_id}</div>{/if}
						{#if reporterId}
							<div class="side-row">
								<i class="ph ph-user" title="Reporter"></i>
								<UserAvatar name={displayName(reporterId)} avatarUrl={userAvatarOf(reporterId)} size={22} colorKey={reporterId} profileUser={{ id: reporterId, name: displayName(reporterId), avatar_url: userAvatarOf(reporterId) }} />
								<span class="side-value">{displayName(reporterId)}</span>
							</div>
						{/if}
						{#if participants.length > 0}
							<div class="side-row top">
								<i class="ph ph-users" title="Participants"></i>
								<div class="side-stack">
									{#each participants.slice(0, 8) as p (p.id)}
										<div class="side-person">
											<UserAvatar name={p.name} avatarUrl={p.avatar_url ?? userAvatarOf(p.id)} size={22} colorKey={p.id} profileUser={{ id: p.id, name: p.name, avatar_url: p.avatar_url ?? userAvatarOf(p.id) }} />
											<span class="side-value">{p.name}</span>
										</div>
									{/each}
									{#if participants.length > 8}
										<span class="side-value muted">+{participants.length - 8} more</span>
									{/if}
								</div>
							</div>
						{/if}
						{#if viewers.length > 0}
							<div class="side-row">
								<i class="ph ph-eye" title="Viewing now"></i>
								<span class="side-value">{viewers.map((v) => v.name).join(", ")}</span>
							</div>
						{/if}
					</div>

					<div class="side-section">
						<h4>State</h4>
						<!-- REDESIGN: each property row IS the control. No edit
						     mode — change the value, it saves. -->
						<!-- OPTION BUTTONS (2026-12-17 user ask): no <select> combos
						     for the stat fields — values as inline chips; the
						     current one fills accent. Click = save, in place. -->
						<div class="prop-row option-row">
							<span class="prop-name">Priority</span>
							<div class="option-chips" role="radiogroup" aria-label="Priority">
								{#each priorityChoices as c (c.value)}
									<button class="opt-chip" class:selected={detail.priority === c.value} role="radio" aria-checked={detail.priority === c.value} disabled={fieldBusy.priority} onclick={() => void persistField("priority", c.value)}>{c.label}</button>
								{/each}
							</div>
						</div>
						{#if fieldErrors.priority}<div class="tfv-field-error">{fieldErrors.priority}</div>{/if}
						<div class="prop-row option-row">
							<span class="prop-name">Progress</span>
							<div class="option-chips" role="radiogroup" aria-label="Progress">
								{#each progressChoices as c (c.value)}
									<button class="opt-chip" class:selected={detail.progress === c.value} role="radio" aria-checked={detail.progress === c.value} disabled={fieldBusy.progress} onclick={() => void persistField("progress", c.value)}>{c.label}</button>
								{/each}
							</div>
						</div>
						{#if fieldErrors.progress}<div class="tfv-field-error">{fieldErrors.progress}</div>{/if}
						<div class="prop-row option-row">
							<span class="prop-name">Status</span>
							<div class="option-chips" role="radiogroup" aria-label="Status">
								{#each statusChoices as c (c.value)}
									<button class="opt-chip" class:selected={detail.status === c.value} role="radio" aria-checked={detail.status === c.value} disabled={fieldBusy.status} onclick={() => void persistField("status", c.value)}>{c.label}</button>
								{/each}
							</div>
						</div>
						{#if fieldErrors.status}<div class="tfv-field-error">{fieldErrors.status}</div>{/if}
						<label class="prop-row">
							<span class="prop-name">Sprint</span>
							<select
								class="prop-control"
								value={detail.sprint_id ?? ""}
								disabled={fieldBusy.sprint_id}
								onchange={(e) => void persistField("sprint_id", e.currentTarget.value)}
							>
								{#each sprintChoices as c (c.value)}<option value={c.value}>{c.label}</option>{/each}
							</select>
						</label>
						{#if fieldErrors.sprint_id}<div class="tfv-field-error">{fieldErrors.sprint_id}</div>{/if}
						<label class="prop-row">
							<span class="prop-name">Due date</span>
							<input
								class="prop-control"
								type="date"
								value={detail.due_date ? detail.due_date.slice(0, 10) : ""}
								disabled={fieldBusy.due_date}
								onchange={(e) => void persistField("due_date", e.currentTarget.value)}
							/>
						</label>
						{#if fieldErrors.due_date}<div class="tfv-field-error">{fieldErrors.due_date}</div>{/if}
						{#if blockers > 0}
							<div class="prop-row">
								<span class="prop-name">Blocked by</span>
								<span class="prop-static danger">⛔ {blockers}</span>
							</div>
						{/if}
					</div>

					<div class="side-section">
						<h4>Tags</h4>
						<div class="side-row tags-row">
							<i class="ph ph-tag" title="Tags"></i>
							<TagChips
								tags={detail.tags ?? []}
								editable
								size="md"
								addTitle="Edit tags"
								onChanged={(next) => {
									if (!detail) return;
									detail = { ...detail, tags: next };
									void persistTags(next);
								}}
							/>
						</div>
					</div>

					<div class="side-section">
						<h4>File under</h4>
						<!-- REDESIGN: the lesson is a plain select — pick where this
						     belongs; nothing to "set". -->
						<label class="prop-row">
							<span class="prop-name">Lesson</span>
							<select
								class="prop-control"
								value={detail.parent_topic_id ?? ""}
								disabled={fieldBusy.parent_topic_id}
								onchange={(e) => void persistField("parent_topic_id", e.currentTarget.value)}
							>
								<option value="">— unfiled —</option>
								{#each lessonChoices as c (c.id)}
									<option value={c.id}>{c.subject}</option>
								{/each}
							</select>
						</label>
						{#if fieldErrors.parent_topic_id}<div class="tfv-field-error">{fieldErrors.parent_topic_id}</div>{/if}
					</div>
					{/if}

					<div class="side-section">
						<h4>Activity</h4>
						<div class="side-row">
							<i class="ph ph-chat-circle" title="Messages"></i>
							<span class="side-value">{messageCount} message{messageCount === 1 ? "" : "s"}</span>
						</div>
						<div class="side-row">
							<i class="ph ph-clock" title="Created"></i>
							<span class="side-value" title={isoChipTitle(detail.created_at)}>{timeAgo(detail.created_at)}</span>
						</div>
						<div class="side-row">
							<i class="ph ph-arrows-counter-clockwise" title="Updated"></i>
							<span class="side-value" title={isoChipTitle(detail.updated_at)}>{timeAgo(detail.updated_at)}</span>
						</div>
					</div>
				</aside>
			</div>
		{/if}
	{/snippet}

	{#if open}
		{#if variant === "dock"}
			<!-- DOCK: rendered inline in the board's inspector column — part of
			     the layout, no dialog element, no backdrop, no floating. -->
			<div class="task-dock" data-testid="task-dock">
				{@render tfvContent()}
			</div>
		{:else}
			<dialog
				bind:this={dlg}
				class="task-fullview"
				onclose={() => {
					open = false;
					onclose?.();
				}}
				onclick={(e) => {
					if (e.target === dlg) requestClose();
				}}
			>
				{@render tfvContent()}
			</dialog>
		{/if}

		<!-- More-settings modal: only fields the inspector doesn't own
		     (type/template/stream). -->
		<TopicEditModal
			topicId={topicId}
			isOpen={showEditModal}
			onClose={() => (showEditModal = false)}
			onSave={() => {
				showEditModal = false;
				reloadTick += 1;
			}}
		/>
	{/if}

<style>
	/* ── DOCK (redesign): part of the board layout, not a floating layer. */
	.task-dock {
		height: 100%;
		display: flex;
		flex-direction: column;
		background: var(--bg-surface);
		border-left: 1px solid var(--border-default);
		color: var(--text-primary);
		overflow: hidden;
	}
	.task-dock .tfv-body {
		flex: 1;
	}
	.task-dock .tfv-head {
		position: sticky;
		top: 0;
		z-index: 2;
		background: var(--bg-surface);
	}
	/* The dock is a real column: single-column stack (main sections flow,
	   the property list follows) — no internal two-column squeeze. */
	.task-dock .tfv-body {
		display: flex;
		flex-direction: column;
		overflow-y: auto;
	}
	.task-dock .tfv-main {
		flex: none;
		max-width: none;
	}
	.task-dock .tfv-side {
		width: auto;
		border-left: none;
		border-top: 1px solid var(--border-subtle);
		padding-top: 10px;
	}

	.task-fullview {
		width: min(1500px, 96vw);
		height: 92vh;
		max-width: none;
		max-height: none;
		/* CENTER: app.css's `* { margin: 0 }` reset kills the UA's native
		   `margin: auto` centering, pinning the dialog top-left. Explicit. */
		margin: auto;
		padding: 0;
		border: 1px solid var(--border-default);
		border-radius: 12px;
		background: var(--bg-surface);
		/* Frost/glass themes define --bg-surface at ~66% alpha (for the
		   frosted bars) — the MAXIMIZED dialog must be OPAQUE: same theme
		   tint rebuilt at full alpha. Browsers without relative-color
		   syntax keep the fallback above. */
		background-color: rgb(from var(--bg-surface) r g b / 1);
		color: var(--text-primary);
		overflow: hidden;
		display: flex;
		flex-direction: column;
	}
	.task-fullview::backdrop {
		background: rgba(0, 0, 0, 0.55);
	}

	/* ── PEEK variant (2026-10 user ask: "detail expanded view like in
	   Linear"): a RIGHT-SIDE expanded panel instead of the centered
	   page — the board list stays visible behind a light dim. Desktop
	   only (≤767px keeps the full-screen sheet). The internal two-column
	   grid stacks so the side fields flow under the description. ──── */
	@media (min-width: 768px) {
		.task-fullview.peek {
			inset: 0 0 0 auto;
			width: min(62vw, 780px);
			height: 100dvh;
			max-width: none;
			max-height: none;
			margin: 0;
			border: none;
			border-left: 1px solid var(--border-default);
			border-radius: 0;
			box-shadow: -28px 0 64px rgba(0, 0, 0, 0.45);
		}
		.task-fullview.peek::backdrop {
			background: rgba(0, 0, 0, 0.28);
		}
		.task-fullview.peek .tfv-body {
			grid-template-columns: minmax(0, 1fr);
		}
		.task-fullview.peek .tfv-side {
			border-left: none;
			border-top: 1px solid var(--border-subtle);
		}
	}

	.tfv-head {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 12px 16px;
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}
	.tfv-head-left {
		display: flex;
		align-items: center;
		gap: 8px;
		flex: 1;
		min-width: 0;
	}
	.tfv-emoji {
		font-size: 15px;
		line-height: 1;
		flex-shrink: 0;
	}
	.tfv-title {
		margin: 0;
		font-size: 16px;
		font-weight: 700;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		min-width: 0;
	}
	.tfv-stream {
		flex-shrink: 0;
		font-size: 11px;
		font-weight: 600;
		color: var(--text-secondary);
		background: var(--bg-elevated);
		border-radius: 4px;
		padding: 2px 7px;
		text-decoration: none;
	}
	.tfv-stream:hover { color: var(--accent); }
	.tfv-close {
		flex-shrink: 0;
		background: transparent;
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 13px;
		padding: 4px 8px;
		display: inline-flex;
		align-items: center;
		transition: all 0.15s;
	}
	.tfv-close:hover {
		color: var(--text-primary);
		border-color: var(--accent);
		background: var(--bg-highlight);
	}

	.tfv-loading,
	.tfv-error {
		padding: 40px;
		text-align: center;
		color: var(--text-tertiary);
		font-style: italic;
	}
	.tfv-error { color: var(--status-blocked, #f43f5e); font-style: normal; }

	.tfv-body {
		flex: 1;
		min-height: 0;
		/* ONE scroll for the whole dialog — never dual scrolling panes */
		overflow-y: auto;
		display: grid;
		grid-template-columns: 1fr 300px;
		gap: 0;
	}

	/* MAIN — description · links · activity, each its own row */
	.tfv-main {
		padding: 14px 18px 20px;
		display: flex;
		flex-direction: column;
		gap: 16px;
		min-width: 0; /* grid child: never let long content blow the column */
	}
	.tfv-section {
		margin: 0;
	}
	.tfv-label {
		display: flex;
		align-items: center;
		gap: 5px;
		margin: 0 0 7px;
		font-size: 10px;
		font-weight: 700;
		text-transform: uppercase;
		letter-spacing: 0.5px;
		color: var(--text-tertiary);
	}
	.tfv-label .ph { font-size: 12px; }

	.tfv-desc {
		font-size: 13px;
		line-height: 1.55;
		color: var(--text-primary);
		overflow-wrap: anywhere;
	}
	.tfv-desc.empty { color: var(--text-tertiary); font-style: italic; }
	/* Markdown body (renderMarkdown output) */
	.tfv-desc :global(p) { margin: 0 0 8px; }
	.tfv-desc :global(p:last-child) { margin-bottom: 0; }
	.tfv-desc :global(ul:not(.task-list)),
	.tfv-desc :global(ol) { margin: 0 0 8px; padding-left: 20px; }
	.tfv-desc :global(h1),
	.tfv-desc :global(h2),
	.tfv-desc :global(h3),
	.tfv-desc :global(h4) {
		margin: 12px 0 5px;
		font-size: 13px;
		font-weight: 700;
		color: var(--text-primary);
	}
	.tfv-desc :global(code) {
		font-size: 11.5px;
		background: var(--bg-elevated);
		border-radius: 3px;
		padding: 1px 4px;
	}
	.tfv-desc :global(pre) {
		margin: 0 0 8px;
		padding: 9px 11px;
		background: var(--bg-elevated);
		border-radius: 6px;
		overflow-x: auto;
	}
	.tfv-desc :global(pre code) { padding: 0; background: none; }
	.tfv-desc :global(a) { color: var(--accent); }
	.tfv-desc :global(blockquote) {
		margin: 0 0 8px;
		padding-left: 10px;
		border-left: 2px solid var(--border-subtle);
		color: var(--text-tertiary);
	}
	.tfv-desc :global(img) { max-width: 100%; }
	.tfv-desc :global(hr) {
		border: none;
		border-top: 1px solid var(--border-subtle);
		margin: 10px 0;
	}

	/* Activity log timeline */
	.tfv-activity {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	.act-row {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 12px;
		padding: 4px 0;
		color: var(--text-secondary);
	}
	.act-row .ph {
		font-size: 12px;
		color: var(--text-tertiary);
		flex-shrink: 0;
	}
	.act-text { flex: 1; min-width: 0; }
	.act-text b { color: var(--text-primary); font-weight: 600; }
	.act-time {
		flex-shrink: 0;
		font-size: 10.5px;
		color: var(--text-tertiary);
	}
	.act-more {
		margin: 2px 0 0;
		font-size: 10.5px;
		font-style: italic;
		color: var(--text-tertiary);
	}

	/* RIGHT SIDEBAR — the cluster in detail (stretches with the body's
	   single scroll; never scrolls on its own) */
	.tfv-side {
		min-width: 0;
		border-left: 1px solid var(--border-subtle);
		padding: 14px 14px 20px;
		display: flex;
		flex-direction: column;
		gap: 14px;
		background: var(--bg-deep, var(--bg-surface));
	}
	.side-section h4 {
		margin: 0 0 7px;
		font-size: 10px;
		font-weight: 700;
		text-transform: uppercase;
		letter-spacing: 0.5px;
		color: var(--text-tertiary);
	}
	.side-row {
		display: flex;
		align-items: center;
		gap: 7px;
		padding: 3px 0;
		font-size: 12px;
		color: var(--text-secondary);
	}
	.side-row.top { align-items: flex-start; }
	.side-row .ph {
		font-size: 13px;
		color: var(--text-tertiary);
		flex-shrink: 0;
		width: 15px;
		text-align: center;
	}
	.side-value {
		color: var(--text-primary);
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.side-value.muted { color: var(--text-tertiary); font-style: italic; }
	.side-value.danger { color: var(--status-blocked, #f43f5e); font-style: normal; }
	/* ── REDESIGN: property rows — the label left, the LIVE control right.
	   The control is always rendered; there is no edit mode. */
	.prop-row {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 4px 0;
		cursor: default;
	}
	.prop-name {
		width: 84px;
		flex: none;
		font-size: 11.5px;
		color: var(--text-tertiary);
	}
	.prop-control {
		flex: 1;
		min-width: 0;
		background: var(--bg-highlight);
		border: 1px solid transparent;
		color: var(--text-primary);
		border-radius: 6px;
		padding: 3px 6px;
		font-size: 12px;
		font-family: inherit;
		transition: border-color 0.12s, background 0.12s;
	}
	.prop-control:hover {
		border-color: var(--border-subtle);
	}
	.prop-control:focus {
		outline: none;
		border-color: var(--border-focus);
		background: var(--bg-surface);
	}
	select.prop-control {
		appearance: none;
		cursor: pointer;
	}
	/* ── OPTION-CHIPS (2026-12-17): stat values as inline buttons, no
	   <select> combos. Wrap in the row; the current value fills accent. */
	.prop-row.option-row {
		flex-wrap: wrap;
		row-gap: 4px;
	}
	.option-chips {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 4px;
	}
	.opt-chip {
		background: var(--bg-highlight);
		border: 1px solid transparent;
		color: var(--text-secondary);
		font-size: 11px;
		font-family: inherit;
		padding: 2px 8px;
		border-radius: 4px;
		cursor: pointer;
		transition: border-color 0.12s, background 0.12s, color 0.12s;
	}
	.opt-chip:hover:not(:disabled) {
		border-color: var(--border-default);
		color: var(--text-primary);
	}
	.opt-chip.selected {
		background: var(--accent-dim, var(--bg-highlight));
		border-color: var(--accent);
		color: var(--text-primary);
		font-weight: 600;
	}
	.opt-chip:disabled {
		opacity: 0.5;
		cursor: default;
	}
	.prop-static {
		font-size: 12px;
		color: var(--text-secondary);
	}
	.prop-static.danger {
		color: var(--status-blocked, #f43f5e);
	}
	/* Title-as-input (Notion pattern) */
	.tfv-title-input {
		flex: 1;
		min-width: 0;
		background: transparent;
		border: 1px solid transparent;
		color: var(--text-primary);
		font-size: 17px;
		font-weight: 700;
		font-family: inherit;
		padding: 2px 6px;
		border-radius: 6px;
		transition: border-color 0.12s, background 0.12s;
	}
	.tfv-title-input:hover {
		border-color: var(--border-subtle);
	}
	.tfv-title-input:focus {
		outline: none;
		border-color: var(--border-focus);
		background: var(--bg-highlight);
	}
	/* Live description editor (CodeMirror · GFM) — looks like prose, saves
	   on blur. The engine ships its own theme; the host restyles it to the
	   dialog's quiet prose look. */
	.tfv-desc-host :global(.cm-editor) {
		width: 100%;
		background: transparent;
		border: 1px solid transparent;
		border-radius: 8px;
		transition: border-color 0.12s, background 0.12s;
	}
	.tfv-desc-host:hover :global(.cm-editor) {
		border-color: var(--border-subtle);
	}
	.tfv-desc-host:focus-within :global(.cm-editor) {
		outline: none;
		border-color: var(--border-focus);
		background: var(--bg-highlight);
	}
	.tfv-desc-host :global(.cm-content) {
		padding: 8px 10px;
		font-size: 12.5px;
		font-family: inherit;
	}
	.tfv-hint {
		font-size: 10px;
		color: var(--text-tertiary);
		padding-left: 4px;
	}
	.lesson-when {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 11px;
		color: var(--text-tertiary);
	}
	/* M1: click-to-edit rows — quiet until hover, then the pencil shows.
	   The whole row is the hit target; the pencil is the affordance. */
	button.side-row {
		width: 100%;
		background: none;
		border: none;
		text-align: left;
		font: inherit;
		cursor: pointer;
		border-radius: 6px;
		padding: 3px 4px;
		margin: 0 -4px;
		transition: background 0.12s;
	}
	button.side-row.as-row {
		display: flex;
		align-items: center;
		gap: 7px;
	}
	button.side-editable:hover {
		background: var(--bg-highlight);
	}
	.side-edit-icon {
		margin-left: auto;
		font-size: 11px;
		color: var(--text-tertiary);
		opacity: 0;
		transition: opacity 0.12s;
		pointer-events: none;
	}
	button.side-editable:hover .side-edit-icon,
	button.side-editable:focus-visible .side-edit-icon {
		opacity: 1;
	}
	.side-select {
		flex: 1;
		min-width: 0;
		background: var(--bg-highlight);
		border: 1px solid var(--border-default);
		color: var(--text-primary);
		border-radius: 6px;
		padding: 2px 6px;
		font-size: 12px;
	}
	.side-select:focus {
		outline: none;
		border-color: var(--border-focus);
	}
	.tfv-field-error {
		font-size: 10.5px;
		color: var(--status-failed, #f87171);
		padding: 2px 0;
	}
	.tfv-inline-edit-btn {
		margin-left: auto;
		background: none;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 11px;
		padding: 2px 4px;
		border-radius: 4px;
		opacity: 0;
		transition: opacity 0.12s, color 0.12s;
	}
	.tfv-label:hover .tfv-inline-edit-btn,
	.tfv-inline-edit-btn:focus-visible {
		opacity: 1;
	}
	.tfv-inline-edit-btn:hover {
		color: var(--text-primary);
		background: var(--bg-highlight);
	}
	.tfv-desc-editor {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.tfv-desc-input {
		width: 100%;
		background: var(--bg-highlight);
		border: 1px solid var(--border-default);
		color: var(--text-primary);
		border-radius: 8px;
		padding: 8px 10px;
		font-size: 12.5px;
		font-family: inherit;
		resize: vertical;
		min-height: 90px;
	}
	.tfv-desc-input:focus {
		outline: none;
		border-color: var(--border-focus);
	}
	.tfv-desc-actions {
		display: flex;
		align-items: center;
		gap: 6px;
	}
	.tfv-save-btn {
		font-size: 11px;
		background: var(--bg-highlight);
		border: 1px solid var(--accent);
		color: var(--accent);
		border-radius: 6px;
		padding: 3px 10px;
		cursor: pointer;
	}
	.tfv-save-btn:disabled {
		opacity: 0.6;
		cursor: wait;
	}
	.tfv-cancel-btn {
		font-size: 11px;
		background: none;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
	}
	/* Classroom: schedule edit + quiz status/live card */
	.sched-input {
		background: var(--bg-highlight);
		border: 1px solid var(--border-default);
		color: var(--text-primary);
		border-radius: 6px;
		padding: 2px 6px;
		font-size: 11px;
	}
	.side-value.lesson-time {
		font-weight: 600;
		color: var(--accent);
	}
	.sched-btn {
		background: none;
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
		border-radius: 6px;
		font-size: 10.5px;
		padding: 2px 7px;
		cursor: pointer;
	}
	.sched-btn:hover { color: var(--text-primary); border-color: var(--text-tertiary); }
	.sched-btn.accent { color: var(--accent); border-color: var(--accent); }
	.sched-btn:disabled { opacity: 0.6; cursor: wait; }
	.side-error { font-size: 10.5px; color: var(--status-failed, #f87171); padding-top: 2px; }
	.quiz-status {
		font-size: 8.5px;
		font-weight: 700;
		letter-spacing: 0.04em;
		border-radius: 4px;
		padding: 1px 5px;
		margin-left: auto;
	}
	.quiz-status.live { color: var(--status-completed, #34d399); background: color-mix(in srgb, var(--status-completed, #34d399) 14%, transparent); }
	.quiz-status.draft { color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, transparent); }
	.quiz-status.closed { color: var(--text-tertiary); background: var(--bg-highlight); }
	.live-quiz {
		border: 1px solid var(--border-subtle);
		background: var(--bg-highlight);
		border-radius: 8px;
		padding: 8px;
		margin-top: 6px;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.lq-prompt { font-size: 11.5px; color: var(--text-primary); }
	.lq-opts { display: flex; flex-direction: column; gap: 3px; }
	.lq-opt {
		display: flex;
		align-items: center;
		gap: 6px;
		font-size: 11.5px;
		color: var(--text-secondary);
		cursor: pointer;
		padding: 3px 6px;
		border-radius: 6px;
		border: 1px solid transparent;
	}
	.lq-opt:hover { background: var(--bg-surface); }
	.lq-opt.picked { border-color: var(--accent); color: var(--text-primary); }
	.lq-verdict { font-size: 11px; font-weight: 600; }
	.lq-verdict.ok { color: var(--status-completed, #34d399); }
	.lq-verdict.no { color: var(--status-failed, #f87171); }
	.tags-row { align-items: flex-start; flex-wrap: wrap; gap: 6px; }
	/* Lesson picker — a quiet pill that opens a native select (matches the
	   TagChips edit affordance). */
	.lesson-pill {
		background: none;
		border: 1px dashed var(--border-subtle);
		border-radius: 6px;
		padding: 2px 8px;
		font-size: 11px;
		color: var(--text-secondary);
		cursor: pointer;
	}
	.lesson-pill:hover { color: var(--text-primary); border-color: var(--text-tertiary); }
	.lesson-select {
		background: var(--bg-surface);
		color: var(--text-primary);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		padding: 2px 6px;
		font-size: 11px;
		max-width: 200px;
	}
	.side-stack {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
		flex: 1;
	}
	.side-person {
		display: flex;
		align-items: center;
		gap: 6px;
		min-width: 0;
	}
	.mini-avatar {
		width: 18px;
		height: 18px;
		border-radius: 50%;
		color: #fff;
		font-size: 8px;
		font-weight: 700;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
	}

  @media (max-width: 767px) {
    /* Full-screen SHEET on phones: the native <dialog> covers the viewport
       edge to edge (safe-area aware), one scrollable body, ✕ stays a
       40px thumb target pinned top-right. */
    .task-fullview {
      width: 100vw;
      height: 100vh;
      height: 100dvh;
      max-width: none;
      max-height: none;
      margin: 0;
      border: none;
      border-radius: 0;
    }
    .task-fullview::backdrop { background: var(--bg-deepest, #000); }
    .tfv-head {
      padding: calc(6px + var(--safe-top, 0px)) 10px 6px;
    }
    .tfv-head-left { flex-wrap: wrap; }
    .tfv-title { font-size: 15px; white-space: normal; overflow-wrap: anywhere; }
    .tfv-close {
      width: var(--tap-min, 40px);
      height: var(--tap-min, 40px);
      padding: 0;
      justify-content: center;
      flex-shrink: 0;
    }
    .tfv-body { grid-template-columns: minmax(0, 1fr); }
    .tfv-main { padding: 12px 12px 16px; }
    .tfv-side {
      border-left: none;
      border-top: 1px solid var(--border-subtle);
      padding: 12px 12px calc(16px + var(--safe-bottom, 0px));
    }
    .tfv-desc { font-size: 14px; }
    .act-row, .side-row { font-size: 13px; }
  }
</style>
