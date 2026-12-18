<!--
	EditStreamModal (2026-10 overhaul) — the FULL stream editing dialog.

	Every field the update endpoint (PUT /api/streams/{id}) accepts plus
	live membership management:

	- identity: name, description, persisted emoji icon (live preview)
	- access: visibility toggle + TEAM management (add via the invite
	  endpoint — any participant may; remove via the admin endpoint —
	  superusers only, matching what the server enforces)
	- workflow: the shared StreamWorkflowEditor
	- danger zone: archive/unarchive + delete (owner/superuser)

	Logo stays managed by the camera button on the stream header.
-->
<script lang="ts">
	import { goto } from "$app/navigation";
	import { getApiUrl } from "$lib/api/config";
	import Dialog from "./Dialog.svelte";
	import DescriptionComposer from "./DescriptionComposer.svelte";
	import StreamWorkflowEditor, { workflowPayload, type WorkflowRow } from "./StreamWorkflowEditor.svelte";
	import StreamModerationPanel from "./StreamModerationPanel.svelte";
	import { streamStatuses } from "$lib/services/stream-statuses.svelte";
	import { streamSubscriptionsApi, bumpStreamCache } from "$lib/services/api";
	import { STREAM_ICON_CHOICES, streamIconClass } from "$lib/utils/stream-icon";
	import { getSessionUser } from "$lib/services/session";
	import type { Stream, Team } from "$lib/types";

	interface Props {
		isOpen: boolean;
		stream: Stream | null;
		onClose: () => void;
		/** Receives the freshly-saved stream payload. */
		onSuccess: (stream: Stream) => void;
		/** Fired after the stream was deleted (navigate away). */
		onDeleted?: () => void;
	}

	let { isOpen, stream, onClose, onSuccess, onDeleted }: Props = $props();

	let name = $state("");
	let description = $state("");
	let icon = $state("");
	let isPrivate = $state(false);
	let loading = $state(false);
	let error = $state("");
	let saved = $state("");
	// Stream options (2026-11): mode + lobby soft-hide + read-only lobby +
	// simple-topic opt-in.
	let streamMode = $state<"project" | "simple">("project");
	let lobbyEnabled = $state(true);
	let lobbyReadOnly = $state(false);
	let allowSimpleTopics = $state(false);
	let sprintsDisabled = $state(false);
	// Host-only call start (2026-12 Phase 2) — 'any' | 'hosts'.
	let callStartPolicy = $state<"any" | "hosts">("any");
	/** Loaded-at-open values — the PATCH carries a stream option ONLY when
	 *  it changed (omitted means untouched, exactly like the workflow's
	 *  useCustomWorkflow/hadCustomWorkflow pattern), so an edit of another
	 *  field never clobbers these. */
	let hadMode: "project" | "simple" = "project";
	let hadLobbyEnabled = true;
	let hadLobbyReadOnly = false;
	let hadAllowSimpleTopics = false;
	let hadSprintsDisabled = false;
	let hadCallStartPolicy: "any" | "hosts" = "any";
	// Custom status workflow (stream.statuses) — prefilled from the stream.
	let useCustomWorkflow = $state(false);
	let workflowRows = $state<WorkflowRow[]>([]);
	/** The stream's workflow when the dialog opened — lets "off" mean
	    "restore to global" only when there actually was one. */
	let hadCustomWorkflow = $state(false);

	let teams = $state<Team[]>([]);
	let teamSearch = $state("");
	let teamAddIds = $state<string[]>([]);
	let membershipBusy = $state(false);

	/** Local mutable copy — refetched after membership changes. */
	let current = $state<Stream | null>(null);

	const isSuperuser = $derived(Boolean(getSessionUser()?.isSuperuser ?? (getSessionUser() as any)?.is_superuser));
	const isOwner = $derived(Boolean(stream && stream.owner_id && stream.owner_id === getSessionUser()?.id));
	const canDanger = $derived(isSuperuser || isOwner);

	/** The stream's teams — refreshed from `current` after each change. */
	const assignedTeams = $derived(current?.teams ?? stream?.teams ?? []);
	const availableTeams = $derived.by(() => {
		const assigned = new Set(assignedTeams.map((t) => t.id));
		const q = teamSearch.trim().toLowerCase();
		return teams.filter(
			(t) => !assigned.has(t.id) && (!q || (t.name || "").toLowerCase().includes(q)),
		);
	});

	const previewIcon = $derived((icon || "").trim());
	const subscriberCount = $derived(current?.subscription_count ?? stream?.subscription_count ?? null);

	function rowFromStatusDef(s: { value: string; label: string; color?: string | null; emoji?: string | null; semantic?: string | null }): WorkflowRow {
		return {
			emoji: s.emoji || "🏷️",
			value: s.value,
			label: s.label,
			color: s.color || "#6E56CF",
			semantic: s.semantic || "",
		};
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
			console.warn("[EditStreamModal] Failed to load teams:", e);
		}
	}

	async function refreshStream(streamId: string, token: string): Promise<Stream | null> {
		try {
			const res = await fetch(getApiUrl(`/streams/${streamId}`), {
				headers: { Authorization: `Bearer ${token}` },
			});
			if (res.ok) return (await res.json()) as Stream;
		} catch {
			/* fall back to the optimistic merge below */
		}
		return null;
	}

	$effect(() => {
		if (isOpen && stream) {
			current = stream;
			name = stream.name;
			description = stream.description || "";
			icon = stream.icon || "";
			isPrivate = Boolean(stream.is_private);
			// Stream options — defaults for legacy rows: mode "project",
			// lobby ON, allowSimpleTopics OFF (contract defaults).
			hadMode = stream.mode === "simple" ? "simple" : "project";
			streamMode = hadMode;
			hadLobbyEnabled = stream.lobby_enabled !== false;
			lobbyEnabled = hadLobbyEnabled;
			hadLobbyReadOnly = stream.lobby_read_only === true;
			lobbyReadOnly = hadLobbyReadOnly;
			hadAllowSimpleTopics = stream.allow_simple_topics === true;
			allowSimpleTopics = hadAllowSimpleTopics;
			hadSprintsDisabled = stream.sprints_disabled === true;
			sprintsDisabled = hadSprintsDisabled;
			hadCallStartPolicy = stream.call_start_policy === "hosts" ? "hosts" : "any";
			callStartPolicy = hadCallStartPolicy;
			hadCustomWorkflow = Boolean(stream.statuses && stream.statuses.length > 0);
			useCustomWorkflow = hadCustomWorkflow;
			workflowRows = (stream.statuses ?? []).map(rowFromStatusDef);
			teamSearch = "";
			teamAddIds = [];
			error = "";
			saved = "";
			loadTeams();
			document.body.style.overflow = "hidden";
		} else if (!isOpen) {
			document.body.style.overflow = "";
		}
	});

	async function handleSave() {
		if (!stream) return;
		if (!name.trim()) {
			error = "Name is required";
			return;
		}
		loading = true;
		error = "";
		saved = "";
		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = { "Content-Type": "application/json" };
			if (token) headers["Authorization"] = `Bearer ${token}`;

			// Build the patch explicitly: statuses MUST be omitted (not sent)
			// when the workflow is untouched, sent as [] to clear back to the
			// global vocabulary, sent as rows to set it. The icon is sent
			// whenever it CHANGED (empty string clears it back to the glyph).
			const payload: Record<string, unknown> = {
				name: name.trim(),
				description: description.trim() || null,
				is_private: isPrivate,
			};
			if ((icon || "").trim() !== (stream.icon || "")) {
				payload.icon = (icon || "").trim(); // "" ⇒ clear (server normalizes)
			}
			if (useCustomWorkflow) {
				const rows = workflowPayload(true, workflowRows);
				if (rows) payload.statuses = rows;
			} else if (hadCustomWorkflow) {
				payload.statuses = []; // explicit clear → global vocabulary
			}
			// Stream options (2026-11) — sent ONLY when changed (omitted
			// means untouched). A simple stream implies allow_simple_topics
			// ON (the toggle is forced + disabled there).
			const effectiveAllowSimple = streamMode === "simple" ? true : allowSimpleTopics;
			if (streamMode !== hadMode) payload.mode = streamMode;
			if (lobbyEnabled !== hadLobbyEnabled) payload.lobby_enabled = lobbyEnabled;
			if (lobbyReadOnly !== hadLobbyReadOnly) payload.lobby_read_only = lobbyReadOnly;
			if (effectiveAllowSimple !== hadAllowSimpleTopics) {
				payload.allow_simple_topics = effectiveAllowSimple;
			}
			if (sprintsDisabled !== hadSprintsDisabled) {
				payload.sprints_disabled = sprintsDisabled;
			}
			if (callStartPolicy !== hadCallStartPolicy) {
				payload.call_start_policy = callStartPolicy;
			}

			const res = await fetch(getApiUrl(`/streams/${stream.id}`), {
				method: "PUT",
				headers,
				body: JSON.stringify(payload),
			});
			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				throw new Error(data.detail || data.title || "Failed to update stream");
			}
			const data = await res.json();

			// Keep every consumer of the workflow cache in sync.
			streamStatuses.set(String(stream.id), data.statuses ?? null);
			// Stream options live on the coalesced Stream rows (2026-11) —
			// drop the caches so the sidebar tree + pickers re-read them.
			bumpStreamCache(String(stream.id));

			current = data as Stream;
			saved = "Saved";
			setTimeout(() => (saved = ""), 2000);
			onSuccess(data as Stream);
		} catch (e: any) {
			error = e.message || "Failed to update stream";
		} finally {
			loading = false;
		}
	}

	// ── Team management ─────────────────────────────────────────────────

	async function addTeams() {
		if (!stream || teamAddIds.length === 0 || membershipBusy) return;
		membershipBusy = true;
		error = "";
		try {
			const token = localStorage.getItem("token") || "";
			await streamSubscriptionsApi.invite(stream.id, teamAddIds, []);
			teamAddIds = [];
			const fresh = await refreshStream(stream.id, token);
			if (fresh) {
				current = fresh;
				onSuccess(fresh);
			}
			saved = "Teams assigned";
			setTimeout(() => (saved = ""), 2000);
		} catch (e: any) {
			error = e?.message || "Failed to assign teams";
		} finally {
			membershipBusy = false;
		}
	}

	async function removeTeam(teamId: string, teamName: string) {
		if (!stream || membershipBusy || !isSuperuser) return;
		membershipBusy = true;
		error = "";
		try {
			const token = localStorage.getItem("token") || "";
			const res = await fetch(getApiUrl(`/admin/streams/${stream.id}/teams/${teamId}`), {
				method: "DELETE",
				headers: { Authorization: `Bearer ${token}` },
			});
			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				throw new Error(data.detail || data.title || "Failed to remove team");
			}
			const fresh = await refreshStream(stream.id, token);
			if (fresh) {
				current = fresh;
				onSuccess(fresh);
			}
			saved = `Removed ${teamName}`;
			setTimeout(() => (saved = ""), 2000);
		} catch (e: any) {
			error = e.message || "Failed to remove team";
		} finally {
			membershipBusy = false;
		}
	}

	// ── Danger zone ─────────────────────────────────────────────────────

	let confirmDelete = $state(false);
	let confirmTimer: ReturnType<typeof setTimeout> | undefined;

	/** Archive flips `is_active`; false means archived (hidden from listings). */
	const isActiveNow = $derived((current ?? stream)?.is_active !== false);

	async function toggleArchive() {
		if (!stream || loading) return;
		loading = true;
		error = "";
		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = { "Content-Type": "application/json" };
			if (token) headers["Authorization"] = `Bearer ${token}`;
			const res = await fetch(getApiUrl(`/streams/${stream.id}`), {
				method: "PUT",
				headers,
				body: JSON.stringify({ is_active: !isActiveNow }),
			});
			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				throw new Error(data.detail || data.title || "Failed to archive stream");
			}
			const data = (await res.json()) as Stream;
			current = data;
			onSuccess(data);
		} catch (e: any) {
			error = e.message || "Failed to change archive state";
		} finally {
			loading = false;
		}
	}

	async function handleDelete() {
		if (!stream || loading) return;
		if (!confirmDelete) {
			// two-stage arm — a second click within 3s fires
			confirmDelete = true;
			confirmTimer = setTimeout(() => (confirmDelete = false), 3000);
			return;
		}
		if (confirmTimer) clearTimeout(confirmTimer);
		loading = true;
		error = "";
		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = {};
			if (token) headers["Authorization"] = `Bearer ${token}`;
			const res = await fetch(getApiUrl(`/streams/${stream.id}`), {
				method: "DELETE",
				headers,
			});
			if (!res.ok && res.status !== 204) {
				const data = await res.json().catch(() => ({}));
				throw new Error(data.detail || data.title || "Failed to delete stream");
			}
			onClose();
			if (onDeleted) onDeleted();
			else goto("/dashboard");
		} catch (e: any) {
			error = e.message || "Failed to delete stream";
		} finally {
			loading = false;
			confirmDelete = false;
		}
	}
</script>

{#if isOpen && stream}
	<Dialog open={isOpen} title="Edit stream" onClose={onClose} width="xl">
		{#if error}
			<div class="error-banner">{error}</div>
		{/if}
		{#if saved && !error}
			<div class="saved-banner">{saved}</div>
		{/if}

		<!-- Identity: live preview + name + icon -->
		<div class="identity-row">
			<div class="preview-chip" title="How this stream appears in the sidebar">
				{#if previewIcon}
					<span class="preview-icon">{previewIcon}</span>
				{:else if (current ?? stream)?.logo_url}
					<img class="preview-logo" src={(current ?? stream)!.logo_url!} alt="" />
				{:else}
					<span class="preview-icon preview-fallback">#</span>
				{/if}
			</div>
			<div class="identity-fields">
				<div class="form-group tight">
					<label for="edit-stream-name">Name <span class="required">*</span></label>
					<input
						type="text"
						id="edit-stream-name"
						bind:value={name}
						placeholder="Stream name"
						class="form-input"
						autocomplete="off"
					/>
				</div>
				<div class="identity-meta">
					<span class="meta-chip" title="Stream slug">/{(current ?? stream)?.slug}</span>
					{#if subscriberCount != null}
						<span class="meta-chip" title="Direct subscribers"><i class="ph ph-users-three"></i> {subscriberCount}</span>
					{/if}
					{#if !isActiveNow}
						<span class="meta-chip archived" title="Archived — hidden from listings">Archived</span>
					{/if}
				</div>
			</div>
		</div>

		<div class="form-group">
			<label for="edit-stream-description">Description</label>
			<DescriptionComposer
				bind:value={description}
				streamId={stream?.id ?? null}
				inputId="edit-stream-description"
				toggleable
				ariaLabel="Stream description"
				placeholder="What is this stream for?"
			/>
		</div>

		<div class="form-group">
			<label>Icon <span class="optional">(pick one, or clear for the default glyph)</span></label>
			<div class="icon-row">
				<input
					type="text"
					class="icon-custom"
					bind:value={icon}
					maxlength="32"
					placeholder="ph-icon-name…"
					title="Phosphor icon name (empty = default glyph)"
					aria-label="Stream icon name"
				/>
				<div class="icon-grid">
					{#each STREAM_ICON_CHOICES as availableIcon (availableIcon)}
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
			</div>
		</div>

		<div class="form-group">
			<label class="toggle-label">
				<input type="checkbox" bind:checked={isPrivate} />
				<span class="toggle-title"><i class="ph ph-lock-simple"></i> Private stream</span>
				<span class="toggle-hint">Only members you invite can see and open this stream.</span>
			</label>
		</div>

		<!-- Stream options (2026-11): mode + lobby soft-hide + simple-topic
		     opt-in. Simple mode is chat-only (no task board/sprints); the
		     allow-simple toggle is forced ON there. -->
		<div class="form-group">
			<div class="group-label">Stream options</div>
			<div class="mode-row" role="radiogroup" aria-label="Stream mode">
				<button
					type="button"
					class="mode-card"
					class:selected={streamMode !== "simple"}
					onclick={() => (streamMode = "project")}
					role="radio"
					aria-checked={streamMode !== "simple"}
				>
					<span class="mode-glyph">🚀</span>
					<span class="mode-name">Project</span>
					<span class="mode-hint">Tasks, sprints, board</span>
				</button>
				<button
					type="button"
					class="mode-card"
					class:selected={streamMode === "simple"}
					onclick={() => (streamMode = "simple")}
					role="radio"
					aria-checked={streamMode === "simple"}
				>
					<span class="mode-glyph">💬</span>
					<span class="mode-name">Simple</span>
					<span class="mode-hint">Chat-only</span>
				</button>
			</div>
			<label class="toggle-label">
				<input type="checkbox" bind:checked={lobbyEnabled} />
				<span class="toggle-title"><i class="ph ph-eye"></i> Lobby</span>
				<span class="toggle-hint">Stream lobby surface (activity feed + lobby chat). Turning it off soft-hides it — nothing is deleted; toggling back on restores everything.</span>
			</label>
			<label class="toggle-label">
				<input type="checkbox" bind:checked={lobbyReadOnly} disabled={!lobbyEnabled} />
				<span class="toggle-title"><i class="ph ph-megaphone"></i> Read-only lobby</span>
				<span class="toggle-hint">{!lobbyEnabled
					? "Lobby is hidden."
					: "Topic & status updates still flow into the lobby, but the chatbox is disabled — members cannot post messages directly. Only you, team admins and system bots (announcements, transcripts) can post."}</span>
			</label>
			<label class="toggle-label">
				<input type="checkbox" bind:checked={allowSimpleTopics} disabled={streamMode === "simple"} />
				<span class="toggle-title"><i class="ph ph-chat-circle-text"></i> Allow simple topics</span>
				<span class="toggle-hint">{streamMode === "simple"
					? "Always on in simple mode — every new topic is a simple topic."
					: "Let people open non-task chat topics (💬) in this project stream."}</span>
			</label>
			<label class="toggle-label">
				<input type="checkbox" bind:checked={sprintsDisabled} />
				<span class="toggle-title"><i class="ph ph-prohibit"></i> Disable sprints</span>
				<span class="toggle-hint">Hide the sprint surface for this stream: no sprint bar, no planning, and the hourly sweep stops starting new sprints after the current one closes. Nothing is deleted — a running sprint still closes normally (unfinished tasks carry to the backlog), and toggling back on re-enables everything.</span>
			</label>
			<!-- Host-only call start (2026-12 Education Edition Phase 2):
			     a select, not a checkbox — the third state is "anyone". -->
			<label class="toggle-label call-policy-label">
				<span class="toggle-title"><i class="ph ph-video-camera"></i> Who can start calls</span>
				<select class="call-policy-select" bind:value={callStartPolicy} aria-label="Who can start calls">
					<option value="any">Anyone can start calls</option>
					<option value="hosts">Only the owner (host) can start calls</option>
				</select>
				<span class="toggle-hint">With “only the owner”, members who join before a host get a “waiting for the host” pill and can hop in the moment the host starts the call. Direct messages are never gated.</span>
			</label>
		</div>

		<div class="form-group">
			<div class="group-label">Teams <span class="optional">{isSuperuser ? "(add / remove)" : "(add)"}</span></div>
			{#if assignedTeams.length === 0}
				<div class="muted-line">No teams assigned — visible to everyone with access.</div>
			{:else}
				<div class="team-chips">
					{#each assignedTeams as team (team.id)}
						<span class="team-chip">
							<i class="ph ph-users-three"></i> {team.name}
							{#if isSuperuser}
								<button
									type="button"
									class="chip-remove"
									disabled={membershipBusy}
									onclick={() => removeTeam(team.id, team.name)}
									title="Unassign {team.name}"
									aria-label="Unassign {team.name}"
								>✕</button>
							{/if}
						</span>
					{/each}
				</div>
				{#if !isSuperuser}
					<p class="hint">Team removal is a superuser action — you can add teams, removal needs an admin.</p>
				{/if}
			{/if}

			{#if availableTeams.length > 0}
				<div class="team-add">
					<input
						type="text"
						class="team-search"
						bind:value={teamSearch}
						placeholder="Search teams to assign…"
						autocomplete="off"
					/>
					{#if teamSearch.trim() || availableTeams.length <= 6}
						<div class="team-pick-list">
							{#each availableTeams.slice(0, 8) as team (team.id)}
								<label class="pick-row">
									<input
										type="checkbox"
										bind:group={teamAddIds}
										value={team.id}
									/>
									<span class="pick-name">👥 {team.name}</span>
								</label>
							{/each}
						</div>
					{/if}
					{#if teamAddIds.length > 0}
						<button type="button" class="btn primary add-teams" disabled={membershipBusy} onclick={addTeams}>
							{membershipBusy ? "Assigning…" : `Assign ${teamAddIds.length} team${teamAddIds.length > 1 ? "s" : ""}`}
						</button>
					{/if}
				</div>
			{/if}
		</div>

		<div class="form-group">
			<StreamWorkflowEditor bind:enabled={useCustomWorkflow} bind:rows={workflowRows} hadCustom={hadCustomWorkflow} />
		</div>

		{#if canDanger && stream?.id}
			<!-- Owner moderation overview (2026-12): active restrictions + bans
			     with lift/unban. Server re-checks every action. -->
			<StreamModerationPanel streamId={stream.id} />
		{/if}

		{#if canDanger}
			<div class="danger-zone">
				<div class="group-label danger-label">Danger zone</div>
				<div class="danger-row">
					<div class="danger-text">
						<span class="danger-title">
							{isActiveNow ? "Archive stream" : "Unarchive stream"}
						</span>
						<span class="danger-hint">
							{!isActiveNow
								? "Restore the stream to the sidebar for everyone."
								: "Hide the stream from listings without deleting anything."}
						</span>
					</div>
					<button type="button" class="btn" disabled={loading} onclick={toggleArchive}>
						{isActiveNow ? "Archive" : "Unarchive"}
					</button>
				</div>
				<div class="danger-row">
					<div class="danger-text">
						<span class="danger-title danger-title-red">Delete stream</span>
						<span class="danger-hint">Permanently removes the stream, its topics and messages.</span>
					</div>
					<button
						type="button"
						class="btn danger"
						class:armed={confirmDelete}
						disabled={loading}
						onclick={handleDelete}
					>
						{confirmDelete ? "Really delete?" : "Delete"}
					</button>
				</div>
			</div>
		{/if}

		{#snippet footer()}
			<button class="btn btn-secondary" onclick={onClose} disabled={loading}>Cancel</button>
			<button class="btn btn-primary" onclick={handleSave} disabled={loading || !name.trim()}>
				{loading ? "Saving…" : "Save changes"}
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

	.saved-banner {
		background: color-mix(in srgb, var(--status-completed, #34d399) 14%, transparent);
		border: 1px solid var(--status-completed, #34d399);
		color: var(--status-completed, #34d399);
		border-radius: 6px;
		padding: 6px 12px;
		font-size: 11.5px;
		margin-bottom: 12px;
	}

	/* ── Identity row ─────────────────────────────────────────────── */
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
		overflow: hidden;
	}

	.preview-icon {
		font-size: 22px;
		line-height: 1;
	}

	.preview-fallback {
		color: var(--text-secondary);
		font-weight: 700;
	}

	.preview-logo {
		width: 100%;
		height: 100%;
		object-fit: cover;
	}

	.identity-fields {
		flex: 1;
		min-width: 0;
	}

	.form-group.tight {
		margin-bottom: 4px;
	}

	.identity-meta {
		display: flex;
		gap: 6px;
		flex-wrap: wrap;
	}

	.meta-chip {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 10.5px;
		color: var(--text-tertiary);
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 1px 8px;
	}

	.meta-chip.archived {
		color: #fbbf24;
		border-color: #fbbf2455;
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

	.form-textarea {
		resize: vertical;
		min-height: 64px;
	}

	/* ── Icon editor ──────────────────────────────────────────────── */
	.icon-row {
		display: flex;
		gap: 8px;
		align-items: flex-start;
	}

	.icon-custom {
		width: 56px;
		text-align: center;
		font-size: 18px;
		flex-shrink: 0;
	}

	.icon-grid {
		flex: 1;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(38px, 1fr));
		gap: 5px;
	}

	.icon-option {
		background: var(--bg-elevated);
		border: 2px solid var(--border-default);
		border-radius: 8px;
		padding: 4px 2px;
		font-size: 16px;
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

	/* ── Toggle / group labels ────────────────────────────────────── */
	.toggle-label {
		display: flex;
		align-items: center;
		gap: 8px;
		cursor: pointer;
		flex-wrap: wrap;
	}

	.toggle-label input[type="checkbox"] {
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

	.toggle-label input[type="checkbox"]:checked {
		background: var(--accent, #6e56cf);
		border-color: var(--accent, #6e56cf);
	}

	.toggle-label input[type="checkbox"]:checked::after {
		content: "✓";
		color: var(--text-inverse, #fff);
		font-size: 11px;
		font-weight: 700;
		line-height: 1;
	}

	.toggle-title {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 12.5px;
		font-weight: var(--font-semibold, 600);
		color: var(--text-primary);
	}

	.toggle-hint {
		flex-basis: 100%;
		font-size: 10.5px;
		color: var(--text-tertiary);
		margin-left: 23px;
	}

	/* ── Who-can-start-calls select (2026-12 Phase 2) ─────────────── */
	.call-policy-label {
		align-items: center;
	}

	.call-policy-select {
		appearance: none;
		-webkit-appearance: none;
		font-size: 11.5px;
		font-weight: var(--font-semibold, 600);
		color: var(--text-primary);
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		padding: 4px 22px 4px 8px;
		cursor: pointer;
		background-image: linear-gradient(45deg, transparent 50%, var(--text-tertiary) 50%),
			linear-gradient(135deg, var(--text-tertiary) 50%, transparent 50%);
		background-position:
			calc(100% - 12px) 55%,
			calc(100% - 8px) 55%;
		background-size: 4px 4px;
		background-repeat: no-repeat;
	}

	.call-policy-select:focus-visible {
		outline: none;
		border-color: var(--accent);
	}

	.group-label {
		font-size: 11px;
		font-weight: var(--font-semibold, 600);
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-secondary);
		display: block;
		margin-bottom: 6px;
	}

	/* ── Stream options (2026-11): compact mode cards ─────────────── */
	.mode-row {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 8px;
		margin-bottom: 10px;
	}

	.mode-card {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 2px;
		text-align: left;
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 10px;
		padding: 8px 10px;
		cursor: pointer;
		transition: border-color 0.15s, background 0.15s;
		font-family: inherit;
	}

	.mode-card:hover {
		border-color: var(--accent);
	}

	.mode-card.selected {
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 12%, var(--bg-elevated));
	}

	.mode-glyph {
		font-size: 15px;
		line-height: 1;
	}

	.mode-name {
		font-size: 12px;
		font-weight: var(--font-semibold, 600);
		color: var(--text-primary);
	}

	.mode-hint {
		font-size: 10px;
		color: var(--text-tertiary);
	}

	/* ── Teams ────────────────────────────────────────────────────── */
	.team-chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}

	.team-chip {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 999px;
		padding: 2px 10px;
		font-size: 11px;
		color: var(--text-secondary);
	}

	.chip-remove {
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 10px;
		padding: 0 0 0 2px;
	}

	.chip-remove:hover:not(:disabled) {
		color: var(--status-blocked);
	}

	.chip-remove:disabled {
		opacity: 0.4;
		cursor: not-allowed;
	}

	.team-add {
		margin-top: 8px;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	.team-search {
		font-size: 12px;
	}

	.team-pick-list {
		display: flex;
		flex-direction: column;
		gap: 2px;
		max-height: 140px;
		overflow-y: auto;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 4px;
	}

	.pick-row {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 4px 6px;
		border-radius: 6px;
		cursor: pointer;
		font-size: 12px;
		color: var(--text-primary);
	}

	.pick-row:hover {
		background: var(--bg-highlight);
	}

	.pick-row input[type="checkbox"] {
		appearance: none;
		-webkit-appearance: none;
		width: 15px;
		height: 15px;
		flex-shrink: 0;
		border: 1px solid var(--border-default);
		border-radius: 4px;
		background: var(--bg-deep);
		display: grid;
		place-content: center;
		cursor: pointer;
		padding: 0;
		margin: 0;
	}

	.pick-row input[type="checkbox"]:checked {
		background: var(--accent);
		border-color: var(--accent);
	}

	.pick-row input[type="checkbox"]:checked::after {
		content: "✓";
		color: var(--text-inverse);
		font-size: 10px;
		font-weight: 700;
		line-height: 1;
	}

	.pick-name {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.btn.add-teams {
		align-self: flex-start;
	}

	.btn.primary {
		background: var(--accent, #6e56cf);
		border: 1px solid var(--accent, #6e56cf);
		color: #fff;
	}

	.btn {
		border: 1px solid var(--border-default);
		background: var(--bg-elevated);
		color: var(--text-primary);
		border-radius: 6px;
		font-size: 12px;
		padding: 6px 12px;
		cursor: pointer;
		transition: all 0.15s;
	}

	.btn:hover:not(:disabled) {
		border-color: var(--accent);
	}

	.btn:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	.hint,
	.muted-line {
		margin-top: 6px;
		font-size: 10.5px;
		color: var(--text-tertiary);
	}

	/* ── Danger zone ──────────────────────────────────────────────── */
	.danger-zone {
		margin-top: 16px;
		border: 1px solid color-mix(in srgb, var(--status-blocked, #f87171) 30%, transparent);
		border-radius: 10px;
		padding: 10px 12px;
	}

	.danger-label {
		color: var(--status-blocked, #f87171);
	}

	.danger-row {
		display: flex;
		align-items: center;
		gap: 12px;
		padding: 6px 0;
	}

	.danger-row + .danger-row {
		border-top: 1px solid var(--border-subtle);
	}

	.danger-text {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 1px;
	}

	.danger-title {
		font-size: 12px;
		font-weight: var(--font-semibold, 600);
		color: var(--text-primary);
	}

	.danger-title-red {
		color: var(--status-blocked, #f87171);
	}

	.danger-hint {
		font-size: 10.5px;
		color: var(--text-tertiary);
	}

	.btn.danger {
		border-color: color-mix(in srgb, var(--status-blocked, #f87171) 45%, transparent);
		color: var(--status-blocked, #f87171);
		background: transparent;
	}

	.btn.danger.armed {
		background: var(--status-blocked, #f87171);
		color: #fff;
		border-color: var(--status-blocked, #f87171);
	}
</style>
