<!--
	NotificationPermissionNudge — a ONE-TIME bottom-right card asking the
	user to enable desktop notifications.

	Why: every desktop popup silently suppresses while
	`Notification.permission` is "default" — users read the gate as
	"desktop notifications are broken". The Settings → Alerts page has an
	Enable button, but nobody finds it. This nudge shows ONCE (dismissals
	persist in localStorage), only when:
	  - the browser supports Notification + secure context,
	  - permission is exactly "default" (never re-ask after deny),
	  - the desktop master switch isn't deliberately off.

	"Enable now" requests permission from the user gesture (required by
	browsers) and registers the service worker on success.
-->
<script lang="ts">
	import { onMount } from "svelte";
	import { browser } from "$app/environment";
	import {
		desktopPermission,
		requestDesktopPermission,
		registerServiceWorker,
	} from "$lib/services/desktop-notifications";
	import { desktopNotificationsEnabled } from "$lib/utils/sound";
	import { get } from "svelte/store";

	const DISMISS_KEY = "sprintflow.notifNudgeDismissed";

	let visible = $state(false);
	let busy = $state(false);
	let outcome = $state<"granted" | "denied" | null>(null);

	onMount(() => {
		if (!browser) return;
		if (localStorage.getItem(DISMISS_KEY) === "1") return;
		if (!("Notification" in window) || !window.isSecureContext) return;
		// Only nudge when the master switch isn't deliberately off — a user
		// who turned popups off in Settings has already answered this
		// question in their own way.
		if (!get(desktopNotificationsEnabled)) return;
		const unsub = desktopPermission.subscribe((state) => {
			if (state === "default") visible = true;
			else visible = false;
		});
		return unsub;
	});

	function dismiss() {
		localStorage.setItem(DISMISS_KEY, "1");
		visible = false;
	}

	async function enable() {
		busy = true;
		try {
			const state = await requestDesktopPermission();
			outcome = state === "granted" ? "granted" : "denied";
			if (state === "granted") await registerServiceWorker();
			if (state === "granted" || state === "denied") {
				// granted → nudge served its purpose; denied → don't nag
				// (the browser blocks further prompts anyway).
				localStorage.setItem(DISMISS_KEY, "1");
				setTimeout(() => (visible = false), 2200);
			}
		} finally {
			busy = false;
		}
	}
</script>

{#if visible}
	<div class="notif-nudge" role="dialog" aria-label="Enable desktop notifications">
		<i class="ph ph-bell-ringing" aria-hidden="true"></i>
		<div class="nn-text">
			<span class="nn-title">Never miss a message</span>
			{#if outcome === "granted"}
				<span class="nn-line ok">Desktop notifications are on.</span>
			{:else if outcome === "denied"}
				<span class="nn-line muted">You can allow them later in Settings → Alerts.</span>
			{:else}
				<span class="nn-line">
					Get popups for direct messages and mentions — even when this tab
					is in the background.
				</span>
			{/if}
		</div>
		<div class="nn-actions">
			{#if outcome === null}
				<button class="nn-btn primary" disabled={busy} onclick={enable}>
					{busy ? "…" : "Enable"}
				</button>
			{/if}
			<button class="nn-btn ghost" onclick={dismiss} aria-label="Dismiss">
				<span class="ph ph-x"></span>
			</button>
		</div>
	</div>
{/if}

<style>
	.notif-nudge {
		position: fixed;
		right: 20px;
		bottom: 20px;
		z-index: 1200;
		display: flex;
		align-items: flex-start;
		gap: 12px;
		max-width: 380px;
		padding: 14px 16px;
		border-radius: 12px;
		background: var(--popover-tint, var(--bg-surface));
		border: 1px solid var(--border-default);
		box-shadow: 0 12px 34px rgba(0, 0, 0, 0.32);
		animation: nn-in 0.25s ease;
	}
	@keyframes nn-in {
		from { opacity: 0; transform: translateY(8px); }
		to { opacity: 1; transform: none; }
	}
	.notif-nudge > .ph {
		font-size: 22px;
		color: var(--accent);
		margin-top: 2px;
	}
	.nn-text {
		display: flex;
		flex-direction: column;
		gap: 3px;
		min-width: 0;
	}
	.nn-title {
		font-size: 13px;
		font-weight: 700;
		color: var(--text-primary);
	}
	.nn-line {
		font-size: 12px;
		color: var(--text-secondary);
		line-height: 1.45;
	}
	.nn-line.ok { color: var(--status-completed, #34d399); }
	.nn-line.muted { color: var(--text-tertiary); }
	.nn-actions {
		display: flex;
		align-items: center;
		gap: 6px;
		margin-left: 4px;
	}
	.nn-btn {
		border-radius: 7px;
		padding: 5px 12px;
		font-size: 12px;
		cursor: pointer;
		border: 1px solid var(--border-default);
		background: var(--bg-surface);
		color: var(--text-secondary);
	}
	.nn-btn.primary {
		background: var(--accent);
		border-color: var(--accent);
		color: #fff;
		font-weight: 600;
	}
	.nn-btn.primary:hover { filter: brightness(1.08); }
	.nn-btn.ghost {
		border: none;
		background: none;
		padding: 4px;
	}
	.nn-btn.ghost:hover { color: var(--text-primary); }
</style>
