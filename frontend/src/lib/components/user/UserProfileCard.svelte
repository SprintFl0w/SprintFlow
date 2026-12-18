<!--
	UserProfileCard.svelte — the ONE popover identity card for any person
	surface (2026-12 user profile cards).

	Clicking a user's avatar / name in chat, the lobby or a DM opens this
	card against the clicked anchor: full name + @username, presence dot,
	joined date, the user's CUSTOM profile fields, and the action row —

	  💬 Mention  — inserts [@Name](user:<id>) into the surface's composer
	  ✉  Invite   — subscribes them to the surface's stream
	  📞 Call     — joins (or starts) the surface's call room
	  💬 DM       — opens the pair's direct-message thread
	  🔔 Nudge    — DIRECT raid ring on their personal channel (user:{id})

	On the viewer's OWN profile the actions row is replaced by an inline
	custom-fields editor (label/value rows, add + remove, Save PATCHes
	/api/me) — "user can put in custom information and fields".

	Rendered by surfaces that pass an anchor + context; the store
	(user-profile-card.svelte.ts) owns open/close/positioning.
-->
<script lang="ts">
	import { tick } from "svelte";
	import type { ComposerTextInput } from "$lib/utils/composer-input";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import { profileCard, fieldsOf } from "./user-profile-card.svelte";
	import { fetchPublicUserByEmail } from "./user-profile-card.svelte";
	import { presenceStore } from "$lib/services/presence.svelte";
	import { insertMention } from "$lib/utils/mentions";
	import { dmsApi } from "$lib/services/api/_dms";
	import { streamSubscriptionsApi } from "$lib/services/api/_streams";
	import { authApi } from "$lib/services/api/_misc";
	import { nudgeUser, joinTopicCall } from "$lib/services/call-join";
	import { getSessionUser } from "$lib/services/session";
	import { goto } from "$app/navigation";

	let { composerEl }: { composerEl?: HTMLTextAreaElement | null } = $props();

	let cardEl = $state<HTMLElement | null>(null);
	let busy = $state<string | null>(null); // which action is in flight
	let notice = $state("");

	const user = $derived(profileCard.state.user);
	const ctx = $derived(profileCard.state.ctx);
	const isSelf = $derived(!!user && user.id === (getSessionUser()?.id ?? ""));
	const fields = $derived(fieldsOf(user));
	const displayName = $derived(user?.name || user?.email || "User");
	const presence = $derived(user ? presenceStore.statusFor(user.id) : "offline");

	// (Custom-fields hydration for OTHER users lives in profileCard.open()
	// itself — the card template just renders whatever the store holds.)
	const joinedLabel = $derived.by(() => {
		const iso = user?.joined_at;
		if (!iso) return null;
		const d = new Date(iso);
		return Number.isNaN(d.getTime())
			? null
			: d.toLocaleDateString(undefined, { month: "short", year: "numeric" });
	});

	// ── positioning: fixed against the anchor, clamped to the viewport ──
	const CARD_W = 304;
	const CARD_H = 330;
	let style = $derived.by(() => {
		const { x, y } = profileCard.state;
		const left = Math.max(8, Math.min(x - CARD_W / 2, window.innerWidth - CARD_W - 8));
		const top = y + CARD_H > window.innerHeight - 8 ? Math.max(8, y - CARD_H - 44) : y;
		return `left:${left}px; top:${top}px; width:${CARD_W}px;`;
	});

	$effect(() => {
		if (profileCard.state.open) {
			notice = "";
			tick().then(() => cardEl?.focus());
			document.addEventListener("pointerdown", onDocPointerDown, true);
			return () => document.removeEventListener("pointerdown", onDocPointerDown, true);
		}
	});

	function onDocPointerDown(e: PointerEvent) {
		if (cardEl && !cardEl.contains(e.target as Node)) profileCard.close();
	}

	function stop(e: Event) {
		e.stopPropagation();
	}

	function mention(): void {
		if (!user) return;
		const ta: ComposerTextInput | null = ctx.composer?.() ?? (composerEl as ComposerTextInput | null) ?? null;
		if (!ta) {
			notice = "No composer on this surface";
			return;
		}
		insertMention(ta, user.name || user.email || "user", "user", user.id);
		profileCard.close();
	}

	async function invite(): Promise<void> {
		if (!user || !ctx.streamId) return;
		busy = "invite";
		try {
			await streamSubscriptionsApi.invite(ctx.streamId, [], [user.id]);
			notice = "Invited to the stream";
		} catch (e: any) {
			notice = e?.message || "Invite failed";
		} finally {
			busy = null;
		}
	}

	async function call(): Promise<void> {
		if (!user) return;
		busy = "call";
		try {
			if (ctx.topicId) {
				await joinTopicCall(ctx.topicId, "meeting");
			} else if (ctx.streamId) {
				window.location.href = `/streams/${ctx.streamId}?call=meeting`;
			}
			profileCard.close();
		} catch (e: any) {
			notice = e?.message || "Call failed";
		} finally {
			busy = null;
		}
	}

	async function dm(): Promise<void> {
		if (!user) return;
		busy = "dm";
		try {
			const thread = await dmsApi.open(user.id);
			profileCard.close();
			await goto(`/streams/${thread.stream_id}/topics/${thread.topic_id}`);
		} catch (e: any) {
			notice = e?.message || "Could not open the conversation";
		} finally {
			busy = null;
		}
	}

	async function nudge(): Promise<void> {
		if (!user) return;
		busy = "nudge";
		try {
			await nudgeUser(user.id, ctx.streamId ?? null);
			notice = "🔔 Nudge sent";
		} catch (e: any) {
			notice = e?.message || "Nudge failed";
		} finally {
			busy = null;
		}
	}

	// ── own-profile custom fields editor ────────────────────────────────
	let draft = $state<{ label: string; value: string }[]>([]);
	let editorFor = $derived(isSelf && profileCard.state.open);
	$effect(() => {
		if (editorFor) draft = fields.map((f) => ({ ...f }));
	});

	async function saveFields(): Promise<void> {
		busy = "fields";
		try {
			const cleaned = draft
				.map((f) => ({ label: f.label.trim().slice(0, 60), value: f.value.trim().slice(0, 300) }))
				.filter((f) => f.label && f.value);
			const updated = await authApi.updateProfile({ profileFields: cleaned });
			profileCard.patchFields(cleaned);
			// mirror into the session cache like SettingsAccount does
			if (typeof localStorage !== "undefined") {
				try {
					const raw = localStorage.getItem("user");
					if (raw) {
						const u = JSON.parse(raw);
						localStorage.setItem(
							"user",
							JSON.stringify({ ...u, profileFields: cleaned, profile_fields: cleaned }),
						);
					}
				} catch {
					/* session mirror is best-effort */
				}
			}
			notice = "Profile saved";
			void updated;
		} catch (e: any) {
			notice = e?.message || "Save failed";
		} finally {
			busy = null;
		}
	}
</script>

<svelte:window onkeydown={(e) => e.key === "Escape" && profileCard.state.open && profileCard.close()} />

{#if profileCard.state.open && user}
	<div
		class="profile-card"
		role="dialog"
		aria-label="User profile — {displayName}"
		style={style}
		bind:this={cardEl}
		tabindex="-1"
		onpointerdown={stop}
		onclick={stop}
	>
		<div class="pc-head">
			<UserAvatar
				name={displayName}
				email={user.email}
				avatarUrl={user.avatar_url ?? user.avatarUrl ?? null}
				size={44}
				colorKey={user.id}
				presence={user.is_bot ? null : presence}
			/>
			<div class="pc-ident">
				<div class="pc-name">{displayName}</div>
				{#if user.username || user.email}
					<div class="pc-handle">@{user.username || user.email}</div>
				{/if}
				{#if joinedLabel}
					<div class="pc-joined">Joined {joinedLabel}</div>
				{/if}
			</div>
		</div>

		{#if fields.length > 0 && !editorFor}
			<div class="pc-fields">
				{#each fields as f, i (i)}
					<div class="pc-field">
						<span class="pc-field-label">{f.label}</span>
						<span class="pc-field-value">{f.value}</span>
					</div>
				{/each}
			</div>
		{/if}

		{#if editorFor}
			<div class="pc-editor">
				<div class="pc-editor-title">Your custom fields</div>
				{#each draft as f, i}
					<div class="pc-edit-row">
						<input class="pc-in label" placeholder="Label" bind:value={f.label} maxlength="60" />
						<input class="pc-in value" placeholder="Value" bind:value={f.value} maxlength="300" />
						<button class="pc-del" title="Remove field" onclick={() => draft.splice(i, 1)}>✕</button>
					</div>
				{/each}
				<div class="pc-editor-actions">
					<button class="pc-add" disabled={draft.length >= 12} onclick={() => draft.push({ label: "", value: "" })}>
						+ Add field
					</button>
					<button class="pc-save" disabled={busy === "fields"} onclick={saveFields}>
						{busy === "fields" ? "Saving…" : "Save"}
					</button>
				</div>
			</div>
		{:else}
			<div class="pc-actions">
				{#if ctx.composer || composerEl}
					<button class="pc-act" title="Mention in the composer" onclick={mention} disabled={!!busy && busy !== "mention"}>
						<span class="pc-act-icon">＠</span> Mention
					</button>
				{/if}
				{#if ctx.streamId}
					<button class="pc-act" title="Invite to this stream" onclick={invite} disabled={!!busy}>
						{#if busy === "invite"}<span class="pc-spinner" />{:else}<span class="pc-act-icon">✉</span>{/if} Invite
					</button>
				{/if}
				{#if ctx.topicId || ctx.streamId}
					<button class="pc-act" title="Start or join the call here" onclick={call} disabled={!!busy}>
						{#if busy === "call"}<span class="pc-spinner" />{:else}<span class="pc-act-icon">📞</span>{/if} Call
					</button>
				{/if}
				<button class="pc-act" title="Open a direct message" onclick={dm} disabled={!!busy}>
					{#if busy === "dm"}<span class="pc-spinner" />{:else}<span class="pc-act-icon">💬</span>{/if} DM
				</button>
				<button class="pc-act nudge" title="Ring them directly — an urgent raid ring on their personal channel" onclick={nudge} disabled={!!busy}>
					{#if busy === "nudge"}<span class="pc-spinner" />{:else}<span class="pc-act-icon">🔔</span>{/if} Nudge
				</button>
			</div>
		{/if}

		{#if notice}
			<div class="pc-notice">{notice}</div>
		{/if}
	</div>
{/if}

<style>
	.profile-card {
		position: fixed;
		z-index: 700; /* above CallDock (450), raid banner (500) and composer overlay */
		background: var(--popover-tint, var(--bg-surface));
		border: 1px solid var(--border-subtle);
		border-radius: var(--rounded-lg, 12px);
		box-shadow: var(--shadow-lg, 0 12px 32px rgb(0 0 0 / 0.35));
		padding: 14px;
		outline: none;
		animation: pc-in 120ms ease-out;
	}
	@keyframes pc-in {
		from {
			opacity: 0;
			transform: translateY(4px);
		}
		to {
			opacity: 1;
			transform: none;
		}
	}

	.pc-head {
		display: flex;
		gap: 10px;
		align-items: center;
	}
	.pc-ident {
		min-width: 0;
	}
	.pc-name {
		font-weight: var(--font-semibold);
		font-size: 15px;
		color: var(--text-primary);
		overflow-wrap: anywhere;
	}
	.pc-handle {
		font-size: 12px;
		color: var(--text-secondary);
		overflow-wrap: anywhere;
	}
	.pc-joined {
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.pc-fields {
		margin-top: 10px;
		border-top: 1px solid var(--border-subtle);
		padding-top: 8px;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.pc-field {
		display: flex;
		gap: 8px;
		font-size: 12px;
	}
	.pc-field-label {
		color: var(--text-tertiary);
		flex: 0 0 auto;
		font-weight: var(--font-medium);
	}
	.pc-field-value {
		color: var(--text-primary);
		overflow-wrap: anywhere;
	}

	.pc-actions {
		margin-top: 12px;
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}
	.pc-act {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		padding: 5px 10px;
		border-radius: var(--rounded-md, 8px);
		border: 1px solid var(--border-subtle);
		background: var(--bg-elevated);
		color: var(--text-primary);
		font-size: 12px;
		font-weight: var(--font-medium);
		cursor: pointer;
	}
	.pc-act:hover:not(:disabled) {
		background: var(--bg-hover, var(--bg-elevated));
		border-color: var(--accent);
	}
	.pc-act.nudge {
		border-color: color-mix(in srgb, var(--status-new, orange) 55%, transparent);
	}
	.pc-act-icon {
		font-size: 13px;
		line-height: 1;
	}

	.pc-notice {
		margin-top: 8px;
		font-size: 11px;
		color: var(--text-secondary);
	}

	/* ── own-profile custom-fields editor ── */
	.pc-editor {
		margin-top: 10px;
		border-top: 1px solid var(--border-subtle);
		padding-top: 8px;
	}
	.pc-editor-title {
		font-size: 11px;
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--text-tertiary);
		margin-bottom: 6px;
	}
	.pc-edit-row {
		display: flex;
		gap: 4px;
		margin-bottom: 5px;
	}
	.pc-in {
		min-width: 0;
		flex: 1 1 40%;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		color: var(--text-primary);
		font-size: 12px;
		padding: 4px 6px;
	}
	.pc-in.value {
		flex: 1 1 60%;
	}
	.pc-del {
		flex: 0 0 auto;
		border: none;
		background: none;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 11px;
	}
	.pc-del:hover {
		color: var(--status-cancelled, red);
	}
	.pc-editor-actions {
		display: flex;
		justify-content: space-between;
		margin-top: 6px;
	}
	.pc-add,
	.pc-save {
		border: 1px solid var(--border-subtle);
		background: var(--bg-elevated);
		color: var(--text-primary);
		border-radius: 6px;
		font-size: 12px;
		padding: 4px 10px;
		cursor: pointer;
	}
	.pc-save {
		background: var(--accent);
		border-color: var(--accent);
		color: white;
		font-weight: var(--font-medium);
	}
	.pc-add:disabled,
	.pc-save:disabled {
		opacity: 0.55;
		cursor: default;
	}

	.pc-spinner {
		width: 11px;
		height: 11px;
		border-radius: 50%;
		border: 2px solid var(--border-subtle);
		border-top-color: var(--accent);
		animation: pc-spin 0.7s linear infinite;
	}
	@keyframes pc-spin {
		to {
			transform: rotate(360deg);
		}
	}
</style>
