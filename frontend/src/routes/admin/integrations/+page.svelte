<script lang="ts">
import { browser } from "$app/environment";
import { getApiUrl } from "$lib/api/config";
import type { User } from "$lib/types";
import Dialog from "$lib/components/Dialog.svelte";
import { confirmDialog } from "$lib/services/dialogs.svelte";
import Select from "$lib/components/Select.svelte";

interface Props {
	user: User;
	token: string;
}

let { user, token }: Props = $props();

// Fallback: get token from localStorage if not passed as prop
if (browser && !token) {
	token = localStorage.getItem("token") || "";
}

interface WebhookBot {
	id: string;
	name: string;
	slug: string;
	service: string;
	description: string | null;
	user_id: string;
	owner_id: string;
	default_stream_id: string | null;
	default_topic_subject: string | null;
	is_active: boolean;
	has_secret: boolean;
	webhook_path: string;
	created_at: string | null;
	api_key?: string;
}

interface StreamOption {
	id: string;
	name: string;
	slug: string;
}

let bots = $state<WebhookBot[]>([]);
let services = $state<string[]>([]);
let streams = $state<StreamOption[]>([]);
let loading = $state(true);
let error = $state("");
let notice = $state("");

// create form
let showCreate = $state(false);
let saving = $state(false);
let form = $state({
	name: "",
	service: "gitea",
	defaultStreamId: "",
	defaultTopic: "",
	secret: "",
	description: "",
});

// newly created bot → show key once with copyable URL
let freshBot = $state<WebhookBot | null>(null);
let busyBotId = $state<string | null>(null);
let copiedField = $state("");

$effect(() => {
	if (browser && token) {
		void loadBots();
		void loadStreams();
	}
});

async function headers(): Promise<Record<string, string>> {
	return {
		Authorization: `Bearer ${token}`,
		"Content-Type": "application/json",
	};
}

async function loadBots() {
	loading = true;
	error = "";
	try {
		const res = await fetch(getApiUrl("/webhook-bots"), { headers: await headers() });
		if (!res.ok) throw new Error(`Failed to load bots (${res.status})`);
		const data = await res.json();
		bots = data.bots ?? [];
		services = data.services ?? ["github", "gitea", "forgejo", "gitlab", "generic"];
	} catch (e: any) {
		error = e.message || "Failed to load webhook bots";
	} finally {
		loading = false;
	}
}

async function loadStreams() {
	try {
		const res = await fetch(getApiUrl("/streams?pageSize=200"), {
			headers: { Authorization: `Bearer ${token}` },
		});
		if (!res.ok) return;
		const data = await res.json();
		const items = data.items ?? data ?? [];
		streams = items.map((s: any) => ({ id: s.id, name: s.name, slug: s.slug }));
	} catch {
		// non-fatal — stream picker just stays empty
	}
}

function webhookUrl(bot: { service: string; api_key?: string }): string {
	if (!browser) return "";
	const base = getApiUrl(`/external/${bot.service}`);
	const absolute = base.startsWith("http") ? base : `${window.location.origin}${base}`;
	return bot.api_key ? `${absolute}?api_key=${bot.api_key}` : absolute;
}

function botBaseUrl(bot: WebhookBot): string {
	if (!browser) return "";
	const base = getApiUrl(`/external/${bot.service}`);
	return base.startsWith("http") ? base : `${window.location.origin}${base}`;
}

async function copyText(text: string, field: string) {
	try {
		await navigator.clipboard.writeText(text);
		copiedField = field;
		setTimeout(() => (copiedField = ""), 1500);
	} catch {
		// clipboard unavailable (http) — user can select manually
	}
}

async function createBot() {
	if (!form.name.trim()) {
		error = "Bot name is required";
		return;
	}
	saving = true;
	error = "";
	notice = "";
	try {
		const res = await fetch(getApiUrl("/webhook-bots"), {
			method: "POST",
			headers: await headers(),
			body: JSON.stringify({
				name: form.name.trim(),
				service: form.service,
				description: form.description.trim() || null,
				default_stream_id: form.defaultStreamId || null,
				default_topic_subject: form.defaultTopic.trim() || null,
				secret: form.secret.trim() || null,
			}),
		});
		const data = await res.json();
		if (!res.ok) throw new Error(data.detail || data.msg || `Failed to create bot (${res.status})`);
		freshBot = data;
		showCreate = false;
		form = { name: "", service: form.service, defaultStreamId: "", defaultTopic: "", secret: "", description: "" };
		await loadBots();
	} catch (e: any) {
		error = e.message || "Failed to create webhook bot";
	} finally {
		saving = false;
	}
}

async function rotateKey(bot: WebhookBot) {
	busyBotId = bot.id;
	error = "";
	notice = "";
	try {
		const res = await fetch(getApiUrl(`/webhook-bots/${bot.id}/rotate-key`), {
			method: "POST",
			headers: await headers(),
		});
		const data = await res.json();
		if (!res.ok) throw new Error(data.detail || "Failed to rotate key");
		freshBot = data;
		await loadBots();
	} catch (e: any) {
		error = e.message;
	} finally {
		busyBotId = null;
	}
}

async function toggleActive(bot: WebhookBot) {
	busyBotId = bot.id;
	error = "";
	try {
		const action = bot.is_active ? "deactivate" : "activate";
		const res = await fetch(getApiUrl(`/webhook-bots/${bot.id}/${action}`), {
			method: "POST",
			headers: await headers(),
		});
		if (!res.ok) throw new Error(`Failed to ${action} bot`);
		await loadBots();
	} catch (e: any) {
		error = e.message;
	} finally {
		busyBotId = null;
	}
}

async function deleteBot(bot: WebhookBot): Promise<void> {
	const ok = await confirmDialog({
		title: `Delete "${bot.name}"?`,
		message: "The bot's chat identity and all webhook history stop working immediately. This cannot be undone.",
		confirmText: "Delete bot",
		danger: true,
	});
	if (!ok) return;
	busyBotId = bot.id;
	error = "";
	try {
		const res = await fetch(getApiUrl(`/webhook-bots/${bot.id}`), {
			method: "DELETE",
			headers: await headers(),
		});
		if (!res.ok) throw new Error("Failed to delete bot");
		await loadBots();
	} catch (e: any) {
		error = e.message;
	} finally {
		busyBotId = null;
	}
}

function streamName(id: string | null): string {
	if (!id) return "—";
	return streams.find((s) => s.id === id)?.name ?? "unknown stream";
}

const SERVICE_LABELS: Record<string, string> = {
	github: "GitHub",
	gitea: "Gitea",
	forgejo: "Forgejo",
	gogs: "Gogs",
	gitlab: "GitLab",
	generic: "Generic",
};

/** Phosphor icon per service (2026-11-21: emojis replaced with ph icons). */
const SERVICE_ICONS: Record<string, string> = {
	github: "ph ph-github-logo",
	gitea: "ph ph-git-branch",
	forgejo: "ph ph-git-pull-request",
	gogs: "ph ph-git-commit",
	gitlab: "ph ph-gitlab-logo",
	generic: "ph ph-gear-six",
};

function serviceLabel(service: string): string {
	return SERVICE_LABELS[service] ?? service;
}

function serviceIcon(service: string): string {
	return SERVICE_ICONS[service] ?? "ph ph-gear-six";
}
</script>

<div class="integrations-page">
	<header class="page-header">
		<div>
			<h1>Integrations</h1>
			<p class="page-sub">
				Register webhook bots (GitHub, Gitea, Forgejo, GitLab, …) that post messages into your streams.
				Webhooks follow the <strong>Zulip incoming-webhook format</strong> — existing Zulip integrations work
				by swapping the hostname (path alias <code>/v1/external/&#123;service&#125;</code>).
			</p>
		</div>
		<button class="btn-primary" onclick={() => (showCreate = true)}>+ Register Bot</button>
	</header>

	{#if error}
		<div class="banner banner-error">{error}</div>
	{/if}
	{#if notice}
		<div class="banner banner-ok">{notice}</div>
	{/if}

	{#if freshBot}
		<div class="banner banner-key">
			<div class="key-title"><span class="ph ph-key" aria-hidden="true"></span> API key for <strong>{freshBot.name}</strong> — copy it now</div>
			<div class="key-row">
				<code class="key-value">{freshBot.api_key}</code>
				<button class="btn-ghost" onclick={() => copyText(freshBot!.api_key ?? "", "key")}>
					{copiedField === "key" ? "Copied" : "Copy key"}
				</button>
			</div>
			<div class="key-title">Webhook URL (Zulip format)</div>
			<div class="key-row">
				<code class="key-value url">{webhookUrl(freshBot)}</code>
				<button class="btn-ghost" onclick={() => copyText(webhookUrl(freshBot!), "url")}>
					{copiedField === "url" ? "Copied" : "Copy URL"}
				</button>
			</div>
			<button class="btn-ghost dismiss" onclick={() => (freshBot = null)}>Dismiss</button>
		</div>
	{/if}

	{#if loading}
		<div class="loading">Loading integrations…</div>
	{:else}
		<div class="bot-grid">
			{#each bots as bot (bot.id)}
				<div class="bot-card" class:inactive={!bot.is_active}>
					<div class="bot-head">
						<span class="bot-icon"><span class="{serviceIcon(bot.service)}" aria-hidden="true"></span></span>
						<div class="bot-title">
							<div class="bot-name">{bot.name}</div>
							<div class="bot-slug">@{bot.slug} · {bot.service}</div>
						</div>
						<span class="badge" class:ok={bot.is_active}>{bot.is_active ? "active" : "inactive"}</span>
					</div>
					{#if bot.description}
						<p class="bot-desc">{bot.description}</p>
					{/if}
					<dl class="bot-meta">
						<div><dt>Posts into</dt><dd>{streamName(bot.default_stream_id)}</dd></div>
						<div><dt>Default topic</dt><dd>{bot.default_topic_subject ?? "(per-event / lobby)"}</dd></div>
						<div><dt>Endpoint</dt><dd><code>{bot.webhook_path}</code></dd></div>
						<div><dt>Signing</dt><dd>{#if bot.has_secret}<span class="ph ph-lock-simple" aria-hidden="true"></span> HMAC secret set{:else}no secret{/if}</dd></div>
					</dl>
					<div class="key-row subtle">
						<code class="key-value url small">{botBaseUrl(bot)}</code>
						<button class="btn-ghost" onclick={() => copyText(botBaseUrl(bot), `url-${bot.id}`)}>
							{copiedField === `url-${bot.id}` ? "Copied" : "Copy"}
						</button>
					</div>
					<div class="bot-actions">
						<button class="btn-ghost" disabled={busyBotId === bot.id} onclick={() => rotateKey(bot)}>Rotate key</button>
						<button class="btn-ghost" disabled={busyBotId === bot.id} onclick={() => toggleActive(bot)}>
							{bot.is_active ? "Deactivate" : "Activate"}
						</button>
						<button class="btn-danger-ghost" disabled={busyBotId === bot.id} onclick={() => deleteBot(bot)}>Delete</button>
					</div>
				</div>
			{:else}
				<div class="empty">
					<p>No webhook bots registered yet.</p>
					<p class="empty-sub">Register one to let GitHub / Gitea / Forgejo / GitLab post into a stream.</p>
				</div>
			{/each}
		</div>
	{/if}

	<!-- create modal -->
	{#if showCreate}
		<Dialog
			open
			title="Register webhook bot"
			width="md"
			showMaximizeButton={false}
			onClose={() => (showCreate = false)}
		>
			<label class="field">
				<span>Name *</span>
				<input bind:value={form.name} placeholder="e.g. Gitea Bot" />
			</label>
			<label class="field">
				<span>Service</span>
				<Select
					bind:value={form.service}
					fullWidth
					ariaLabel="Service"
					options={services.map((s) => ({ value: s, label: serviceLabel(s) }))}
				/>
			</label>
			<label class="field">
				<span>Default stream</span>
				<Select
					searchable
					bind:value={form.defaultStreamId}
					fullWidth
					ariaLabel="Default stream"
					placeholder="— per-request ?stream= —"
					options={[
						{ value: "", label: "— per-request ?stream= —" },
						...streams.map((s) => ({ value: s.id, label: s.name })),
					]}
				/>
			</label>
			<label class="field">
				<span>Default topic</span>
				<input bind:value={form.defaultTopic} placeholder="empty → per-event topic / (lobby)" />
			</label>
			<label class="field">
				<span>Signing secret (optional)</span>
				<input bind:value={form.secret} placeholder="HMAC-SHA256 webhook secret" />
			</label>
			<label class="field">
				<span>Description</span>
				<input bind:value={form.description} placeholder="what is this bot for?" />
			</label>
			<p class="hint">
				Delivery target per webhook call: <code>?stream=</code> → <code>?topic=</code> → bot defaults → stream lobby.
			</p>
			{#snippet footer()}
				<button class="btn btn-secondary" onclick={() => (showCreate = false)}>Cancel</button>
				<button class="btn btn-primary" disabled={saving} onclick={createBot}>{saving ? "Registering…" : "Register"}</button>
			{/snippet}
		</Dialog>
	{/if}
</div>

<style>
  .integrations-page {
    max-width: 1100px;
    margin: 0 auto;
  }

  .page-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
    margin-bottom: 20px;
  }

  h1 {
    font-size: 20px;
    color: var(--text-primary);
    margin: 0 0 4px;
  }

  .page-sub {
    font-size: 12px;
    color: var(--text-secondary);
    margin: 0;
    max-width: 640px;
    line-height: 1.5;
  }

  .page-sub code {
    background: var(--bg-elevated);
    padding: 1px 5px;
    border-radius: 4px;
    font-size: 11px;
  }

  /* buttons */
  .btn-primary {
    background: var(--accent);
    color: white;
    border: none;
    border-radius: 6px;
    padding: 8px 14px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }

  .btn-primary:disabled {
    opacity: 0.6;
    cursor: wait;
  }

  .btn-ghost {
    background: transparent;
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
    color: var(--text-secondary);
    padding: 5px 10px;
    font-size: 11px;
    cursor: pointer;
  }

  .btn-ghost:hover {
    background: var(--bg-elevated);
    color: var(--text-primary);
  }

  .btn-ghost:disabled {
    opacity: 0.5;
    cursor: wait;
  }

  .btn-danger-ghost {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: #e5484d;
    padding: 5px 10px;
    font-size: 11px;
    cursor: pointer;
  }

  .btn-danger-ghost:hover {
    border-color: #e5484d55;
  }

  .btn-danger {
    background: #e5484d;
    border: none;
    border-radius: 6px;
    color: white;
    padding: 8px 14px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }

  /* banners */
  .banner {
    border-radius: 8px;
    padding: 10px 14px;
    font-size: 12px;
    margin-bottom: 14px;
  }

  .banner-error {
    background: #e5484d18;
    border: 1px solid #e5484d55;
    color: #ff8589;
  }

  .banner-ok {
    background: #2c9c6418;
    border: 1px solid #2c9c6455;
    color: #4cc38a;
  }

  .banner-key {
    background: var(--bg-surface);
    border: 1px solid var(--accent);
  }

  .key-title {
    font-size: 12px;
    color: var(--text-primary);
    margin: 6px 0;
  }

  .key-row {
    display: flex;
    align-items: center;
    gap: 8px;
    margin: 4px 0 10px;
  }

  .key-row.subtle {
    margin: 6px 0 0;
  }

  .key-value {
    flex: 1;
    background: var(--bg-deep);
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
    padding: 7px 10px;
    font-size: 11px;
    color: var(--text-primary);
    word-break: break-all;
    font-family: var(--font-mono, ui-monospace, monospace);
  }

  .key-value.small {
    font-size: 10px;
    padding: 5px 8px;
  }

  .dismiss {
    margin-top: 4px;
  }

  /* bot cards */
  .bot-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(320px, 100%), 1fr));
    gap: 14px;
  }

  .bot-card {
    background: var(--bg-surface);
    border: 1px solid var(--border-subtle);
    border-radius: 10px;
    padding: 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .bot-card.inactive {
    opacity: 0.65;
  }

  .bot-head {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .bot-icon {
    font-size: 18px;
    flex-shrink: 0;
    white-space: nowrap;
  }

  .bot-title {
    flex: 1;
    min-width: 0;
  }

  .bot-name {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-primary);
  }

  .bot-slug {
    font-size: 11px;
    color: var(--text-secondary);
  }

  .badge {
    font-size: 10px;
    padding: 2px 8px;
    border-radius: 10px;
    background: var(--bg-elevated);
    color: var(--text-secondary);
  }

  .badge.ok {
    background: #2c9c6425;
    color: #4cc38a;
  }

  .bot-desc {
    font-size: 11px;
    color: var(--text-secondary);
    margin: 0;
  }

  .bot-meta {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px 12px;
    margin: 0;
  }

  .bot-meta dt {
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.4px;
    color: var(--text-secondary);
  }

  .bot-meta dd {
    font-size: 11px;
    color: var(--text-primary);
    margin: 2px 0 0;
    word-break: break-all;
  }

  .bot-meta code {
    background: var(--bg-elevated);
    padding: 1px 5px;
    border-radius: 4px;
  }

  .bot-actions {
    display: flex;
    gap: 8px;
    border-top: 1px solid var(--border-subtle);
    padding-top: 10px;
  }

  .loading,
  .empty {
    text-align: center;
    color: var(--text-secondary);
    font-size: 12px;
    padding: 40px 0;
  }

  .empty-sub {
    font-size: 11px;
  }

  .field {
    display: flex;
    flex-direction: column;
    gap: 4px;
    margin-bottom: 10px;
  }

  .field span {
    font-size: 11px;
    color: var(--text-secondary);
    font-weight: 600;
  }

  .field input,
  /* The reusable Select trigger tinted like the form's inputs. */
  .field :global(.sf-select) {
    background: var(--bg-deep);
    border-color: var(--border-subtle);
  }

  .field input {
    width: 100%;
    min-width: 0;
    min-height: 40px;
    padding: 8px 10px;
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
    color: var(--text-primary);
    font: inherit;
  }
  .field input::placeholder { color: var(--text-tertiary); }

  .field input:focus,
  .field :global(.sf-select:focus-visible) {
    outline: none;
    border-color: var(--accent);
  }

  .hint {
    font-size: 11px;
    color: var(--text-secondary);
    line-height: 1.5;
  }

  .hint code {
    background: var(--bg-elevated);
    padding: 1px 4px;
    border-radius: 4px;
  }

</style>
