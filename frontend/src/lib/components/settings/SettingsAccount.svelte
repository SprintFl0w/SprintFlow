<!--
	SettingsAccount — the Account section: the caller's own editable
	identity (display name + username). This is the self-service profile
	edit QA asked for (2026-10-24): the fields prefill with the ACTUAL
	/api/me identity (name + username — never the user id, which only
	keys the row), and Save PATCHes /api/me (AccountProfileUpdate —
	ProfileUpdate accepts name/username/phone for the calling user; no
	admin gate). Email is read-only here: ProfileUpdate has no email
	field, so it goes through an administrator.
-->
<script lang="ts">
	import { authApi } from "$lib/services/api";

	let loading = $state(true);
	let loadError = $state("");
	let saving = $state(false);
	let saveError = $state("");
	let savedFlash = $state(false);

	/** The editable identity + the loaded snapshot it is compared against
	 *  (Save stays disabled until something actually differs). */
	let name = $state("");
	let username = $state("");
	let email = $state("");
	let loadedName = $state("");
	let loadedUsername = $state("");

	const dirty = $derived(name !== loadedName || username !== loadedUsername);
	// Mirror the server's rules (app/lib/validation.py) so a bad username is
	// corrected inline — the backend answers invalid usernames with an
	// opaque 500, not a usable 400 detail.
	const USERNAME_PATTERN = /^[a-z0-9_-]+$/;
	const usernameInvalid = $derived.by(() => {
		const u = username.trim().toLowerCase();
		if (u.length === 0) return false; // empty is just "not saveable yet"
		return u.length < 3 || u.length > 30 || !USERNAME_PATTERN.test(u);
	});
	const canSave = $derived(
		dirty
		&& name.trim().length > 0
		&& username.trim().length > 0
		&& !usernameInvalid
		&& !saving,
	);

	// Mount-only load (the dialog renders this section via {#if active},
	// so the component instance is fresh per tab open). Writes only — no
	// reactive deps read, so the effect cannot loop.
	$effect(() => {
		let cancelled = false;
		loading = true;
		loadError = "";
		(async () => {
			try {
				const me = await authApi.getCurrentUser();
				if (cancelled) return;
				name = me.name ?? "";
				username = me.username ?? "";
				loadedName = name;
				loadedUsername = username;
				email = me.email ?? "";
			} catch (e) {
				if (!cancelled) {
					loadError = e instanceof Error ? e.message : "Could not load your profile";
				}
			} finally {
				if (!cancelled) loading = false;
			}
		})();
		return () => {
			cancelled = true;
		};
	});

	/** Mirror the saved profile into the localStorage session store (the
	 *  pattern persistAvatar uses) and tell live surfaces to re-read it —
	 *  the sidebar's user bar and the rail then show the new name without
	 *  a page refresh. */
	function mirrorSession(me: Record<string, unknown>): void {
		try {
			const raw = localStorage.getItem("user");
			const parsed = raw ? JSON.parse(raw) : {};
			const next = { ...parsed, ...me };
			// the wire is camelCase (avatarUrl) but avatar renderers read the
			// snake key — keep the mirror alive (session.ts does the same)
			if (me.avatarUrl && !next.avatar_url) next.avatar_url = me.avatarUrl;
			localStorage.setItem("user", JSON.stringify(next));
		} catch {
			/* session sync is best-effort */
		}
		document.dispatchEvent(new CustomEvent("sf-profile-updated"));
	}

	async function save(): Promise<void> {
		if (!canSave) return;
		saving = true;
		saveError = "";
		try {
			// ProfileUpdate is a CamelizedBaseStruct, but name/username are
			// single-word keys — identical in both casings. The server
			// normalizes + validates (username → 3-30 chars a-z0-9_-); the
			// inline pre-check above keeps malformed values off the wire
			// (the backend currently answers those with an opaque 500).
			const updated = await authApi.updateProfile({
				name: name.trim(),
				username: username.trim().toLowerCase(),
			});
			name = updated.name ?? name.trim();
			username = updated.username ?? username.trim().toLowerCase();
			loadedName = name;
			loadedUsername = username;
			mirrorSession(updated as unknown as Record<string, unknown>);
			savedFlash = true;
			setTimeout(() => (savedFlash = false), 2500);
		} catch (e) {
			saveError = e instanceof Error ? e.message : "Could not save your profile";
		} finally {
			saving = false;
		}
	}
</script>

<div class="account-section">
	<p class="account-intro">
		Your identity across SprintFlow — the display name people see and the
		@username they use to mention you and to log in.
	</p>
	{#if loading}
		<div class="account-note">Loading your profile…</div>
	{:else if loadError}
		<div class="account-error">{loadError}</div>
	{:else}
		<div class="settings-group">
			<div class="field">
				<label for="account-email">Email</label>
				<input id="account-email" type="email" value={email} disabled />
				<p class="field-hint">Email changes go through an administrator.</p>
			</div>

			<div class="field">
				<label for="account-name">Display name</label>
				<input
					id="account-name"
					type="text"
					bind:value={name}
					maxlength={100}
					autocomplete="name"
					placeholder="Your name"
				/>
			</div>

			<div class="field">
				<label for="account-username">Username</label>
				<input
					id="account-username"
					type="text"
					bind:value={username}
					maxlength={30}
					autocomplete="username"
					spellcheck="false"
					placeholder="yourname"
				/>
				<p class="field-hint">
					3–30 characters — letters, numbers, hyphens, underscores (saved
					lowercase). Used for logins and @mentions.
				</p>
				{#if usernameInvalid}
					<p class="field-hint field-invalid">
						3–30 characters — letters, numbers, hyphens, underscores only.
					</p>
				{/if}
			</div>

			{#if saveError}
				<div class="account-error">{saveError}</div>
			{/if}

			<div class="account-actions">
				<span class="account-flash" class:visible={savedFlash}>Saved ✓</span>
				<button class="account-save" onclick={save} disabled={!canSave}>
					{saving ? "Saving…" : "Save changes"}
				</button>
			</div>
		</div>
	{/if}
</div>

<style>
	.account-section {
		display: flex;
		flex-direction: column;
		gap: 12px;
	}

	.account-intro {
		margin: 0;
		font-size: 11.5px;
		color: var(--text-tertiary);
		line-height: 1.5;
	}

	.account-note {
		font-size: 12px;
		color: var(--text-tertiary);
		padding: 14px;
		border: 1px solid var(--border-subtle);
		border-radius: var(--rounded-md, 8px);
		background: var(--bg-surface);
	}

	.settings-group {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 14px;
		border: 1px solid var(--border-subtle);
		border-radius: var(--rounded-md, 8px);
		background: var(--bg-surface);
	}

	.field {
		display: flex;
		flex-direction: column;
		gap: 5px;
	}

	.field label {
		font-size: 11px;
		font-weight: var(--font-semibold, 600);
		color: var(--text-tertiary);
		letter-spacing: 0.04em;
		text-transform: uppercase;
	}

	/* app.css sets `* { margin: 0 }` + `input { appearance: none }` globally —
	   draw the field explicitly or it renders as a bare line. */
	.field input {
		appearance: none;
		-webkit-appearance: none;
		width: 100%;
		box-sizing: border-box;
		padding: 8px 10px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: var(--rounded-sm, 6px);
		color: var(--text-primary);
		font-size: 12.5px;
		font-family: inherit;
		outline: none;
		transition: border-color 0.15s, box-shadow 0.15s;
	}

	.field input:focus {
		border-color: var(--accent);
		box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 18%, transparent);
	}

	.field input:disabled {
		opacity: 0.65;
		cursor: not-allowed;
	}

	.field-hint {
		margin: 0;
		font-size: 10px;
		color: var(--text-tertiary);
		line-height: 1.5;
	}

	.field-invalid {
		color: var(--status-blocked);
	}

	.account-error {
		font-size: 11px;
		color: var(--status-blocked);
	}

	.account-actions {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		gap: 10px;
	}

	.account-flash {
		font-size: 11px;
		color: var(--status-completed, #34d399);
		opacity: 0;
		transition: opacity 0.2s;
	}

	.account-flash.visible {
		opacity: 1;
	}

	.account-save {
		border: none;
		border-radius: var(--rounded-sm, 6px);
		padding: 7px 14px;
		font-size: 12px;
		font-weight: var(--font-medium, 500);
		background: var(--accent);
		color: var(--text-inverse, #fff);
		cursor: pointer;
		transition: filter 0.15s, opacity 0.15s;
	}

	.account-save:hover:not(:disabled) {
		filter: brightness(1.08);
	}

	.account-save:disabled {
		opacity: 0.5;
		cursor: default;
	}
</style>
