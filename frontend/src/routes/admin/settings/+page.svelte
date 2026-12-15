<!--
	Admin · Settings — org-wide policy switches (superuser only).

	Overhauled: proper toggle SWITCHES (the checked state is unmistakable —
	accent track + slid knob, plus an ON/OFF caption), section cards with
	icons, and the DM section is titled "Direct messages" (it was labelled
	"Messaging" although the page is Settings).

	Saves on change; the server value wins (it is the audited truth).
-->
<script lang="ts">
	import {
		adminAgentApi,
		adminSettingsApi,
		adminSprintsApi,
		type AgentSkillInfo,
		type AgentToolInfo,
		type SprintyAgentSettings,
	} from "$lib/services/api";
	import { dmPolicy } from "$lib/services/dm-policy.svelte";
	import { featureFlags } from "$lib/services/features.svelte";
	import { getSessionUser } from "$lib/services/session";
	import type { User } from "$lib/types";

	interface Props {
		user?: User | null;
	}

	let { user = null }: Props = $props();

	// ⚠️ No `token` plumbing: the admin layout's slot passthrough can deliver
	// `undefined` here (see admin/users), and every call goes through
	// `fetchWithAuth`, which reads the session token itself.
	const effectiveUser = $derived(user ?? getSessionUser());
	const isSuperuser = $derived(
		Boolean(effectiveUser?.isSuperuser ?? (effectiveUser as any)?.is_superuser),
	);

	let loading = $state(true);
	let saving = $state(false);
	let error = $state("");
	/** One-shot save confirmation, cleared on the next change. */
	let savedNote = $state("");
	let allowDms = $state(true);

	let template = $state("default");
	let sprintsDisabled = $state(false);
	let closingAll = $state(false);

	// ── Sprinty model configuration (system_setting['sprinty_agent']) ──
	// OpenAI-compatible endpoint + tool governance; unset fields fall back
	// to the environment. api_key is write-only (masked hint on read).
	let agent = $state<SprintyAgentSettings | null>(null);
	let agentForm = $state({
		enabled: true,
		baseUrl: "",
		apiKey: "",
		model: "",
		temperature: 0.3,
		maxIterations: 12,
	});
	let agentTools = $state<AgentToolInfo[]>([]);
	let agentSkills = $state<AgentSkillInfo[]>([]);
	let agentSaving = $state(false);
	let agentError = $state("");
	let agentSavedNote = $state("");
	/** Tool governance mode per tool: "" default | "allowed" | "denied". */
	let toolMode = $state<Record<string, string>>({});
	let showApiKey = $state(false);
	// ── danger zone (2026-11): external web / browser / scheduling ──
	let dangerForm = $state({
		webAccess: "off" as "off" | "read" | "full",
		webAllowedDomains: "",
		webDeniedDomains: "",
		webAllowPrivateAddresses: false,
		allowBrowser: false,
		browserBin: "agent-browser",
		allowScheduling: true,
	});

	function parseDomainList(text: string): string[] {
		return text
			.split(/[\n,]/)
			.map((s) => s.trim().toLowerCase().replace(/^\.+/, ""))
			.filter(Boolean);
	}

	async function loadAgentSettings() {
		try {
			const [settings, catalog, skills] = await Promise.all([
				adminAgentApi.getSprinty(),
				adminAgentApi.toolCatalog(),
				adminAgentApi.skillCatalog().catch(() => [] as AgentSkillInfo[]),
			]);
			agent = settings;
			agentForm = {
				enabled: settings.enabled,
				baseUrl: settings.baseUrl ?? "",
				apiKey: "",
				model: settings.model ?? "",
				temperature: settings.temperature,
				maxIterations: settings.maxIterations,
			};
			agentTools = catalog;
			agentSkills = skills;
			const mode: Record<string, string> = {};
			for (const t of settings.allowedTools) mode[t] = "allowed";
			for (const t of settings.deniedTools) mode[t] = "denied";
			toolMode = mode;
			dangerForm = {
				webAccess: settings.webAccess ?? "off",
				webAllowedDomains: (settings.webAllowedDomains ?? []).join(", "),
				webDeniedDomains: (settings.webDeniedDomains ?? []).join(", "),
				webAllowPrivateAddresses: settings.webAllowPrivateAddresses ?? false,
				allowBrowser: settings.allowBrowser ?? false,
				browserBin: settings.browserBin || "agent-browser",
				allowScheduling: settings.allowScheduling ?? true,
			};
		} catch (e) {
			console.error("Failed to load agent settings:", e);
		}
	}

	function setToolMode(name: string, mode: string) {
		toolMode = { ...toolMode, [name]: mode === (toolMode[name] ?? "") ? "" : mode };
		agentSavedNote = "";
	}

	async function saveAgentSettings() {
		if (!agent) return;
		agentSaving = true;
		agentError = "";
		agentSavedNote = "";
		try {
			// ⚠️ camelCase on the wire — the update struct is a CamelizedBaseStruct.
			// (2026-11-21 bug: snake_case keys here were silently dropped by
			// msgspec, so apiKey/baseUrl never persisted. The backend now also
			// accepts snake_case for safety, but send the contract casing.)
			const patch: Record<string, unknown> = {
				enabled: agentForm.enabled,
				provider: "openai",
				baseUrl: agentForm.baseUrl.trim() || null,
				model: agentForm.model.trim() || null,
				temperature: Number(agentForm.temperature) || 0.3,
				maxIterations: Number(agentForm.maxIterations) || 12,
				allowedTools: Object.entries(toolMode).filter(([, m]) => m === "allowed").map(([n]) => n),
				deniedTools: Object.entries(toolMode).filter(([, m]) => m === "denied").map(([n]) => n),
				// danger zone (2026-11): external web / browser / scheduling
				webAccess: dangerForm.webAccess,
				webAllowedDomains: parseDomainList(dangerForm.webAllowedDomains),
				webDeniedDomains: parseDomainList(dangerForm.webDeniedDomains),
				webAllowPrivateAddresses: dangerForm.webAllowPrivateAddresses,
				allowBrowser: dangerForm.allowBrowser,
				browserBin: dangerForm.browserBin.trim() || "agent-browser",
				allowScheduling: dangerForm.allowScheduling,
			};
			if (agentForm.apiKey.trim()) patch.apiKey = agentForm.apiKey.trim();
			const saved = await adminAgentApi.updateSprinty(patch);
			agent = saved;
			agentForm = {
				enabled: saved.enabled,
				baseUrl: saved.baseUrl ?? "",
				apiKey: "",
				model: saved.model ?? "",
				temperature: saved.temperature ?? 0.3,
				maxIterations: saved.maxIterations ?? 12,
			};
			dangerForm = {
				webAccess: saved.webAccess ?? "off",
				webAllowedDomains: (saved.webAllowedDomains ?? []).join(", "),
				webDeniedDomains: (saved.webDeniedDomains ?? []).join(", "),
				webAllowPrivateAddresses: saved.webAllowPrivateAddresses ?? false,
				allowBrowser: saved.allowBrowser ?? false,
				browserBin: saved.browserBin || "agent-browser",
				allowScheduling: saved.allowScheduling ?? true,
			};
			void loadAgentSettings(); // refresh the tool catalog + active skills
			agentSavedNote = saved.source === "database"
				? "Saved — Sprinty runs on this configuration."
				: "Saved — values reset to the environment defaults.";
		} catch (e) {
			agentError = e instanceof Error ? e.message : "Failed to save agent settings";
		} finally {
			agentSaving = false;
		}
	}

	async function loadSettings() {
		loading = true;
		error = "";
		void loadAgentSettings();
		try {
			// camelCase on the wire — `AdminSettings` is a CamelizedBaseStruct
			const settings = await adminSettingsApi.get();
			allowDms = settings.allowDms ?? true;
			template = settings.template ?? "default";
			sprintsDisabled = settings.sprints?.disabled === true;
		} catch (e: any) {
			console.error("Failed to load admin settings:", e);
			error = e?.message || "Failed to load settings";
		} finally {
			loading = false;
		}
	}

	$effect(() => {
		if (isSuperuser) loadSettings();
		else loading = false;
	});

	/** Saves on change; the server value wins (it is the audited truth). */
	async function handleToggle() {
		// `bind:checked` already applied the click to `allowDms`
		const next = allowDms;
		saving = true;
		error = "";
		savedNote = "";
		try {
			const saved = await adminSettingsApi.update({ allowDms: next });
			allowDms = saved.allowDms ?? next;
			savedNote = allowDms
				? "Saved — direct messages are enabled."
				: "Saved — direct messages are disabled for everyone except superusers.";
			// every DM affordance in this tab re-reads the same decision
			void dmPolicy.refresh();
		} catch (e: any) {
			console.error("Failed to save admin settings:", e);
			error = e?.message || "Failed to save settings";
			// the switch moved in the DOM only — put it back to the truth
			await loadSettings();
		} finally {
			saving = false;
		}
	}

	/** Applies a workspace edition template (one-shot preset).
	 *  The server applies the template FIRST, then any explicit keys in the
	 *  same patch — so a preset can be customized in one save. Here: just
	 *  the template, then re-read everything it rewrote. */
	async function applyTemplate(name: string) {
		if (name === template) return;
		if (
			name === "vanilla" &&
			!confirm(
				"Apply the Vanilla edition?\n\nSprints will be turned off for EVERY stream (running sprints are NOT closed — close them first if needed), and only Simple streams/topics can be created. Existing data is kept but hidden.",
			)
		) {
			return;
		}
		saving = true;
		error = "";
		savedNote = "";
		try {
			await adminSettingsApi.update({ template: name });
			template = name;
			// the preset rewrote the sprints gate — re-read all
			await loadSettings();
			savedNote =
				name === "vanilla"
					? "Saved — Vanilla edition applied (sprints off org-wide)."
					: name === "enterprise"
						? "Saved — Enterprise edition template recorded."
						: "Saved — Default edition applied.";
		} catch (e: any) {
			console.error("Failed to apply template:", e);
			error = e?.message || "Failed to apply template";
			await loadSettings();
		} finally {
			saving = false;
		}
	}

	/** Flips the org-wide sprint gate. The server bulk-mirrors every
	 *  stream's sprints_disabled row in BOTH directions. */
	async function handleSprintsGate() {
		const next = sprintsDisabled;
		saving = true;
		error = "";
		savedNote = "";
		try {
			const saved = await adminSettingsApi.update({ sprints: { disabled: next } });
			sprintsDisabled = saved.sprints?.disabled === true;
			featureFlags.apply({ ...featureFlags.flags, sprintsDisabled });
			savedNote = sprintsDisabled
				? "Saved — sprints are disabled for every stream (their switches were reset; new streams start disabled)."
				: "Saved — sprints are enabled again (every stream's switch was reset to enabled).";
		} catch (e: any) {
			console.error("Failed to save sprints gate:", e);
			error = e?.message || "Failed to save settings";
			await loadSettings();
		} finally {
			saving = false;
		}
	}

	/** Org-wide close-all: every ACTIVE sprint closes with normal per-sprint
	 *  semantics. Nothing is ever started or activated by this. */
	async function closeAllSprints() {
		if (
			!confirm(
				"Close ALL active sprints org-wide?\n\nEvery active sprint closes now: checked-in tasks are marked done, completion points are paid, and unfinished tasks carry to the stream's next planned sprint — or to the BACKLOG while sprints are disabled. Nothing new starts. This cannot be undone.",
			)
		) {
			return;
		}
		closingAll = true;
		error = "";
		savedNote = "";
		try {
			const result = await adminSprintsApi.closeAll();
			const parts = [`closed ${result.closed} sprint${result.closed === 1 ? "" : "s"}`];
			if (result.carried > 0) parts.push(`${result.carried} task${result.carried === 1 ? "" : "s"} carried`);
			if (result.skipped > 0) parts.push(`${result.skipped} skipped (already closed)`);
			if (result.planned_remaining > 0) parts.push(`${result.planned_remaining} planned left untouched`);
			savedNote = `Done — ${parts.join(", ")}.`;
		} catch (e: any) {
			console.error("Failed to close sprints:", e);
			error = e?.message || "Failed to close sprints";
		} finally {
			closingAll = false;
		}
	}
</script>

<div class="admin-page">
	<div class="page-header">
		<div>
			<h1 class="page-title"><i class="ph ph-gear-six"></i> Settings</h1>
			<p class="page-subtitle">Org-wide policy switches (superuser only).</p>
		</div>
		{#if saving}
			<span class="save-state saving">Saving…</span>
		{:else if savedNote}
			<span class="save-state saved">{savedNote}</span>
		{/if}
	</div>

	{#if !isSuperuser}
		<div class="error-banner">
			These settings are restricted to superusers.
		</div>
	{:else if loading}
		<div class="loading-state">Loading settings…</div>
	{:else}
		{#if error}
			<div class="error-banner">{error}</div>
		{/if}

		<!-- ── workspace edition (template) ────────────────────────────── -->
		<section class="settings-section">
			<h2 class="section-title"><i class="ph ph-sparkle"></i> Edition</h2>
			<p class="hint" style="margin: 0 0 12px">
				The workspace template is a one-shot starting point: applying it
				rewrites the feature flags and the sprint gate below. You can keep
				tuning each switch individually afterwards — the template records
				which edition the workspace runs on, it doesn't lock anything.
			</p>
			<div class="template-grid">
				<button
					type="button"
					class="template-card"
					class:active={template === "vanilla"}
					disabled={saving}
					onclick={() => applyTemplate("vanilla")}
				>
					<span class="template-name"><i class="ph ph-leaf"></i> Vanilla</span>
					<span class="template-desc">Simple topics + Simple streams only. No sprints — plain chat and task tracking.</span>
					{#if template === "vanilla"}<span class="template-badge">Current</span>{/if}
				</button>
				<button
					type="button"
					class="template-card"
					class:active={template === "default"}
					disabled={saving}
					onclick={() => applyTemplate("default")}
				>
					<span class="template-name"><i class="ph ph-kanban"></i> Default</span>
					<span class="template-desc">Sprints on, sprints gate managed per org. Timesheet, points and payroll are SprintFlow Enterprise.</span>
					{#if template === "default"}<span class="template-badge">Current</span>{/if}
				</button>
				<button
					type="button"
					class="template-card"
					class:active={template === "enterprise"}
					disabled={saving}
					onclick={() => applyTemplate("enterprise")}
				>
					<span class="template-name"><i class="ph ph-buildings"></i> Enterprise</span>
					<span class="template-desc">Timesheets, points and payroll — available in the SprintFlow Enterprise edition.</span>
					{#if template === "enterprise"}<span class="template-badge">Current</span>{/if}
				</button>
			</div>
		</section>

		<!-- ── direct messages ──────────────────────────────────────────── -->
		<section class="settings-section">
			<h2 class="section-title"><i class="ph ph-chats-circle"></i> Direct messages</h2>

			<div class="setting-row">
				<div class="setting-copy">
					<span class="setting-label">Allow direct messages</span>
					<p class="hint">
						Off blocks every non-superuser from starting or continuing a direct
						message (their existing threads stay readable). Individual teams can
						switch it off for their own members from Teams.
					</p>
				</div>
				<label class="switch" class:on={allowDms}>
					<input
						type="checkbox"
						bind:checked={allowDms}
						disabled={saving}
						onchange={handleToggle}
					/>
					<span class="switch-track" aria-hidden="true"><span class="switch-knob"></span></span>
					<span class="switch-state">{allowDms ? "On" : "Off"}</span>
				</label>
			</div>
		</section>

		<!-- ── sprints (org-wide gate + close-all) ─────────────────────── -->
		<section class="settings-section">
			<h2 class="section-title"><i class="ph ph-repeat"></i> Sprints</h2>

			<div class="setting-row">
				<div class="setting-copy">
					<span class="setting-label">Disable sprints for all streams</span>
					<p class="hint">
						While ON, the sprint surface is off for EVERY stream — this
						dominates each stream's own switch, and every stream's switch is
						reset (new streams start with sprints disabled too). Running
						sprints are NOT closed by this switch; teams keep seeing their
						current sprint until it is closed. Turning it back ON→OFF resets
						every stream's switch to enabled.
					</p>
				</div>
				<label class="switch" class:on={sprintsDisabled}>
					<input
						type="checkbox"
						checked={sprintsDisabled}
						disabled={saving}
						onchange={handleSprintsGate}
					/>
					<span class="switch-track" aria-hidden="true"><span class="switch-knob"></span></span>
					<span class="switch-state">{sprintsDisabled ? "Off" : "On"}</span>
				</label>
			</div>

			<div class="setting-row">
				<div class="setting-copy">
					<span class="setting-label">Close all active sprints</span>
					<p class="hint">
						Closes every ACTIVE sprint in every stream with the normal
						close semantics: checked-in tasks are marked done, completion
						points are paid, and unfinished tasks carry to the stream's next
						planned sprint — or to the backlog while sprints are disabled.
						Nothing new starts, planned sprints stay untouched.
					</p>
				</div>
				<button type="button" class="danger-action" disabled={closingAll || saving} onclick={closeAllSprints}>
					<i class="ph ph-x-circle"></i> {closingAll ? "Closing…" : "Close all sprints"}
				</button>
			</div>
		</section>

		<!-- ── sprinty model configuration ───────────────────────────────── -->
		<section class="settings-section">
			<h2 class="section-title"><i class="ph ph-paw-print"></i> Sprinty model</h2>
			<p class="hint" style="margin: 0 0 12px">
				Sprinty runs on any OpenAI-compatible endpoint. Fields left empty fall
				back to the server environment (source: <strong>{agent?.source ?? "…"}</strong>{#if agent?.hasApiKey && agent?.apiKeyHint}&nbsp;· stored key {agent.apiKeyHint}{/if}).
			</p>

			{#if agent}
				<div class="agent-grid">
					<label class="agent-field">
						<span>Enabled</span>
						<label class="switch" class:on={agentForm.enabled}>
							<input type="checkbox" bind:checked={agentForm.enabled} disabled={agentSaving} />
							<span class="switch-track" aria-hidden="true"><span class="switch-knob"></span></span>
							<span class="switch-state">{agentForm.enabled ? "On" : "Off"}</span>
						</label>
					</label>
					<label class="agent-field">
						<span>Base URL <em>— OpenAI-compatible /v1</em></span>
						<input type="text" bind:value={agentForm.baseUrl} placeholder="https://api.openai.com/v1" disabled={agentSaving} />
					</label>
					<label class="agent-field">
						<span>API key {#if agent?.hasApiKey && agent?.apiKeyHint}<em>— stored {agent.apiKeyHint}, type to replace</em>{/if}</span>
						<div class="key-wrap">
							<input
								type={showApiKey ? "text" : "password"}
								bind:value={agentForm.apiKey}
								placeholder={agent.hasApiKey ? "•••• (unchanged)" : "sk-…"}
								disabled={agentSaving}
								autocomplete="off"
							/>
							<button type="button" class="key-toggle" onclick={() => (showApiKey = !showApiKey)} title={showApiKey ? "Hide" : "Show"}>
								<i class="ph {showApiKey ? 'ph-eye-slash' : 'ph-eye'}"></i>
							</button>
						</div>
					</label>
					<label class="agent-field">
						<span>Model</span>
						<input type="text" bind:value={agentForm.model} placeholder="gpt-4o-mini" disabled={agentSaving} />
					</label>
					<label class="agent-field">
						<span>Temperature</span>
						<input type="number" step="0.1" min="0" max="2" bind:value={agentForm.temperature} disabled={agentSaving} />
					</label>
					<label class="agent-field">
						<span>Max tool rounds</span>
						<input type="number" step="1" min="1" max="50" bind:value={agentForm.maxIterations} disabled={agentSaving} />
					</label>
				</div>

				<div class="agent-tools">
					<div class="tools-head">
						<span class="setting-label">Tools</span>
						<p class="hint">
							Allow = only these tools run (empty list = no restriction).
							Deny = always removed (deny wins over allow).
						</p>
					</div>
					<div class="tools-grid">
						{#each agentTools as tool (tool.name)}
							<div class="tool-row" class:admin-only={tool.admin_only}>
								<div class="tool-copy">
									<code>{tool.name}</code>
									{#if tool.admin_only}<span class="tool-badge">admin</span>{/if}
									<p class="hint tool-desc">{tool.description}</p>
								</div>
								<div class="tool-modes">
									<button
										type="button"
										class="mode-btn"
										class:active={toolMode[tool.name] === "allowed"}
										disabled={agentSaving}
										onclick={() => setToolMode(tool.name, "allowed")}
										title="Add to the allow-list"
									><span class="ph ph-check" aria-hidden="true"></span> Allow</button>
									<button
										type="button"
										class="mode-btn deny"
										class:active={toolMode[tool.name] === "denied"}
										disabled={agentSaving}
										onclick={() => setToolMode(tool.name, "denied")}
										title="Add to the deny-list"
									><span class="ph ph-x" aria-hidden="true"></span> Deny</button>
								</div>
							</div>
						{/each}
					</div>
				</div>

				<!-- ── skills (derived from the danger zone) ─────────────── -->
				{#if agentSkills.length > 0}
					<div class="agent-tools">
						<div class="tools-head">
							<span class="setting-label">Skills</span>
							<p class="hint">
								Instruction packs injected into Sprinty's prompt. They
								activate with their capability below — no separate toggle.
							</p>
						</div>
						<div class="skills-grid">
							{#each agentSkills as skill (skill.name)}
								<div class="skill-row" class:active={skill.active}>
									<div class="tool-copy">
										<code>{skill.name}</code>
										<span class="tool-badge" class:on={skill.active}>{skill.active ? "active" : "off"}</span>
										<p class="hint tool-desc">{skill.description}</p>
									</div>
								</div>
							{/each}
						</div>
					</div>
				{/if}

				<!-- ── danger zone ───────────────────────────────────────── -->
				<div class="danger-zone">
					<div class="tools-head">
						<span class="setting-label"><i class="ph ph-flame"></i> Danger zone</span>
						<p class="hint">
							Capabilities that let Sprinty reach outside SprintFlow. Everything
							here is OFF unless you enable it; domain lists and the method
							level are enforced server-side on every run.
						</p>
					</div>

					<div class="dz-rows">
						<div class="dz-row">
							<div class="setting-copy">
								<span class="setting-label">External web access (curl)</span>
								<p class="hint">
									The <code>web_request</code> tool: REST APIs, pages, webhooks.
									Off · Read (GET/HEAD) · Full (all methods incl. POST/DELETE).
									Env pin: SPRINTY_WEB_ACCESS.
								</p>
							</div>
							<select bind:value={dangerForm.webAccess} disabled={agentSaving} class="dz-select">
								<option value="off">Off</option>
								<option value="read">Read-only</option>
								<option value="full">Full (curl)</option>
							</select>
						</div>

						<div class="dz-row">
							<div class="setting-copy">
								<span class="setting-label">Allowed domains</span>
								<p class="hint">Comma/newline separated host suffixes. Empty = every public host (deny-list still applies).</p>
							</div>
							<textarea
								class="dz-text"
								rows="2"
								bind:value={dangerForm.webAllowedDomains}
								placeholder="api.github.com, example.com"
								disabled={agentSaving || dangerForm.webAccess === "off"}
							></textarea>
						</div>

						<div class="dz-row">
							<div class="setting-copy">
								<span class="setting-label">Denied domains</span>
								<p class="hint">Never reachable, even if allow-listed. Deny always wins.</p>
							</div>
							<textarea
								class="dz-text"
								rows="2"
								bind:value={dangerForm.webDeniedDomains}
								placeholder="internal.corp, metadata.google.internal"
								disabled={agentSaving}
							></textarea>
						</div>

						<div class="dz-row">
							<div class="setting-copy">
								<span class="setting-label">Allow private/internal addresses</span>
								<p class="hint">
									SSRF guard: internal networks (10.x, 192.168.x, localhost, link-local)
									are always blocked unless you explicitly allow them here.
								</p>
							</div>
							<label class="switch" class:on={dangerForm.webAllowPrivateAddresses}>
								<input type="checkbox" bind:checked={dangerForm.webAllowPrivateAddresses} disabled={agentSaving} />
								<span class="switch-track" aria-hidden="true"><span class="switch-knob"></span></span>
								<span class="switch-state">{dangerForm.webAllowPrivateAddresses ? "On" : "Off"}</span>
							</label>
						</div>

						<div class="dz-row">
							<div class="setting-copy">
								<span class="setting-label">Browser automation (agent-browser)</span>
								<p class="hint">
									The <code>browser_run</code> tool drives headless Chrome
									(vercel-labs/agent-browser). Requires the CLI on the host:
									<code>npm i -g agent-browser && agent-browser install</code>.
									Env pin: SPRINTY_ALLOW_BROWSER.
								</p>
							</div>
							<label class="switch" class:on={dangerForm.allowBrowser}>
								<input type="checkbox" bind:checked={dangerForm.allowBrowser} disabled={agentSaving} />
								<span class="switch-track" aria-hidden="true"><span class="switch-knob"></span></span>
								<span class="switch-state">{dangerForm.allowBrowser ? "On" : "Off"}</span>
							</label>
						</div>

						{#if dangerForm.allowBrowser}
							<div class="dz-row">
								<div class="setting-copy">
									<span class="setting-label">Browser binary</span>
									<p class="hint">CLI invoked per command (subprocess, no shell). Default: agent-browser.</p>
								</div>
								<input type="text" class="dz-input" bind:value={dangerForm.browserBin} disabled={agentSaving} />
							</div>
						{/if}

						<div class="dz-row">
							<div class="setting-copy">
								<span class="setting-label">Scheduling (send later / recurring runs)</span>
								<p class="hint">
									<code>schedule_message</code> + <code>schedule_agent_job</code> and the
									/api/schedule routes: future sends, queued tool/prompt runs with
									daily/weekly/… recurrence. Jobs run with the requester's own authority.
									Env pin: SPRINTY_ALLOW_SCHEDULING.
								</p>
							</div>
							<label class="switch" class:on={dangerForm.allowScheduling}>
								<input type="checkbox" bind:checked={dangerForm.allowScheduling} disabled={agentSaving} />
								<span class="switch-track" aria-hidden="true"><span class="switch-knob"></span></span>
								<span class="switch-state">{dangerForm.allowScheduling ? "On" : "Off"}</span>
							</label>
						</div>
					</div>
				</div>

				{#if agentError}<p class="agent-error">{agentError}</p>{/if}
				<div class="agent-actions">
					<button class="save-agent-btn" onclick={saveAgentSettings} disabled={agentSaving}>
						{agentSaving ? "Saving…" : "Save Sprinty configuration"}
					</button>
					{#if agentSavedNote}<span class="agent-note">{agentSavedNote}</span>{/if}
				</div>
			{:else}
				<p class="hint">Loading agent settings…</p>
			{/if}
		</section>

		<!-- ── enterprise edition note ─────────────────────────────────── -->
		<section class="settings-section">
			<h2 class="section-title"><i class="ph ph-rocket-launch"></i> Enterprise edition</h2>
			<div class="enterprise-note">
				<span class="ent-lock"><i class="ph ph-lock-simple" aria-hidden="true"></i></span>
				<p>
					Timesheets, points and payroll are part of the
					<strong>SprintFlow Enterprise</strong> edition.
				</p>
			</div>
		</section>
	{/if}
</div>

<style>
	.admin-page {
		width: 100%;
		max-width: none;
	}

	.page-header {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 16px;
		margin-bottom: 24px;
		flex-wrap: wrap;
	}

	.page-title {
		font-size: 19px;
		font-weight: 600;
		color: var(--text-primary);
		margin: 0 0 4px;
		display: flex;
		align-items: center;
		gap: 8px;
	}

	.page-title i {
		color: var(--accent);
	}

	.page-subtitle {
		font-size: 13px;
		color: var(--text-secondary);
		margin: 0;
	}

	.settings-section {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-left: 3px solid var(--accent);
		border-radius: 12px;
		padding: 20px;
		margin-bottom: 16px;
	}

	.section-title {
		font-size: 13px;
		font-weight: 600;
		color: var(--text-tertiary);
		text-transform: uppercase;
		letter-spacing: 0.04em;
		margin: 0 0 16px;
		display: flex;
		align-items: center;
		gap: 7px;
	}

	.section-title i {
		color: var(--accent);
		font-size: 15px;
	}

	/* each setting = copy on the left, control on the right */
	.setting-row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 20px;
		padding: 12px 0;
		border-bottom: 1px solid var(--border-subtle);
	}

	/* edition template cards */
	.template-grid {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
		gap: 12px;
		margin-bottom: 4px;
	}

	.template-card {
		position: relative;
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 14px 16px;
		text-align: left;
		border-radius: 12px;
		border: 1px solid var(--border-subtle);
		background: var(--bg-surface);
		color: var(--text-primary);
		cursor: pointer;
		transition:
			border-color 0.15s ease,
			box-shadow 0.15s ease,
			transform 0.15s ease;
	}

	.template-card:hover:not(:disabled) {
		border-color: var(--accent);
		transform: translateY(-1px);
	}

	.template-card:disabled {
		opacity: 0.55;
		cursor: default;
	}

	.template-card.active {
		border-color: var(--accent);
		box-shadow: 0 0 0 1px var(--accent);
	}

	.template-name {
		display: flex;
		align-items: center;
		gap: 7px;
		font-size: 13px;
		font-weight: 600;
	}

	.template-name i {
		color: var(--accent);
		font-size: 15px;
	}

	.template-desc {
		font-size: 11px;
		color: var(--text-tertiary);
		line-height: 1.5;
	}

	.template-badge {
		position: absolute;
		top: 10px;
		right: 12px;
		font-size: 9px;
		font-weight: 700;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--accent);
	}

	/* close-all sprints — the one destructive-looking button on the page */
	.danger-action {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding: 8px 14px;
		border-radius: 9px;
		border: 1px solid rgba(239, 68, 68, 0.45);
		background: rgba(239, 68, 68, 0.12);
		color: #ef4444;
		font-size: 12px;
		font-weight: 600;
		cursor: pointer;
		flex-shrink: 0;
		transition: background 0.15s ease;
	}

	.danger-action:hover:not(:disabled) {
		background: rgba(239, 68, 68, 0.2);
	}

	.danger-action:disabled {
		opacity: 0.55;
		cursor: default;
	}

	@media (max-width: 860px) {
		.template-grid {
			grid-template-columns: 1fr;
		}
	}

	.setting-row:last-child {
		border-bottom: none;
		padding-bottom: 0;
	}

	.setting-copy {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
	}

	.setting-label {
		font-size: 13px;
		font-weight: 500;
		color: var(--text-primary);
	}

	.hint {
		font-size: 11px;
		color: var(--text-tertiary);
		margin: 0;
		max-width: 58ch;
		line-height: 1.5;
	}

	/* toggle switch — the checked state is unmistakable */
	.switch {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		cursor: pointer;
		flex-shrink: 0;
		user-select: none;
		/* Contain the abspos hidden checkbox: with a fully static ancestor
		   chain the 1×1 checkbox's containing block is the ROOT — it escapes
		   .admin-main's clip and inflates documentElement.scrollHeight to the
		   page depth, so clicking a below-the-fold toggle makes Chrome reveal
		   it through the ROOT scroller and slides the whole shell out of view
		   ("the whole html is broken"). Anchoring it here keeps it inside the
		   admin-main scroll container. */
		position: relative;
	}

	.switch input[type="checkbox"] {
		position: absolute;
		width: 1px;
		height: 1px;
		opacity: 0;
		pointer-events: none;
	}

	.switch-track {
		display: inline-flex;
		align-items: center;
		width: 38px;
		height: 21px;
		border-radius: 999px;
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		padding: 2px;
		box-sizing: border-box;
		transition: background 0.15s, border-color 0.15s;
	}

	.switch-knob {
		display: inline-block;
		width: 15px;
		height: 15px;
		border-radius: 999px;
		background: var(--text-tertiary);
		transition: transform 0.15s, background 0.15s;
	}

	.switch.on .switch-track {
		background: color-mix(in srgb, var(--accent) 30%, transparent);
		border-color: var(--accent);
	}

	.switch.on .switch-knob {
		transform: translateX(17px);
		background: var(--accent);
	}

	.switch-state {
		font-size: 11px;
		font-weight: 600;
		color: var(--text-tertiary);
		min-width: 22px;
	}

	.switch.on .switch-state {
		color: var(--accent);
	}

	.switch input[type="checkbox"]:disabled + .switch-track {
		opacity: 0.6;
	}

	.switch input[type="checkbox"]:disabled ~ .switch-state {
		opacity: 0.6;
	}

	.switch:has(input[type="checkbox"]:disabled) {
		cursor: not-allowed;
	}

	.save-state {
		font-size: 11px;
	}

	.save-state.saved {
		color: var(--status-completed, #4ade80);
	}

	.save-state.saving {
		color: var(--text-tertiary);
	}

	/* Community edition: the static enterprise note. */
	.enterprise-note {
		display: flex;
		align-items: center;
		gap: 12px;
		border: 1px dashed var(--border-subtle);
		border-radius: 8px;
		padding: 14px 16px;
	}

	.enterprise-note .ent-lock {
		font-size: 16px;
		color: var(--text-tertiary);
		flex-shrink: 0;
	}

	.enterprise-note p {
		margin: 0;
		font-size: 12px;
		color: var(--text-tertiary);
		line-height: 1.5;
	}

	.loading-state {
		text-align: center;
		padding: 40px;
		color: var(--text-tertiary);
		font-style: italic;
	}
	/* Sprinty model configuration (2026-10) */
	.agent-grid {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 12px 18px;
		margin-bottom: 14px;
	}
	.agent-field {
		display: flex;
		flex-direction: column;
		gap: 4px;
		font-size: 11px;
		color: var(--text-secondary);
	}
	.agent-field > span {
		font-weight: var(--font-semibold, 600);
		color: var(--text-primary);
	}
	.agent-field em {
		color: var(--text-tertiary);
		font-style: normal;
		font-weight: var(--font-medium, 500);
	}
	.agent-field input[type="text"],
	.agent-field input[type="password"],
	.agent-field input[type="number"] {
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-primary);
		font-size: 12px;
		padding: 7px 9px;
		outline: none;
		width: 100%;
	}
	.agent-field input:focus {
		border-color: var(--accent);
	}
	.key-wrap {
		display: flex;
		align-items: center;
		gap: 6px;
	}
	.key-wrap input {
		flex: 1;
	}
	.key-toggle {
		background: var(--bg-highlight);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-secondary);
		padding: 6px 8px;
		cursor: pointer;
	}
	.agent-tools {
		border-top: 1px solid var(--border-subtle);
		padding-top: 12px;
	}
	.tools-head {
		margin-bottom: 8px;
	}
	.tools-grid {
		display: flex;
		flex-direction: column;
		max-height: 320px;
		overflow-y: auto;
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
	}
	.tool-row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		padding: 8px 12px;
		border-bottom: 1px solid var(--border-subtle);
	}
	.tool-row:last-child {
		border-bottom: none;
	}
	.tool-row.admin-only {
		background: color-mix(in srgb, var(--accent) 4%, transparent);
	}
	.tool-copy {
		min-width: 0;
		flex: 1;
	}
	.tool-copy code {
		color: var(--accent);
		font-size: 11px;
	}
	.tool-badge {
		margin-left: 6px;
		font-size: 8px;
		font-weight: var(--font-bold, 700);
		text-transform: uppercase;
		letter-spacing: 0.06em;
		background: var(--accent-dim, var(--bg-highlight));
		color: var(--accent);
		border-radius: 4px;
		padding: 1px 5px;
	}
	.tool-desc {
		margin: 1px 0 0;
		font-size: 10px;
		display: -webkit-box;
		-webkit-line-clamp: 1;
		line-clamp: 1;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
	.tool-modes {
		display: inline-flex;
		gap: 4px;
		flex-shrink: 0;
	}
	.mode-btn {
		background: var(--bg-highlight);
		border: 1px solid var(--border-default);
		border-radius: 4px;
		color: var(--text-tertiary);
		font-size: 10px;
		padding: 3px 9px;
		cursor: pointer;
		white-space: nowrap;
	}
	.mode-btn:hover:not(:disabled) {
		color: var(--text-primary);
		border-color: var(--accent);
	}
	.mode-btn.active {
		background: var(--accent);
		border-color: var(--accent);
		color: #fff;
	}
	.mode-btn.deny.active {
		background: var(--status-blocked, #f43f5e);
		border-color: var(--status-blocked, #f43f5e);
	}
	.agent-error {
		color: var(--status-blocked, #f43f5e);
		font-size: 11px;
		margin: 10px 0 0;
	}
	.agent-actions {
		display: flex;
		align-items: center;
		gap: 10px;
		margin-top: 12px;
	}
	.save-agent-btn {
		background: var(--accent);
		border: 1px solid var(--accent);
		color: #fff;
		font-size: 12px;
		font-weight: var(--font-semibold, 600);
		border-radius: 6px;
		padding: 7px 16px;
		cursor: pointer;
	}
	.save-agent-btn:hover:not(:disabled) {
		background: var(--accent-hover, var(--accent));
	}
	.save-agent-btn:disabled {
		opacity: 0.6;
		cursor: not-allowed;
	}
	.agent-note {
		color: var(--status-completed, #34d399);
		font-size: 11px;
	}

	/* ── skills grid + danger zone ── */
	.skills-grid {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.skill-row {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 10px;
		padding: 8px 10px;
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		opacity: 0.62;
	}
	.skill-row.active {
		opacity: 1;
		border-left: 2px solid var(--accent);
	}
	.tool-badge.on {
		color: var(--status-completed, #34d399);
		border-color: var(--status-completed, #34d399);
	}

	.danger-zone {
		margin-top: 14px;
		padding: 12px;
		border: 1px solid color-mix(in srgb, var(--status-blocked, #f87171) 35%, var(--border-subtle));
		border-radius: 10px;
		background: color-mix(in srgb, var(--status-blocked, #f87171) 4%, transparent);
	}
	.danger-zone .setting-label .ph {
		color: var(--status-blocked, #f87171);
		margin-right: 4px;
	}
	.dz-rows {
		display: flex;
		flex-direction: column;
		gap: 12px;
		margin-top: 10px;
	}
	.dz-row {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 16px;
		padding-bottom: 12px;
		border-bottom: 1px dashed var(--border-subtle);
	}
	.dz-row:last-child {
		padding-bottom: 0;
		border-bottom: none;
	}
	.dz-row .setting-copy {
		max-width: 640px;
	}
	.dz-select,
	.dz-input {
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-primary);
		font-size: 12px;
		padding: 6px 10px;
		min-width: 170px;
	}
	.dz-text {
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-primary);
		font-size: 12px;
		font-family: var(--font-mono, monospace);
		padding: 6px 10px;
		width: 260px;
		resize: vertical;
	}
	.dz-text:focus,
	.dz-input:focus,
	.dz-select:focus {
		outline: none;
		border-color: var(--accent);
	}
</style>