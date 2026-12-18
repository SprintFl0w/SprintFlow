<!--
	CreateStreamModal (2026-10 overhaul) — FULL stream creation.

	Identity (name · description · persisted emoji icon with live preview),
	access (public vs private radio cards — the old dialog hardcoded
	is_private=false), team assignment (searchable) and the custom status
	workflow (shared StreamWorkflowEditor). Every field the create endpoint
	accepts is offered here.
-->
<script lang="ts">
	import { getApiUrl } from "$lib/api/config";
	import Dialog from "./Dialog.svelte";
	import DescriptionComposer from "./DescriptionComposer.svelte";
	import StreamWorkflowEditor, { workflowPayload, type WorkflowRow } from "./StreamWorkflowEditor.svelte";
	import { streamStatuses } from "$lib/services/stream-statuses.svelte";
	import { featureFlags } from "$lib/services/features.svelte";
	import { Term } from "$lib/services/vocabulary";
	import { bumpStreamCache } from "$lib/services/api";
	import { STREAM_ICON_CHOICES, STREAM_ICON_DEFAULT, streamIconClass } from "$lib/utils/stream-icon";
	import type { Team } from "$lib/types";

	interface Props {
		isOpen: boolean;
		preFill?: { name?: string; description?: string; icon?: string };
		onClose: () => void;
		onSuccess: (streamId: string) => void;
	}

	let { isOpen, preFill = {}, onClose, onSuccess }: Props = $props();

	let name = $state("");
	let description = $state("");
	// Detached uploads staged by the description composer — no stream exists
	// yet, so the create call claims them onto the new stream.
	let descriptionAttachmentIds = $state<string[]>([]);
	let icon = $state(STREAM_ICON_DEFAULT);
	let isPrivate = $state(false);
	// Stream options (2026-11): mode + lobby soft-hide + read-only lobby +
	// simple-topic opt-in.
	let streamMode = $state<"project" | "simple">("project");
	let lobbyEnabled = $state(true);
	let lobbyReadOnly = $state(false);
	let allowSimpleTopics = $state(false);
	let loading = $state(false);
	let error = $state("");
	let teams = $state<Team[]>([]);
	let teamSearch = $state("");
	let selectedTeamIds = $state<string[]>([]);

	// Edition template (2026-12): the Vanilla workspace admits Simple
	// streams ONLY — the project card is disabled, and the default flips to
	// simple. The backend refuses project mode anyway (defense in depth).

	// Custom status workflow (stream.statuses) — optional at creation.
	let useCustomWorkflow = $state(false);
	let workflowRows = $state<WorkflowRow[]>([
		{ emoji: "🗃️", value: "backlog", label: "Backlog", color: "#8B8FA3", semantic: "not_started" },
		{ emoji: "🛠️", value: "building", label: "Building", color: "#FB923C", semantic: "started" },
		{ emoji: "✅", value: "shipped", label: "Shipped", color: "#34D399", semantic: "done" },
	]);

	/** Phosphor icon choices (stored as "ph-<name>" in stream.icon). */
	const availableIcons = STREAM_ICON_CHOICES;

	const filteredTeams = $derived.by(() => {
		const q = teamSearch.trim().toLowerCase();
		if (!q) return teams;
		return teams.filter((t) => (t.name || "").toLowerCase().includes(q));
	});

	/** Live preview glyph — mirrors the sidebar's chip rendering. */
	const previewIcon = $derived(streamIconClass(icon) ?? STREAM_ICON_DEFAULT);

	/** Simple-mode streams are chat-only — every new topic is a simple
	 *  topic, so "allow simple topics" is implied ON (toggle disabled). */
	const isSimpleMode = $derived(streamMode === "simple");
	const effectiveAllowSimple = $derived(isSimpleMode || allowSimpleTopics);

	/** Vanilla edition: project mode is not offered. */
	const vanillaLocked = $derived(featureFlags.isVanilla);

	function reset() {
		name = preFill.name || "";
		description = preFill.description || "";
		descriptionAttachmentIds = [];
		icon = preFill.icon || STREAM_ICON_DEFAULT;
		isPrivate = false;
		streamMode = featureFlags.isVanilla ? "simple" : "project";
		lobbyEnabled = true;
		lobbyReadOnly = false;
		allowSimpleTopics = false;
		selectedTeamIds = [];
		teamSearch = "";
		useCustomWorkflow = false;
		workflowRows = [
			{ emoji: "🗃️", value: "backlog", label: "Backlog", color: "#8B8FA3", semantic: "not_started" },
			{ emoji: "🛠️", value: "building", label: "Building", color: "#FB923C", semantic: "started" },
			{ emoji: "✅", value: "shipped", label: "Shipped", color: "#34D399", semantic: "done" },
		];
		error = "";
	}

	async function loadTeams() {
		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = {};
			if (token) headers["Authorization"] = `Bearer ${token}`;

			const res = await fetch(getApiUrl("/teams?pageSize=100"), { headers });
			if (res.ok) {
				const data = await res.json();
				teams = (data.items || []).map((t: any) => ({
					id: t.id,
					name: t.name,
					description: t.description,
					slug: t.slug,
				}));
			}
		} catch (e) {
			console.error("Failed to load teams:", e);
		}
	}

	$effect(() => {
		if (isOpen) {
			reset();
			loadTeams();
			document.body.style.overflow = "hidden";
		} else {
			document.body.style.overflow = "";
		}
	});

	async function handleSubmit() {
		if (!name.trim()) {
			error = "Name is required";
			return;
		}

		loading = true;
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
					name: name.trim(),
					description: description.trim() || null,
					icon: (icon || "").trim() || null,
					is_private: isPrivate,
					// Stream options (2026-11) — snake_case on the wire. A
					// simple stream implies allow_simple_topics=ON.
					mode: streamMode,
					lobby_enabled: lobbyEnabled,
					lobby_read_only: lobbyReadOnly,
					allow_simple_topics: effectiveAllowSimple,
					team_ids: selectedTeamIds.length > 0 ? selectedTeamIds : null,
					statuses: workflowPayload(useCustomWorkflow, workflowRows),
					// Detached composer uploads — claimed onto the new stream.
					...(descriptionAttachmentIds.length > 0
						? { attachment_ids: descriptionAttachmentIds }
						: {}),
				}),
			});

			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				throw new Error(data.detail || data.title || "Failed to create stream");
			}

			const data = await res.json();
			const streamId = data.id || data.stream_id;

			// New stream may carry a custom workflow — drop the cache so pickers
			// pick it up on next render. ⚠️ bumpStreamCache is REQUIRED here
			// (2026-12 realtime fix): the create POST is a raw fetch, so without
			// the bump the sidebar's event-driven loadStreams() could still be
			// inside streamsApi.getAll()'s 4s TTL and serve the pre-create list.
			bumpStreamCache();
			streamStatuses.invalidate();

			onClose();
			onSuccess(streamId);
		} catch (e: any) {
			error = e.message || "Failed to create stream";
		} finally {
			loading = false;
		}
	}
</script>

{#if isOpen}
	<Dialog open={isOpen} title="Create stream" onClose={onClose} width="xl">
		{#if error}
			<div class="error-banner">{error}</div>
		{/if}

		<!-- Identity: live preview + name + icon -->
		<div class="identity-row">
			<div class="preview-chip" title="How this stream appears in the sidebar">
				<span class="preview-icon {previewIcon}" aria-hidden="true"></span>
			</div>
			<div class="identity-fields">
				<div class="form-group tight">
					<label for="stream-name">Name <span class="required">*</span></label>
					<input
						type="text"
						id="stream-name"
						bind:value={name}
						placeholder="e.g., Engineering, Product, Bugs"
						class="form-input"
						autocomplete="off"
					/>
				</div>
			</div>
		</div>

		<div class="form-group">
			<label for="stream-description">Description <span class="optional">(optional)</span></label>
			<DescriptionComposer
				bind:value={description}
				bind:attachmentIds={descriptionAttachmentIds}
				rows={3}
				inputId="stream-description"
				toggleable
				ariaLabel="Stream description"
				placeholder="What is this stream for?"
			/>
		</div>

		<div class="form-group">
			<label>Icon <span class="optional">(shown in the sidebar; pick one)</span></label>
			<div class="icon-grid">
				{#each availableIcons as availableIcon (availableIcon)}
					<button
						type="button"
						class="icon-option {icon === availableIcon ? 'selected' : ''}"
						onclick={() => (icon = availableIcon)}
						title={availableIcon}
					>
						<span class={availableIcon} aria-hidden="true"></span>
					</button>
				{/each}
			</div>
			<input
				type="text"
				class="icon-custom"
				bind:value={icon}
				maxlength="32"
				placeholder="ph-icon-name…"
				title="Phosphor icon name (e.g. ph-rocket-launch)"
				aria-label="Custom phosphor icon name"
			/>
		</div>

		<!-- Access -->
		<div class="form-group">
			<label>Visibility</label>
			<div class="visibility-cards">
				<button
					type="button"
					class="vis-card"
					class:selected={!isPrivate}
					onclick={() => (isPrivate = false)}
				>
					<span class="vis-glyph">🌐</span>
					<span class="vis-name">Public</span>
					<span class="vis-hint">Anyone can find and join this stream.</span>
				</button>
				<button
					type="button"
					class="vis-card"
					class:selected={isPrivate}
					onclick={() => (isPrivate = true)}
				>
					<span class="vis-glyph">🔒</span>
					<span class="vis-name">Private</span>
					<span class="vis-hint">Only invited members and assigned teams can see it.</span>
				</button>
			</div>
		</div>

		<!-- Stream options (2026-11): mode + lobby soft-hide + simple-topic
		     opt-in. Simple mode is chat-only (no task board/sprints); the
		     allow-simple toggle is forced ON there. -->
		<div class="form-group">
			<label>Stream options</label>
			<div class="visibility-cards mode-cards">
				<button
					type="button"
					class="vis-card"
					class:selected={!isSimpleMode}
					disabled={vanillaLocked}
					title={vanillaLocked ? "The workspace edition is Vanilla — only Simple streams are allowed." : undefined}
					onclick={() => (streamMode = "project")}
				>
					<span class="vis-glyph">🚀</span>
					<span class="vis-name">{Term("stream")}</span>
					<span class="vis-hint">Lessons, assignments and a lesson board — the full classroom.</span>
				</button>
				<button
					type="button"
					class="vis-card"
					class:selected={isSimpleMode}
					onclick={() => (streamMode = "simple")}
				>
					<span class="vis-glyph">💬</span>
					<span class="vis-name">Simple</span>
					<span class="vis-hint">Chat-only — every topic is a conversation, no task fields.</span>
				</button>
			</div>
			{#if vanillaLocked}
				<p class="vanilla-note"><i class="ph ph-leaf"></i> The workspace edition is Vanilla — only Simple streams can be created.</p>
			{/if}
			<label class="option-toggle">
				<input type="checkbox" bind:checked={lobbyEnabled} />
				<span class="option-title"><i class="ph ph-eye"></i> Lobby</span>
				<span class="option-hint">Stream lobby surface (activity feed + lobby chat). Turning it off soft-hides it — nothing is deleted.</span>
			</label>
			<label class="option-toggle">
				<input type="checkbox" bind:checked={lobbyReadOnly} disabled={!lobbyEnabled} />
				<span class="option-title"><i class="ph ph-megaphone"></i> Read-only lobby</span>
				<span class="option-hint">{!lobbyEnabled
					? "Lobby is hidden."
					: "Topic & status updates still flow into the lobby, but the chatbox is disabled — members cannot post messages directly. Only you, team admins and system bots can post."}</span>
			</label>
			<label class="option-toggle">
				<input type="checkbox" bind:checked={allowSimpleTopics} disabled={isSimpleMode} />
				<span class="option-title"><i class="ph ph-chat-circle-text"></i> Allow simple topics</span>
				<span class="option-hint">{isSimpleMode
					? "Always on in simple mode — every topic is a simple topic."
					: "Let people open non-task chat topics (💬) in this project stream."}</span>
			</label>
		</div>

		<div class="form-group">
			<label>Teams <span class="optional">(optional — restricted access)</span></label>
			{#if teams.length === 0}
				<div class="no-teams">No teams available</div>
			{:else}
				<input
					type="text"
					class="team-search"
					bind:value={teamSearch}
					placeholder="Search teams…"
					autocomplete="off"
				/>
				<div class="team-checkboxes">
					{#each filteredTeams as team (team.id)}
						<label class="team-checkbox-label">
							<input
								type="checkbox"
								bind:group={selectedTeamIds}
								value={team.id}
							/>
							<span class="team-name">👥 {team.name}</span>
							{#if team.description}
								<span class="team-description">{team.description}</span>
							{/if}
						</label>
					{/each}
					{#if filteredTeams.length === 0}
						<div class="no-teams">No teams match “{teamSearch}”</div>
					{/if}
				</div>
				<p class="teams-hint">
					{selectedTeamIds.length === 0
						? "No teams selected — the stream stays public."
						: `${selectedTeamIds.length} team${selectedTeamIds.length > 1 ? "s" : ""} selected — only their members (plus invited people) can access.`}
				</p>
			{/if}
		</div>

		<div class="form-group">
			<StreamWorkflowEditor bind:enabled={useCustomWorkflow} bind:rows={workflowRows} />
		</div>

		{#snippet footer()}
			<button class="btn btn-secondary" onclick={onClose} disabled={loading}>
				Cancel
			</button>
			<button class="btn btn-primary" onclick={handleSubmit} disabled={loading || !name.trim()}>
				{loading ? "Creating…" : "Create stream"}
			</button>
		{/snippet}
	</Dialog>
{/if}

<style>
	.error-banner {
		background: var(--status-blocked-dim, rgba(248, 113, 113, 0.12));
		border: 1px solid var(--status-blocked, #f87171);
		color: var(--status-blocked, #f87171);
		border-radius: 6px;
		padding: 8px 12px;
		font-size: 12px;
		margin-bottom: 12px;
	}

	/* ── Identity row: preview chip + name ─────────────────────────── */
	.identity-row {
		display: flex;
		align-items: center;
		gap: 12px;
		margin-bottom: 12px;
	}

	.preview-chip {
		width: 44px;
		height: 44px;
		border-radius: 12px;
		flex-shrink: 0;
		display: flex;
		align-items: center;
		justify-content: center;
		background: color-mix(in srgb, var(--accent, #6e56cf) 26%, var(--bg-elevated));
		border: 1px solid var(--border-subtle);
	}

	.preview-icon {
		font-size: 22px;
		line-height: 1;
	}

	.identity-fields {
		flex: 1;
		min-width: 0;
	}

	.form-group.tight {
		margin-bottom: 0;
	}

	.required {
		color: var(--status-blocked);
	}

	.optional {
		font-weight: 400;
		color: var(--text-tertiary);
		text-transform: none;
		letter-spacing: normal;
	}

	/* ── Icon picker ───────────────────────────────────────────────── */
	.icon-grid {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(44px, 1fr));
		gap: 6px;
	}

	.icon-option {
		background: var(--bg-elevated);
		border: 2px solid var(--border-default);
		border-radius: 8px;
		padding: 5px 2px;
		font-size: 18px;
		cursor: pointer;
		transition: all 0.15s;
		display: flex;
		align-items: center;
		justify-content: center;
	}

	.icon-option:hover {
		background: var(--bg-highlight);
		border-color: var(--accent);
	}

	.icon-option.selected {
		background: var(--accent);
		border-color: var(--accent);
	}

	.icon-custom {
		margin-top: 8px;
		width: 90px;
		text-align: center;
		font-size: 16px;
	}

	/* ── Visibility cards ──────────────────────────────────────────── */
	.visibility-cards {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 8px;
	}

	.vis-card {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 3px;
		text-align: left;
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 10px;
		padding: 10px 12px;
		cursor: pointer;
		transition: border-color 0.15s, background 0.15s;
	}

	.vis-card:hover {
		border-color: var(--accent);
	}

	.vis-card.selected {
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 12%, var(--bg-elevated));
	}

	.vis-card:disabled {
		opacity: 0.45;
		cursor: not-allowed;
	}

	.vis-card:disabled:hover {
		border-color: var(--border-default);
	}

	.vis-glyph {
		font-size: 16px;
		line-height: 1;
	}

	.vis-name {
		font-size: 12.5px;
		font-weight: var(--font-semibold, 600);
		color: var(--text-primary);
	}

	.vis-hint {
		font-size: 10.5px;
		color: var(--text-tertiary);
	}

	/* ── Stream options (2026-11) ──────────────────────────────────── */
	.mode-cards {
		margin-bottom: 10px;
	}

	/* Vanilla edition notice (2026-12) */
	.vanilla-note {
		display: flex;
		align-items: center;
		gap: 6px;
		font-size: 11px;
		color: var(--text-tertiary);
		margin: 0 0 8px;
	}

	.vanilla-note i {
		color: var(--accent);
	}

	/* Toggle rows mirror EditStreamModal's .toggle-label pattern. */
	.option-toggle {
		display: flex;
		align-items: center;
		gap: 8px;
		cursor: pointer;
		flex-wrap: wrap;
		margin-top: 8px;
	}

	.option-toggle input[type="checkbox"] {
		/* app.css strips native input appearance globally — draw the box +
		   checkmark explicitly or the toggles render invisible */
		appearance: none;
		-webkit-appearance: none;
		width: 16px;
		height: 16px;
		flex-shrink: 0;
		border: 1px solid var(--border-default);
		border-radius: 4px;
		background: var(--bg-deep);
		display: grid;
		place-content: center;
		cursor: pointer;
		transition: background 0.15s, border-color 0.15s;
		padding: 0;
		margin: 0;
	}

	.option-toggle input[type="checkbox"]:checked {
		background: var(--accent, #6e56cf);
		border-color: var(--accent, #6e56cf);
	}

	.option-toggle input[type="checkbox"]:checked::after {
		content: "✓";
		color: var(--text-inverse, #fff);
		font-size: 11px;
		font-weight: 700;
		line-height: 1;
	}

	.option-toggle input[type="checkbox"]:disabled {
		opacity: 0.55;
		cursor: not-allowed;
	}

	.option-title {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 12.5px;
		font-weight: var(--font-semibold, 600);
		color: var(--text-primary);
	}

	.option-hint {
		flex-basis: 100%;
		font-size: 10.5px;
		color: var(--text-tertiary);
		margin-left: 23px;
	}

	/* ── Teams ─────────────────────────────────────────────────────── */
	.team-search {
		margin-bottom: 6px;
	}

	.team-checkboxes {
		display: flex;
		flex-direction: column;
		gap: 4px;
		max-height: 160px;
		overflow-y: auto;
		padding: 6px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 8px;
	}

	.form-group label.team-checkbox-label {
		display: flex;
		flex-direction: row;
		align-items: center;
		gap: 10px;
		cursor: pointer;
		padding: 6px 8px;
		border-radius: 6px;
		transition: background 0.15s;
	}

	.team-checkbox-label:hover {
		background: var(--bg-highlight);
	}

	.team-checkbox-label input[type="checkbox"] {
		appearance: none;
		-webkit-appearance: none;
		width: 18px;
		height: 18px;
		flex-shrink: 0;
		cursor: pointer;
		border: 1px solid var(--border-default);
		border-radius: 4px;
		background: var(--bg-deep);
		display: grid;
		place-content: center;
		transition: background 0.15s, border-color 0.15s;
	}
	.team-checkbox-label input[type="checkbox"]:checked {
		background: var(--accent);
		border-color: var(--accent);
	}
	.team-checkbox-label input[type="checkbox"]:checked::after {
		content: "✓";
		color: var(--text-inverse);
		font-size: 12px;
		font-weight: 700;
		line-height: 1;
	}

	.team-name {
		font-size: 13px;
		font-weight: 500;
		color: var(--text-primary);
	}

	.team-description {
		font-size: 11px;
		color: var(--text-secondary);
		margin-left: 26px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.no-teams {
		padding: 12px;
		text-align: center;
		color: var(--text-tertiary);
		font-style: italic;
	}

	.teams-hint {
		margin-top: 8px;
		font-size: 10px;
		color: var(--text-tertiary);
		font-style: italic;
	}
</style>
