<!--
	SettingsAlerts — the Alerts section: per-family toggles, desktop
	notification state, test sends, and the per-family notification sound
	pickers (2026-10). Reads/writes the settings store directly.

	Layout (2026-12-12 reorganization): one SETTING PER ROW in an aligned
	grid — toggle · label · visible hint — instead of toggles scattering
	across wrapped rows. Hints that used to hide in `title` attrs now sit
	right in the row (muted); the tooltips stay for narrow widths.
-->
<script lang="ts">
	import { Capacitor } from "@capacitor/core";
	import Select from "$lib/components/Select.svelte";
	import {
		type NotificationSoundFamily,
		type UserSettings,
		NOTIFICATION_SOUNDS,
		playAssignmentSound,
		playBeep,
		playDmSound,
		playMentionSound,
		playMessageSound,
		settingsStore,
		updateSettings,
	} from "$lib/utils/sound";
	import {
		desktopPermission,
		requestDesktopPermission,
		showDesktopNotification,
		testNativeNotification,
	} from "$lib/services/desktop-notifications";
	import { fetchNotifications } from "$lib/services/notifications";
	import { notificationsApi } from "$lib/services/api";

	const isNative = Capacitor.isNativePlatform();
	let sendingTestNotif = $state<"" | "mention" | "assignment" | "native">("");
	let nativeTestMessage = $state("");
	let nativeTestFailed = $state(false);

	async function sendNativeTest() {
		if (sendingTestNotif) return;
		sendingTestNotif = "native";
		nativeTestMessage = "";
		nativeTestFailed = false;
		try {
			await testNativeNotification();
			nativeTestMessage = "Notification sent to your device. If no banner appears, check your notification center and device notification or Focus settings.";
		} catch (err) {
			nativeTestFailed = true;
			nativeTestMessage = err instanceof Error ? err.message : "Could not display the notification. Please try again.";
		} finally {
			sendingTestNotif = "";
		}
	}

	function setSetting(
		key:
			| "sound_mention"
			| "sound_assignment"
			| "sound_message"
			| "sound_general"
			| "sound_dm"
			| "inapp_mentions"
			| "inapp_replies"
			| "inapp_assignments"
			| "inapp_sprint_alerts"
			| "inapp_new_tasks"
			| "notifications_enabled"
			| "desktop_notifications"
			| "desktop_messages"
			| "desktop_dm"
			| "desktop_calls"
			| "desktop_when_focused",
		value: boolean,
	) {
		updateSettings({ [key]: value });
	}

	// ── Per-family notification sound picker (2026-10, Zulip-style) ──────
	const SOUND_FAMILIES: { id: NotificationSoundFamily; label: string; hint: string }[] = [
		{ id: "mention", label: "Mentions", hint: "Someone @mentioned you or replied to your message" },
		{ id: "assignment", label: "Assignments", hint: "A task was assigned to you" },
		{ id: "message", label: "Messages", hint: "New messages in your subscribed streams" },
		{ id: "dm", label: "Direct messages", hint: "New direct messages" },
		{ id: "general", label: "General", hint: "Sprints started, invites, status changes" },
	];

	const soundPickOptions = [
		{ value: "default", label: "Default", hint: "own motif" },
		...NOTIFICATION_SOUNDS.map((s) => ({ value: s.id, label: s.label, hint: s.note })),
	];

	const FAMILY_SAMPLE: Record<NotificationSoundFamily, () => Promise<void>> = {
		mention: playMentionSound,
		assignment: playAssignmentSound,
		message: playMessageSound,
		dm: playDmSound,
		general: playBeep,
	};

	function soundPickOf(family: NotificationSoundFamily): string {
		return $settingsStore[`sound_pick_${family}` as keyof UserSettings] as string;
	}

	function setSoundPick(family: NotificationSoundFamily, value: string | number | null): void {
		updateSettings({
			[`sound_pick_${family}`]: (value as string) || "default",
		} as unknown as Partial<UserSettings>);
		// Play the freshly-picked cue immediately — hear what you chose.
		void FAMILY_SAMPLE[family]();
	}

	async function sendTestNotification(kind: "mention" | "assignment") {
		if (sendingTestNotif) return;
		sendingTestNotif = kind;
		try {
			await requestDesktopPermission();
			if (kind === "mention") {
				await notificationsApi.testMention();
			} else {
				await notificationsApi.testTaskAssignment();
			}
			await fetchNotifications();
			await showDesktopNotification({
				title: kind === "mention" ? "Test mention" : "Test assignment",
				body: "Desktop notifications are working ✅ (popups show while the app is in the background)",
				tag: `sprintflow-test-${kind}`,
				force: true,
			});
		} catch (err) {
			console.error("[Notifications] Test send failed:", err);
		} finally {
			sendingTestNotif = "";
		}
	}
</script>

<p class="theme-subtitle">
	Sounds and desktop popups for messages, direct messages, mentions,
	assignments, calls and general notifications — every family has its
	own switch. Test buttons send a real ping to yourself.
</p>

<!-- ── Sound alerts ─────────────────────────────────────────────────── -->
<div class="settings-group">
	<span class="pref-group-title">Sound alerts</span>
	<label class="setting-row" title="Master switch — every sound SprintFlow plays">
		<input
			type="checkbox"
			checked={$settingsStore.notifications_enabled}
			onchange={(e) => setSetting("notifications_enabled", e.currentTarget.checked)}
		/>
		<span class="setting-label">All alert sounds</span>
		<span class="setting-hint">Master switch — every sound SprintFlow plays</span>
	</label>
	<label class="setting-row sub" class:dim={!$settingsStore.notifications_enabled} title="Play a sound when someone @mentions you">
		<input
			type="checkbox"
			checked={$settingsStore.sound_mention}
			onchange={(e) => setSetting("sound_mention", e.currentTarget.checked)}
		/>
		<span class="setting-label">Mentions</span>
		<span class="setting-hint">Someone @mentions you or replies to your message</span>
	</label>
	<label class="setting-row sub" class:dim={!$settingsStore.notifications_enabled} title="Play a sound when a task is assigned to you">
		<input
			type="checkbox"
			checked={$settingsStore.sound_assignment}
			onchange={(e) => setSetting("sound_assignment", e.currentTarget.checked)}
		/>
		<span class="setting-label">Assignments</span>
		<span class="setting-hint">A task is assigned to you</span>
	</label>
	<label class="setting-row sub" class:dim={!$settingsStore.notifications_enabled} title="Play a sound for new messages in streams you subscribe to">
		<input
			type="checkbox"
			checked={$settingsStore.sound_message}
			onchange={(e) => setSetting("sound_message", e.currentTarget.checked)}
		/>
		<span class="setting-label">Messages</span>
		<span class="setting-hint">New messages in streams you subscribe to</span>
	</label>
	<label class="setting-row sub" class:dim={!$settingsStore.notifications_enabled} title="Play a distinct sound for direct messages">
		<input
			type="checkbox"
			checked={$settingsStore.sound_dm}
			onchange={(e) => setSetting("sound_dm", e.currentTarget.checked)}
		/>
		<span class="setting-label">Direct messages</span>
		<span class="setting-hint">New direct messages</span>
	</label>
	<label class="setting-row sub" class:dim={!$settingsStore.notifications_enabled} title="Play a sound for general notifications (sprints, invites, status changes)">
		<input
			type="checkbox"
			checked={$settingsStore.sound_general}
			onchange={(e) => setSetting("sound_general", e.currentTarget.checked)}
		/>
		<span class="setting-label">General</span>
		<span class="setting-hint">Sprints started, invites, status changes</span>
	</label>
</div>

<!-- ── In-app popups ────────────────────────────────────────────────── -->
<div class="settings-group">
	<span class="pref-group-title">In-app popups</span>
	<label class="setting-row" title="Show a bottom-right card when someone mentions you">
		<input
			type="checkbox"
			checked={$settingsStore.inapp_mentions}
			onchange={(e) => setSetting("inapp_mentions", e.currentTarget.checked)}
		/>
		<span class="setting-label">Mentions</span>
		<span class="setting-hint">Bottom-right card when someone @mentions you</span>
	</label>
	<label class="setting-row" title="Show a bottom-right card when someone replies to you">
		<input
			type="checkbox"
			checked={$settingsStore.inapp_replies}
			onchange={(e) => setSetting("inapp_replies", e.currentTarget.checked)}
		/>
		<span class="setting-label">Replies</span>
		<span class="setting-hint">Bottom-right card when someone replies to you</span>
	</label>
	<label class="setting-row" title="Show a card when a task is assigned to you">
		<input
			type="checkbox"
			checked={$settingsStore.inapp_assignments}
			onchange={(e) => setSetting("inapp_assignments", e.currentTarget.checked)}
		/>
		<span class="setting-label">Task assignments</span>
		<span class="setting-hint">Card when a task is assigned to you</span>
	</label>
	<label class="setting-row" title="Show a card for sprint lifecycle alerts (started, closing, closed)">
		<input
			type="checkbox"
			checked={$settingsStore.inapp_sprint_alerts}
			onchange={(e) => setSetting("inapp_sprint_alerts", e.currentTarget.checked)}
		/>
		<span class="setting-label">Sprint alerts</span>
		<span class="setting-hint">Sprint started, closing, closed</span>
	</label>
	<label class="setting-row" title="Show a card when a new task lands on a sprint you follow">
		<input
			type="checkbox"
			checked={$settingsStore.inapp_new_tasks}
			onchange={(e) => setSetting("inapp_new_tasks", e.currentTarget.checked)}
		/>
		<span class="setting-label">New sprint tasks</span>
		<span class="setting-hint">A new task lands on a sprint you follow</span>
	</label>
</div>

<!-- ── Desktop notifications ────────────────────────────────────────── -->
<div class="settings-group" class:dim={!$settingsStore.desktop_notifications && $desktopPermission === "granted"}>
	<span class="pref-group-title">{isNative ? "Device notifications" : "Desktop notifications"}</span>
	<div class="setting-row head-row">
		<span class="setting-label">Popups outside the app</span>
		<span class="setting-hint">
			{#if $desktopPermission === "granted"}
				<span class="pref-state ok" title="Browser permission: granted"
					>{$settingsStore.desktop_notifications ? "Granted · On" : "Granted · Muted"}</span
				>
			{:else if $desktopPermission === "denied"}
				<span class="unblock-hint">
					{#if isNative}Allow notifications for SprintFlow in your device settings.
					{:else}Blocked in your browser — click the 🔒 / site icon in the
					address bar → Notifications → Allow, then reload.{/if}
				</span>
			{:else if $desktopPermission === "unsupported"}
				<span class="pref-state">Not supported by this browser</span>
			{:else}
				<span class="pref-state">Ask for browser permission to enable</span>
			{/if}
		</span>
		{#if $desktopPermission === "granted"}
			<button
				class="pref-btn"
				title="Stop showing desktop popups"
				onclick={() => setSetting("desktop_notifications", !$settingsStore.desktop_notifications)}
			>{$settingsStore.desktop_notifications ? "Mute" : "Unmute"}</button>
		{:else if $desktopPermission !== "denied" && $desktopPermission !== "unsupported"}
			<button class="pref-btn accent" onclick={() => requestDesktopPermission()}>Enable</button>
		{/if}
	</div>
	<label class="setting-row sub" title="Show a desktop popup for new messages in streams you subscribe to">
		<input
			type="checkbox"
			checked={$settingsStore.desktop_messages}
			onchange={(e) => setSetting("desktop_messages", e.currentTarget.checked)}
		/>
		<span class="setting-label">Messages</span>
		<span class="setting-hint">New messages in your streams</span>
	</label>
	<label class="setting-row sub" title="Show a desktop popup for new direct messages">
		<input
			type="checkbox"
			checked={$settingsStore.desktop_dm}
			onchange={(e) => setSetting("desktop_dm", e.currentTarget.checked)}
		/>
		<span class="setting-label">Direct messages</span>
		<span class="setting-hint">New direct messages</span>
	</label>
	<label class="setting-row sub" title="Show a desktop popup for incoming calls and raid calls">
		<input
			type="checkbox"
			checked={$settingsStore.desktop_calls}
			onchange={(e) => setSetting("desktop_calls", e.currentTarget.checked)}
		/>
		<span class="setting-label">Calls &amp; raids</span>
		<span class="setting-hint">Incoming calls and raid calls</span>
	</label>
	<label
		class="setting-row sub"
		title="Popups normally wait until the SprintFlow window is in the background — the in-app bell and sounds cover it while you are looking. Turn this on to always pop."
	>
		<input
			type="checkbox"
			checked={$settingsStore.desktop_when_focused}
			onchange={(e) => setSetting("desktop_when_focused", e.currentTarget.checked)}
		/>
		<span class="setting-label">Pop while focused</span>
		<span class="setting-hint">Pop even while SprintFlow is the front window</span>
	</label>
	<div class="pref-row pref-tests">
		<button
			class="notif-test-btn"
			title="Send a sample mention notification to yourself"
			disabled={sendingTestNotif !== ""}
			onclick={() => sendTestNotification("mention")}
		>{sendingTestNotif === "mention" ? "…" : "💬"} Test mention</button>
		<button
			class="notif-test-btn"
			title="Send a sample task-assignment notification to yourself"
			disabled={sendingTestNotif !== ""}
			onclick={() => sendTestNotification("assignment")}
		>{sendingTestNotif === "assignment" ? "…" : "🙋"} Test assignment</button>
		<button
			type="button"
			class="notif-test-btn"
			title="Show a native device notification, even while this app is focused or alerts are muted"
			disabled={sendingTestNotif !== ""}
			onclick={sendNativeTest}
		>{sendingTestNotif === "native" ? "…" : "🔔"} Test native notification</button>
	</div>
	{#if nativeTestMessage}
		<p class="native-test-message" class:failed={nativeTestFailed} role="status">{nativeTestMessage}</p>
	{/if}
</div>

<!-- ── Notification sound per event ─────────────────────────────────── -->
<div class="settings-group">
	<span class="pref-group-title">Notification sound per event</span>
	<p class="sound-pick-hint">
		The default keeps a distinct motif per event. If a cue is too
		subtle over music or noise, pick a louder one — each event can
		use a different sound.
	</p>
	{#each SOUND_FAMILIES as fam (fam.id)}
		<div class="setting-row sound-pick-row" title={fam.hint}>
			<span class="setting-label">{fam.label}</span>
			<span class="sound-pick-combo">
				<Select
					variant="ghost"
					size="sm"
					value={soundPickOf(fam.id)}
					controlled
					ariaLabel="Sound for {fam.label}"
					options={soundPickOptions}
					onchange={(v) => setSoundPick(fam.id, v)}
				/>
			</span>
			<button
				type="button"
				class="sound-preview-btn"
				title="Play a sample of the selected sound"
				aria-label="Play a sample of the {fam.label} sound"
				onclick={() => void FAMILY_SAMPLE[fam.id]()}
			>
				<span class="ph ph-speaker-high" aria-hidden="true"></span>
			</button>
		</div>
	{/each}
</div>

<style>
	.settings-group {
		display: flex;
		flex-direction: column;
		gap: 4px;
		padding: 14px;
		border: 1px solid var(--border-subtle);
		border-radius: var(--rounded-md, 8px);
		background: var(--bg-surface);
		margin-bottom: 14px;
	}
	.settings-group > .pref-group-title {
		margin-bottom: 8px;
	}

	/* ── The aligned setting row: toggle · label · hint ──
	   One grid shared by EVERY row so labels and hints line up in
	   columns across all four groups. */
	.setting-row {
		display: grid;
		grid-template-columns: 26px 190px 1fr;
		align-items: center;
		gap: 10px;
		padding: 5px 6px;
		margin: 0 -6px;
		border-radius: var(--rounded-sm, 4px);
		cursor: pointer;
		transition: background 0.12s;
	}
	.setting-row:hover {
		background: var(--bg-highlight);
	}
	.setting-row.sub {
		/* indented children under a master/head row */
		padding-left: 14px;
	}
	.setting-row.dim {
		opacity: 0.45;
	}
	div.setting-row {
		/* head + sound rows are not clickable as a whole */
		cursor: default;
	}
	.setting-row.head-row {
		grid-template-columns: 190px 1fr auto;
	}

	.setting-label {
		font-size: 12px;
		color: var(--text-primary);
		user-select: none;
	}
	.setting-hint {
		font-size: 11px;
		line-height: 1.4;
		color: var(--text-tertiary);
		user-select: none;
		min-width: 0;
	}

	.pref-group-title {
		font-size: 10px;
		font-weight: var(--font-semibold, 600);
		letter-spacing: 0.05em;
		text-transform: uppercase;
		color: var(--text-tertiary);
		cursor: default;
		user-select: none;
	}

	.setting-row input[type="checkbox"] {
		appearance: none;
		-webkit-appearance: none;
		width: 26px;
		height: 15px;
		border-radius: 999px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		position: relative;
		cursor: pointer;
		margin: 0;
		flex-shrink: 0;
		transition:
			background 0.15s,
			border-color 0.15s;
	}
	.setting-row input[type="checkbox"]::after {
		content: "";
		position: absolute;
		top: 1px;
		left: 1px;
		width: 11px;
		height: 11px;
		border-radius: 999px;
		background: var(--text-tertiary);
		transition:
			transform 0.15s,
			background 0.15s;
	}
	.setting-row input[type="checkbox"]:checked {
		background: var(--accent);
		border-color: var(--accent);
	}
	.setting-row input[type="checkbox"]:checked::after {
		transform: translateX(11px);
		background: #fff;
	}

	.pref-state {
		font-size: 11px;
		color: var(--text-tertiary);
	}
	.pref-state.ok {
		color: var(--status-done, var(--accent));
	}
	.unblock-hint {
		font-size: 10.5px;
		color: var(--status-blocked, #f87171);
	}
	.pref-btn {
		padding: 3px 10px;
		border: 1px solid var(--border-default);
		border-radius: var(--rounded-xs, 4px);
		background: transparent;
		color: var(--text-secondary);
		font-family: inherit;
		font-size: 11px;
		cursor: pointer;
		transition: border-color 0.15s, color 0.15s;
	}
	.pref-btn:hover {
		border-color: var(--accent);
		color: var(--accent);
	}
	.pref-btn.accent {
		border-color: var(--accent);
		color: var(--accent);
	}

	.pref-tests {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
		padding: 8px 6px 2px;
		margin: 4px -6px 0;
		border-top: 1px solid var(--border-subtle);
	}
	.notif-test-btn {
		padding: 4px 10px;
		border: 1px dashed var(--border-default);
		border-radius: var(--rounded-xs, 4px);
		background: transparent;
		color: var(--text-secondary);
		font-family: inherit;
		font-size: 11px;
		cursor: pointer;
		transition: border-color 0.15s, color 0.15s;
	}
	.notif-test-btn:hover:not(:disabled) {
		border-color: var(--accent);
		color: var(--accent);
	}
	.notif-test-btn:disabled {
		opacity: 0.6;
		cursor: default;
	}

	.native-test-message {
		margin: 4px 0 0;
		padding: 0 6px;
		font-size: 12px;
		line-height: 1.5;
		color: var(--text-secondary);
	}
	.native-test-message.failed {
		color: var(--status-blocked, #ef4444);
	}

	/* ── Per-family sound picker rows (2026-10) ── */
	.sound-pick-hint {
		margin: 0 0 4px;
		padding: 0 6px;
		font-size: 11.5px;
		line-height: 1.5;
		color: var(--text-tertiary);
	}
	/* same left offset as the label column above (26px toggle + 10px gap) */
	.sound-pick-row {
		grid-template-columns: 190px minmax(0, 260px) 26px;
		cursor: default;
	}
	.sound-pick-combo {
		min-width: 0;
		display: inline-flex;
		border: 1px solid var(--border-default);
		border-radius: 6px;
		background: var(--bg-deep);
	}
	.sound-pick-combo :global(.sf-select) {
		max-width: 100%;
	}
	.sound-pick-combo :global(.sf-select .sf-text) {
		max-width: 170px;
	}
	.sound-preview-btn {
		width: 26px;
		height: 26px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
		border: 1px solid var(--border-default);
		border-radius: 6px;
		background: transparent;
		color: var(--text-secondary);
		font-size: 14px;
		cursor: pointer;
		transition: border-color 0.15s, color 0.15s, background 0.15s;
	}
	.sound-preview-btn:hover {
		border-color: var(--accent);
		color: var(--accent);
		background: var(--bg-highlight);
	}

	@media (max-width: 767px) {
		/* narrow: hint wraps under the label instead of its own column */
		.setting-row {
			grid-template-columns: 26px 1fr;
			grid-template-areas: "toggle label" ". hint";
		}
		.setting-row > input[type="checkbox"] {
			grid-area: toggle;
		}
		.setting-row > .setting-label {
			grid-area: label;
		}
		.setting-row > .setting-hint {
			grid-area: hint;
		}
		.setting-row.head-row {
			grid-template-columns: 1fr auto;
			grid-template-areas: "label btn" "hint btn";
		}
		.setting-row.head-row > .setting-label {
			grid-area: label;
		}
		.setting-row.head-row > .setting-hint {
			grid-area: hint;
		}
		.setting-row.head-row > .pref-btn {
			grid-area: btn;
		}
		.sound-pick-row {
			grid-template-columns: 1fr 26px;
			grid-template-areas: "name ." "combo btn";
		}
		.sound-pick-row > .setting-label {
			grid-area: name;
		}
		.sound-pick-row > .sound-pick-combo {
			grid-area: combo;
		}
		.sound-pick-row > .sound-preview-btn {
			grid-area: btn;
		}
	}
</style>
