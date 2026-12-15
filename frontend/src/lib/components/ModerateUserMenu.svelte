<!--
	ModerateUserMenu — the shared moderation menu (2026-12): a shield
	trigger + OptionMenu with the tier-appropriate actions for ONE target
	user in ONE stream. Rendered by the message action strip (ChatBox) and
	the member lists (roster / admin modal) whenever the payload stamps
	`can_moderate`.

	Tiers enforced SERVER-side (the client only hides what the caller
	cannot do): warn/mute/remove for stream moderators (owner, team admin
	of an assigned team, superuser); ban needs owner/SU (`canBan` prop —
	stream STRUCTURE, D1). Every action sends a PRIVATE notice (D4); no
	public shaming.

	Product rules honored: one field + Enter → promptDialog (warn/mute
	custom duration); one confirm → confirmDialog (remove/ban/DM-block).
	Native dialogs never appear.
-->
<script lang="ts">
	import OptionMenu from "./OptionMenu.svelte";
	import type { OptionMenuItem } from "./OptionMenu.svelte";
	import { alertDialog, confirmDialog, promptDialog } from "$lib/services/dialogs.svelte";
	import { moderationApi } from "$lib/services/api";

	interface Props {
		userId: string;
		userName?: string | null;
		streamId: string;
		/** Stream STRUCTURE (ban) — owner/SU only. Hidden when false. */
		canBan?: boolean;
		/** Extra class for the trigger button (strip sizing). */
		triggerClass?: string;
		/** Called after a successful action (lists reload, rows update). */
		onaction?: () => void;
	}

	let { userId, userName = null, streamId, canBan = false, triggerClass = "", onaction }: Props = $props();

	let open = $state(false);
	let trigger: HTMLButtonElement | null = $state(null);

	const who = $derived(userName || "this member");

	const items = $derived<OptionMenuItem[]>([
		{ value: "warn", label: "Warn…", emoji: "⚠️" },
		{ value: "mute-10", label: "Mute 10 minutes", emoji: "🔇" },
		{ value: "mute-60", label: "Timeout 1 hour", emoji: "⏳" },
		{ value: "mute-480", label: "Timeout 8 hours", emoji: "⏳" },
		{ value: "mute-1440", label: "Timeout 1 day", emoji: "⏳" },
		{ value: "mute-custom", label: "Custom timeout…", emoji: "⏱️" },
		{ value: "block-dm", label: "Restrict DMs in stream", emoji: "🚫" },
		{ value: "remove", label: "Remove from stream", emoji: "📤" },
		...(canBan ? [{ value: "ban", label: "Ban from stream", emoji: "⛔" }] : []),
	]);

	function fail(e: unknown) {
		void alertDialog({
			title: "Moderation failed",
			message: e instanceof Error ? e.message : String(e),
			tone: "error",
		});
	}

	async function act(value: string) {
		open = false;
		try {
			switch (value) {
				case "warn": {
					const reason = await promptDialog({
						title: `Warn ${who}`,
						message: "They receive a private notice with your reason.",
						placeholder: "Reason (optional)",
					});
					if (reason === null) return;
					await moderationApi.warnInStream(streamId, userId, reason || undefined);
					break;
				}
				case "mute-10":
					await moderationApi.restrict(streamId, userId, { muteMinutes: 10 });
					break;
				case "mute-60":
					await moderationApi.restrict(streamId, userId, { muteMinutes: 60 });
					break;
				case "mute-480":
					await moderationApi.restrict(streamId, userId, { muteMinutes: 480 });
					break;
				case "mute-1440":
					await moderationApi.restrict(streamId, userId, { muteMinutes: 1440 });
					break;
				case "mute-custom": {
					const minutes = await promptDialog({
						title: `Timeout ${who}`,
						message: "Duration in minutes (they can still read everything).",
						placeholder: "Minutes",
						inputType: "number",
						required: true,
					});
					if (minutes === null) return;
					const n = Number.parseInt(minutes, 10);
					if (!Number.isFinite(n) || n <= 0) {
						void alertDialog({ title: "Invalid duration", message: "Enter a positive number of minutes.", tone: "error" });
						return;
					}
					await moderationApi.restrict(streamId, userId, { muteMinutes: n });
					break;
				}
				case "block-dm": {
					const ok = await confirmDialog({
						title: `Restrict DMs for ${who}`,
						message: "They can no longer DM anyone who is in this stream. Reading is never affected.",
						confirmText: "Restrict",
					});
					if (!ok) return;
					await moderationApi.restrict(streamId, userId, { blockDm: true });
					break;
				}
				case "remove": {
					const ok = await confirmDialog({
						title: `Remove ${who} from the stream?`,
						message: "Their subscription is removed and they get a private notice.",
						confirmText: "Remove",
						danger: true,
					});
					if (!ok) return;
					await moderationApi.removeSubscriber(streamId, userId);
					break;
				}
				case "ban": {
					const reason = await promptDialog({
						title: `Ban ${who}`,
						message: "Bans are reversible from the stream's moderation list.",
						placeholder: "Reason (optional)",
					});
					if (reason === null) return;
					await moderationApi.ban(streamId, userId, reason || undefined);
					break;
				}
			}
			onaction?.();
		} catch (e) {
			fail(e);
		}
	}
</script>

<button
	bind:this={trigger}
	class="msg-action moderate-trigger {triggerClass}"
	title="Moderate {who}"
	onclick={() => (open = !open)}
>
	<i class="ph ph-shield-warning"></i>
</button>
<OptionMenu
	bind:open
	trigger={trigger}
	{items}
	onclose={() => (open = false)}
	onpick={(value) => void act(value)}
	align="right"
/>

<style>
	/* Self-contained trigger: matches the row-action icon buttons it rides
	   with (the message strip's .msg-action and the roster cluster). */
	.moderate-trigger {
		width: 22px;
		height: 22px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		padding: 0;
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 13px;
		border-radius: 5px;
		transition: all 0.15s;
	}
	.moderate-trigger:hover {
		color: var(--status-in-progress, var(--accent));
		background: color-mix(in srgb, var(--status-in-progress, var(--accent)) 14%, transparent);
	}
</style>
