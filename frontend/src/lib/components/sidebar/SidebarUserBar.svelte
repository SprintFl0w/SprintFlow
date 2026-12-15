<script lang="ts">
	/**
	 * SidebarUserBar — extracted from Sidebar.svelte (P2-3, audit F7).
	 * Presence is passed in from the omni socket (Online/Offline/Away), the ⋯ menu
	 * hosts account-level entries that live elsewhere (command palette,
	 * keyboard help, notification prefs), and logout stays one click away.
	 * Clicking the avatar opens the crop editor (circle/square, auto-resized
	 * to ≤ 512px) and then uploads the cropped PNG (JPEG/GIF/WEBP/SVG also OK).
	 */
	import type { User } from "$lib/types";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import { goto } from "$app/navigation";
	import { mediaApi } from "$lib/services/api";
	import type { PresenceStatus } from "$lib/services/presence.svelte";
	import ImageCropModal from "$lib/components/ImageCropModal.svelte";

	interface Props {
		user: User | null;
		/** Legacy socket-state fallback (optional once `status` is passed). */
		online?: boolean;
		/** 3-state presence (Online / Away / Offline) — wins over `online`. */
		status?: PresenceStatus;
		onOpenPalette?: () => void;
		onOpenShortcuts?: () => void;
		onOpenNotifPrefs?: () => void;
		onLogout: () => void;
		onAvatarChanged?: (url: string | null) => void;
	}

	let {
		user,
		online,
		status,
		onOpenPalette,
		onOpenShortcuts,
		onOpenNotifPrefs,
		onLogout,
		onAvatarChanged,
	}: Props = $props();

	const PRESENCE_LABEL: Record<PresenceStatus, string> = {
		online: "Online",
		away: "Away",
		offline: "Offline",
	};

	const presenceStatus = $derived<PresenceStatus>(status ?? (online ? "online" : "offline"));

	let showMenu = $state(false);
	let avatarInput: HTMLInputElement | null = null;
	let uploadingAvatar = $state(false);
	let avatarError = $state("");
	/** Picked file waiting in the crop editor (circle/square, ≤ 512px out). */
	let pendingAvatarCrop = $state<File | null>(null);

	function pickAvatar() {
		avatarInput?.click();
	}

	async function handleAvatarChange(event: Event) {
		const input = event.target as HTMLInputElement;
		const file = input.files?.[0];
		input.value = ""; // allow re-picking the same file
		if (!file || !user) return;
		// every image goes through the crop editor first — big photos are
		// cropped (circle default) and downscaled to ≤ 512px before upload
		if (file.type.startsWith("image/")) {
			pendingAvatarCrop = file;
			return;
		}
		await uploadAvatarFile(file);
	}

	async function uploadAvatarFile(file: File) {
		if (!user) return;
		uploadingAvatar = true;
		avatarError = "";
		try {
			const { url } = await mediaApi.uploadAvatar(file);
			persistAvatar(url);
			onAvatarChanged?.(url);
		} catch (e: any) {
			avatarError = e?.message || "Avatar upload failed";
			setTimeout(() => (avatarError = ""), 4000);
		} finally {
			uploadingAvatar = false;
		}
	}

	async function removeAvatar() {
		if (!user) return;
		try {
			await mediaApi.deleteAvatar();
			persistAvatar(null);
			onAvatarChanged?.(null);
		} catch (e: any) {
			avatarError = e?.message || "Failed to remove avatar";
			setTimeout(() => (avatarError = ""), 4000);
		}
	}

	function persistAvatar(url: string | null) {
		// keep the localStorage session in sync — other surfaces read it
		try {
			const raw = localStorage.getItem("user");
			if (raw) {
				const parsed = JSON.parse(raw);
				parsed.avatar_url = url;
				parsed.avatarUrl = url;
				localStorage.setItem("user", JSON.stringify(parsed));
			}
		} catch {
			/* session sync is best-effort */
		}
	}

	$effect(() => {
		if (!showMenu) return;
		const close = (e: MouseEvent) => {
			const target = e.target as HTMLElement | null;
			if (target?.closest(".user-bar")) return;
			showMenu = false;
		};
		document.addEventListener("click", close);
		return () => document.removeEventListener("click", close);
	});
</script>

<div class="user-bar">
	{#if user}
		<button
			type="button"
			class="avatar-wrap"
			onclick={pickAvatar}
			title="Upload avatar"
			disabled={uploadingAvatar}
		>
			<UserAvatar name={user?.name} email={user?.email} avatarUrl={user?.avatar_url} size={32} colorKey={user?.id} />
			{#if uploadingAvatar}
				<span class="avatar-uploading"><span class="ph ph-spinner-gap" aria-hidden="true"></span></span>
			{:else}
				<span class="avatar-edit-hint" aria-hidden="true"><span class="ph ph-camera"></span></span>
			{/if}
		</button>
		<input
			bind:this={avatarInput}
			type="file"
			accept="image/png,image/jpeg,image/gif,image/webp,image/svg+xml"
			class="avatar-file-input"
			onchange={handleAvatarChange}
			aria-label="Upload avatar image"
		/>
		<div class="user-info">
			<div class="user-name">{user.name || user.email}</div>
			<div class="user-status">
				<span class="status-dot" class:away={presenceStatus === "away"} class:offline={presenceStatus === "offline"}></span>
				{PRESENCE_LABEL[presenceStatus]}
			</div>
			{#if avatarError}
				<div class="avatar-error">{avatarError}</div>
			{/if}
		</div>
		<button
			class="user-menu-btn"
			onclick={(e) => { e.stopPropagation(); showMenu = !showMenu; }}
			title="Account menu"
			aria-label="Account menu"
			aria-expanded={showMenu}
		>
			<span class="ph ph-dots-three-vertical" aria-hidden="true"></span>
		</button>
		<button class="logout-btn" onclick={onLogout} title="Logout" aria-label="Logout">
			<span class="ph ph-sign-out" aria-hidden="true"></span>
		</button>
		{#if showMenu}
			<div class="user-menu" role="menu" aria-label="Account actions">
				{#if user?.id}
					<button
						type="button"
						role="menuitem"
						onclick={() => { showMenu = false; void goto(`/profile/${user.id}`); }}
					>
						<span class="ph ph-user-circle" aria-hidden="true"></span> My profile
					</button>
				{/if}
				{#if user.avatar_url}
					<button type="button" role="menuitem" onclick={() => { showMenu = false; removeAvatar(); }}>
						<span class="ph ph-user-circle-minus" aria-hidden="true"></span> Remove avatar
					</button>
				{/if}
				{#if onOpenPalette}
					<button type="button" role="menuitem" onclick={() => { showMenu = false; onOpenPalette(); }}>
						<span class="ph ph-command" aria-hidden="true"></span> Command palette <span class="user-menu-kbd">⌘K</span>
					</button>
				{/if}
				{#if onOpenShortcuts}
					<button type="button" role="menuitem" onclick={() => { showMenu = false; onOpenShortcuts(); }}>
						<span class="ph ph-keyboard" aria-hidden="true"></span> Keyboard shortcuts <span class="user-menu-kbd">?</span>
					</button>
				{/if}
				{#if onOpenNotifPrefs}
					<button type="button" role="menuitem" onclick={() => { showMenu = false; onOpenNotifPrefs(); }}>
						<span class="ph ph-bell-ringing" aria-hidden="true"></span> Notification preferences
					</button>
				{/if}
			</div>
		{/if}
	{:else}
		<div class="user-avatar">?</div>
		<div class="user-info">
			<div class="user-name">Not authenticated</div>
			<div class="user-status">
				<span class="status-dot offline"></span>
				Offline
			</div>
		</div>
	{/if}
</div>

{#if pendingAvatarCrop}
	<ImageCropModal
		file={pendingAvatarCrop}
		title="Set your avatar"
		shape="circle"
		aspect={1}
		maxSize={512}
		confirmLabel="Crop & set avatar"
		secondaryLabel="Use original"
		busy={uploadingAvatar}
		onconfirm={(cropped) => {
			pendingAvatarCrop = null;
			void uploadAvatarFile(cropped);
		}}
		onuseoriginal={(original) => {
			pendingAvatarCrop = null;
			void uploadAvatarFile(original);
		}}
		oncancel={() => (pendingAvatarCrop = null)}
	/>
{/if}

<style>
	/* Styles mirror the Sidebar.svelte user-bar block 1:1 (Svelte scopes per
	   component, so they must live here — see the CallDock tile-style gotcha
	   in AGENTS.md: parent selectors never reach child markup). */
	.user-bar {
		padding: 10px 12px;
		border-top: 1px solid var(--border-subtle);
		background: var(--bg-surface);
		display: flex;
		align-items: center;
		gap: 8px;
		cursor: pointer;
		transition: background 0.15s;
		position: relative;
	}

	.user-bar:hover {
		background: var(--bg-elevated);
	}

	.avatar-wrap {
		position: relative;
		width: 32px;
		height: 32px;
		padding: 0;
		border: none;
		background: transparent;
		cursor: pointer;
		flex-shrink: 0;
		border-radius: var(--rounded-full);
	}

	.avatar-edit-hint,
	.avatar-uploading {
		position: absolute;
		inset: auto -4px -4px auto;
		width: 15px;
		height: 15px;
		border-radius: var(--rounded-full);
		background: var(--accent);
		color: white;
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 9px;
		opacity: 0;
		transition: opacity 0.15s;
		pointer-events: none;
	}

	.avatar-uploading {
		opacity: 1;
	}

	.avatar-wrap:hover .avatar-edit-hint {
		opacity: 1;
	}

	.avatar-file-input {
		display: none;
	}

	.avatar-error {
		font-size: 10px;
		color: var(--status-blocked);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		max-width: 150px;
	}

	.user-info {
		flex: 1;
		min-width: 0;
	}

	.user-name {
		font-size: var(--text-body-sm);
		font-weight: var(--font-medium);
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.user-status {
		font-size: 11px;
		color: var(--text-tertiary);
		display: flex;
		align-items: center;
		gap: 4px;
	}

	.status-dot {
		width: 6px;
		height: 6px;
		border-radius: var(--rounded-full);
		background: var(--status-completed);
	}

	.status-dot.away {
		background: var(--status-in-progress, #fbbf24);
	}

	.status-dot.offline {
		background: var(--text-tertiary);
	}

	.user-menu-btn {
		background: transparent;
		border: none;
		color: var(--text-secondary);
		cursor: pointer;
		padding: 6px;
		border-radius: 4px;
		display: flex;
		align-items: center;
		justify-content: center;
		transition: all 0.15s;
		flex-shrink: 0;
	}

	.user-menu-btn:hover,
	.user-menu-btn[aria-expanded='true'] {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	.user-menu-btn .ph {
		font-size: 15px;
	}

	.logout-btn {
		background: transparent;
		border: none;
		color: var(--text-secondary);
		cursor: pointer;
		padding: 6px;
		border-radius: 4px;
		display: flex;
		align-items: center;
		justify-content: center;
		transition: all 0.15s;
		flex-shrink: 0;
	}

	.logout-btn:hover {
		/* darkened so the white icon clears 4.5:1 (raw #f87171 is 2.77:1) */
		background: color-mix(in srgb, var(--status-blocked) 75%, black);
		color: white;
	}

	.logout-btn .ph {
		font-size: 17px;
	}

	.user-menu {
		position: absolute;
		bottom: calc(100% + 6px);
		right: 8px;
		min-width: 210px;
		/* frosted glass — canonical dialog recipe (popover tokens). Direct
		   filter, per frost-base.css's popup policy: this is an opaque-ish
		   (≈90%) transient popover, not a persistent reading surface, and
		   popovers keep their frost on the element itself — the structural
		   panes (.sidebar, .pins-bar) are the ones that carry it on a
		   ::before so their text stays off a compositing surface. */
		background: var(--popover-tint, var(--bg-surface));
		backdrop-filter: blur(var(--popover-blur, 24px)) saturate(var(--frost-saturate, 1.15));
		-webkit-backdrop-filter: blur(var(--popover-blur, 24px)) saturate(var(--frost-saturate, 1.15));
		border: 1px solid var(--border-default);
		border-radius: 8px;
		box-shadow: 0 12px 32px rgba(0, 0, 0, 0.4);
		padding: 4px;
		z-index: 500;
		display: flex;
		flex-direction: column;
	}

	.user-menu button {
		display: flex;
		align-items: center;
		gap: 8px;
		width: 100%;
		text-align: left;
		border: none;
		background: transparent;
		color: var(--text-secondary);
		font-size: 12px;
		padding: 7px 9px;
		border-radius: 6px;
		cursor: pointer;
		transition: background 0.15s, color 0.15s;
	}

	.user-menu button:hover {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	.user-menu button .ph {
		font-size: 14px;
		color: var(--text-tertiary);
	}

	.user-menu-kbd {
		margin-left: auto;
		font-family: var(--font-mono, monospace);
		font-size: 10px;
		color: var(--text-tertiary);
		border: 1px solid var(--border-default);
		border-radius: 4px;
		padding: 1px 5px;
	}
	@media (max-width: 767px) {
		.user-name, .avatar-error { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.avatar-edit-hint { opacity: 1; }
	}
</style>
