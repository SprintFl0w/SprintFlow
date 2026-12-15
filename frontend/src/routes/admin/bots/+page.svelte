<!--
	AI Bots (2026-10) — manage the org's custom GenAI bots.

	Each bot is an OpenAI-compatible agent (base URL + API key + model)
	with its own system prompt and tool allow/deny lists. Creating one
	mints its chat identity, so it becomes @mentionable and DM-able like
	Sprinty. API keys are write-only (masked last-4 hint on read).
-->
<script lang="ts">
	import { adminAgentApi, type AgentToolInfo } from "$lib/services/api";
	import { getSessionUser } from "$lib/services/session";

	interface CustomBot {
		id: string;
		name: string;
		slug: string;
		description: string | null;
		base_url: string;
		model: string;
		system_prompt: string;
		temperature: number;
		max_iterations: number;
		allowed_tools: string[];
		denied_tools: string[];
		enabled: boolean;
		user_id: string;
		has_api_key: boolean;
		api_key_hint: string | null;
		created_at: string | null;
	}

	const isSuperuser = Boolean(getSessionUser()?.isSuperuser ?? (getSessionUser() as any)?.is_superuser);

	let bots = $state<CustomBot[]>([]);
	let tools = $state<AgentToolInfo[]>([]);
	let loading = $state(true);
	let saving = $state(false);
	let error = $state("");
	let note = $state("");

	// editor state (null = list view)
	let editing = $state<CustomBot | null>(null);
	let creating = $state(false);
	let form = $state(emptyForm());
	let showKey = $state(false);
	/** Tool governance mode per tool: "" default | "allowed" | "denied". */
	let toolMode = $state<Record<string, string>>({});

	function emptyForm() {
		return {
			name: "",
			slug: "",
			baseUrl: "",
			apiKey: "",
			model: "",
			systemPrompt: "",
			temperature: 0.3,
			maxIterations: 12,
			enabled: true,
		};
	}

	async function load() {
		loading = true;
		error = "";
		try {
			const [list, catalog] = await Promise.all([
				fetchBots(),
				adminAgentApi.toolCatalog(),
			]);
			bots = list;
			tools = catalog;
		} catch (e) {
			error = e instanceof Error ? e.message : "Failed to load bots";
		} finally {
			loading = false;
		}
	}

	/** The management endpoint is dict-shaped snake_case (bots endpoints keep
	 *  the house bot convention); read through fetchWithAuth manually. */
	async function fetchBots(): Promise<CustomBot[]> {
		const { fetchWithAuth, API_BASE } = await import("$lib/services/api/_client");
		const res = await fetchWithAuth(`${API_BASE}/bots/custom`);
		if (!res.ok) throw new Error("Failed to load custom bots (admin only)");
		return res.json();
	}

	async function saveBot() {
		saving = true;
		error = "";
		note = "";
		try {
			const { fetchWithAuth, API_BASE } = await import("$lib/services/api/_client");
			const payload: Record<string, unknown> = {
				name: form.name.trim(),
				base_url: form.baseUrl.trim(),
				model: form.model.trim(),
				system_prompt: form.systemPrompt,
				temperature: Number(form.temperature) || 0.3,
				max_iterations: Number(form.maxIterations) || 12,
				enabled: form.enabled,
				allowed_tools: Object.entries(toolMode).filter(([, m]) => m === "allowed").map(([n]) => n),
				denied_tools: Object.entries(toolMode).filter(([, m]) => m === "denied").map(([n]) => n),
			};
			if (form.slug.trim()) payload.slug = form.slug.trim();
			if (form.apiKey.trim()) payload.api_key = form.apiKey.trim();
			const res = await fetchWithAuth(
				creating ? `${API_BASE}/bots/custom` : `${API_BASE}/bots/custom/${editing?.id}`,
				{
					method: creating ? "POST" : "PATCH",
					body: JSON.stringify(payload),
				},
			);
			if (!res.ok) {
				const body = await res.json().catch(() => ({}) as Record<string, string>);
				throw new Error(body.detail || body.title || "Failed to save the bot");
			}
			note = creating ? "Bot created — it is now @mentionable." : "Saved.";
			closeEditor();
			await load();
		} catch (e) {
			error = e instanceof Error ? e.message : "Failed to save the bot";
		} finally {
			saving = false;
		}
	}

	async function toggleBot(bot: CustomBot) {
		saving = true;
		try {
			const { fetchWithAuth, API_BASE } = await import("$lib/services/api/_client");
			const res = await fetchWithAuth(`${API_BASE}/bots/custom/${bot.id}`, {
				method: "PATCH",
				body: JSON.stringify({ enabled: !bot.enabled }),
			});
			if (!res.ok) throw new Error("Failed to update the bot");
			await load();
		} catch (e) {
			error = e instanceof Error ? e.message : "Failed to update the bot";
		} finally {
			saving = false;
		}
	}

	let deleteArm = $state<string | null>(null);
	async function deleteBot(bot: CustomBot) {
		if (deleteArm !== bot.id) {
			deleteArm = bot.id;
			setTimeout(() => (deleteArm = deleteArm === bot.id ? null : deleteArm), 3000);
			return;
		}
		saving = true;
		deleteArm = null;
		try {
			const { fetchWithAuth, API_BASE } = await import("$lib/services/api/_client");
			const res = await fetchWithAuth(`${API_BASE}/bots/custom/${bot.id}`, { method: "DELETE" });
			if (!res.ok && res.status !== 204) throw new Error("Failed to delete the bot");
			note = `${bot.name} removed (its past messages stay).`;
			await load();
		} catch (e) {
			error = e instanceof Error ? e.message : "Failed to delete the bot";
		} finally {
			saving = false;
		}
	}

	function openCreate() {
		creating = true;
		editing = null;
		form = emptyForm();
		toolMode = {};
		showKey = false;
	}

	function openEdit(bot: CustomBot) {
		creating = false;
		editing = bot;
		form = {
			name: bot.name,
			slug: bot.slug,
			baseUrl: bot.base_url,
			apiKey: "",
			model: bot.model,
			systemPrompt: bot.system_prompt,
			temperature: bot.temperature,
			maxIterations: bot.max_iterations,
			enabled: bot.enabled,
		};
		const mode: Record<string, string> = {};
		for (const t of bot.allowed_tools) mode[t] = "allowed";
		for (const t of bot.denied_tools) mode[t] = "denied";
		toolMode = mode;
		showKey = false;
	}

	function closeEditor() {
		creating = false;
		editing = null;
	}

	function setToolMode(name: string, mode: string) {
		toolMode = { ...toolMode, [name]: mode === (toolMode[name] ?? "") ? "" : mode };
	}

	load();
</script>

<div class="bots-page">
	<header class="page-head">
		<div>
			<h1><i class="ph ph-robot"></i> AI Bots</h1>
			<p class="sub">
				Custom GenAI bots on any OpenAI-compatible endpoint. A bot has its own
				prompt, model and tool permissions — mention it with
				<code>@{bots[0]?.slug ?? "its-name"}</code> or DM it once created.
			</p>
		</div>
		<button class="create-btn" onclick={openCreate}>+ New bot</button>
	</header>

	{#if error}<p class="banner error">{error}</p>{/if}
	{#if note}<p class="banner note">{note}</p>{/if}

	{#if loading}
		<p class="sub">Loading bots…</p>
	{:else}
		<div class="bot-list">
			{#each bots as bot (bot.id)}
				<article class="bot-card" class:disabled={!bot.enabled}>
					<div class="bot-main">
						<div class="bot-title">
							<strong>{bot.name}</strong>
							<code class="slug">@{bot.slug}</code>
							<span class="pill" class:on={bot.enabled}>{bot.enabled ? "enabled" : "disabled"}</span>
						</div>
						<p class="bot-meta">
							<code>{bot.model}</code> · {bot.base_url}
							{#if bot.has_api_key && bot.api_key_hint} · key {bot.api_key_hint}{/if}
						</p>
						{#if bot.system_prompt}
							<p class="bot-prompt">{bot.system_prompt.slice(0, 160)}{bot.system_prompt.length > 160 ? "…" : ""}</p>
						{/if}
						<p class="bot-tools">
							{#if bot.allowed_tools.length > 0}
								allow: {bot.allowed_tools.join(", ")}
							{:else}
								allow: (all tools)
							{/if}
							{#if bot.denied_tools.length > 0}
								· deny: {bot.denied_tools.join(", ")}
							{/if}
						</p>
					</div>
					<div class="bot-actions">
						<button onclick={() => openEdit(bot)}>Edit</button>
						<button onclick={() => toggleBot(bot)} disabled={saving}>
							{bot.enabled ? "Disable" : "Enable"}
						</button>
						<button class="danger" onclick={() => deleteBot(bot)} disabled={saving}>
							{deleteArm === bot.id ? "Confirm delete?" : "Delete"}
						</button>
					</div>
				</article>
			{:else}
				<p class="sub">No custom bots yet — create one to give your team its own AI agent.</p>
			{/each}
		</div>
	{/if}

	{#if creating || editing}
		<div class="editor-card">
			<h2>{creating ? "New bot" : `Edit ${editing?.name}`}</h2>

			<div class="form-grid">
				<label>
					<span>Name</span>
					<input type="text" bind:value={form.name} placeholder="Deploy Helper" disabled={saving} />
				</label>
				<label>
					<span>Handle <em>— @mention slug (blank = from name)</em></span>
					<input type="text" bind:value={form.slug} placeholder="deploy-helper" disabled={saving || !creating} />
				</label>
				<label>
					<span>Base URL <em>— OpenAI-compatible /v1</em></span>
					<input type="text" bind:value={form.baseUrl} placeholder="https://api.openai.com/v1" disabled={saving} />
				</label>
				<label>
					<span>API key {#if editing?.has_api_key && editing.api_key_hint}<em>— stored {editing.api_key_hint}, type to replace</em>{/if}</span>
					<div class="key-wrap">
						<input
							type={showKey ? "text" : "password"}
							bind:value={form.apiKey}
							placeholder={editing?.has_api_key ? "•••• (unchanged)" : "sk-…"}
							disabled={saving}
							autocomplete="off"
						/>
						<button type="button" class="key-toggle" aria-label={showKey ? "Hide API key" : "Show API key"} onclick={() => (showKey = !showKey)}>
							<i class="ph {showKey ? 'ph-eye-slash' : 'ph-eye'}"></i>
						</button>
					</div>
				</label>
				<label>
					<span>Model</span>
					<input type="text" bind:value={form.model} placeholder="gpt-4o-mini" disabled={saving} />
				</label>
				<label>
					<span>Temperature</span>
					<input type="number" step="0.1" min="0" max="2" bind:value={form.temperature} disabled={saving} />
				</label>
				<label>
					<span>Max tool rounds</span>
					<input type="number" step="1" min="1" max="50" bind:value={form.maxIterations} disabled={saving} />
				</label>
				<label class="enabled-row">
					<span>Enabled</span>
					<label class="switch" class:on={form.enabled}>
						<input type="checkbox" bind:checked={form.enabled} disabled={saving} />
						<span class="switch-track" aria-hidden="true"><span class="switch-knob"></span></span>
						<span class="switch-state">{form.enabled ? "On" : "Off"}</span>
					</label>
				</label>
			</div>

			<label class="prompt-label">
				<span>System prompt <em>— the bot's own instructions (platform rules stay on top)</em></span>
				<textarea
					bind:value={form.systemPrompt}
					rows="5"
					placeholder="You are the release manager's assistant. Be terse, link the tasks you touch…"
					disabled={saving}
				></textarea>
			</label>

			<div class="tools-block">
				<div class="tools-head">
					<span class="label">Tools</span>
					<p class="sub">
						Allow = only these tools run (empty list = no restriction).
						Deny = always removed (deny wins over allow).
					</p>
				</div>
				<div class="tools-grid">
					{#each tools as tool (tool.name)}
						<div class="tool-row" class:admin-only={tool.admin_only}>
							<div class="tool-copy">
								<code>{tool.name}</code>
								{#if tool.admin_only}<span class="tool-badge">admin</span>{/if}
								<p class="tool-desc">{tool.description}</p>
							</div>
							<div class="tool-modes">
								<button
									type="button"
									class="mode-btn"
									class:active={toolMode[tool.name] === "allowed"}
									disabled={saving}
									onclick={() => setToolMode(tool.name, "allowed")}
								><span class="ph ph-check" aria-hidden="true"></span> Allow</button>
								<button
									type="button"
									class="mode-btn deny"
									class:active={toolMode[tool.name] === "denied"}
									disabled={saving}
									onclick={() => setToolMode(tool.name, "denied")}
								><span class="ph ph-x" aria-hidden="true"></span> Deny</button>
							</div>
						</div>
					{/each}
				</div>
			</div>

			<div class="editor-actions">
				<button class="primary" onclick={saveBot} disabled={saving || !form.name.trim() || !form.baseUrl.trim() || !form.model.trim() || (creating && !form.apiKey.trim())}>
					{saving ? "Saving…" : creating ? "Create bot" : "Save changes"}
				</button>
				<button onclick={closeEditor} disabled={saving}>Cancel</button>
			</div>
		</div>
	{/if}
</div>

<style>
	.bots-page {
		padding: 24px 28px;
		max-width: 960px;
		margin: 0 auto;
	}
	.page-head {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 16px;
		margin-bottom: 18px;
	}
	h1 {
		font-size: 18px;
		margin: 0 0 4px;
		color: var(--text-primary);
	}
	.sub {
		color: var(--text-tertiary);
		font-size: 12px;
		margin: 0;
	}
	.create-btn {
		background: var(--accent);
		border: 1px solid var(--accent);
		color: #fff;
		border-radius: 6px;
		padding: 8px 14px;
		font-size: 12px;
		font-weight: var(--font-semibold, 600);
		cursor: pointer;
		flex-shrink: 0;
	}
	.banner {
		font-size: 12px;
		border-radius: 6px;
		padding: 8px 12px;
	}
	.banner.error {
		background: color-mix(in srgb, var(--status-blocked, #f43f5e) 12%, transparent);
		color: var(--status-blocked, #f43f5e);
	}
	.banner.note {
		background: color-mix(in srgb, var(--status-completed, #34d399) 12%, transparent);
		color: var(--status-completed, #34d399);
	}
	.bot-list {
		display: flex;
		flex-direction: column;
		gap: 10px;
		margin-bottom: 18px;
	}
	.bot-card {
		display: flex;
		justify-content: space-between;
		gap: 16px;
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		padding: 14px 16px;
	}
	.bot-card.disabled {
		opacity: 0.6;
	}
	.bot-title {
		display: flex;
		align-items: center;
		gap: 8px;
		margin-bottom: 4px;
	}
	.slug {
		color: var(--accent);
		font-size: 11px;
	}
	.pill {
		font-size: 9px;
		text-transform: uppercase;
		letter-spacing: 0.05em;
		border-radius: 4px;
		padding: 1px 6px;
		background: var(--bg-highlight);
		color: var(--text-tertiary);
	}
	.pill.on {
		background: color-mix(in srgb, var(--status-completed, #34d399) 18%, transparent);
		color: var(--status-completed, #34d399);
	}
	.bot-meta {
		margin: 0 0 4px;
		font-size: 11px;
		color: var(--text-secondary);
	}
	.bot-prompt {
		margin: 0 0 4px;
		font-size: 11px;
		color: var(--text-tertiary);
		font-style: italic;
	}
	.bot-tools {
		margin: 0;
		font-size: 10px;
		color: var(--text-tertiary);
	}
	.bot-actions {
		display: flex;
		flex-direction: column;
		gap: 6px;
		flex-shrink: 0;
	}
	.bot-actions button {
		background: var(--bg-highlight);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-secondary);
		font-size: 11px;
		padding: 5px 12px;
		cursor: pointer;
		white-space: nowrap;
	}
	.bot-actions button:hover:not(:disabled) {
		border-color: var(--accent);
		color: var(--text-primary);
	}
	.bot-actions button.danger:hover:not(:disabled) {
		border-color: var(--status-blocked, #f43f5e);
		color: var(--status-blocked, #f43f5e);
	}
	.editor-card {
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		border-radius: 10px;
		padding: 18px;
	}
	.editor-card h2 {
		font-size: 14px;
		margin: 0 0 14px;
	}
	.form-grid {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 12px 18px;
		margin-bottom: 12px;
	}
	.form-grid label,
	.prompt-label {
		display: flex;
		flex-direction: column;
		gap: 4px;
		font-size: 11px;
		color: var(--text-primary);
	}
	.form-grid label > span,
	.prompt-label > span {
		font-weight: var(--font-semibold, 600);
	}
	.form-grid em,
	.prompt-label em {
		color: var(--text-tertiary);
		font-style: normal;
		font-weight: var(--font-medium, 500);
	}
	.form-grid input,
	.prompt-label textarea {
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-primary);
		font-size: 12px;
		padding: 7px 9px;
		outline: none;
		width: 100%;
		font-family: inherit;
	}
	.form-grid input:focus,
	.prompt-label textarea:focus {
		border-color: var(--accent);
	}
	.prompt-label textarea {
		resize: vertical;
		min-height: 90px;
	}
	.key-wrap {
		display: flex;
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
	.enabled-row {
		flex-direction: row !important;
		align-items: center;
		gap: 12px !important;
	}
	.tools-block {
		border-top: 1px solid var(--border-subtle);
		padding-top: 12px;
		margin: 12px 0;
	}
	.tools-head .label {
		font-weight: var(--font-semibold, 600);
		font-size: 12px;
	}
	.tools-grid {
		display: flex;
		flex-direction: column;
		max-height: 300px;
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
		color: var(--text-tertiary);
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
	.mode-btn.active {
		background: var(--accent);
		border-color: var(--accent);
		color: #fff;
	}
	.mode-btn.deny.active {
		background: var(--status-blocked, #f43f5e);
		border-color: var(--status-blocked, #f43f5e);
	}
	.editor-actions {
		display: flex;
		gap: 10px;
	}
	.editor-actions button {
		border-radius: 6px;
		font-size: 12px;
		padding: 8px 16px;
		cursor: pointer;
		background: var(--bg-highlight);
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
	}
	.editor-actions button.primary {
		background: var(--accent);
		border-color: var(--accent);
		color: #fff;
		font-weight: var(--font-semibold, 600);
	}
	.editor-actions button:disabled {
		opacity: 0.6;
		cursor: not-allowed;
	}

	@media (max-width: 1024px) {
		.bots-page { padding: 0; }
		.page-head, .bot-card { flex-wrap: wrap; }
		.page-head > div, .bot-main { flex: 1 1 100%; min-width: 0; }
		.bot-main { overflow-wrap: anywhere; }
		.bot-title { flex-wrap: wrap; }
		.bot-actions { flex-direction: row; flex-wrap: wrap; }
		.form-grid { grid-template-columns: minmax(0, 1fr); }
		.editor-card { padding: 14px; }
		.key-wrap input { min-width: 0; }
		.tool-row { flex-wrap: wrap; }
		.tool-copy { flex: 1 1 100%; overflow-wrap: anywhere; }
		.tool-desc { display: block; -webkit-line-clamp: unset; line-clamp: unset; overflow: visible; }
		.tool-modes, .editor-actions { flex-wrap: wrap; }
	}
</style>
