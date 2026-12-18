<script lang="ts">
	import { attachmentImage } from "$lib/utils/attachment-image";
	import { onDestroy } from "svelte";
	import { getApiUrl } from "$lib/api/config";
	import Dialog from "./Dialog.svelte";
	import DescriptionComposer from "./DescriptionComposer.svelte";
	import Select from "./Select.svelte";
	import type { SprintSummary } from "$lib/types";
	import ImageCropModal from "./ImageCropModal.svelte";
	import UploadJobRow from "./UploadJobRow.svelte";
	import AttachmentSourceMenu from "./attachment/AttachmentSourceMenu.svelte";
	import { topicsApi } from "$lib/services/api";
	import { AttachmentManager } from "$lib/services/attachments.svelte";
	import { attachmentIcon, formatSize } from "$lib/utils/chat-format";
	import { fileDropZone } from "$lib/utils/file-drop";
	import { filesFromPaste } from "$lib/utils/clipboard";
	import { isTouchLike } from "$lib/utils/mobile";

	interface Stream {
		id: string;
		name: string;
		icon: string;
		description?: string;
		/** Stream options (2026-11): "project" | "simple". */
		mode?: string;
		/** Per-stream opt-in for simple topics in project streams (snake_case on the wire). */
		allow_simple_topics?: boolean;
	}

	interface User {
		id: string;
		username: string | null;
		name: string | null;
		avatar_url?: string;
	}

	interface Template {
		type: string;
		name: string;
		emoji: string;
		subject_prefix: string;
		description?: string;
	}

	interface Props {
		isOpen: boolean;
		streamId: string | null;
		preFill?: {
			subject?: string;
			priority?: string;
			status?: string;
			assigneeId?: string;
			dueDate?: string;
			progress?: string;
		};
		onClose: () => void;
		onSuccess: (topicId: string, streamId?: string) => void;
		wide?: boolean;
		topicId?: string | null;
		/** Simple-mode streams open the modal pre-set to Simple — the
		 *  Task option is not offered at all (Stream Options 2026-11). */
		forceSimple?: boolean;
	}

	let {
		isOpen,
		streamId = null,
		preFill = {},
		onClose,
		onSuccess,
		wide = false,
		topicId: editTopicId = null,
		forceSimple = false,
	}: Props = $props();

	import { streamStatuses } from "$lib/services/stream-statuses.svelte";
	import { PROGRESS_META } from "$lib/utils/emoji-utils";
	import { streamTopicLabel } from "$lib/utils/compose-context";

	// Custom per-stream workflow: the status picker follows the selected
	// stream's vocabulary when it defines one (global list otherwise).
	$effect(() => {
		streamStatuses.ensure();
	});
	const statusOptions = $derived.by(() => {
		const custom = streamStatuses.get(selectedStream);
		if (custom && custom.length > 0) {
			return custom.map((s) => ({
				value: s.value,
				label: `${s.emoji || "🏷️"} ${s.label}`,
			}));
		}
		return [
			{ value: "not_started", label: "☀️ New" },
			{ value: "in_progress", label: "🛠️ In Progress" },
			{ value: "checked-in", label: "🔳 Checked In" },
			{ value: "completed", label: "✅ Completed" },
			{ value: "blocked", label: "🚫 Blocked" },
		];
	});

	let subject = $state(preFill.subject || "");
	let content = $state("");
	// Detached uploads staged by the description composer — claimed onto the
	// topic's first message by the create/edit save call.
	let descriptionAttachmentIds = $state<string[]>([]);
	let loading = $state(false);
	let error = $state("");
	let selectedStream = $state(streamId || null);
	let priority = $state(preFill.priority || "high");
	let status = $state(preFill.status || "not_started");
	let assigneeId = $state(preFill.assigneeId || "");
	let dueDate = $state(preFill.dueDate || "");
	// 2026-10 user ask: the edit dialog carries ALL the taskboard's in-place
	// features — progress + sprint membership included.
	let progress = $state<string>(preFill.progress || "empty");
	let sprintId = $state("");
	let sprints = $state<SprintSummary[]>([]);
	let sprintsLoading = $state(false);
	let showDueDateSuggestion = $state(!preFill.dueDate);
	let streams = $state<Stream[]>([]);
	let users = $state<User[]>([]);
	let templates = $state<Template[]>([]);
	let streamsLoading = $state(false);
	let usersLoading = $state(false);
	let templatesLoading = $state(false);
	let showCreateStream = $state(false);
	let selectedTemplate = $state<Template | null>(null);
	let selectedTemplateType = $state<string>("");
	let originalSubject = $state(preFill.subject || "");
	// Loaded-at-open field values — the edit PATCH carries ONLY changed
	// fields: the backend's linked status⇄progress matrix treats an
	// explicit status as the driver (sending an unchanged "not_started"
	// alongside a new progress silently reset that progress to empty).
	let originalStatus = $state("");
	let originalProgress = $state("");
	let originalPriority = $state("");
	let originalAssigneeId = $state("");
	let newStreamName = $state("");
	let newStreamIcon = $state("📁");
	let newStreamDescription = $state("");
	let creatingStream = $state(false);
	let topicLoading = $state(false);
	let isWide = $state(wide);

	// ── Stream Options (2026-11): simple (non-task chat) topics ────────
	// Create mode: a Task/Simple switch (default Task). The selected
	// stream's options decide whether Simple is offered at all — and a
	// simple-MODE stream offers ONLY simple (task fields/templates are
	// hidden entirely). Edit mode follows the loaded topic's own type:
	// simple topics are never convertible to tasks.
	let topicKind = $state<"task" | "simple">("task");
	let editTopicKind = $state<"task" | "simple">("task");

	$effect(() => {
		isWide = wide;
	});

	/** The selected stream row (options live on it). */
	const selectedStreamObj = $derived(streams.find((s) => s.id === selectedStream) ?? null);
	/** The selected stream allows creating simple (non-task chat) topics:
	 *  any simple-mode stream, an explicit per-stream opt-in, or the
	 *  simple-mode stream page opening this modal pre-set (forceSimple). */
	const allowsSimple = $derived(
		forceSimple ||
			selectedStreamObj?.mode === "simple" ||
			selectedStreamObj?.allow_simple_topics === true,
	);
	/** Simple-MODE stream: ONLY simple topics — no Task option, no task
	 *  fields/templates at all. */
	const simpleOnly = $derived(forceSimple || selectedStreamObj?.mode === "simple");
	/** Effective kind for THIS submit/view (edit mode: the topic's own
	 *  type; create mode: forced simple, or the switch when allowed). */
	const effectiveKind = $derived.by(() => {
		if (editTopicId) return editTopicKind;
		if (simpleOnly) return "simple";
		if (topicKind === "simple" && allowsSimple) return "simple";
		return "task";
	});
	const isSimpleTopic = $derived(effectiveKind === "simple");

	/** Initial-message placeholder opens with WHERE it will land:
	 *  "Stream › Subject draft" (the breadcrumb follows the subject
	 *  as it's typed; "new topic"/"new task" until then). */
	const initialMessagePlaceholder = $derived.by(() => {
		const label = streamTopicLabel(
			selectedStreamObj?.name,
			subject.trim() || (isSimpleTopic ? "new topic" : "new task"),
		);
		return label ? `${label} — describe it in detail...` : "Describe the task in detail...";
	});

	// ── attachments (ATT-019) ──────────────────────────────────────────────
	// The dialog stages files through the universal AttachmentManager — the
	// SAME pipeline the chat composer, the lobby and the task file list use:
	// pick, desktop drop, screenshot paste, the server-backed size gate,
	// duplicate refusal and the per-file job board. Only the owner differs:
	// editing has the task already, so rows are born topic-owned; creating
	// has no task yet, so rows stage on the stream and SAVING hands them to
	// the new task — closing before that purges the drafts, which is exactly
	// the orphan docs/ATTACHMENTS.md §5.3 named.
	const files = new AttachmentManager({
		upload: (file, context) =>
			topicsApi.uploadAttachmentDetailed(file, {
				topicId: editTopicId || undefined,
				streamId: editTopicId ? undefined : (selectedStream || undefined),
				onProgress: context.onProgress,
				signal: context.signal,
			}),
		deletesStagedOnRemove: true,
	});

	/** Files need an owner to stage onto: the task when editing, else a
	 *  chosen stream. Until then the affordance stays out of the way. */
	const canStage = $derived(isOpen && (!!editTopicId || !!selectedStream));
	const touchFirst = isTouchLike();
	let fileInputRef = $state<HTMLInputElement | null>(null);
	let sourceMenu = $state<{ activate: (trigger: HTMLElement | null) => void } | null>(null);

	/** Desktop drop / camera / photo library / files all arrive as plain File[]. */
	function stageFiles(incoming: File[]): void {
		if (!canStage) return;
		void files.stageFiles(incoming);
	}

	function handleFileSelected(event: Event): void {
		void files.stageFromInput(event);
	}

	function removeStaged(attId: string): void {
		void files.removeItem(attId);
	}

	/** Closing the dialog abandons the draft: jobs abort and every held row
	 *  that is still the caller's own UNCLAIMED upload is deleted server-side,
	 *  so an abandoned create cannot leave stream-level rows behind (§5.3). */
	let wasOpen = $state(false);
	$effect(() => {
		if (isOpen) {
			wasOpen = true;
			return;
		}
		if (wasOpen) {
			wasOpen = false;
			files.cancelCrop(); // an open crop editor dies with the dialog
			void files.discardHeld();
		}
	});
	onDestroy(() => {
		files.cancelCrop();
		void files.discardHeld();
	});

	$effect(() => {
		if (isOpen && !editTopicId && !preFill.dueDate && showDueDateSuggestion) {
			const today = new Date();
			const threeDaysLater = new Date(today);
			threeDaysLater.setDate(today.getDate() + 3);
			dueDate = threeDaysLater.toISOString().split("T")[0];
		}
	});

	/** Rich options for the searchable stream combo (Select.svelte does the filtering). */
	const streamOptions = $derived(
		streams.map((s) => ({
			value: s.id,
			label: s.name,
			icon: s.icon || "📁",
		})),
	);

	$effect(() => {
		if (isOpen) {
			if (editTopicId) {
				descriptionAttachmentIds = [];
				loadTopicData();
			} else {
				originalSubject = preFill.subject || "";
				subject = originalSubject;
				priority = preFill.priority || "high";
				status = preFill.status || "not_started";
				assigneeId = preFill.assigneeId || "";
				dueDate = preFill.dueDate || "";
				selectedStream = streamId || null;
				selectedTemplate = null;
				selectedTemplateType = "";
				// Simple-mode streams open pre-set to Simple; everything
				// else defaults to Task.
				topicKind = forceSimple ? "simple" : "task";
				content = "";
				descriptionAttachmentIds = [];
				loadStreams();
				loadUsers();
				loadTemplates();
			}
		}
	});

	async function loadTopicData() {
		topicLoading = true;
		error = "";
		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = {};
			if (token) headers["Authorization"] = `Bearer ${token}`;

			const res = await fetch(getApiUrl(`/topics/${editTopicId}`), { headers });
			if (!res.ok) {
				throw new Error("Failed to load topic data");
			}

			const data = await res.json();

			subject = data.subject || "";
			originalSubject = data.subject || "";
			originalStatus = data.status || "not_started";
			originalProgress = data.progress || "empty";
			originalPriority = data.priority || "normal";
			originalAssigneeId = data.assignee_id || "";
			priority = data.priority || "normal";
			status = data.status || "not_started";
			assigneeId = data.assignee_id || "";
			progress = data.progress || "empty";
			// Simple topics are chat-only — no task fields, no sprint.
			editTopicKind = data.topic_type === "simple" ? "simple" : "task";
			sprintId = data.sprint_id || "";

			if (data.due_date) {
				const date = new Date(data.due_date);
				if (!isNaN(date.getTime())) {
					const year = date.getFullYear();
					const month = String(date.getMonth() + 1).padStart(2, "0");
					const day = String(date.getDate()).padStart(2, "0");
					dueDate = `${year}-${month}-${day}`;
				} else {
					dueDate = "";
				}
			} else {
				dueDate = "";
			}

			if (data.description) {
				content = data.description;
			}

			await loadStreams();
			if (data.stream_id) {
				selectedStream = data.stream_id;
			}

			await loadUsers();
			await loadTemplates();
		} catch (e: any) {
			console.error("Failed to load topic:", e);
			error = e.message || "Failed to load topic data";
		} finally {
			topicLoading = false;
		}
	}

	/** Sprint options follow the selected stream (the modal's stream combo
	 *  can change in create mode) — cached coalesced list, no reset of the
	 *  chosen sprint on refetch. */
	$effect(() => {
		const sid = selectedStream;
		if (!sid) {
			sprints = [];
			return;
		}
		sprintsLoading = true;
		topicsApi
			.listSprints(sid)
			.then((list) => (sprints = list))
			.catch(() => (sprints = []))
			.finally(() => (sprintsLoading = false));
	});

	async function loadStreams() {
		streamsLoading = true;
		try {
			// /streams is a paginated endpoint — fetch all pages.
			const { fetchAllPages } = await import("$lib/services/api");
			streams = await fetchAllPages<any>("/streams", { pageSize: 200 });
		} catch (e) {
			console.error("Failed to load streams:", e);
			streams = [];
		} finally {
			streamsLoading = false;
		}
	}

	async function loadUsers() {
		usersLoading = true;
		try {
			// /users/public is a paginated endpoint — fetch all pages so the
			// assignee picker isn't capped at the server's default page size.
			const { fetchAllPages } = await import("$lib/services/api");
			users = await fetchAllPages<any>("/users/public", { pageSize: 100 });
		} catch (e) {
			console.error("Exception loading users:", e);
			users = [];
		} finally {
			usersLoading = false;
		}
	}

	async function loadTemplates() {
		templatesLoading = true;
		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = {};
			if (token) headers["Authorization"] = `Bearer ${token}`;

			const res = await fetch(getApiUrl("/topic-templates"), { headers });
			if (res.ok) {
				const data = await res.json();
				templates = data || [];
			}
		} catch (e) {
			console.error("Failed to load templates:", e);
			templates = [];
		} finally {
			templatesLoading = false;
		}
	}

	function handleTemplateSelect(template: Template) {
		selectedTemplate = template;
		selectedTemplateType = template.type;
		subject = template.subject_prefix + (subject ? subject : "");
		content = template.description || "";
	}

	function handleTemplateClear() {
		selectedTemplate = null;
		selectedTemplateType = "";
		if (subject) {
			subject = subject.replace(/^BUG: |FEAT: |DEVOPS: |FE: |BE: |TEST: /, "");
		}
		content = "";
	}

	$effect(() => {
		if (
			selectedTemplateType &&
			selectedTemplateType !== "" &&
			templates.length > 0
		) {
			const template = templates.find((t) => t.type === selectedTemplateType);
			if (template) {
				selectedTemplate = template;
				const prefix = template.subject_prefix;
				if (!originalSubject.startsWith(prefix)) {
					subject = prefix + (originalSubject ? originalSubject : "");
				} else {
					subject = originalSubject;
				}
				content = template.description || "";
			}
		} else if (selectedTemplateType === "") {
			selectedTemplate = null;
			subject = originalSubject;
		}
	});

	const priorities = [
		{ value: "urgent", label: "🔴 Urgent" },
		{ value: "high", label: "🟡 High" },
		{ value: "normal", label: "🔵 Normal" },
		{ value: "low", label: "🟢 Low" },
		{ value: "trivial", label: "⚪ Trivial" },
	];

	function getUserName(user: User): string {
		// Display name = profile name only; username is never a person's name.
		return user.name || "Unknown User";
	}

	async function handleSubmit() {
		if (!subject.trim()) {
			error = "Subject is required";
			return;
		}
		// Staged rows are real uploads; claiming mid-flight would hand the
		// task a row that may still fail, so saving waits for the board.
		if (files.uploading) {
			error = "Wait for the uploads to finish first";
			return;
		}

		loading = true;
		error = "";

		// ATT-019: the moment these ids ride into the save they are claimed
		// content — a teardown purge must not delete rows the task is about
		// to own (chat-send's rule, same reason).
		const stagedIds = files.items.map((att) => att.id);
		if (stagedIds.length > 0) files.markClaimed(stagedIds);

		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = {
				"Content-Type": "application/json",
			};
			if (token) headers["Authorization"] = `Bearer ${token}`;

			if (editTopicId) {
				const payload: any = {};

				// Minimal diff payload — see the original* note above.
				if (subject.trim() && subject.trim() !== originalSubject) payload.subject = subject.trim();
				if (priority && priority !== originalPriority) payload.priority = priority;
				if (status && status !== originalStatus) payload.status = status;
				if (progress && progress !== originalProgress) payload.progress = progress;
				if (assigneeId && assigneeId !== originalAssigneeId) payload.assignee_id = assigneeId;

				if (
					dueDate &&
					dueDate.trim() !== "" &&
					/^\d{4}-\d{2}-\d{2}$/.test(dueDate)
				) {
					// Noon-UTC keeps the calendar date stable regardless of the
					// viewer's timezone (matches api.ts normalizeDueDate). msgspec
					// rejects bare YYYY-MM-DD ("Invalid RFC3339 encoded datetime").
					payload.due_date = `${dueDate}T12:00:00Z`;
				}

				if (content.trim()) {
					await fetch(getApiUrl(`/topics/${editTopicId}/description`), {
						method: "PATCH",
						headers,
						body: JSON.stringify({
							content: content.trim(),
							...(descriptionAttachmentIds.length > 0
								? { attachment_ids: descriptionAttachmentIds }
								: {}),
						}),
					});
				}

				if (Object.keys(payload).length > 0) {
					const res = await fetch(getApiUrl(`/topics/${editTopicId}`), {
						method: "PATCH",
						headers,
						body: JSON.stringify(payload),
					});

					if (!res.ok) {
						const data = await res.json().catch(() => ({}));
						throw new Error(
							data.detail || data.title || "Failed to update topic",
						);
					}
				}

				// Sprint membership rides its own endpoint (same as the board's
				// quick-toggle) and bumps the rollup caches itself.
				if (editTopicKind !== "simple") {
					await topicsApi.assignTopicToSprint(editTopicId, sprintId || null);
				}

				onClose();
				onSuccess(editTopicId);
				// The edit dialog's rows were born topic-owned — saving keeps
				// them, nothing left to protect or purge.
				files.clearItems();
			} else {
				const payload: any = {
					stream_id: selectedStream,
					subject: subject.trim(),
				};

				if (content.trim()) {
					payload.content = content.trim();
				}
				if (descriptionAttachmentIds.length > 0) {
					// Detached composer uploads — claimed onto the first message.
					payload.attachment_ids = descriptionAttachmentIds;
				}
				if (isSimpleTopic) {
					// Simple topic: chat only — no priority/status/progress/
					// assignee/due/sprint. topic_type marks it on the wire.
					payload.topic_type = "simple";
				} else {
					if (priority) payload.priority = priority;
					if (status) payload.status = status;
					if (progress) payload.progress = progress;
					if (assigneeId) payload.assignee_id = assigneeId;
					if (dueDate && /^\d{4}-\d{2}-\d{2}$/.test(dueDate)) {
						// msgspec needs a full RFC3339 datetime; noon-UTC keeps the
						// calendar date stable across timezones (see api.ts).
						payload.due_date = `${dueDate}T12:00:00Z`;
					}
				}

				const res = await fetch(getApiUrl("/topics"), {
					method: "POST",
					headers,
					body: JSON.stringify(payload),
				});

				if (!res.ok) {
					const data = await res.json().catch(() => ({}));
					throw new Error(data.detail || data.title || "Failed to create topic");
				}

				const data = await res.json();
				const newTopicId = data.id || data.topic_id;

				// Sprint membership for freshly created topics too (never for
				// simple topics — they are chat-only, no sprint).
				if (sprintId && newTopicId && !isSimpleTopic) {
					await topicsApi.assignTopicToSprint(newTopicId, sprintId);
				}

				// ATT-019: the staged rows were parked on the stream because
				// this task did not exist yet. Saving hands them to it — one
				// claim call for the whole batch, not one per file.
				if (stagedIds.length > 0) {
					const claim = await topicsApi.claimTopicAttachments(stagedIds, newTopicId);
					if (claim) {
						const taken = new Set(claim.ids);
						const stranded = stagedIds.filter((id) => !taken.has(id));
						if (stranded.length > 0) {
							// The rows the task took stay claimed, so the
							// teardown purge below cannot delete content the
							// task now owns; the ones it could not take are
							// drafts again and go NOW — otherwise they sit on
							// the stream forever (§5.3).
							files.releaseClaims(stranded);
							void files.discardHeld();
							error = "Task created — some files could not be attached to it.";
						}
					} else {
						// The claim never answered, so it is unknown whether the
						// task took the rows. Keep every row claimed: a leak on
						// the stream is recoverable, deleting content a task
						// already owns is not.
						error = "Task created — the files could not be confirmed on it.";
					}
					files.clearItems();
				}

				subject = "";
				content = "";
				descriptionAttachmentIds = [];
				onClose();
				onSuccess(newTopicId, data.stream_id || selectedStream || undefined);
			}
		} catch (e: any) {
			// Nothing reached the server (or only the topic did) — the rows
			// stay staged chips, purgeable again, exactly as before the save.
			files.releaseClaims(stagedIds);
			error =
				e.message ||
				(editTopicId ? "Failed to update topic" : "Failed to create topic");
		} finally {
			loading = false;
		}
	}

	/** Stream combo picked an existing stream ("" → none). */
	function handleStreamChange(id: string | number | null) {
		selectedStream = (id as string) || null;
	}

	async function handleCreateStream() {
		if (!newStreamName.trim()) {
			error = "Stream name is required";
			return;
		}

		creatingStream = true;
		error = "";

		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = {
				"Content-Type": "application/json",
			};
			if (token) headers["Authorization"] = `Bearer ${token}`;

			const res = await fetch(getApiUrl("/streams"), {
				method: "POST",
				headers,
				body: JSON.stringify({
					name: newStreamName.trim(),
					icon: newStreamIcon,
					description: newStreamDescription.trim(),
				}),
			});

			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				throw new Error(data.detail || data.title || "Failed to create stream");
			}

			const newStream = await res.json();

			streams = [...streams, newStream];
			selectedStream = newStream.id;

			newStreamName = "";
			newStreamIcon = "📁";
			newStreamDescription = "";
			showCreateStream = false;
		} catch (e: any) {
			error = e.message || "Failed to create stream";
		} finally {
			creatingStream = false;
		}
	}
</script>

<Dialog
	bind:open={isOpen}
	title={editTopicId ? "Edit Topic" : "Create New Topic"}
	onClose={onClose}
	width={isWide ? "xl" : "lg"}
>
	{#if error}
		<div class="error-banner">{error}</div>
	{/if}

	{#if topicLoading}
		<div class="loading-text">Loading topic data...</div>
	{:else}
		<div class="form-group">
			<label for="topic-stream">Stream</label>
			{#if streamsLoading}
				<div class="loading-text">Loading streams...</div>
			{:else}
				<!-- Searchable combo (Select.svelte): dialog-based panel, quick
				     filter, "Create" affordance in the empty state. -->
				<Select
					id="topic-stream"
					searchable
					value={selectedStream ?? ""}
					onchange={handleStreamChange}
					fullWidth
					searchPlaceholder="Filter streams…"
					emptyText="No streams found."
					ariaLabel="Stream"
					options={streamOptions}
				>
					{#snippet empty(q)}
						{#if q}
							<button
								class="btn-create-new"
								onclick={() => {
									newStreamName = q;
									showCreateStream = true;
								}}
							>
								Create "{q}"
							</button>
						{/if}
					{/snippet}
				</Select>

				{#if showCreateStream}
					<div class="create-stream-form">
						<div class="form-group">
							<label for="new-stream-name">Stream Name</label>
							<input
								type="text"
								id="new-stream-name"
								bind:value={newStreamName}
								placeholder="Enter stream name..."
								class="form-input"
								autocomplete="off"
							/>
						</div>

						<div class="form-group">
							<label for="new-stream-icon">Icon (emoji)</label>
							<input
								type="text"
								id="new-stream-icon"
								bind:value={newStreamIcon}
								placeholder="📁"
								class="form-input"
								maxlength="2"
							/>
						</div>

						<div class="form-group">
							<label for="new-stream-desc">Description (optional)</label>
							<input
								type="text"
								id="new-stream-desc"
								bind:value={newStreamDescription}
								placeholder="Stream description..."
								class="form-input"
							/>
						</div>

						<div class="form-actions">
							<button
								class="btn btn-secondary"
								onclick={() => {
									showCreateStream = false;
									newStreamName = "";
								}}
								disabled={creatingStream}
							>
								Cancel
							</button>
							<button
								class="btn btn-primary"
								onclick={handleCreateStream}
								disabled={creatingStream || !newStreamName.trim()}
							>
								{creatingStream ? "Creating..." : "Create Stream"}
							</button>
						</div>
					</div>
				{/if}
			{/if}
		</div>

		{#if !editTopicId && allowsSimple}
			<!-- Stream Options (2026-11): Task/Simple type switch. Simple =
			     non-task chat topic (no priority/status/progress/assignee/
			     due/sprint/template). In simple-MODE streams only Simple is
			     offered — task fields/templates are hidden entirely. -->
			<div class="form-group">
				<label>Topic type</label>
				<div class="kind-switch" role="radiogroup" aria-label="Topic type">
					{#if !simpleOnly}
						<button
							type="button"
							class="kind-pill"
							class:selected={effectiveKind === "task"}
							role="radio"
							aria-checked={effectiveKind === "task"}
							onclick={() => (topicKind = "task")}
						>✅ Task</button>
					{/if}
					<button
						type="button"
						class="kind-pill"
						class:selected={effectiveKind === "simple"}
						role="radio"
						aria-checked={effectiveKind === "simple"}
						onclick={() => (topicKind = "simple")}
					>💬 Simple topic</button>
				</div>
				{#if simpleOnly}
					<p class="kind-hint">Simple stream — every new topic is a chat topic, no task fields.</p>
				{/if}
			</div>
		{/if}

		<div class="form-group">
			<label for="topic-subject">Subject <span class="required">*</span></label>
			<input
				type="text"
				id="topic-subject"
				bind:value={subject}
				placeholder={isSimpleTopic ? "e.g., Random — anyone up for a call?" : "e.g., Implement user authentication"}
				class="form-input"
				autocomplete="off"
			/>
		</div>

		{#if templates.length > 0 && !isSimpleTopic}
			<div class="form-group">
				<label for="topic-template">Template (optional)</label>
				{#if templatesLoading}
					<div class="loading-text">Loading templates...</div>
				{:else}
					<div class="template-selector">
					<Select
						id="topic-template"
						bind:value={selectedTemplateType}
						fullWidth
						placeholder="Select a template..."
						ariaLabel="Template"
						options={templates.map((t) => ({
							value: t.type,
							label: t.name,
							icon: t.emoji,
						}))}
					/>
						{#if selectedTemplate}
							<button
								class="btn-template-clear"
								onclick={handleTemplateClear}
								type="button"
							>
								Clear Template
							</button>
						{/if}
					</div>
				{/if}
			</div>
		{/if}

		{#if !isSimpleTopic}
		<div class="form-row-compact">
			<div class="form-group">
				<label for="topic-priority">Priority</label>
				<Select
					id="topic-priority"
					bind:value={priority}
					fullWidth
					ariaLabel="Priority"
					options={priorities}
				/>
			</div>

			<div class="form-group">
				<label for="topic-status">Status</label>
				<Select
					id="topic-status"
					bind:value={status}
					fullWidth
					ariaLabel="Status"
					options={statusOptions}
				/>
			</div>

			<div class="form-group">
				<label for="topic-progress">Progress</label>
				<Select
					id="topic-progress"
					bind:value={progress}
					fullWidth
					ariaLabel="Progress"
					options={Object.entries(PROGRESS_META).map(([value, meta]) => ({
						value,
						label: `${meta.emoji} ${meta.label}`,
					}))}
				/>
			</div>

			<div class="form-group">
				<label for="topic-sprint">Sprint</label>
				{#if sprintsLoading}
					<div class="loading-text">Loading…</div>
				{:else}
					<Select
						id="topic-sprint"
						searchable
						bind:value={sprintId}
						fullWidth
						ariaLabel="Sprint"
						placeholder="No sprint"
						searchPlaceholder="Filter sprints…"
						emptyText="No sprints match"
						options={[
							{ value: "", label: "No sprint" },
							...sprints.map((s) => ({
								value: s.sprint_id,
								label: `${s.status === "closed" ? "🏁" : s.status === "active" ? "⚡" : "🗓"} ${s.name}`,
							})),
						]}
					/>
				{/if}
			</div>

			<div class="form-group">
				<label for="topic-assignee">Assignee</label>
				{#if usersLoading}
					<div class="loading-text">Loading...</div>
				{:else}
					<Select
						id="topic-assignee"
						searchable
						bind:value={assigneeId}
						fullWidth
						ariaLabel="Assignee"
						placeholder="Unassigned"
						searchPlaceholder="Filter people…"
						emptyText="No people match"
						options={[
							{ value: "", label: "Unassigned" },
							...users.map((user) => ({ value: user.id, label: getUserName(user) })),
						]}
					/>
				{/if}
			</div>

			<div class="form-group">
				<label for="topic-due-date">
					Due Date
					{#if showDueDateSuggestion && !dueDate}
						<span
							class="suggestion-text"
							onclick={() => {
								const today = new Date();
								const threeDaysLater = new Date(today);
								threeDaysLater.setDate(today.getDate() + 3);
								dueDate = threeDaysLater.toISOString().split("T")[0];
								showDueDateSuggestion = false;
							}}
						>
							(Suggested: +3 days)
						</span>
					{/if}
				</label>
				<input
					type="date"
					id="topic-due-date"
					bind:value={dueDate}
					class="form-input"
				/>
			</div>
		</div>
		{/if}

		<div
			class="form-group content-expand"
			class:ctm-dropzone={canStage}
			use:fileDropZone={{ enabled: canStage, onFiles: stageFiles }}
		>
			<label for="topic-content">Initial Message</label>
			{#if canStage}
				<!-- ATT-019: the universal intake, in the dialog it belongs to. -->
				<div class="ctm-attach-row">
					<button
						type="button"
						class="ctm-attach"
						onclick={(e) => sourceMenu?.activate(e.currentTarget)}
						disabled={files.uploading}
						title={files.uploading
							? "Uploading…"
							: touchFirst
								? "Add photos or files to this task"
								: "Attach files (or drop them here, or paste a screenshot)"}
						aria-label="Attach files to this task"
					>
						<i
							class="ph {files.uploading
								? 'ph-circle-notch ph-spin'
								: 'ph-paperclip-right'}"
						></i>
						{files.uploading ? "Uploading…" : "Attach"}
					</button>
					<input
						type="file"
						multiple
						bind:this={fileInputRef}
						onchange={handleFileSelected}
						style="display: none"
						aria-hidden="true"
					/>
					<AttachmentSourceMenu
						bind:this={sourceMenu}
						onFiles={stageFiles}
						onOpenFiles={() => fileInputRef?.click()}
					/>
					<span class="ctm-attach-hint">
						{touchFirst ? "" : "or drop files / paste a screenshot here"}
					</span>
				</div>
			{/if}
			<DescriptionComposer
				bind:value={content}
				bind:attachmentIds={descriptionAttachmentIds}
				inputId="topic-content"
				toggleable
				ariaLabel="Initial message"
				placeholder={initialMessagePlaceholder}
			/>
			{#if files.jobs.length > 0}
				<div class="ctm-jobs" role="status">
					{#each files.jobs as job (job.id)}
						<UploadJobRow
							{job}
							oncancel={() => files.cancelJob(job.id)}
							onretry={() => files.retryJob(job.id)}
							ondismiss={() => files.dismissJob(job.id)}
						/>
					{/each}
				</div>
			{/if}
			{#if files.items.length > 0}
				<div class="ctm-chips">
					{#each files.items as att (att.id)}
						<span class="ctm-chip" title={att.filename}>
							{#if att.preview_kind === "image"}
								<img class="ctm-chip-thumb" use:attachmentImage={att.raw_url} alt="" />
							{:else}
								<i class="ph {attachmentIcon(att.preview_kind)}"></i>
							{/if}
							<span class="ctm-chip-name">{att.filename}</span>
							<span class="ctm-chip-size">{formatSize(att.size_bytes)}</span>
							<button
								type="button"
								class="ctm-chip-x"
								onclick={() => removeStaged(att.id)}
								title="Remove attachment"
								aria-label={`Remove {att.filename}`}
							>✕</button>
						</span>
					{/each}
				</div>
			{/if}
			{#if files.error}<div class="ctm-att-error">{files.error}</div>{/if}
		</div>
	{/if}

	{#snippet footer()}
		<button class="btn btn-secondary" onclick={onClose} disabled={loading || topicLoading}>
			Cancel
		</button>
		<button
			class="btn btn-primary"
			onclick={handleSubmit}
			disabled={loading || topicLoading || !subject.trim() || files.uploading}
		>
			{loading
				? editTopicId
					? "Saving..."
					: "Creating..."
				: editTopicId
					? "Save Changes"
					: "Create Topic"}
		</button>
	{/snippet}
</Dialog>

{#if files.pendingCrop}
	<!-- ONE crop editor for the whole dialog — picked/pasted/dropped images all
	     pass through it, exactly like the chat composer and the task file list.
	     WITHOUT this block the manager parks the File in `pendingCrop` and
	     nothing ever consumes it: a single image would upload nothing at all.
	     Rendered OUTSIDE the Dialog on purpose: a native <dialog> closed by its
	     parent is display:none, and a crop editor still holding a File would be
	     invisible-but-alive inside it. -->
	<ImageCropModal
		file={files.pendingCrop}
		title="Edit image before attaching"
		shape="rect"
		maxSize={2048}
		confirmLabel="Crop & attach"
		secondaryLabel="Attach original"
		busy={files.uploading}
		onconfirm={(cropped) => files.acceptCrop(cropped)}
		onuseoriginal={(original) => files.useOriginal(original)}
		oncancel={() => files.cancelCrop()}
	/>
{/if}

<style>
	.loading-text {
		text-align: center;
		color: var(--text-tertiary);
		padding: 20px;
	}

	/* Compact deltas on top of the global .form-group/.form-input utilities
	   (app.css) — this dialog uses a tighter metric than the default. */
	.form-group {
		margin-bottom: 10px;
		width: 100%;
	}

	.form-row-compact {
		display: grid;
		grid-template-columns: repeat(4, 1fr);
		gap: 8px;
		margin-bottom: 10px;
		width: 100%;
	}

	@media (max-width: 767px) {
		.form-row-compact { grid-template-columns: repeat(2, minmax(0, 1fr)); }
		.form-row-compact .form-group,
		.form-row-compact .form-input { min-width: 0; }
	}

	.form-group label {
		font-size: 10px;
		margin-bottom: 6px;
	}

	.required {
		color: var(--status-blocked);
	}

	.form-input,
	.form-textarea {
		border-radius: 6px;
		padding: 8px 12px;
		font-size: 12px;
	}

	.form-input:focus,
	.form-textarea:focus {
		box-shadow: 0 0 0 2px rgba(110, 86, 207, 0.15);
	}

	/* The reusable Select triggers stretch like the other form fields;
	   their look comes from Select.svelte's theme-token styles. */
	.form-group :global(.sf-select) {
		background: var(--bg-elevated);
	}

	.content-expand {
		flex: 1;
		display: flex;
		flex-direction: column;
		min-height: 0;
		width: 100%;
	}

	.content-expand .form-textarea,
	.content-expand :global(.desc-composer-input) {
		flex: 1;
		min-height: 200px;
		max-height: none;
		resize: vertical;
		width: 100%;
		height: 100%;
		box-sizing: border-box;
	}

	/* ── universal intake (ATT-019) ─────────────────────────────────────── */

	/* fileDropZone marks the field with [data-file-drop] while a FILE drag
	   hovers it — same feedback language as the composer pill. The attribute
	   is set at runtime, hence the :global() form (svelte-check scans cannot
	   see dynamic attributes). */
	.content-expand.ctm-dropzone:global([data-file-drop="true"]) {
		outline: 2px dashed var(--accent);
		outline-offset: 2px;
		border-radius: 8px;
	}

	.ctm-attach-row {
		display: flex;
		align-items: center;
		gap: 8px;
		margin-bottom: 6px;
	}

	.ctm-attach {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		border: 1px solid var(--border-default);
		border-radius: 6px;
		background: var(--bg-elevated);
		color: var(--text-secondary);
		font-size: 11px;
		font-weight: 600;
		padding: 4px 9px;
		cursor: pointer;
	}

	.ctm-attach:hover:not(:disabled) {
		color: var(--text-primary);
		border-color: var(--accent);
	}

	.ctm-attach:disabled {
		opacity: 0.6;
		cursor: default;
	}

	.ctm-attach .ph-spin {
		animation: ctm-spin 1s linear infinite;
	}

	@keyframes ctm-spin {
		to {
			transform: rotate(360deg);
		}
	}

	.ctm-attach-hint {
		font-size: 10px;
		color: var(--text-tertiary);
	}

	.ctm-jobs {
		display: flex;
		flex-direction: column;
		gap: 4px;
		margin-top: 8px;
	}

	.ctm-chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
		margin-top: 8px;
	}

	.ctm-chip {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		max-width: 240px;
		border: 1px solid var(--border-default);
		border-radius: 999px;
		background: var(--bg-highlight);
		color: var(--text-secondary);
		font-size: 11px;
		padding: 3px 8px;
	}

	.ctm-chip > .ph {
		font-size: 14px;
		flex-shrink: 0;
	}

	.ctm-chip-thumb {
		width: 22px;
		height: 22px;
		object-fit: cover;
		border-radius: 4px;
		flex-shrink: 0;
	}

	.ctm-chip-name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		min-width: 0;
	}

	.ctm-chip-size {
		color: var(--text-tertiary);
		flex-shrink: 0;
	}

	.ctm-chip-x {
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 11px;
		padding: 0 2px;
		flex-shrink: 0;
	}

	.ctm-chip-x:hover {
		color: var(--status-blocked);
	}

	.ctm-att-error {
		margin-top: 6px;
		font-size: 11px;
		color: var(--status-blocked);
	}

	/* When dialog is maximized, textarea should fill all available space */
	.dialog-container-maximized .content-expand {
		flex: 1;
		min-height: 0;
		width: 100%;
	}

	.dialog-container-maximized .content-expand .form-textarea,
	.dialog-container-maximized .content-expand :global(.desc-composer-input) {
		width: 100%;
		height: 100%;
		min-height: 100%;
		max-height: none;
	}

	.btn-create-new {
		background: var(--accent);
		color: white;
		border: none;
		padding: 4px 8px;
		border-radius: 4px;
		font-size: 11px;
		cursor: pointer;
		margin-left: 8px;
		transition: background 0.15s;
	}

	.btn-create-new:hover {
		background: var(--accent-hover);
	}

	.create-stream-form {
		border-top: 1px solid var(--border-subtle);
		padding: 16px;
		background: var(--bg-elevated);
		margin-top: 8px;
		border-radius: 0 0 8px 8px;
	}

	.form-actions {
		display: flex;
		justify-content: flex-end;
		gap: 8px;
		margin-top: 12px;
	}

	.form-textarea {
		resize: vertical;
		min-height: 100px;
	}

	.template-selector {
		display: flex;
		gap: 8px;
		align-items: center;
	}

	/* ── Task/Simple type switch (Stream Options 2026-11) ──────────── */
	.kind-switch {
		display: flex;
		gap: 6px;
		flex-wrap: wrap;
	}

	.kind-pill {
		border: 1px solid var(--border-default);
		background: var(--bg-elevated);
		color: var(--text-secondary);
		border-radius: 999px;
		padding: 5px 14px;
		font-size: 12px;
		font-weight: var(--font-medium, 500);
		cursor: pointer;
		transition: border-color 0.15s, background 0.15s, color 0.15s;
		font-family: inherit;
	}

	.kind-pill:hover {
		border-color: var(--accent);
		color: var(--text-primary);
	}

	.kind-pill.selected {
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 14%, var(--bg-elevated));
		color: var(--text-primary);
		font-weight: var(--font-semibold, 600);
	}

	.kind-hint {
		margin-top: 6px;
		font-size: 10.5px;
		color: var(--text-tertiary);
	}

	.template-selector :global(.sf-select) {
		flex: 1;
	}

	.btn-template-clear {
		background: var(--bg-highlight);
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
		padding: 8px 12px;
		border-radius: 6px;
		font-size: 11px;
		cursor: pointer;
		transition: all 0.15s;
		white-space: nowrap;
	}

	.btn-template-clear:hover {
		background: var(--bg-elevated);
		color: var(--text-primary);
		border-color: var(--border-default);
	}

	.suggestion-text {
		font-size: 8.5px;
		color: var(--accent);
		font-weight: 400;
		text-transform: none;
		letter-spacing: normal;
		cursor: pointer;
		opacity: 0.8;
		transition: opacity 0.15s;
	}

	.suggestion-text:hover {
		opacity: 1;
		text-decoration: underline;
	}

</style>
